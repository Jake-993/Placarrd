# Changelog

Every feature that is added, changed or removed is listed here, newest first, so the README
and release notes can be updated from one place. Each pull request adds its line under
**Unreleased**; a release moves those lines under its version number.

## Unreleased

### Added
- Versioning: Settings → Updates shows the running version and the commit it was built from, with
  a **Check for updates** button (newer releases, or for `:latest` images the pull requests merged
  since the build) and how to update. Optional automatic check with an **Update available** badge.
  `GET /api/v1/version` and `GET /api/v1/updates` in the API. A `v*` tag now publishes a GitHub release with notes
  from this file. (#14)
- Public REST API at `/api/v1`, protected by an API key (Settings → API, or `PLACARRD_API_KEY`), covering
  overlays, library, runs, settings, placeholders, webhooks, images, collections and backups. Interactive docs at
  `/api/docs`, OpenAPI spec at `/api/v1/openapi.json`, and `/api/v1/health` for uptime checks.
- Labels: other programs can tag a title (by Silo id or TMDB/TVDB/IMDb id) with text and an optional
  expiry, such as "Requested by Sam". Overlays use them through the new `api.labels`, `api.text` and
  `api.expires_in` fields, and the poster is redrawn within seconds.
- Full backup and restore of settings, overlays, images and labels as one JSON file (through the API).
- Collections: keep server collections on Silo up to date from rules (any value from any source,
  with a sort and a maximum) or from TMDB charts, TMDB lists and MDBList lists that Silo syncs
  itself. Starter collections, a live preview from your library, a Collections page
  (`/collections/<name>`), and sync on every run or with Sync to Silo. Placarrd only changes
  collections it created. (#11)
- Collections API: `/api/collections` to list, add, change, delete, preview and sync collections. (#11)
- New Silo values for overlays and collections: genres, content rating, IMDb, TMDB and Rotten
  Tomatoes ratings, studios and networks. (#11)
- Sonarr and Radarr webhooks: an import, upgrade, rename or delete updates only that show or
  movie straight away, and takes down its coming-soon placeholder. Retries after 2, 10 and 30
  minutes while Silo catches up. Settings → Webhooks has the addresses and recent events. (#8)
- Every page has its own address (`/designer/<overlay>`, `/library/<id>`, `/activity`,
  `/settings/<section>`, `/setup/<step>`), so refresh, Back/Forward and shared links work. (#9)
- Coming-soon placeholders: monitored Radarr movies and Sonarr shows that aren't out yet get a
  short placeholder video in a folder Silo scans, with a Coming soon poster, and are removed when
  the real file arrives. Optional real trailers from YouTube. (#1)
- Placeholders: a play is cleared on the next run (unwatched, no resume point), so they never sit
  in Continue Watching. (#5)

### Changed
- Settings is laid out as a sidebar of pages in groups (General, Connections, Automation, System),
  one page at a time, each with its own address (`/settings/<page>`) and a status dot per service. (#14)
- Placeholders use a 2-second clip, so a play counts as watched rather than in progress. (#3)
- Placeholders for movies use digital release dates only; cinema dates are an opt-in setting. (#4, #6)
- The web app is served with `Cache-Control: no-cache`, so browsers pick up fixes after an update. (#7)

### Fixed
- Settings: edits made after pressing Save or Save and test are no longer lost. (#2)
- Settings: tick boxes save again. (#4)

## 1.0

First release.

- Poster overlay designer with live previews on your own Silo posters, rules built from Silo,
  Sonarr, Radarr, Maintainerr, Tautulli, Tracearr and TMDB fields, and text templates.
- Scheduled runs (daily time plus an optional re-check every N hours) that only re-upload posters
  that changed, keep a clean backup of every original, and can restore them all.
- Library view, Activity log, dry runs, overlay import and export with their images.
- First-run setup wizard: connect Silo, pick and set up services, choose a schedule, then start
  from starter templates or build an overlay from scratch on a real poster.
- Starter overlays sized to read on a TV: big condensed text and shapes that hug their labels.
- Optional login (`PLACARRD_USERNAME` / `PLACARRD_PASSWORD`). Default port 7272.
