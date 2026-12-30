# Use Beepcorn

[Install and claim the instance](install.md) first. On smaller screens, open the menu beside the Beepcorn logo to switch pages, change the theme or sign out. Before sign-in, only the theme selector is available in the menu. Integration clients can also use the [HTTP API](api.md).

## Connect Plex and choose libraries

1. In **Settings**, open **Plex setup**.
2. Choose **Guided sign-in** to authorise in a Plex tab, then return to Beepcorn and choose **Check sign-in**. You can also choose **Use Plex token** and enter a token in the masked field, or **Use configured token** if one is already available.
3. Select a Plex server and, if offered, a connection. Choose **Find libraries** and select one or more film or series libraries.
4. Choose **Save Plex settings**. The server and libraries are saved together. A new token is stored only when the selection is saved.

If guided sign-in expires or is denied, start a new attempt. Use **Cancel setup** to abandon an open attempt. The service accepts advertised HTTPS server connections and verifies the server identity before sending its access token. If no server or library appears, check that the account has access and that Plex advertises a reachable HTTPS origin. A restricted account may have access to shared libraries without access to the Plex Home profile list.

## Browse your library and create cards

Open **Library** and choose **Refresh library** to import the selected Plex libraries. Automatic refresh runs hourly by default. If Plex is unreachable, you can still search the titles saved by the last successful refresh.

Search by title or filter by media type. On phones, tap **Filters** beside the search box in **Library** or **Cards**. Closing the filters keeps your choices and shows the number of active filters. **Show unavailable** reveals titles that disappeared from Plex. These entries cannot be selected for new cards. Select up to 100 available titles across pages and choose **Create cards** to save them together. A successful manual refresh clears the selection so you can choose from the updated results.

Open **Cards** to browse the saved collection. You can search by title and filter by media type, pairing status and current print status. Cards remain in the collection if their titles disappear from Plex.

## Edit a card design

Open a saved card by its title in **Cards**. Choose a template, artwork crop and title font in **Design preferences**, then check the preview. **Save design** creates a new unprinted revision and carries forward any saved artwork. Earlier revisions retain their own layout, image and print status.

In **Artwork**, choose **Load Plex posters** or pick a PNG, JPEG or WebP file. The browser previews your choice. **Save artwork** stores the image in its own revision using the saved layout. You can cancel the preview or keep editing your draft layout. Saved artwork appears on Cards and stays available when Plex is offline.

## Print card inserts

Open **Print**, search for a card and choose **Add card**. Use **Design revision** to reprint an earlier version. Add it again for a second copy. Each entry keeps the design revision you picked, even if you edit the card later. Choose **Save queue and settings** before leaving the page to keep the batch on this Beepcorn server. Everyone using the server shares the saved queue.

Measure the **insert** separately from the pouch. The default 58 × 87 mm insert is intended for a 65 × 95 mm pouch. Check the seal allowance with the pouch maker. With 5 mm margins and 2 mm gaps, nine inserts fit on A4 or US Letter. Use **Best fit** to try both paper orientations, or choose one yourself. Rotation can fit more cards without shrinking them.

Check each sheet in the preview. **Download PDF** uses your current choices, including unsaved edits. Check the final title wrapping and colours in the PDF. The bundled fonts cover Latin text and unsupported characters appear as question marks. Print single-sided at **actual size (100%)** with page scaling off.

For a test sheet, choose **Download calibration PDF**. Both rulers should measure 100 mm. If the length is wrong, check the paper size and print scaling first. The rulers should meet 10 mm from the left and 15 mm from the top. If they meet 12 mm from the left, for example, enter −2 mm in **Shift right**. Use **Shift down** to correct the vertical position. Negative values move inserts left or up.

After printing, choose **Mark printed** for one revision or **Mark all printed** for the batch. All copies of the same revision share that status. Downloading, clearing the queue and reprinting leave it unchanged. You can clear the status if needed. Printing works independently of tag pairing.

## Pair cards

**Physical pairing is pending.** Open **Cards → Pair cards** to see saved
readers with a programming role. The current build keeps pairing disabled
because it has no verified reader adapter. The wizard has been tested with
simulated readers, including both reader and phone writing.

In the wizard, choose a reader and select cards in the order you want to
pair them. Check each title and picture before presenting its tag. For a
known tag, check the existing title before choosing **Replace pairing**.
The phone workflow asks you to lift the tag, write the supplied address
as an NDEF URL and return it for verification. A reader must report the
expected ID before the app saves the link.

