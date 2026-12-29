# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from beepcorn.tag_events import (
    TAG_URL_PREFIX,
    TagEvent,
    TagEvents,
    normalise_tag_id,
    parse_tag_event,
)

TAG = "4e4deb94-34ba-4187-a193-d7e15ae103ef"


def test_event_and_websocket_envelope_refer_to_the_same_tag() -> None:
    event = {
        "event_type": "tag_scanned",
        "data": {"device_id": "reader-A", "tag_id": TAG, "uid": "ignored"},
        "context": {"user_id": "ignored"},
    }
    expected = TagEvent("reader-A", TAG)
    assert parse_tag_event(event) == expected
    envelope = {
        "id": 2,
        "type": "event",
        "event": {
            "event_type": "tag_scanned",
            "data": {"device_id": "reader-A", "tag_id": TAG_URL_PREFIX + TAG.upper()},
        },
    }
    assert parse_tag_event(envelope) == expected
    assert normalise_tag_id("Room_3.Test-1") == "Room_3.Test-1"
    assert normalise_tag_id("X" * 255) == "X" * 255


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"type": "result", "id": 2, "event": {}},
        {"type": "event", "id": True, "event": {}},
        {"type": "event", "id": 1, "event": None},
        {"event_type": "state_changed", "data": {"device_id": "a", "tag_id": TAG}},
        {"event_type": "tag_scanned", "data": []},
        {"event_type": "tag_scanned", "data": {"device_id": "a", "uid": TAG}},
        {"event_type": "tag_scanned", "data": {"tag_id": TAG, "name": "reader"}},
        {"event_type": "tag_scanned", "data": {"tag_id": TAG, "device_id": " a"}},
    ],
)
def test_requires_explicit_reader_and_tag_in_a_scan_event(payload: object) -> None:
    with pytest.raises(ValueError) as error:
        parse_tag_event(payload)
    assert TAG not in str(error.value)


@pytest.mark.parametrize(
    "tag_id",
    [
        None,
        123,
        "",
        " tag",
        "tag\n",
        "x" * 256,
        "http://www.home-assistant.io/tag/" + TAG,
        "https://www.home-assistant.io.example/tag/" + TAG,
        TAG_URL_PREFIX,
        TAG_URL_PREFIX + "..",
        TAG_URL_PREFIX + TAG + "/extra",
        TAG_URL_PREFIX + TAG + "?admin=1",
        TAG_URL_PREFIX + TAG + "#fragment",
        TAG_URL_PREFIX + "%2F",
    ],
)
def test_rejects_ambiguous_tags(tag_id: object) -> None:
    with pytest.raises(ValueError):
        normalise_tag_id(tag_id)


def test_only_a_lift_permits_another_scan_on_the_same_device() -> None:
    events = TagEvents()
    assert not events.removed("one")
    assert events.present("one", TAG)
    assert events.held("one")
    assert not events.present("one", TAG)
    assert not events.present("one", "newly-written")
    assert events.present("two", TAG)
    assert events.removed("one")
    assert not events.removed("one")
    assert not events.held("one")
    assert events.held("two")
    assert events.present("one", TAG)


@pytest.mark.parametrize("was_held", [False, True])
def test_disconnect_requires_a_fresh_empty_reader_observation(was_held: bool) -> None:
    events = TagEvents()
    if was_held:
        assert events.present("one", TAG)
    events.disconnect("one")
    events.disconnect("one")
    assert events.held("one")
    assert not events.present("one", TAG)
    assert events.present("two", TAG)
    assert events.removed("one")
    assert events.present("one", TAG)
