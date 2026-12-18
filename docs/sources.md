# Sources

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
| **Coming soon placeholders** | Puts titles that aren't out yet on Silo (see [Coming soon placeholders](placeholders.md)) |
| **Trakt** | Charts, public lists and watchlists for [collections](collections.md) (your own client ID) |
| **Simkl** | Trending charts for collections (your own client ID) |
| **Seerr** | Requests for collections, everyone's or one collection per person (Overseerr and Jellyseerr work too) |

Every key is your own, entered in Settings. Placarrd doesn't ship with any.

## What each one needs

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

## Notes

- Silo's API is young. If your build uses a different auth header for API keys, set **Auth header** and **Auth prefix** in Settings.
- Tautulli doesn't see plays on Silo. If you watch on Silo, use Tracearr for watch stats, since it monitors Silo directly.
- The Maintainerr and Tracearr readers handle a few response shapes, because neither documents its full format publicly. If **Save and test** connects but reports 0 titles, open an issue with a sample response.
