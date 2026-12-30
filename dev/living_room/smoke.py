# SPDX-License-Identifier: AGPL-3.0-only
"""Run only on a new disposable project. A fresh claim consumes setup access."""

import http.client
import json
import os
import ssl
import subprocess
from pathlib import Path

ORIGIN = "https://localhost:8443"
LAUNCH = "./scripts/living-room"


def main() -> None:
    state = Path(os.environ["XDG_STATE_HOME"]) / "beepcorn/living-room"
    project = (state / "project").read_text().strip()
    assert project.startswith("beepcornvlr")
    route = subprocess.check_output(
        ["docker", "exec", project + "-room-1", "cat", "/proc/net/route"]
    )
    assert len(route.splitlines()) == 1
    tls = ssl.create_default_context(cafile=str(state / "root.crt"))
    connection = http.client.HTTPSConnection("localhost", 8443, timeout=8, context=tls)

    def post(path: str, body: dict, expected: int = 200):
        connection.request(
            "POST",
            path,
            json.dumps(body),
            {
                "Content-Type": "application/json",
                "Origin": ORIGIN,
                "X-Beepcorn-Request": "1",
            },
        )
        response = connection.getresponse()
        data = response.read()
        assert response.status == expected, (path, response.status)
        if path.endswith("/access"):
            cookie = response.getheader("Set-Cookie") or ""
            assert all(
                word in cookie.lower()
                for word in ("secure", "httponly", "samesite=strict")
            )
        return json.loads(data) if data else None

    def code(action: str) -> str:
        return subprocess.check_output([LAUNCH, action], text=True).strip()

    post("/room/api/v1/access", {"code": code("access")})
    post(
        "/api/v1/auth/setup",
        {"bootstrap_secret": code("bootstrap"), "mode": "disabled"},
        204,
    )
    discovery = post(
        "/api/v1/settings/plex/discover",
        {
            "token": "room-catalogue",
            "server_id": "room-server-1",
            "server_url": "https://lantern.example.test:32400",
        },
    )
    assert discovery is not None
    assert [library["id"] for library in discovery["libraries"]] == ["1", "2"]
    connection.close()
    print(
        "Verified host TLS, isolated runtime, room access, household claim and library discovery"
    )


if __name__ == "__main__":
    main()
