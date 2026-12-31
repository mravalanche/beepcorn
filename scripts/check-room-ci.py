# SPDX-License-Identifier: AGPL-3.0-only
"""Run the bounded PR journeys. Only a closed set of report fields may leave CI."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

RUN = "./scripts/living-room"
BROWSER = [RUN, "test", "--browser", "--suite", "smoke"]
REPLAY = [RUN, "run", "--all", "--repeat", "2"]
STAGES = frozenset(
    [
        "launch",
        "private inputs",
        "two tabs",
        "room access",
        "claim",
        "login",
        "settings",
        "navigation",
        "isolation",
        "auth off",
        "mutation guard",
        "home assistant",
        "plex",
        "catalogue scope",
        "cards",
        "poster",
        "upload",
        "queue",
        "a4",
        "letter",
        "print status",
        "writer setup",
        "writing",
        "verification",
        "print after pairing",
        "destinations",
        "playback",
        "natural end",
        "restart",
    ]
)
REQUIRED = {"lost-plex-reply", "held-reconnect", "interrupted-off"}
PRESETS = {path.stem for path in Path("dev/living_room/presets").glob("*.json")}


def safe_event(line: str) -> dict | None:
    """Ignore unknown data, including validation details and build output."""
    if len(line) > 512:
        return None
    if (
        matched := re.fullmatch(
            r"([a-z-]+) × 2 · seed 27 · (\d{1,4}) steps · (\d{1,6}) events", line
        )
    ) and matched[1] in PRESETS:
        return {
            "preset": matched[1],
            "steps": int(matched[2]),
            "events": int(matched[3]),
        }
    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if not isinstance(event, dict) or event.get("browser") != "chromium":
        return None
    stage = event.get("step")
    result = event.get("status")
    number = event.get("line")
    if (
        isinstance(stage, str)
        and stage in STAGES
        and type(number) is int
        and 0 <= number <= 10000
        and result in ("failed", "timedOut", "passed", "skipped", "interrupted")
    ):
        return {"browser": "chromium", "status": result, "step": stage, "line": number}
    return None


def run(command: list[str], output: Path) -> None:
    started = time.monotonic()
    events: list[dict] = []
    print("Running", *command, flush=True)
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    ) as child:
        assert child.stdout
        for line in child.stdout:
            event = safe_event(line.rstrip())
            if event and len(events) < 32:
                print(json.dumps(event), flush=True)
                events.append(event)
        result = child.wait()
    print(f"Finished in {time.monotonic() - started:.1f}s", flush=True)
    if command == BROWSER:
        ok = len(events) == 2 and all(e.get("status") == "passed" for e in events)
    else:
        ok = REQUIRED <= PRESETS == {e.get("preset") for e in events}
    if result or not ok:
        report = {
            "version": 1,
            "seed": 27,
            "fixture": "clean@1" if command == BROWSER else "family@1",
            "command": " ".join(command),
            "events": events,
        }
        with output.open("x") as file:
            json.dump(report, file)
        raise SystemExit(
            "Room check failed or evidence is missing. Reproduce with the displayed command."
        )


if __name__ == "__main__":
    for command in (BROWSER, REPLAY):
        run(command, Path(sys.argv[1]))
