# Install and run

## Docker compose

```yaml
services:
  placarrd:
    image: ghcr.io/jake-993/placarrd:latest
    container_name: placarrd
    ports:
      - "7272:7272"
    environment:
      TZ: Europe/London
    volumes:
      - ./placarrd:/data
    restart: unless-stopped
```

Save this as `docker-compose.yml` (or paste it into a Portainer stack) and run `docker compose up -d`. A fuller example with every optional setting is in [`docker-compose.yml`](../docker-compose.yml). Then open `http://<host>:7272`. A setup wizard walks you through connecting Silo, then asks which of the other services you use and sets each one up in turn. Then it helps you make your first overlay, either by picking templates (previewed on posters from your own library) or by building one step by step. Every service is optional, and you can skip the wizard and use **Settings** instead. You can run it again from Settings later.

Any `SONARR_URL`, `SONARR_API_KEY`, `RADARR_URL`, `TAUTULLI_URL` (and so on) environment variables pre-fill Settings on first start. What each service needs is in [Sources](sources.md#what-each-one-needs).

## Updating

From the folder with your `docker-compose.yml`:

```bash
docker compose pull
docker compose up -d
```

In Portainer, open the stack, choose **Pull and redeploy** and turn on **Re-pull image**. Your settings and backups in `/data` are kept.

## Versions and update checks

**Settings → Updates** shows the version you're running and the commit it was built from, and **Check for updates** asks GitHub whether there's anything newer. A `:latest` image follows the main branch, so it lists the changes merged since your build; a version-tagged image (`:1.1.0`) compares itself with the latest release. By default Placarrd checks when it opens (at most every 6 hours) and shows **Update available** at the top; turn **Automatic checks** off to stop it contacting GitHub. Nothing is ever installed on its own. The API has the same answers at `GET /api/v1/version` and `GET /api/v1/updates`. How releases are cut is in [RELEASING.md](../RELEASING.md).

## Login

By default the web UI is open to anyone who can reach it. To require a login, set `PLACARRD_USERNAME` and `PLACARRD_PASSWORD`. You should do this if the port is reachable from outside your home network.

## Runs and safety

- It runs daily at a set time so day counts move on, and optionally every few hours as well. [Webhooks](webhooks.md) update single titles in between. A poster is only uploaded again when its text or design actually changes.
- Four posters are processed at once. Progress is saved as the run goes, so a restart mid-run loses nothing. If 20 titles fail in a row (for example, Silo went down), the run stops cleanly and the next one carries on.
- Poster links from Silo are signed and expire, so a stale link is refreshed and retried automatically.
- Every poster Placarrd uploads carries an invisible marker. If you ever lose `/data` and reinstall, Placarrd won't mistake its own overlaid posters for originals and stack overlays on overlays. It skips those titles and tells you to reset their artwork in Silo.
- Automatic runs only begin after you've pressed **Apply to Silo** yourself once, so a fresh install never uploads anything you haven't checked.
- Before a poster is changed for the first time, the clean version is saved to `/data/originals`. **Restore all original posters** in Activity puts every one back, and **Cancel** there stops a run or restore part-way. If a backup turns out to be a thumbnail, or Silo's poster still carries an overlay with no clean copy, Placarrd puts Silo's best full-size provider poster back by itself.
- **Library → Dry run** renders everything without uploading anything.

## Things to know

- **Uploading a poster locks it in Silo.** That's how Silo treats manual artwork. While Placarrd manages a show, change its artwork in Placarrd rather than in Silo. If you change it in Silo anyway, run **Restore all** first so Placarrd's backups stay correct.
- Every page has its own address, so refreshing keeps you where you are and you can link straight to a page: `/designer/leaving-soon` (an overlay, by name; add `/design` for its Design tab), `/library/<title id>`, `/activity`, `/settings/sonarr` (any settings page: `general`, `silo`, a service, `schedule`, `webhooks`, `api`, `updates`) and `/setup/silo` (a setup step).
- Everything lives in `/data`: `config.json`, `state.json`, `labels.json`, `originals/`. Keep that volume.
- **Smaller screens.** Placarrd is built for desktop browsers, but it stays usable on a phone or tablet. Below 820px wide (or on any touch screen held upright, up to 1180px, so a zoomed-out phone browser or one showing the desktop site still gets it) every page turns into one scrolling column: the page tabs swipe sideways under a sticky header, the overlay and collection lists become a strip of cards, and the Designer's poster sits above its Rules and Design panels. Drag a layer with a finger; swipe anywhere else on the poster to scroll.
