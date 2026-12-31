<h1 align="center">
  <img src="frontend/src/ui/brand-mark.svg" alt="" width="72" height="72" align="middle">
  <img src="docs/wordmark.svg" alt="Beepcorn" width="184" height="48" align="middle">
</h1>

<p align="center"><strong>Tap. Watch. Enjoy.</strong></p>

Beepcorn is a self-hosted app for turning films and TV series from your Plex library into physical cards. Browse cached titles, create cards in batches and [print card inserts](docs/using-beepcorn.md#print-card-inserts) from saved artwork, even when Plex is offline.

You can connect Home Assistant, configure readers and destinations, and set [playback preferences](docs/using-beepcorn.md#set-playback-preferences) for individual cards. **Household controls are experimental and can affect viewing history.** A film can replace an existing stream only when Home Assistant and Plex agree on the active account and player. Idle starts, including phone starts, and series playback remain blocked. Read the [device requirements](docs/using-beepcorn.md#configure-destinations-and-readers) before connecting a household. No physical playback or [pairing](docs/using-beepcorn.md#pair-cards) has been verified.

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

To try a tap without connecting your household, [run the Virtual Living Room](docs/development/living-room/README.md). Play a fictional film, disconnect a reader or interrupt playback while watching what Beepcorn does.

- [Install, configure and back up Beepcorn](docs/install.md)
- [Set up Plex, Home Assistant, readers and destinations](docs/using-beepcorn.md)
- [Use the HTTP API](docs/api.md)
- [Develop and test Beepcorn](CONTRIBUTING.md)

## Licence and source

To download the source for the exact build you’re running, select **Source code** or open `/source` on your instance. No sign-in is required.

Beepcorn software is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). It comes without warranty to the extent permitted by law. See the [licensing and distribution guide](LICENSING.md) for source availability and third-party notices.
