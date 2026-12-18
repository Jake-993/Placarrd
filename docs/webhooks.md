# Instant updates from Sonarr and Radarr

Scheduled runs catch everything eventually. With webhooks, Sonarr and Radarr tell Placarrd the moment a file is imported, upgraded, renamed or deleted, and **only that show or movie** is updated: Placarrd asks Sonarr or Radarr about that one title, re-checks its overlays and uploads its poster if something changed (a *4K* badge after an upgrade, *New episode* after an import). An import also removes that title's coming-soon placeholder at once. Nothing else in your library is read or touched.

To set it up, open **Settings → Webhooks** in Placarrd and copy the Sonarr and Radarr addresses. They look like this:

```
http://<placarrd-host>:7272/api/webhook/sonarr?token=…
http://<placarrd-host>:7272/api/webhook/radarr?token=…
```

Then, in each app:

1. **Settings → Connect → + → Webhook**.
2. Name it *Placarrd* and tick these triggers:
   - Sonarr: **On File Import**, **On File Upgrade**, **On Rename**, **On Series Delete**, **On Episode File Delete**
   - Radarr: **On File Import**, **On File Upgrade**, **On Rename**, **On Movie Delete**, **On Movie File Delete**
3. Paste the address into **URL** and leave **Method** on POST.
4. Press **Test**. It should show as received under **Recent** in Placarrd's Settings. Then **Save**.

Use an address Sonarr and Radarr can reach: the host's LAN IP, or `http://placarrd:7272` if they share a Docker network. The token in the address is the only thing that lets a webhook in, so the address works even when `PLACARRD_PASSWORD` is set. **New address** in Settings replaces the token if it ever leaks.

Good to know:

- A season pack sends one event per episode. They're collected into one update about 20 seconds after the first.
- A brand new title isn't on Silo until Silo has scanned it. If it isn't there yet, Placarrd checks again after about 2, 10 and 30 minutes, then leaves it to the next scheduled run.
- If a full run is going when an event arrives, the update waits for it to finish.
- Like scheduled runs, webhooks don't upload anything until you've pressed **Apply to Silo** once.
