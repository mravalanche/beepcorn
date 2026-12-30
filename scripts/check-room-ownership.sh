#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# A test-only project with a real volume owned by someone else.
set -euo pipefail
umask 077
export XDG_STATE_HOME
XDG_STATE_HOME=$(mktemp -d)
directory=$XDG_STATE_HOME/beepcorn/living-room
mkdir -p "$directory"
project="beepcornvlr$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"
echo "$project" > "$directory/project"
echo 'family yes' > "$directory/options"
volume=${project}_household
docker volume create --label "io.beepcorn.room=foreign-$project" "$volume" >/dev/null
cleanup() {
    if [[ $(docker volume inspect -f '{{index .Labels "io.beepcorn.room"}}' "$volume") == "foreign-$project" ]]; then
        docker volume rm "$volume" >/dev/null
    fi
    rm -f -- "$directory/project" "$directory/options" "$directory/result"
    rmdir "$directory" "$XDG_STATE_HOME/beepcorn" "$XDG_STATE_HOME"
}
trap cleanup EXIT
if ./scripts/living-room destroy --yes > "$directory/result" 2>&1; then
    echo 'Accepted foreign data' >&2
    exit 1
fi
grep -F 'Refusing foreign volume' "$directory/result"
docker volume inspect "$volume" >/dev/null
