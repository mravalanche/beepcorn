# Use Beepcorn

[Install and claim the instance](install.md) first. The current browser interface covers Settings and Activity. The card and catalogue operations available to integrations are described in the [HTTP API guide](api.md).

## Connect Plex and choose libraries

1. In **Settings**, open **Plex setup**.
2. Choose **Guided sign-in** to authorise in a Plex tab, then return to Beepcorn and choose **Check sign-in**. You can also choose **Use Plex token** and enter a token in the masked field, or **Use configured token** if one is already available.
3. Select a Plex server and, if offered, a connection. Choose **Find libraries** and select one or more film or series libraries.
4. Choose **Save Plex settings**. The server and libraries are saved together. A new token is stored only when the selection is saved.

If guided sign-in expires or is denied, start a new attempt. Use **Cancel setup** to abandon an open attempt. The service accepts advertised HTTPS server connections and verifies the server identity before sending its access token. If no server or library appears, check that the account has access and that Plex advertises a reachable HTTPS origin. A restricted account may have access to shared libraries without access to the Plex Home profile list.

Automatic refresh runs hourly by default after startup. A manual refresh is available through the [catalogue API](api.md#catalogue). Cached search remains available when Plex is unreachable. The browser's Library screen is still a placeholder.

## Connect Home Assistant

Open **Settings → Home Assistant**, enter the base URL and access token, and choose **Save connection settings**. Use HTTPS with a trusted certificate. With an HTTP base URL, the WebSocket sends the token without transport encryption.

Choose **Check saved connection** to discover device and entity IDs. Discovery supplies suggestions for the forms below and you can still enter IDs manually. The check reads references rather than changing device state. Fields managed through [environment overrides](install.md#configuration) display their variable names and are locked.

## Configure destinations and readers

A playback destination groups the television entity, input entity and source, and player entity. Save the destination before assigning a playback reader.

In **Settings → Readers**, enter a reader name, its Home Assistant device ID and a role. A programming-only reader has no playback destination. For playback or combined roles, choose a saved destination and enter the Plex profile ID. Multiple readers may share a destination. The form saves identifiers and configuration for later operation. It does not establish physical playback or pairing support.

## Inspect activity

Use **Activity** to filter and page through recent events, watch live updates and change history retention. Events are retained for 30 days by default. Reducing retention immediately removes entries older than the new cutoff. Edit activity can be explored without any physical devices.

## Integration status

Current automated checks use fixtures for Plex, Home Assistant and playback decisions. Live Plex browser authorisation and library visibility, Home Assistant connectivity with real equipment, NFC pairing and physical playback remain to be checked.
