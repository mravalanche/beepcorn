# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise delivery policies without contacting GitHub or a registry."""

import json
import re
import runpy
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"


def test_version_and_partial_updates(tmp_path: Path) -> None:
    check = runpy.run_path(str(ROOT / "scripts/check-version.py"))["check"]
    version = check(ROOT)
    assert check(ROOT, f"v{version}") == version
    for tag in ("latest", version, f"v{version}-rc", "v00.1.0"):
        with pytest.raises(ValueError):
            check(ROOT, tag)
    (tmp_path / "frontend").mkdir()
    for name in (
        "pyproject.toml",
        "uv.lock",
        "Dockerfile",
        ".release-please-manifest.json",
        "frontend/package.json",
        "frontend/package-lock.json",
    ):
        shutil.copy(ROOT / name, tmp_path / name)
    lock = tmp_path / "frontend/package-lock.json"
    data = json.loads(lock.read_text())
    data["packages"][""]["version"] = "99.99.99"
    lock.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="npm root"):
        check(tmp_path)


def test_pinned_actions() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        for action in re.findall(r"uses: (\S+)", path.read_text()):
            assert action.startswith("./") or re.fullmatch(r".+@[a-f0-9]{40}", action)


def shell(script: str, **env: str) -> bool:
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script],
        env={"PATH": "/usr/bin:/bin", **env},
        timeout=5,
        check=False,
    )
    return result.returncode == 0


def test_gate() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text()
    job = ci.split("  required:\n")[1].split("\n  release:")[0]
    gate = textwrap.dedent(job.split("run: |\n")[1])
    results = {
        key: {"result": "success"}
        for key in ("backend", "frontend", "visual", "audit", "image")
    }
    env = {
        "GITHUB_BASE_REF": "main",
        "GITHUB_HEAD_REF": "develop",
        "HEAD_REPO": "owner/app",
        "GITHUB_REPOSITORY": "owner/app",
    }
    assert shell(gate, RESULTS=json.dumps(results), **env)
    for field in ("HEAD_REPO", "GITHUB_HEAD_REF"):
        assert not shell(gate, RESULTS=json.dumps(results), **{**env, field: "other"})
    for status in ("cancelled", "skipped", "failure"):
        results["image"]["result"] = status
        assert not shell(gate, RESULTS=json.dumps(results), **env)
    del results["image"]
    assert not shell(gate, RESULTS=json.dumps(results), **env)


@pytest.mark.parametrize(
    ("mergeable", "status", "expected"),
    [
        ("true", "success", True),
        ("false", "success", False),
        ("true", "failure", False),
        ("true", "skipped", False),
        ("true", "cancelled", False),
    ],
)
def test_sync(tmp_path: Path, mergeable: str, status: str, expected: bool) -> None:
    script = textwrap.dedent((WORKFLOWS / "sync.yml").read_text().split("run: |\n")[1])
    mock = """
    gh() {
      case "$*" in
        *compare*) echo 1 ;;
        *pulls\\?*) echo 8 ;;
        *pulls/8) echo '{"state":"open","mergeable":MERGEABLE,"mergeable_state":"clean","head":{"ref":"main","sha":"abc","repo":{"full_name":"owner/app"}},"base":{"ref":"develop"}}' ;;
        *workflows*) echo '{"workflow_runs":[{"id":9,"pull_requests":[{"number":8}]}]}' ;;
        *runs/9/jobs*) echo "$STATUS" ;;
        'pr merge 8 --merge --match-head-commit abc') touch "$MARKER" ;;
        *) return 1 ;;
      esac
    }
    """
    marker = tmp_path / "merge"
    assert (
        shell(
            mock.replace("MERGEABLE", mergeable) + script,
            STATUS=status,
            MARKER=str(marker),
            GH_REPO="owner/app",
            GH_TOKEN="fixture",
            READ_TOKEN="fixture",
            GITHUB_SHA="abc",
            GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        )
        == expected
    )
    assert marker.exists() == expected


@pytest.mark.parametrize("stable", [True, False])
def test_publish_verified_tags(tmp_path: Path, stable: bool) -> None:
    work = tmp_path / "verified"
    work.mkdir()
    version = runpy.run_path(str(ROOT / "scripts/check-version.py"))["check"](ROOT)
    sha = "a" * 40
    tag = f"v{version}" if stable else ""
    env = {
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_REPOSITORY": "mravalanche/beepcorn",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_SHA": sha,
        "GITHUB_ACTOR": "fixture",
        "GITHUB_REF": "refs/heads/main" if stable else "refs/heads/develop",
        "RELEASE_TAG": tag,
        "GH_TOKEN": "fixture",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "log"),
    }
    # The fake registry returns the digest of a known index after each copy.
    mock = """
    git() { if [[ "$1" == rev-parse ]]; then echo "$GITHUB_SHA"; fi; }
    gh() { echo "$RELEASE_TAG"; }
    skopeo() {
      case "$1" in
        login) cat >/dev/null ;;
        copy) echo "${!#}" >> targets ;;
        inspect)
          if [[ -f targets ]]; then echo index; else echo 'manifest unknown' >&2; return 1; fi ;;
        *) return 1 ;;
      esac
    }
    export -f git gh skopeo
    (
      cd "$RUNNER_TEMP/verified"
      echo "revision $GITHUB_SHA" > image-digests.txt
      echo "index sha256:$(echo index | sha256sum | cut -d' ' -f1)" >> image-digests.txt
      touch image.tar beepcorn-source.tar.gz
      sha256sum beepcorn-source.tar.gz > SHA256SUMS
      sha256sum image.tar SHA256SUMS image-digests.txt > verified.sha256
    )
    export EXPECTED_SHA256=$(sha256sum "$RUNNER_TEMP/verified/verified.sha256" | cut -d' ' -f1)
    if [[ -n "$TAMPER" ]]; then echo altered >> "$RUNNER_TEMP/verified/image.tar"; fi
    bash scripts/publish.sh
    """
    assert not shell(mock, **env, TAMPER="yes")
    assert not (work / "targets").exists()
    (work / "image.tar").unlink()
    assert not shell(mock, **{**env, "GITHUB_EVENT_NAME": "pull_request"})
    assert shell(mock, **env)
    tags = (
        [version, version.rsplit(".", 1)[0], version.split(".")[0], "latest"]
        if stable
        else [f"dev-{sha}"]
    )
    assert (work / "targets").read_text().splitlines() == [
        f"docker://ghcr.io/mravalanche/beepcorn:{tag}" for tag in tags
    ]
