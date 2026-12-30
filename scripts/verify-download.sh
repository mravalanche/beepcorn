#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
if [[ "$GITHUB_REF" == refs/heads/main ]]; then
  python3 scripts/check-version.py "$RELEASE_TAG"
  test "$(git rev-parse --verify "refs/tags/$RELEASE_TAG^{commit}")" = "$GITHUB_SHA"
  git merge-base --is-ancestor "$GITHUB_SHA" origin/main
  test "$(gh api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .tag_name)" = "$RELEASE_TAG"
else
  test "$GITHUB_REF" = refs/heads/develop
  test -z "$RELEASE_TAG"
fi
cd "$RUNNER_TEMP/verified"
echo "$EXPECTED_SHA256  verified.sha256" | sha256sum -c -
sha256sum -c verified.sha256
sha256sum -c SHA256SUMS
grep -Fx "revision $GITHUB_SHA" image-digests.txt
