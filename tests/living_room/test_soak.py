# SPDX-License-Identifier: AGPL-3.0-only
"""Keep default collection small. The full Linux profile is launcher-only."""

import sys

import pytest
from test_host import isolated  # noqa: F401
from test_plex_transport import ATLAS

from dev.living_room.interpreter import ReplayError
from dev.living_room.scenario import Group
from dev.living_room.soak import DAY_MS, Report, Sample, failure, plan, trial


def test_workload_and_reproduction() -> None:
    script = plan(27)
    assert script == plan(27) and script != plan(28)
    assert script.steps[0].op == "refresh" and script.steps[-1].at_ms == DAY_MS
    assert sum(step.op == "restart_app" for step in script.steps) == 20
    groups = [step for step in script.steps if isinstance(step, Group)]
    assert len(groups) == 20 and {group.release[0] == "den" for group in groups} == {
        True,
        False,
    }
    assert (
        sum(
            len(step.actions)
            if isinstance(step, Group)
            else int(step.op not in ("restart_app", "refresh", "expect", "fault"))
            for step in script.steps
        )
        == 1000
    )
    index = script.steps.index(groups[-1]) + 3
    report = failure(script, ReplayError(script, index, "Replay diverged"))
    assert report["step"] == index
    assert report["command"] == (
        "./scripts/living-room test --suite resilience --seed 27 --repeat 2"
    )
    assert len(report["order"]) == 3 and report["order"][0]["release"] == list(
        groups[-1].release
    )


def test_resource_budget_catches_transient_growth_and_regressions() -> None:
    script = plan(27, batches=1, duration_ms=60_000)
    ready = Sample(14, 7, 100_000)
    report = Report(ready, [ready, Sample(14, 7, 100_000 + 64 * 1024), ready])
    report.check_budget(script)
    report.checkpoints[1] = Sample(14, 7, 100_001 + 64 * 1024)
    with pytest.raises(ReplayError, match="resident growth"):
        report.check_budget(script)
    report.checkpoints[1] = ready
    for metric, limit in (
        ("elapsed_s", 120),
        ("cpu_s", 90),
        ("ready_s", 15),
        ("refresh_s", 5),
        ("peak_rss_kib", 288 * 1024),
    ):
        setattr(report, metric, limit)
        report.check_budget(script)
        setattr(report, metric, limit + 1)
        with pytest.raises(ReplayError, match="budget"):
            report.check_budget(script)
        setattr(report, metric, 0)


@pytest.mark.anyio
@pytest.mark.skipif(sys.platform != "linux", reason="Room profile uses Linux /proc")
async def test_small_batch_with_live_resource_checks() -> None:
    script = plan(27, batches=1, duration_ms=60_000)
    result, trace = await trial(script, ATLAS, titles=205)
    assert result.interactions == 50 and result.restarts == 1
    assert result.peak_streams == 2 and result.virtual_ms == 60_000
    assert result.titles == 205 and result.refresh_s > 0
    assert result.refreshes == 1 and result.peak_batch_cpu_percent > 0
    assert result.elapsed_s > result.ready_s > result.cold_start_s > 0
    assert result.cpu_s > 0 and result.peak_rss_kib > 0
    assert len(result.checkpoints) == 2 and result.after
    assert result.peak_backlog > 0 and result.events == len(trace.events)
    assert (
        sum(e.action == "catalogue" and e.outcome == "delivered" for e in trace.events)
        >= 4
    )
