# Run a Virtual Living Room

Use this development environment with fictional data only. It runs the Beepcorn household and a separate simulation dashboard. Leave your usual household deployment alone. Nothing needs a real Plex account, Home Assistant, Shield or reader.

## Start with a clean household

Use Linux with Bash and local Docker Engine with Compose v2.20.2 or later. The first build downloads base images and locked dependencies. Reserve TCP port 8443 on loopback. From the repository root run the following commands.

```sh
./scripts/living-room up
./scripts/living-room status
```

The launcher builds locally, starts the app in a networkless container and waits for the HTTPS gateway to reach the control service. It prints two local addresses and the path and SHA-256 fingerprint of the public test certificate. The gateway has a dedicated bridge and reaches the application only through a Unix socket. Only the gateway has a published port. The launcher ignores Compose overrides, integration settings and proxy variables from your shell. Use the same user and local Docker daemon for the whole run.

### Trust this room only

Use a fresh, dedicated Firefox profile. Close its other tabs. Open Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import. Choose the printed `root.crt`, check its SHA-256 fingerprint against `status` and enable website trust for this profile only. Never install this issuer system-wide, copy a private key or bypass a certificate warning. If the fingerprint differs, stop and check the project. The automated browser suite uses a disposable trust store instead.

Open [Beepcorn](https://localhost:8443/) and the [room](https://localhost:8443/room/) in two tabs. Use a private terminal for both commands below. Each prints a separate secret. Keep them out of recordings and shell arguments.

```sh
./scripts/living-room access
./scripts/living-room bootstrap
```

Enter the one-use access code in the room and the setup secret in Beepcorn. Choose a new test password or explicitly turn off household authentication. Neither choice unlocks the simulation. To connect the fixtures in Settings use **Use Plex token** with `room-catalogue`, select Lantern and both libraries, then refresh. Guided sign-in is blocked. For Home Assistant use `http://127.0.0.1:18123` and `room-ha-token`. This address belongs to the private application container. Never substitute real credentials.

### Stop and remove trust

Close both tabs and delete the disposable browser profile or remove this issuer from its Authorities list. Run `./scripts/living-room down` to remove the disposable stack, including the test database and issuer. The next fresh run has a new root. If a port collision interrupts startup, leave the existing listener alone and run `down` for the failed room. Wait until the port is free before starting again.

The private project marker and public certificate live under `${XDG_STATE_HOME:-$HOME/.local/state}/beepcorn/living-room`. Do not edit the marker or reuse a volume from another project. A missing marker or incorrect ownership label stops cleanup.
