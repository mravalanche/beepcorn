# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import logging
import sys
from dataclasses import replace

import httpx
import pytest

from beepcorn import plex_probe

ACCOUNT_TOKEN = "fixture-account-token"
SERVER_TOKEN = "fixture-server-token"
SERVER_ORIGIN = "https://server.example.test:32400"
SERVER_ID = "fixture-server"
TARGET_URL = f"{SERVER_ORIGIN}/library/metadata/42?skipRefresh=1"
SESSIONS_URL = f"{SERVER_ORIGIN}/status/sessions"
IDENTITY_URL = f"{SERVER_ORIGIN}/identity"
RESOURCES_URL = "https://clients.plex.tv/api/v2/resources?includeHttps=1"
CONFIG = plex_probe.ProbeConfig(
    server_url=f"{SERVER_ORIGIN}/",
    server_id=SERVER_ID,
    client_id="fixture-client",
    token=ACCOUNT_TOKEN,
    profile_id="700",
    rating_key="42",
)


type PlexFixture = tuple[dict[str, httpx.Response], list[httpx.Request]]


@pytest.fixture
def plex() -> PlexFixture:
    return {
        "https://plex.tv/api/v2/user": httpx.Response(
            200, json={"id": 700, "authToken": ACCOUNT_TOKEN, "email": "private email"}
        ),
        RESOURCES_URL: httpx.Response(
            200,
            json=[
                {
                    "clientIdentifier": "other-server",
                    "provides": "server",
                    "accessToken": "other-token",
                },
                {
                    "clientIdentifier": SERVER_ID,
                    "provides": "server",
                    "accessToken": SERVER_TOKEN,
                    "connections": [{"uri": SERVER_ORIGIN}],
                },
            ],
        ),
        IDENTITY_URL: httpx.Response(
            200, text=f'<MediaContainer machineIdentifier="{SERVER_ID}"/>'
        ),
        "https://plex.tv/api/v2/home/users": httpx.Response(
            200, text='<home><users><user id="700"/><user id="701"/></users></home>'
        ),
        TARGET_URL: httpx.Response(
            200, json={"MediaContainer": {"Metadata": [{"ratingKey": "42"}]}}
        ),
        SESSIONS_URL: httpx.Response(
            200,
            json={
                "MediaContainer": {
                    "size": 1,
                    "Metadata": [{"title": "private title", "token": SERVER_TOKEN}],
                }
            },
        ),
    }, []


def run_probe(
    config: plex_probe.ProbeConfig,
    responses: dict[str, httpx.Response],
    requests: list[httpx.Request],
) -> plex_probe.ProbeResult:
    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return responses[str(request.url)]

    return asyncio.run(plex_probe.probe(config, transport=httpx.MockTransport(respond)))


def test_resolves_server_profile_target_and_session_count(
    plex: PlexFixture,
    caplog: pytest.LogCaptureFixture,
) -> None:
    responses, requests = plex
    caplog.set_level(logging.DEBUG)
    result = run_probe(CONFIG, responses, requests)

    assert result == plex_probe.ProbeResult(
        SERVER_ID, "700", ("700", "701"), "visible", 1
    )
    assert [str(request.url) for request in requests] == list(responses)
    assert [request.headers.get("X-Plex-Token") for request in requests] == [
        ACCOUNT_TOKEN,
        ACCOUNT_TOKEN,
        None,
        ACCOUNT_TOKEN,
        SERVER_TOKEN,
        SERVER_TOKEN,
    ]
    for request in requests:
        assert request.method == "GET"
        assert request.content == b""
        assert request.headers["X-Plex-Client-Identifier"] == CONFIG.client_id
        assert "X-Plex-Token" not in request.url.params
    for secret in (ACCOUNT_TOKEN, SERVER_TOKEN, "private email", "private title"):
        assert secret not in repr(result)
        assert secret not in repr(CONFIG)
        assert secret not in caplog.text


@pytest.mark.parametrize(
    ("config", "error"),
    [
        (replace(CONFIG, token=""), "BEEPCORN_PLEX_TOKEN"),
        (replace(CONFIG, token="invalid\nvalue"), "invalid format"),
        (replace(CONFIG, client_id=""), "BEEPCORN_PLEX_CLIENT_ID"),
        (replace(CONFIG, profile_id=None), "Supply a profile identifier"),
        (replace(CONFIG, rating_key="../history"), "numeric Plex target"),
        (replace(CONFIG, server_url="http://server.example.test"), "trusted HTTPS"),
        (
            replace(CONFIG, server_url="https://user@server.example.test"),
            "trusted HTTPS",
        ),
        (replace(CONFIG, server_url=f"{SERVER_ORIGIN}?token=value"), "trusted HTTPS"),
        (replace(CONFIG, server_url=f"{SERVER_ORIGIN}/library"), "trusted HTTPS"),
    ],
)
def test_invalid_config_stops_before_network(
    config: plex_probe.ProbeConfig, error: str
) -> None:
    requests: list[httpx.Request] = []
    with pytest.raises(plex_probe.PlexProbeError, match=error):
        run_probe(config, {}, requests)
    assert requests == []


def test_uses_profile_bound_credentials_and_reports_restricted_reads(
    plex: PlexFixture,
) -> None:
    responses, requests = plex
    responses["https://plex.tv/api/v2/home/users"] = httpx.Response(403)
    responses[SESSIONS_URL] = httpx.Response(401)
    result = run_probe(replace(CONFIG, profile_id="701"), responses, requests)

    assert result == plex_probe.ProbeResult(
        SERVER_ID, "700", None, "profile_mismatch", None
    )
    assert TARGET_URL not in [str(request.url) for request in requests]


