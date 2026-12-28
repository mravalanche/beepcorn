# SPDX-License-Identifier: AGPL-3.0-only

from xml.etree import ElementTree

import httpx
import pytest

from beepcorn import plex
from beepcorn.artwork import MAX_IMAGE_BYTES

ORIGIN = "https://media.example.test:32400"
SERVER_ID = "fixture-artwork-server"
ACCOUNT_TOKEN = "fixture-cloud-token"
SERVER_TOKEN = "fixture-server-token"
SCOPE = {
    "account_profile_id": "78",
    "server_id": SERVER_ID,
    "server_url": ORIGIN,
    "rating_key": "42",
}
POSTERS_PATH = "/library/metadata/42/posters"
BUNDLE_PATH = "/library/metadata/42/file"
BUNDLE_REFERENCE = "metadata://posters/local-agent_poster-1"
BUNDLE_THUMB = f"{BUNDLE_PATH}?url=metadata%3A%2F%2Fposters%2Flocal-agent_poster-1"
THUMB_PATH = "/library/metadata/42/thumb/12345"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def poster_fixture(
    choices: list[tuple[str, bool]],
    requests: list[httpx.Request],
    *,
    image: httpx.Response | None = None,
    profile: int = 78,
) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert request.headers.get("Cookie") is None
        sent_token = request.headers.get("X-Plex-Token")
        if request.url.host == "plex.tv" and request.url.path == "/api/v2/user":
            assert sent_token == ACCOUNT_TOKEN
            return httpx.Response(200, json={"id": profile})
        if request.url.host == "clients.plex.tv":
            assert request.url.path == "/api/v2/resources"
            assert sent_token == ACCOUNT_TOKEN
            return httpx.Response(
                200,
                json=[
                    {
                        "clientIdentifier": SERVER_ID,
                        "provides": "server",
                        "accessToken": SERVER_TOKEN,
                        "connections": [{"uri": ORIGIN}],
                    }
                ],
            )

        assert request.url.host == "media.example.test"
        if request.url.path == "/identity":
            assert sent_token is None
            return httpx.Response(
                200,
                content=f'<MediaContainer machineIdentifier="{SERVER_ID}"/>'.encode(),
            )
        assert sent_token == SERVER_TOKEN
        if request.url.path == POSTERS_PATH:
            assert request.headers["Accept"] == "application/xml"
            root = ElementTree.Element("MediaContainer", {"size": str(len(choices))})
            for thumb, selected in choices:
                ElementTree.SubElement(
                    root,
                    "Photo",
                    {"thumb": thumb, "selected": str(int(selected))},
                )
            return httpx.Response(200, content=ElementTree.tostring(root))
        if request.url.path == BUNDLE_PATH:
            assert dict(request.url.params) == {"url": BUNDLE_REFERENCE}
        else:
            assert request.url.path == THUMB_PATH
            assert not request.url.query
        assert "image/png" in request.headers["Accept"]
        return (
            image if image is not None else httpx.Response(200, content=b"image data")
        )

    return httpx.MockTransport(handle)


@pytest.mark.anyio
async def test_poster_listing_and_download_use_only_verified_server() -> None:
    requests: list[httpx.Request] = []
    transport = poster_fixture([(BUNDLE_THUMB, True), (THUMB_PATH, False)], requests)
    choices = await plex.fetch_posters(
        ACCOUNT_TOKEN, "fixture-client", **SCOPE, transport=transport
    )
    assert [choice.selected for choice in choices] == [True, False]
    assert len({choice.id for choice in choices}) == 2
    assert all(len(choice.id) == 64 for choice in choices)
    assert all(BUNDLE_REFERENCE not in repr(choice) for choice in choices)
    assert [request.url.path for request in requests] == [
        "/api/v2/user",
        "/api/v2/resources",
        "/identity",
        POSTERS_PATH,
    ]

    requests.clear()
    assert (
        await plex.fetch_poster(
            ACCOUNT_TOKEN,
            "fixture-client",
            **SCOPE,
            poster_id=choices[0].id,
            transport=transport,
        )
        == b"image data"
    )
    assert [request.url.path for request in requests][-2:] == [
        POSTERS_PATH,
        BUNDLE_PATH,
    ]


