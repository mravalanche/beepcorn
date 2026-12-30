# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace

import pytest

from beepcorn.tag_events import TAG_URL_PREFIX, TagEvents
from dev.living_room.clock import Clock
from dev.living_room.readers import CAPABILITIES, PROPS, Capabilities, Readers
from dev.living_room.world import Actor, World


def readers() -> Readers:
    return Readers(
        World(
            Clock(),
            [Actor(alias=alias, kind="reader") for alias in CAPABILITIES]
            + [Actor(alias=alias, kind="card") for alias in PROPS],
        )
    )


def test_single_location_and_positive_empty() -> None:
    slots = readers()
    first = slots.place("desk", "unknown")
    assert (
        first.kind == "tag"
        and first.content
        and first.content.startswith(TAG_URL_PREFIX)
    )
    assert first.content not in repr(first) + repr(slots.props) + repr(
        slots.world.since(0)
    )
    for device, card in (("desk", "blank"), ("hall", "unknown")):
        with pytest.raises(ValueError):
            slots.place(device, card)
    assert slots.report("desk") == first
    assert slots.place("hall", "blank").kind == "blank"
    assert slots.lift("desk").kind == "empty"
    assert slots.place("phone", "unknown").content == first.content
    with pytest.raises(ValueError):
        slots.lift("desk")


def test_substitution_never_generates_a_lift() -> None:
    slots = readers()
    gate = TagEvents()
    first = slots.place("desk", "unknown")
    assert first.content and gate.present("desk", first.content)
    slots.props["spare"] = replace(
        slots.props["spare"],
        content=TAG_URL_PREFIX + "00000000-0000-4000-8000-000000000001",
    )
    second = slots.place("desk", "spare", substitute=True)
    assert (
        second.generation != first.generation
        and second.content
        and second.content != first.content
    )
    assert not gate.present("desk", second.content)
    assert "lift" not in [e.action for e in slots.world.since(0)]
    assert slots.lift("desk").kind == "empty"
    assert gate.removed("desk")
    assert slots.place("desk", "spare").content == second.content
    assert gate.present("desk", second.content)


@pytest.mark.parametrize("card", ["unreadable", "disabled"])
def test_read_failure_is_not_blank_or_empty(card: str) -> None:
    slots = readers()
    assert slots.place("desk", card).kind == "failed"
    assert slots.slots["desk"].card == card
    assert slots.connect("desk", False).kind == "lost"
    assert slots.report("desk").kind == "unavailable"
    assert slots.connect("desk", True).kind == "unavailable"
    slots.connect("desk", False)
    assert slots.lift("desk").kind == "unavailable"
    assert slots.connect("desk", True).kind == "empty"


def test_capabilities_are_independent() -> None:
    slots = readers()
    assert CAPABILITIES["desk"].methods == ("writer",)
    assert CAPABILITIES["hall"].methods == ("writer", "phone")
    assert CAPABILITIES["phone"].methods == ("phone",)
    assert not CAPABILITIES["den"].methods
    limited = replace(CAPABILITIES["hall"], removal=False)
    slots.configure("hall", limited)
    assert not limited.methods
    assert slots.place("hall", "blank").kind == "unavailable"
    assert slots.lift("hall").kind == "unavailable"
    assert not replace(CAPABILITIES["desk"], readback=False).methods
    with pytest.raises(ValueError):
        Capabilities(volume=101)
