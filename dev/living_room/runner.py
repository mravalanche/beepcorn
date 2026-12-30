# SPDX-License-Identifier: AGPL-3.0-only
"""Replay trusted local presets on disposable, isolated households."""

import argparse
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from dev.living_room import RoomConfig
from dev.living_room.host import Room, create_host
from dev.living_room.interpreter import Interpreter, ReplayError
from dev.living_room.scenario import MAX_BYTES, Scenario, ScenarioError, parse_scenario
from dev.living_room.trace import Trace

PRESETS = Path(__file__).with_name("presets")
ATLAS = Path("/app/web/assets/fixture-posters.webp")


def presets() -> dict[str, Scenario]:
    result = {}
    for path in sorted(PRESETS.glob("*.json")):
        scenario = parse_scenario(path.read_bytes())
        if scenario.name != path.stem:
            raise ValueError("Preset name mismatch")
        result[scenario.name] = scenario
    return result


async def execute(scenario: Scenario, atlas: Path) -> Trace:
    fixture: Literal["clean", "family"] = (
        "clean" if scenario.fixture == "clean@1" else "family"
    )
    with TemporaryDirectory() as directory:
        room = Room(RoomConfig(Path(directory), fixture, scenario.seed), atlas)
        host = create_host(room)
        async with asyncio.timeout(90), host.router.lifespan_context(host):
            return await Interpreter(room, scenario).run()


async def repeat(scenario: Scenario, times: int, atlas: Path) -> None:
    first = await execute(scenario, atlas)
    for _ in range(times - 1):
        if divergence := first.diff(await execute(scenario, atlas)):
            raise AssertionError(f"{scenario.name}: {divergence}")
    print(
        f"{scenario.name} × {times} · seed {scenario.seed} · {len(first.steps)} steps · {len(first.events)} events"
    )


def main() -> None:
    catalogue = presets()
    parser = argparse.ArgumentParser()
    parser.add_argument("name", nargs="?")
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="validate a saved scenario on standard input",
    )
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=1)
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    if args.stdin:
        try:
            script = parse_scenario(sys.stdin.buffer.read(MAX_BYTES + 1))
        except ScenarioError as exc:
            parser.error(str(exc))
        if args.all or args.name and args.name != script.name:
            parser.error("Expected a single matching scenario")
        args.name = script.name
        catalogue = {script.name: script}
    if (
        not catalogue
        or args.all == bool(args.name)
        or (args.name and args.name not in catalogue)
    ):
        parser.error("Choose a preset or --all")
    if args.seed is not None and not 0 <= args.seed < 2**32:
        parser.error("Seed outside range")
    for name, scenario in catalogue.items():
        if args.all or name == args.name:
            if args.seed is not None:
                scenario = scenario.model_copy(update={"seed": args.seed})
            try:
                asyncio.run(repeat(scenario, args.repeat, ATLAS))
            except ReplayError as exc:
                parser.error(str(exc))


if __name__ == "__main__":
    main()
