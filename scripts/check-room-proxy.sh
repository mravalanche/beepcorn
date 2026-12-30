#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Run only inside a disposable launcher project. No additional published ports.
set -euo pipefail
umask 077
source scripts/room-engine.sh
export XDG_STATE_HOME
XDG_STATE_HOME=$(mktemp -d)
state=$XDG_STATE_HOME/beepcorn/living-room
relay=
cleanup() {
    if [[ -n $relay ]]; then engine rm -f "$relay" >/dev/null; fi
    if [[ -f $state/project ]]; then ./scripts/living-room down; fi
    rmdir "$state" "$XDG_STATE_HOME/beepcorn" "$XDG_STATE_HOME"
}
trap cleanup EXIT
./scripts/living-room up
project=$(cat "$state/project")
[[ $project =~ ^beepcornvlr[0-9a-f]{24}$ ]]
# Copy the public certificate only, readable by the unprivileged relay UID.
chmod 644 "$state/root.crt"
relay=$(engine run -d --pull never --network "container:$project-gateway-1" \
    --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --tmpfs /tmp:size=8m --tmpfs /data:size=8m,uid=10001,gid=10001,mode=0700 \
    -v "$state/root.crt:/run/issuer.crt:ro" \
    -v "$PWD/dev/living_room/LocalProxy.caddyfile:/etc/caddy/Caddyfile:ro" \
    "$project-gateway")
./scripts/living-room access | engine exec -i "$relay" python -c '
import http.client, json, ssl, sys, time
from pathlib import Path
root = Path("/data/caddy/pki/authorities/local/root.crt")
for _ in range(100):
    if root.exists():
        break
    time.sleep(.1)
context = ssl.create_default_context(cafile=str(root))
origin = "https://localhost:9443"
def request(method, path, body=None, **headers):
    c = http.client.HTTPSConnection("localhost", 9443, context=context, timeout=4)
    c.request(method, "/room/api/v1/" + path, body, headers)
    return c.getresponse()

assert request("GET", "health").status == 200
assert request("GET", "health", Host="localhost:9444").status == 403
assert request("GET", "snapshot").status == 401
headers = {"X-Beepcorn-Request":"1", "Content-Type":"application/json"}
body = json.dumps({"code":sys.stdin.readline().strip()})
for other in ("https://localhost:8443", "https://other.invalid", "null"):
    assert request("POST","access",body,Origin=other,**headers).status == 403
assert request("POST","access",body,**headers).status == 403
response = request("POST","access",body,Origin=origin,**headers)
assert response.status == 200
cookie = response.getheader("Set-Cookie")
assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
headers = {"Cookie":cookie.split(";")[0],"Origin":origin}
view = json.load(request("GET","snapshot",**headers))
stream = request("GET", "events?generation={generation}&cursor={sequence}".format(**view), **headers)
assert stream.status == 200 and stream.readline() == b": connected\n"
print("Verified two trusted TLS hops, origin rejection, secure session and immediate SSE.")
'