Keep the page open and lift each verified tag before presenting the next.
If verification fails, lift the tag and choose **Retry card**. **Cancel
pairing** ends the session and keeps earlier verified links. Each card
has a five-minute window. After an interruption, check **Pairing status**
in Cards. A saved link cannot tell you whether an interrupted physical
write changed the sticker.

## Connect Home Assistant

Open **Settings → Home Assistant**, enter the base URL and access token, and choose **Save connection settings**. Use HTTPS with a trusted certificate. With an HTTP base URL, the WebSocket sends the token without transport encryption.

Choose **Check saved connection** to discover device and entity IDs. Discovery supplies suggestions for the forms below and you can still enter IDs manually. The check reads references rather than changing device state. Fields managed through [environment overrides](install.md#configuration) display their variable names and are locked.

## Configure destinations and readers

A playback destination groups the television entity, input entity and source, and player entity. Save the destination before assigning a playback reader.

In **Settings → Readers**, enter a reader name, its Home Assistant device ID and a role. A programming-only reader has no playback destination. For playback or combined roles, choose a saved destination and enter the Plex profile ID. Multiple readers may share a destination. The form saves identifiers and configuration for later operation. It does not establish physical playback or pairing support.

## Set playback preferences

You can save preferences now. The distributed app has no live playback
driver yet, so **Play on…** reports that playback is unavailable. The
following behaviour is covered by simulated players and readers.

In **Settings → Playback defaults**, choose whether films resume and what
happens when every episode has been watched. The episode limit includes a
resumed episode and defaults to one. To override a setting, open a card by
its title and use **Card playback**. Choose **Use global setting** or clear
the episode limit to inherit the default. Saving card playback leaves the
design and print status unchanged.

Choose a repeat action separately for films and series. Pause and resume
keep the current budget. **Next episode** starts a new budget. After a
natural end, leave Plex open, return home or switch off a TV that Beepcorn
explicitly woke. Set a delay of up to 86,400 seconds. A manual stop or loss
of control cancels automatic actions. Saving new global defaults also cancels
pending switches, automatic continuation and end actions.

In **Cards**, choose **Play on…**, check the reader, destination and profile,
then choose **Play**. To interrupt another title, choose **Confirm switch**.
With a reader, lift the new card and tap it again. The confirmation window
defaults to five seconds and accepts 1–300 seconds. If a request times out,
check the TV and Activity before trying again. A read cue only acknowledges
the tag. Success requires a matching playback observation.

![Switch confirmation with the Desk reader, Living room destination and Alex profile](playback-confirmation.png)

This example uses a simulated player. Closing the dialog dismisses the prompt.
If you already sent a command, closing the window cannot recall it.

## Inspect activity

Use **Activity** to filter and page through recent events, watch live updates and change history retention. Events are retained for 30 days by default. Reducing retention immediately removes entries older than the new cutoff. Edit activity can be explored without any physical devices.

## Integration status

No household device or client version has been verified yet.

| Equipment | What you can check now | What remains unverified |
| --- | --- | --- |
| Plex Media Server and Plex Home | Configure the server and libraries, then check cached titles | Live authorisation, profile switching, viewing progress and episode limits |
| Home Assistant | Run **Check saved connection** and review the suggested IDs | Live entity discovery, service calls and feedback |
| Nvidia Shield and TV | Save the destination, input and reader profile | Wake, input selection, Plex launch, playback and power control |
| Apollo NFC-1, generic readers and phones | Save a reader and check its role in the pairing wizard | Removal detection, writing, readback and repeat taps |
| Printer and pouches | Preview the sheet and download a calibration PDF | Actual size, alignment and seal clearance on your equipment |

### Troubleshooting

- **No reader in Play on…** Check that the role includes playback, the destination still exists and the reader has a Plex profile. A programming-only reader cannot start playback.
- **Playback unavailable** The current build has no live player driver. Saving a destination alone cannot send commands. In a test installation with an adapter, check for a recent disconnect in Activity and start a fresh request after reconnecting.
- **Playback could not be verified** Check the active profile, player and title before sending another request. If playback started under the wrong account, stop the test and check profile access. Never use a household member’s watch history for testing.
- **A reader appears but cannot pair** The reader needs a verified writing or phone-verification method. Changing its role cannot add a missing capability.
- **The insert does not fit** Check both [calibration rulers](#print-card-inserts) before changing the design. An offset adjustment moves the print without resizing it.
