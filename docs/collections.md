# Collections

Placarrd can also keep **server collections** on Silo up to date. Open **Collections** and press **+ New collection**: a short wizard asks one question at a time, starting with what kind of collection it is, and each answer decides the next question. When it's created, the edit screen shows every setting in numbered sections, in the same order: the collection and where its titles come from, its rules, filters (language, genres, release year), what happens to titles you don't have, the order and limit, where and when it shows on Silo, and its poster. Each section folds shut with a click and then shows a one-line summary of its settings; the editor remembers which ones you keep shut. Press **Sync to Silo** to send it now; collections also sync on every scheduled run.

![Collections](../screens/collections.png)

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

  **Release year.** Keep only titles released from one year, up to one year, or between the two (both included), for example nothing before 2000, or 2025 onwards. Quick buttons fill in the common ones. Lists use the year they give each title, otherwise Silo's; titles you don't have use Radarr's or Sonarr's year when the list doesn't say. Titles with no year are kept. In the API it's `years: {"from": 2000, "to": null}` on the collection (`null` for no limit).

  **Blocklist.** Hover a title in any collection's preview and press **Block** to keep it out of that collection or out of every collection. The **Blocklist** tab lists everything blocked, where you can let titles back in or change their reach.

  **Titles you don't have.** A list collection either leaves out titles that aren't on Silo, puts them in as placeholders, or adds them to Radarr and Sonarr (see Missing titles). Placeholders count toward the title limit. Previews show the real poster of each title you don't have (from TMDB when a TMDB key is set, otherwise Radarr or Sonarr), with the placeholder label as a badge. The preview shows exactly what will be in the collection, and puts anything cut by the limit under "Not making this collection".

  **Same name on Silo.** Placarrd marks its own collections and only changes those. If Silo already has a collection with the same name, the editor asks once whether to use it or rename yours, and scheduled syncs never wait on that choice.

  **Poster.** Each collection gets a generated Placarrd poster with its name on it, in a colour picked from the name (it changes when you rename the collection). Choose **Your own** to upload an image (JPEG, PNG or WebP, cropped to 2:3), or **Silo's** to keep Silo's own poster. Posters go to Silo at the next sync, and only when they change.

  **Missing titles.** For a list Placarrd reads, titles that aren't on Silo can be left out, or:
  - **Shown as placeholders.** Each one sits in the collection in the list's order, tagged with a label you choose (*Not in library*, *Request needed* or your own). The **Not in library** overlay shows that label on its poster (the value *Why it's a placeholder* in any overlay). Placeholders use the folders from Settings → Coming soon (you can switch its own movies and shows off), and go when the real title arrives or leaves the list.
  - **Added to Radarr and Sonarr**, optionally searching straight away, with a quality profile and root folder of your choice and at most a set number per run. Titles Radarr or Sonarr already have are left alone, and each is only added once. You can also show a placeholder until each one arrives. Then a title that's already out (digital release passed for movies, first episode aired for shows) and gets added and searched for skips its placeholder, since it should download soon. If it still isn't on Silo 6 hours later, it gets one.

  Lists don't always give TMDB or TVDB ids (Seerr gives only ids, Letterboxd only a name), so each missing title is looked up once in Radarr or Sonarr and remembered in `/data/lookups.json`.

  ![A Trakt list collection](../screens/collection-lists.png)

For each collection you choose its libraries (or let Placarrd use the libraries its titles are in), whether it shows on the Collections tab, and whether it hides while nothing matches.

**Rows.** A collection can also get a row on Silo's Home, on its library pages, or both, with its own name and size, and it can be the page's hero banner. The **Rows on Silo** tab lists every row on Home and each library page, Silo's own included, in the order everyone sees. Drag a row (or use the arrows) and the new order is saved on Silo straight away. Silo's own rows can be switched on and off there too. Each profile can still hide or move rows for itself in Silo.

**When it shows.** Always, between dates every year (for example 1 to 26 December, or 20 December to 2 January), or on certain weekdays. Outside those times the collection is hidden and its rows are switched off.

Placarrd tags everything it creates and only ever changes or deletes its own collections. Switching one off or deleting it removes it from Silo at the next sync. If a Home or library row in Silo still uses it, Silo won't delete it, so Placarrd hides it instead.

Every action is also in the [API](api.md) under `/api/v1/collections` (list, add, change, delete, preview, titles, starters, status, sync, and the rows on each page with their order).
