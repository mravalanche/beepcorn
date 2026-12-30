#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Pin the local Linux socket even if the saved Docker context selects a remote host.
engine() {
    local socket=/var/run/docker.sock
    if [[ -S /run/user/$UID/docker.sock ]]; then socket=/run/user/$UID/docker.sock; fi
    env -i HOME="$HOME" PATH="$PATH" ROOM_FIXTURE="${fixture:-clean}" docker --host "unix://$socket" "$@"
}
