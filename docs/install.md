# Install Beepcorn

Beepcorn currently builds from a source checkout. You need Docker with the Compose plugin and access to the base images and package registries during the build. The image targets amd64 and arm64. This walkthrough was tested on amd64. For browser setup, you also need HTTPS with a certificate the browser trusts.

## Build and start

Run these commands from the repository root.

```sh
docker compose up --build -d
docker compose ps
curl --fail --silent --show-error http://127.0.0.1:8000/health
```

The health response is `{"status":"ok"}`. This checks that the app is running. Plex and Home Assistant connections have separate checks. If the service fails to start, inspect `docker compose logs beepcorn`.

Compose publishes port 8000 on the host's loopback interface and keeps data in the project-scoped `beepcorn-data` volume mounted at `/data`. If port 8000 is busy, set `BEEPCORN_PORT` before starting Compose and use the same port in the health check and proxy configuration.

## Configure HTTPS

Setup, sign-in and all protected requests require HTTPS, including in password-disabled mode. Choose a trusted HTTPS hostname before entering a setup secret or any integration tokens.

### Use a reverse proxy

Point a reverse proxy on the Docker host to `http://127.0.0.1:8000` or your configured host port. The proxy must:

- Serve a trusted certificate for the public hostname.
- Preserve the original `Host` header, including any non-default port, and set `X-Forwarded-Proto: https`.
- Overwrite forwarded headers supplied by clients. If forwarding client addresses, use a trusted `X-Forwarded-For` chain so login limits can distinguish clients.
- Allow streaming responses for `/api/v1/activity/stream`.

Set `UVICORN_FORWARDED_ALLOW_IPS` to the immediate proxy peer as seen by the container. For a host proxy the peer can be the Docker bridge gateway. Keep this setting limited to the proxy peers you control. Compose defaults it to `127.0.0.1`. Recreate the service after changes with `docker compose up -d`.

If the UI still asks for HTTPS through the proxy, check the forwarded scheme and the peer allowlist. If a mutation fails with an origin error, check the original host and port.

### Serve HTTPS directly

If you already have a certificate and private key for the browser hostname, Uvicorn can serve HTTPS directly. For example, save this override as `compose.tls.yaml` beside `compose.yaml`. Point `BEEPCORN_TLS_DIR` at an absolute path outside the checkout containing `cert.pem` and `key.pem`. Grant the container user (UID 10001 with standard Docker UID mapping) read access to the key and directory traversal while keeping the key private.

```yaml
services:
  beepcorn:
    command:
      - python
      - -m
      - uvicorn
      - beepcorn.app:app
      - --host
      - 0.0.0.0
      - --ssl-certfile
      - /certs/cert.pem
      - --ssl-keyfile
      - /certs/key.pem
    volumes:
      - "${BEEPCORN_TLS_DIR:?Set an absolute certificate directory}:/certs:ro"
```

Start it with `docker compose -f compose.yaml -f compose.tls.yaml up --build -d`. The health check now uses HTTPS at the certificate hostname and configured port. Include the same `-f` options in subsequent Compose commands. The published port remains loopback-only.

## Claim the instance

Generate a one-time setup secret using the running container and its existing data volume.

```sh
docker compose exec beepcorn python -m beepcorn.auth
```

Keep the output private. The secret expires after 15 minutes. Rerunning the command before setup replaces it. Open your HTTPS URL, enter the secret, choose **Require a password**, and use a password between 15 and 256 characters. Choose **Complete setup**, then sign in. The setup flow also offers **Disable sign-in**. Use that only where every client that can reach the service is trusted.

Continue with [Plex and device settings](using-beepcorn.md).

## Configuration

Set Compose inputs in your shell or a local Compose `.env` file. The supplied Compose file consumes `BEEPCORN_PORT` and `UVICORN_FORWARDED_ALLOW_IPS`. Pass application settings into the container using an `environment` entry in a Compose override or the deployment's secret injection mechanism. A variable in Compose's `.env` file alone is only available for interpolation.

| Application variable | Behaviour |
| --- | --- |
| `BEEPCORN_PLEX_TOKEN` | Overrides the saved Plex token and locks token changes in Settings. |
| `BEEPCORN_HA_URL`, `BEEPCORN_HA_TOKEN` | Override and lock the corresponding Home Assistant fields. |
| `BEEPCORN_CATALOGUE_SYNC_INTERVAL_SECONDS` | Seconds between scheduled refresh attempts. Defaults to 3600. Use `0` to disable scheduling. |
| `BEEPCORN_DATA_DIR` | Database directory. The image uses `/data`. Outside the image it defaults to `./data`. |

Keep environment files, TLS material and backups outside the build context. They can contain private data. The container runs as an unprivileged user and expects a database file owned by that account with mode `0600` on POSIX. The data directory must allow that account to write and must disallow group and other writes.

## Back up and upgrade

Back up the data volume before changing revisions. Stop the app so the copy includes a consistent SQLite state. The archive contains local settings and may contain integration tokens, so use private storage. Run these commands from the repository root, with the same Compose options as your running instance.

```sh
backup_dir=$(mktemp -d "${TMPDIR:-/tmp}/beepcorn-backup.XXXXXX")
(
  umask 077
  docker compose stop beepcorn &&
    docker compose run --rm --no-deps -T beepcorn tar -C /data -cpf - . > "$backup_dir/beepcorn-data.tar"
)
tar -tf "$backup_dir/beepcorn-data.tar"
docker compose up -d
```

Check that the archive lists `./beepcorn.db`. Move it to your private backup storage before changing the checkout. To upgrade, switch the checkout to your chosen revision and run `docker compose up --build -d` with the same project name and volume. Startup applies migrations. Keep the prior revision and its backup together for recovery.

### Test recovery in a separate volume

Use the revision that produced the backup and a fresh Compose project name. Only extract a backup you trust. The restore command runs as root inside the helper container so it can preserve numeric ownership and file modes. Set `backup_file` to the absolute path to your archive and choose an unused loopback port.

```sh
backup_file=/absolute/path/to/beepcorn-data.tar
docker compose -p beepcorn-recovery build beepcorn
docker compose -p beepcorn-recovery run --rm --no-deps -T --user 0:0 \
  beepcorn tar --numeric-owner -C /data -xpf - < "$backup_file"
BEEPCORN_PORT=8001 docker compose -p beepcorn-recovery up -d
curl --fail --silent --show-error http://127.0.0.1:8001/health
```

This starts a separate HTTP instance for a health check. To verify settings in the browser, configure HTTPS for this instance and sign in with the password from the backup. Once you have checked the restored instance, stop it with `docker compose -p beepcorn-recovery stop`.

## Source and licence

The container serves the source archive at `/source`, its licence at `/license` and bundled frontend notices under `/notices/`. Preserve access to those routes through a proxy. See [licensing and release checks](../LICENSING.md) when distributing or deploying a modified build.
