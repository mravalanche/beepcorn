# Beepcorn 🍿

*Tap. Watch. Enjoy.*

Beepcorn is a self-hosted app in development for making physical film and TV cards and starting playback with a tap. You can set up the app, configure Plex libraries, connect Home Assistant, save reader and destination settings, and inspect the Activity screen.

Use Library to browse cached Plex titles and create cards in batches. Cards shows separate print and [pairing](docs/using-beepcorn.md#pair-cards) statuses. In [Print](docs/using-beepcorn.md#print-card-inserts), you can preview sheets and download a PDF using saved artwork, even when Plex is offline. You can save [playback preferences](docs/using-beepcorn.md#set-playback-preferences) and per-card overrides. Physical pairing and TV playback remain disabled pending device verification. Live Plex sign-in still needs testing.

![Plex setup in Beepcorn Settings, with the example Film library selected and the TV library unchecked](docs/plex-setup.png)

The screenshot shows the Plex wizard with fixture data.

## Run from source

Use Docker and Docker Compose on an amd64 or arm64 host. Run these commands from a checkout of this repository.

```sh
docker compose up --build -d
curl --fail --silent --show-error http://127.0.0.1:8000/health
```

A running instance responds with `{"status":"ok"}`. The default port is available only on the Docker host. To finish setup in a browser, [configure HTTPS and claim the instance](docs/install.md#configure-https). The build uses the source in your checkout.

## Guides

- [Install, configure and back up Beepcorn](docs/install.md)
- [Set up Plex, Home Assistant, readers and destinations](docs/using-beepcorn.md)
- [Use the HTTP API](docs/api.md)
- [Develop and test Beepcorn](CONTRIBUTING.md)

## Licence

Beepcorn software is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). It comes without warranty to the extent permitted by law. See the [licensing and distribution guide](LICENSING.md) for source availability and third-party notices.