@pytest.mark.parametrize("status_code", [403, 404])
def test_unavailable_target_and_empty_sessions(
    plex: PlexFixture, status_code: int
) -> None:
    responses, requests = plex
    responses[TARGET_URL] = httpx.Response(status_code)
    responses[SESSIONS_URL] = httpx.Response(200, json={"MediaContainer": {"size": 0}})

    result = run_probe(CONFIG, responses, requests)
    assert result.visibility == "not_visible"
    assert result.observed_session_count == 0


def test_discovery_can_omit_target(
    plex: PlexFixture,
) -> None:
    responses, requests = plex
    result = run_probe(
        replace(CONFIG, profile_id=None, rating_key=None), responses, requests
    )

    assert result.visibility == "not_requested"
    assert TARGET_URL not in [str(request.url) for request in requests]


@pytest.mark.parametrize(
    ("server_url", "identity", "error"),
    [
        (
            "https://wrong.example.test",
            SERVER_ID,
            "absent from the selected Plex resource",
        ),
        (SERVER_ORIGIN, "different-server", "does not match the selected server"),
    ],
)
def test_server_token_never_reaches_an_unverified_origin(
    plex: PlexFixture,
    server_url: str,
    identity: str,
    error: str,
) -> None:
    responses, requests = plex
    responses[IDENTITY_URL] = httpx.Response(
        200, text=f'<MediaContainer machineIdentifier="{identity}"/>'
    )
    with pytest.raises(plex_probe.PlexProbeError, match=error):
        run_probe(replace(CONFIG, server_url=server_url), responses, requests)
    assert all(
        request.headers.get("X-Plex-Token") != SERVER_TOKEN for request in requests
    )
    assert all(request.url.host != "wrong.example.test" for request in requests)


def test_rejects_ambiguous_server_resources(
    plex: PlexFixture,
) -> None:
    responses, requests = plex
    resources = responses[RESOURCES_URL].json()
    responses[RESOURCES_URL] = httpx.Response(200, json=[*resources, resources[1]])
    with pytest.raises(plex_probe.PlexProbeError, match="one authorised resource"):
        run_probe(CONFIG, responses, requests)
    assert len(requests) == 2


def test_rejects_redirect_with_server_token_without_following_it(
    plex: PlexFixture,
) -> None:
    responses, requests = plex
    responses[TARGET_URL] = httpx.Response(
        307, headers={"Location": f"https://wrong.example.test/{SERVER_TOKEN}"}
    )
    with pytest.raises(plex_probe.PlexProbeError, match="unexpected response") as error:
        run_probe(CONFIG, responses, requests)
    assert SERVER_TOKEN not in str(error.value)
    assert str(requests[-1].url) == TARGET_URL


@pytest.mark.parametrize(
    ("status_code", "error"),
    [(401, "denied access"), (200, "invalid JSON response")],
)
def test_account_failure_redacts_response(
    caplog: pytest.LogCaptureFixture, status_code: int, error: str
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(plex_probe.PlexProbeError, match=error) as caught:
        run_probe(
            CONFIG,
            {plex_probe.ACCOUNT_USER: httpx.Response(status_code, text=ACCOUNT_TOKEN)},
            [],
        )
    assert ACCOUNT_TOKEN not in str(caught.value)
    assert ACCOUNT_TOKEN not in caplog.text


def test_rejects_wrong_target(plex: PlexFixture) -> None:
    responses, requests = plex
    responses[TARGET_URL] = httpx.Response(
        200, json={"MediaContainer": {"Metadata": [{"ratingKey": "7"}]}}
    )
    with pytest.raises(plex_probe.PlexProbeError, match="unexpected target metadata"):
        run_probe(CONFIG, responses, requests)


def test_rejects_oversized_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plex_probe, "MAX_RESPONSE_BYTES", 10)
    with pytest.raises(plex_probe.PlexProbeError, match="response exceeded"):
        run_probe(
            CONFIG,
            {plex_probe.ACCOUNT_USER: httpx.Response(200, content=b"x" * 11)},
            [],
        )


def test_transport_error_redacts_details() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(ACCOUNT_TOKEN, request=request)

    with pytest.raises(plex_probe.PlexProbeError, match="Could not reach") as error:
        asyncio.run(plex_probe.probe(CONFIG, transport=httpx.MockTransport(respond)))
    assert ACCOUNT_TOKEN not in str(error.value)
    assert error.value.__suppress_context__


def test_rejects_xml_document_types(
    plex: PlexFixture,
) -> None:
    responses, requests = plex
    responses[IDENTITY_URL] = httpx.Response(
        200,
        text=f'<!DOCTYPE MediaContainer><MediaContainer machineIdentifier="{SERVER_ID}"/>',
    )
    with pytest.raises(plex_probe.PlexProbeError, match="invalid XML"):
        run_probe(CONFIG, responses, requests)
    assert str(requests[-1].url) == IDENTITY_URL


def test_cli_reports_missing_environment_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("BEEPCORN_PLEX_TOKEN", raising=False)
    monkeypatch.setattr(
        sys, "argv", ["probe", "--server-url", SERVER_ORIGIN, "--server-id", SERVER_ID]
    )
    with monkeypatch.context() as scoped:
        scoped.setattr(logging.getLogger("httpcore"), "level", logging.NOTSET)
        with pytest.raises(SystemExit, match="1"):
            plex_probe.main()
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "Plex probe: Set BEEPCORN_PLEX_TOKEN to a Plex account token.\n"