@pytest.mark.anyio
async def test_poster_choices_skip_untrusted_paths_and_require_unchanged_listing() -> (
    None
):
    requests: list[httpx.Request] = []
    raw_choices = [
        ("https://other.example.test/private.jpg", True),
        ("//other.example.test/private.jpg", False),
        ("/library/metadata/99/thumb/12345", False),
        (f"{THUMB_PATH}?X-Plex-Token=untrusted", False),
        (f"{BUNDLE_THUMB}&url=upload%3A%2F%2Fposters%2Fother", False),
        (f"{BUNDLE_PATH}?url=metadata://posters/../internal", False),
        (f"{BUNDLE_PATH}?url=metadata://posters%252f..%252finternal", False),
        (f"{BUNDLE_PATH}?url=https://other.example.test/private.jpg", False),
        ("/library/metadata/42/%2e%2e/file", False),
        (THUMB_PATH, True),
    ]
    transport = poster_fixture(raw_choices, requests)
    (choice,) = await plex.fetch_posters(
        ACCOUNT_TOKEN, "fixture-client", **SCOPE, transport=transport
    )
    assert choice.selected

    raw_choices[:] = [(BUNDLE_THUMB, True)]
    requests.clear()
    with pytest.raises(plex.PlexPosterUnavailableError):
        await plex.fetch_poster(
            ACCOUNT_TOKEN,
            "fixture-client",
            **SCOPE,
            poster_id=choice.id,
            transport=transport,
        )
    assert requests[-1].url.path == POSTERS_PATH

    requests.clear()
    with pytest.raises(plex.PlexPosterUnavailableError):
        await plex.fetch_poster(
            ACCOUNT_TOKEN,
            "fixture-client",
            **SCOPE,
            poster_id=THUMB_PATH,
            transport=transport,
        )
    assert not requests


@pytest.mark.anyio
async def test_poster_scope_requires_the_saved_account_and_advertised_origin() -> None:
    requests: list[httpx.Request] = []
    raised = pytest.raises(plex.PlexSelectionError, match="account differs")
    with raised:
        await plex.fetch_posters(
            ACCOUNT_TOKEN,
            "fixture-client",
            **SCOPE,
            transport=poster_fixture([], requests, profile=222),
        )
    assert [request.url.path for request in requests] == ["/api/v2/user"]
    requests.clear()
    with pytest.raises(plex.PlexSelectionError):
        await plex.fetch_posters(
            ACCOUNT_TOKEN,
            "fixture-client",
            **(SCOPE | {"server_url": "https://other.example.test"}),
            transport=poster_fixture([], requests),
        )
    assert [request.url.path for request in requests] == [
        "/api/v2/user",
        "/api/v2/resources",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("reason", ["redirect", "size"])
async def test_poster_download_refuses_redirects_and_overlarge_images(
    reason: str,
) -> None:
    requests: list[httpx.Request] = []
    image = (
        httpx.Response(302, headers={"Location": "https://other.example.test/photo"})
        if reason == "redirect"
        else httpx.Response(200, content=b"x" * (MAX_IMAGE_BYTES + 1))
    )
    transport = poster_fixture([(THUMB_PATH, True)], requests, image=image)
    (choice,) = await plex.fetch_posters(
        ACCOUNT_TOKEN, "fixture-client", **SCOPE, transport=transport
    )
    with pytest.raises(plex.PlexProbeError) as error:
        await plex.fetch_poster(
            ACCOUNT_TOKEN,
            "fixture-client",
            **SCOPE,
            poster_id=choice.id,
            transport=transport,
        )
    assert requests[-1].url.path == THUMB_PATH
    assert "other.example" not in str(error.value)
    assert ACCOUNT_TOKEN not in str(error.value)
    assert SERVER_TOKEN not in str(error.value)
