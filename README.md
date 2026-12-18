# Placarrd

Rule-based poster overlays for [Silo](https://siloserver.org). Placarrd pulls data from your other services, works out which overlays each movie and show should have today, draws them onto the poster and uploads the result to Silo on a schedule. When an overlay stops applying, the original poster goes back.

Some example overlays, all built from the same rule builder and all editable: **Season 3 in 5 days**, **Leaving in 6 days**, **#2 on the server**, **4 people watched this**, **Trending this week**, **New on Silo**, **Finale tomorrow**, **4K**.

![Designer](screens/designer.png)

## Sources

All of them are optional. Titles are matched across services by TMDB, TVDB and IMDb ids.

| Source | Gives you |
|---|---|
| **Silo** | Titles, posters, date added, release date, genres, ratings (IMDb, TMDB, Rotten Tomatoes), content rating, studios, networks, and quality from the files themselves (resolution, HDR, Dolby Vision, Atmos, audio, codec) |
| **Sonarr** | Premieres, finales, next and latest episodes, status, network, genres, **tags** |
| **Radarr** | Digital, physical and cinema release dates, date added, quality and resolution, studio, **tags** |
| **Maintainerr** | Days until a title is deleted, and which collection it's in |
| **Tautulli** | Plays, viewers and most-watched rank over a window you set, from Tautulli's history |
| **Tracearr** | Plays, viewers, rank and last watched, across every server Tracearr monitors, Silo included |
| **TMDB** | Position on TMDB's daily or weekly trending list |
| **Coming soon placeholders** | Puts titles that aren't out yet on Silo (see below) |
| **Trakt** | Charts, public lists and watchlists for [collections](#collections) (your own client ID) |
| **Simkl** | Trending charts for collections (your own client ID) |
| **Seerr** | Requests for collections, everyone's or one collection per person (Overseerr and Jellyseerr work too) |

Every key is your own, entered in Settings. Placarrd doesn't ship with any.

## Overlays

An overlay is made of three parts.

- **Rules.** Pick any value from any source, then a comparison (*is at most*, *is between*, *contains*, *is one of*, *has a value*…). Choose whether **all** or **any** of the conditions must match, and whether it's for movies, shows or both.
- **Slot.** Overlays in the same slot replace each other, and the highest one in the list wins. Overlays in different slots stack, so a movie can show *Just added* in the corner, *#2 on the server* at the top and *4K* together. To let particular overlays in one slot show together, tick them under **Shows with** in an overlay's rules (either side is enough). Ticked overlays are also drawn with it in the designer, so you can line them up.
- **Design.** Built from layers: text, rectangles, pills, circles, corner ribbons, bands, fades (top-to-bottom or sideways) and **your own images**, such as network logos or HDR and Dolby badges, uploaded as PNG. Everything can be dragged, resized and rotated. You can set colour, opacity, outline, font, weight, letter spacing, alignment and shrink-to-fit.

Text can show any value, with optional formatting:

```
Season {sonarr.premiere_season} {sonarr.premiere_in|when}   → SEASON 3 IN 5 DAYS / TOMORROW / TODAY
Leaving {maintainerr.delete_in|when}                         → LEAVING IN 6 DAYS
Watch before {maintainerr.delete_in|date}                    → WATCH BEFORE THU 24 DEC
{tracearr.viewers} {tracearr.viewers|plural:person:people} watched this
#{tracearr.rank} on the server                               → #2 ON THE SERVER
Back {sonarr.premiere_in|month}                              → BACK MARCH 2027
```

Formatters: `when`, `date`, `date_long`, `month`, `weekday`, `plural:one:many`, `ordinal`, `default:text`, `join:sep`.

The designer previews your real library titles using their real data. It tells you whether a title matches the overlay (or which higher overlay beats it), and it draws the overlay together with the ones ticked under **Shows with**, so you can line them up. With **Auto-switch poster** on, picking an overlay in the list jumps the preview to a title that gets it; switch it off to keep the current poster while you go through your overlays. **Final render** shows the exact image that will be uploaded.

To reuse parts of one overlay, use **Copy to** on a layer (or on all of them) or on a rule. It adds a copy to another overlay with the same size, style and position, or starts a new overlay with it. The **New** menu can also start an overlay from the current one's design only, its rules only, or both.

18 starter overlays are included. Some are switched off by default. Change them, delete them or add your own.

**Sharing designs.** **Share → Export** saves one overlay, or all of them, as a `.placarrd.json` file with its images inside. **Share → Import** adds overlays from someone else's file. Imported files are cleaned before use, so a shared file can't run code in your browser.

## Coming soon placeholders

Silo only shows what's on disk, so Placarrd can put a title there before it's out. On each run it looks for **monitored Radarr movies and Sonarr shows with nothing downloaded** whose digital release is within the next 90 days (you can change this, and optionally count cinema dates for movies too). For each one it writes a 2-second "Coming soon" clip (short so it plays to the end instead of landing in Continue Watching) into a placeholder folder:

```
/placeholders/movies/Title (2027) {tmdb-123}/Title (2027) {tmdb-123} {edition-Coming Soon}.mp4
/placeholders/tv/Title (2027) {tvdb-456}/Specials/Title S00E01 - Coming Soon.mp4
```

Silo matches them by the id in the folder name, so they get the right poster and details. Once Silo has scanned them they're ordinary titles, and the **Coming soon** starter overlay puts *Coming soon · On digital Sun 27 Dec* (or *In cinemas*, *Premieres*) on their posters. You can design your own with the *Is a coming-soon placeholder*, *Days until it comes out* and *How it comes out* rules.

When Radarr or Sonarr has the real file, the placeholder folder is deleted (straight away if you've set up [webhooks](#instant-updates-from-sonarr-and-radarr), otherwise on the next run) and Silo drops it at its next library scan. Placarrd only ever deletes folders it made itself (each has a `.placarrd-placeholder` marker), and if Radarr or Sonarr can't be reached it leaves the existing placeholders alone.

To set it up:

1. Add two folders to Placarrd's container, for example `/mnt/media/placeholders/movies:/placeholders/movies` and `/mnt/media/placeholders/tv:/placeholders/tv`.
2. Mount the same folders into Silo and add them as their own library (for example "Coming Soon"). Don't add them to Radarr or Sonarr. A separate library keeps the placeholder and the real title apart, so playing a placeholder never marks the real movie as watched.
3. Turn on **Coming soon placeholders** in Settings (or in the setup wizard) and press **Save and test**.

Optional: **Use the real trailer** swaps the stock clip for the title's trailer from YouTube (Radarr's trailer for movies, falling back to TMDB's; TMDB's for shows, so shows need TMDB set up). It tries three a run and keeps the stock clip if YouTube refuses; the run log in Activity says why, and a failed title is tried again the next day or after an update. The image ships yt-dlp with the JavaScript runtime (Deno) YouTube now needs.

If someone plays a placeholder, the next run clears its watched mark and resume point for that profile (on any account, using Silo's admin impersonation for other accounts), so it never shows as watched or sits in Continue Watching. Lower **Also check every** in Settings if you want that to happen sooner.

Placeholders don't count as *New on Silo*. Turning the feature off removes them all on the next run, and **Remove all placeholders** in Settings removes them straight away.

## Instant updates from Sonarr and Radarr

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

## API

Everything Placarrd's pages do is also available to other programs through a REST API at `/api/v1`: Home Assistant, n8n, Homepage or Uptime Kuma widgets, scripts and other *arr tools. The full reference, where you can also try each call, is at **`http://<placarrd-host>:7272/api/docs`** (the OpenAPI spec is at `/api/v1/openapi.json`).

**Key.** Find it in **Settings → API** (or set your own with `PLACARRD_API_KEY`). Send it as an `X-Api-Key` header, `Authorization: Bearer <key>`, or `?apikey=` for tools that only take an address. The API works with its key even when `PLACARRD_USERNAME`/`PLACARRD_PASSWORD` are set. `/api/v1/health` needs no key.

| Area | What you can do |
|---|---|
| System | `GET /health`, `GET /status` (run state, counts, service health: cheap enough to poll), test connections, field list, rotate the key |
| Overlays | List, add, change, switch on or off, reorder, delete, preview on any poster, export and import |
| Library | List and search titles (by kind, overlay, label, TMDB/TVDB/IMDb id), read every field, get the clean or previewed poster, refresh one title now |
| Labels | Put a label on a title, with optional text and expiry, by Silo id or TMDB/TVDB/IMDb id |
| Runs | Start a run or dry run, follow its progress and log, restore every original poster |
| Settings | Read and change Silo, schedule, webhook and service settings |
| Placeholders, webhooks, images | List and remove placeholders, get the webhook addresses and recent events, upload and delete images |
| Collections | List, add, change, delete, preview and sync collections |
| Backup | Export everything (settings, overlays, images, labels) as one file and restore it |

**Labels** let another program decide what a poster says. For example, when someone requests a movie:

```bash
curl -X PUT -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  http://placarrd:7272/api/v1/titles/movie/tmdb/603/labels/requested \
  -d '{"text": "Requested by Sam", "expires_in_days": 14}'
```

Give an overlay the rule **Labels set through the API contains requested** and the text `{api.text}` (or `{api.text.requested}`), and the poster is redrawn within seconds. A label can be set before the title is on Silo, and an expired one is dropped by the next run. `{api.expires_in|when}` shows how long it has left.

Within v1, endpoints and fields are only ever added, never renamed or removed.

## Collections

Placarrd can also keep **server collections** on Silo up to date. Open **Collections** and press **+ New collection**: a short wizard asks one question at a time, starting with what kind of collection it is, and each answer decides the next question. When it's created, the edit screen shows every setting as numbered steps in the same order (where the titles come from, which of them go in, what happens to titles you don't have, the order and limit, where it shows on Silo, when it shows, and its poster). Press **Sync to Silo** to send it now; collections also sync on every scheduled run.

![Collections](screens/collections.png)

There are two kinds:

- **Pick with rules.** The same conditions as overlays, using any value from any source, plus a sort and a maximum. For example *Most watched this month* (Tracearr or Tautulli rank), *Coming soon* (placeholders), *Leaving soon* (Maintainerr), *New seasons* and *Returning soon* (Sonarr), *Tagged in Radarr*, *Critically acclaimed* (Silo's ratings). The page previews the titles it would hold from your real library. Placarrd adds, removes and reorders titles on every run.
- **Follow a list.** A TMDB chart (trending, popular, top rated, now playing, upcoming, airing today, on the air), a public TMDB list or an MDBList list. Placarrd creates it as a Silo synced list and Silo keeps it up to date as often as you choose (changing it updates Silo's sync without importing the list again). Private MDBList lists use the MDBList key you set in Silo (Admin → Integrations → Providers).
  Placarrd can also read lists itself and keep a Silo collection of the titles you already have, in the list's order:
  - **Trakt**: trending, most popular, most anticipated, most watched this week, box office, or any public list or watchlist link. Needs your Trakt client ID (trakt.tv → Settings → Your API Apps).
  - **Simkl**: trending today, this week or this month. Needs your Simkl client ID.
  - **Seerr**: requests (all, waiting, approved, downloading or available), either as one collection for everyone or **a collection for each person**. Put `{user}` in the name where their name goes, for example *{user}'s requests*.
  - **IMDb**: the Top 250 movies or shows, most popular movies or shows, box office, or any public list or watchlist link. No key needed.
  - **Letterboxd**: any public list or watchlist link. No key needed.

  Lists are read again as often as you choose: every 1, 3, 6, 12 or 24 hours, weekly, or any number of hours you type (`list.hours` in the API). If a read fails, the last good copy is used. The preview shows which titles are on Silo and which aren't.

  **Language and order.** Pick original languages from the full list (search by name; each shows how many titles you have in it) and choose **Only these** or **Not these**. New collections start on English only; remove every language to allow any. For lists, the language comes from the list itself where it says (Trakt, Simkl), otherwise from Silo, then Radarr or Sonarr; titles with no language data are kept. A list collection can keep the list's order or be sorted by date added, newest or oldest release, title, IMDb rating, status or **random** (shuffled once a day, so it doesn't change on every run). Rules collections can sort randomly too.

  **Genres.** Include only some genres (a title needs at least one of them) and leave others out. Lists use their own genres where they give them (Trakt, Simkl), otherwise Silo's. Titles with no genre data are kept.

  **Blocklist.** Hover a title in any collection's preview and press **Block** to keep it out of that collection or out of every collection. The **Blocklist** tab lists everything blocked, where you can let titles back in or change their reach.

  **Titles you don't have.** A list collection either leaves out titles that aren't on Silo, puts them in as placeholders, or adds them to Radarr and Sonarr (see Missing titles). Placeholders count toward the title limit. Previews show the real poster of each title you don't have (from TMDB when a TMDB key is set, otherwise Radarr or Sonarr), with the placeholder label as a badge. The preview shows exactly what will be in the collection, and puts anything cut by the limit under "Not making this collection".

  **Same name on Silo.** Placarrd marks its own collections and only changes those. If Silo already has a collection with the same name, the editor asks once whether to use it or rename yours, and scheduled syncs never wait on that choice.

  **Poster.** Each collection gets a generated Placarrd poster with its name on it, in a colour picked from the name (it changes when you rename the collection). Choose **Your own** to upload an image (JPEG, PNG or WebP, cropped to 2:3), or **Silo's** to keep Silo's own poster. Posters go to Silo at the next sync, and only when they change.

  **Missing titles.** For a list Placarrd reads, titles that aren't on Silo can be left out, or:
  - **Shown as placeholders.** Each one sits in the collection in the list's order, tagged with a label you choose (*Not in library*, *Request needed* or your own). The **Not in library** overlay shows that label on its poster (the value *Why it's a placeholder* in any overlay). Placeholders use the folders from Settings → Coming soon (you can switch its own movies and shows off), and go when the real title arrives or leaves the list.
  - **Added to Radarr and Sonarr**, optionally searching straight away, with a quality profile and root folder of your choice and at most a set number per run. Titles Radarr or Sonarr already have are left alone, and each is only added once. You can also show a placeholder until each one arrives. Then a title that's already out (digital release passed for movies, first episode aired for shows) and gets added and searched for skips its placeholder, since it should download soon. If it still isn't on Silo 6 hours later, it gets one.

  Lists don't always give TMDB or TVDB ids (Seerr gives only ids, Letterboxd only a name), so each missing title is looked up once in Radarr or Sonarr and remembered in `/data/lookups.json`.

  ![A Trakt list collection](screens/collection-lists.png)

For each collection you choose its libraries (or let Placarrd use the libraries its titles are in), whether it shows on the Collections tab, and whether it hides while nothing matches.

**Rows.** A collection can also get a row on Silo's Home, on its library pages, or both, with its own name and size, and it can be the page's hero banner. The **Rows on Silo** tab lists every row on Home and each library page, Silo's own included, in the order everyone sees. Drag a row (or use the arrows) and the new order is saved on Silo straight away. Silo's own rows can be switched on and off there too. Each profile can still hide or move rows for itself in Silo.

**When it shows.** Always, between dates every year (for example 1 to 26 December, or 20 December to 2 January), or on certain weekdays. Outside those times the collection is hidden and its rows are switched off.

Placarrd tags everything it creates and only ever changes or deletes its own collections. Switching one off or deleting it removes it from Silo at the next sync. If a Home or library row in Silo still uses it, Silo won't delete it, so Placarrd hides it instead.

Every action is also in the [API](#api) under `/api/v1/collections` (list, add, change, delete, preview, titles, starters, status, sync, and the rows on each page with their order).

## Runs and safety

- It runs daily at a set time so day counts move on, and optionally every few hours as well. [Webhooks](#instant-updates-from-sonarr-and-radarr) update single titles in between. A poster is only uploaded again when its text or design actually changes.
- Four posters are processed at once. Progress is saved as the run goes, so a restart mid-run loses nothing. If 20 titles fail in a row (for example, Silo went down), the run stops cleanly and the next one carries on.
- Poster links from Silo are signed and expire, so a stale link is refreshed and retried automatically.
- Every poster Placarrd uploads carries an invisible marker. If you ever lose `/data` and reinstall, Placarrd won't mistake its own overlaid posters for originals and stack overlays on overlays. It skips those titles and tells you to reset their artwork in Silo.
- Automatic runs only begin after you've pressed **Apply to Silo** yourself once, so a fresh install never uploads anything you haven't checked.
- Before a poster is changed for the first time, the clean version is saved to `/data/originals`. **Restore all original posters** in Activity puts every one back.
- **Library → Dry run** renders everything without uploading anything.

## Install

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

Save this as `docker-compose.yml` (or paste it into a Portainer stack) and run `docker compose up -d`. A fuller example with every optional setting is in [`docker-compose.yml`](docker-compose.yml). Then open `http://<host>:7272`. A setup wizard walks you through connecting Silo, then asks which of the other services you use and sets each one up in turn. Then it helps you make your first overlay, either by picking templates (previewed on posters from your own library) or by building one step by step. Every service is optional, and you can skip the wizard and use **Settings** instead. You can run it again from Settings later.

What each setting needs:

| Setting | Where to get it |
|---|---|
| Silo address + API key | An **admin** API key from Silo. Placarrd reads the catalog (`/api/v2/admin/catalog/items`) and uploads posters (`/api/v2/admin/items/{id}/images/upload`). |
| Sonarr / Radarr | Settings → General → API Key |
| Maintainerr | Address only (add a key if you've set one) |
| Tautulli | Settings → Web Interface → API key |
| Tracearr | Settings → API → a public key starting `trr_pub_` (Tracearr 2.0 or later) |
| TMDB | A free API key or read access token from themoviedb.org |
| Time zone | Day counts flip at midnight in this zone |

Switch on the sources you use and press **Save and test** on each. Then try **Library → Dry run**. When the previews look right, press **Apply to Silo**. From then on it runs by itself.

Any `SONARR_URL`, `SONARR_API_KEY`, `RADARR_URL`, `TAUTULLI_URL` (and so on) environment variables pre-fill Settings on first start.

**Updating.** From the folder with your `docker-compose.yml`:

```bash
docker compose pull
docker compose up -d
```

In Portainer, open the stack, choose **Pull and redeploy** and turn on **Re-pull image**. Your settings and backups in `/data` are kept.

**Versions and update checks.** **Settings → Updates** shows the version you're running and the commit it was built from, and **Check for updates** asks GitHub whether there's anything newer. A `:latest` image follows the main branch, so it lists the changes merged since your build; a version-tagged image (`:1.1.0`) compares itself with the latest release. By default Placarrd checks when it opens (at most every 6 hours) and shows **Update available** at the top; turn **Automatic checks** off to stop it contacting GitHub. Nothing is ever installed on its own. The API has the same answers at `GET /api/v1/version` and `GET /api/v1/updates`. How releases are cut is in [RELEASING.md](RELEASING.md).

**Login.** By default the web UI is open to anyone who can reach it. To require a login, set `PLACARRD_USERNAME` and `PLACARRD_PASSWORD`. You should do this if the port is reachable from outside your home network.

## Things to know

- **Uploading a poster locks it in Silo.** That's how Silo treats manual artwork. While Placarrd manages a show, change its artwork in Placarrd rather than in Silo. If you change it in Silo anyway, run **Restore all** first so Placarrd's backups stay correct.
- Every page has its own address, so refreshing keeps you where you are and you can link straight to a page: `/designer/leaving-soon` (an overlay, by name; add `/design` for its Design tab), `/library/<title id>`, `/activity`, `/settings/sonarr` (any settings page: `general`, `silo`, a service, `schedule`, `webhooks`, `api`, `updates`) and `/setup/silo` (a setup step).
- Everything lives in `/data`: `config.json`, `state.json`, `labels.json`, `originals/`. Keep that volume.
- **Works on phones and tablets.** Below 820px wide every page turns into one scrolling column: the page tabs swipe sideways under a sticky header, the overlay and collection lists become a strip of cards, and the Designer's poster sits above its Rules and Design panels. Drag a layer with a finger; swipe anywhere else on the poster to scroll.
- Silo's API is young. If your build uses a different auth header for API keys, set **Auth header** and **Auth prefix** in Settings.
- Tautulli doesn't see plays on Silo. If you watch on Silo, use Tracearr for watch stats, since it monitors Silo directly.
- The Maintainerr and Tracearr readers handle a few response shapes, because neither documents its full format publicly. If **Save and test** connects but reports 0 titles, open an issue with a sample response.

## Development

Pull requests describe their change in a new file in [`changelog.d/`](changelog.d/README.md) rather than editing `CHANGELOG.md`; releases fold those in ([RELEASING.md](RELEASING.md)).

```bash
pip install -r requirements.txt
python tests/mock_servers.py 9100 &          # fake Silo, Sonarr, Radarr, Maintainerr, Tautulli, Tracearr and TMDB
PLACARRD_DATA=./data uvicorn app.main:app --reload --port 7272
```

In Settings, point Silo at `http://127.0.0.1:9100` and each source at `http://127.0.0.1:9100/<source>` (for example `/sonarr`, `/tmdb`), with any key.

Tests:

```bash
pip install pytest httpx
pytest tests/                 # 160+ tests: templating, rules, every source parser, runs with injected failures, API, rendering edge cases
python tests/parity.py        # the editor's JS and the server's Python agree on ~950 template and rule cases
python tests/browser_check.py # drives every editor control in Chrome (needs the app + mock servers running, and Playwright)
python tests/wizard_check.py scratch  # walks the setup wizard and designs a first overlay (start with an empty data folder)
python tests/routes_check.py  # every page's address: clicking, refresh, Back and pasted links (needs a set-up app + mock servers)
MOCK_SCALE=3000 python tests/mock_servers.py 9100   # load test: 6,000+ titles
```

No build step: the UI is plain HTML, CSS and JS in `app/static`. Server rendering (`app/render.py`) uses cairo for shapes and Pillow for text with the same bundled fonts as the editor, so the two match.

## Licence

MIT. Fonts are under the SIL Open Font License (see `fonts/README.md`). Placarrd is an independent project and isn't affiliated with Silo Media L.L.C. "Silo" is their trademark.
