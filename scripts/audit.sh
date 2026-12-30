#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
uv export --locked --all-groups --no-emit-project -o "$work/requirements.txt" >/dev/null
status=0
uvx pip-audit==2.10.0 --require-hashes --disable-pip --strict --progress-spinner off \
  -r "$work/requirements.txt" -f json -o "$work/report.json" || status=$?
# pip-audit also exits 1 for advisories without an available fix.
jq -r '.dependencies[] | .name as $name | .vulns[] |
  [$name, .id, (.fix_versions | join(","))] | @tsv' "$work/report.json"
jq -e --argjson status "$status" '
  [.dependencies[].vulns[]] as $issues |
  (.dependencies | length > 0) and
  (if ($issues | length) == 0 then $status == 0
   else $status == 1 and all($issues[]; .fix_versions == []) end)
' "$work/report.json"
npm --prefix frontend audit --package-lock-only --include=dev --audit-level=high
