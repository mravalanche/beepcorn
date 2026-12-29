# SPDX-License-Identifier: AGPL-3.0-only
"""Normalise tag reports independently of the reader's presence sensor."""

import re
from dataclasses import dataclass

TAG_URL_PREFIX = "https://www.home-assistant.io/tag/"
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


@dataclass(frozen=True, slots=True)
class TagEvent:
    device_id: str
    tag_id: str


def _device_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 255
        or not value.isprintable()
        or value != value.strip()
    ):
        raise ValueError("Missing or invalid reader device ID.")
    return value


def normalise_tag_id(value: object) -> str:
    """Accept one literal HA tag path segment or the ID sent in tag_scanned."""
    if not isinstance(value, str) or not value:
        raise ValueError("Missing tag ID.")
    tag_id = value.removeprefix(TAG_URL_PREFIX)
    if tag_id in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._~-]{1,255}", tag_id):
        raise ValueError("Invalid tag ID.")
    # An opaque ID may be case-sensitive. Only canonicalise recognisable UUIDs.
    return tag_id.lower() if _UUID.fullmatch(tag_id) else tag_id


def parse_tag_event(payload: object) -> TagEvent:
    """Read an HA bus event or a WebSocket event from a routed subscription."""
    if not isinstance(payload, dict) or not payload:
        raise ValueError("Invalid Home Assistant event.")
    if "type" in payload or "event" in payload:
        subscription = payload.get("id")
        if (
            payload.get("type") != "event"
            or type(subscription) is not int
            or subscription <= 0
        ):
            raise ValueError("Invalid Home Assistant event envelope.")
        payload = payload.get("event")
    if not isinstance(payload, dict) or payload.get("event_type") != "tag_scanned":
        raise ValueError("Expected a tag scan.")
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        raise ValueError("Missing tag scan data.")
    return TagEvent(
        _device_id(data.get("device_id")), normalise_tag_id(data.get("tag_id"))
    )


class TagEvents:
    """Gate scans for configured devices on one serial event stream.

    Only an explicit empty-reader observation re-arms the reader. Neither
    elapsed time nor a changed ID proves a lift (a write can change the ID).
    """

    def __init__(self) -> None:
        self._blocked: set[str] = set()

    def present(self, device_id: str, tag_id: str) -> bool:
        """Return true for the first presentation since a confirmed removal."""
        device_id = _device_id(device_id)
        normalise_tag_id(tag_id)
        if device_id in self._blocked:
            return False
        self._blocked.add(device_id)
        return True

    def held(self, device_id: str) -> bool:
        return _device_id(device_id) in self._blocked

    def removed(self, device_id: str) -> bool:
        """Return true once, when a trusted sensor clears a blocked reader."""
        if not self.held(device_id):
            return False
        self._blocked.remove(device_id)
        return True

    def disconnect(self, device_id: str) -> None:
        # A reconnect snapshot may describe a tag already used for pairing.
        self._blocked.add(_device_id(device_id))
