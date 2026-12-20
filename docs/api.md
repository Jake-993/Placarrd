# API

Everything Placarrd's pages do is also available to other programs through a REST API at `/api/v1`: Home Assistant, n8n, Homepage or Uptime Kuma widgets, scripts and other *arr tools. The full reference, where you can also try each call, is at **`http://<placarrd-host>:7272/api/docs`** (the OpenAPI spec is at `/api/v1/openapi.json`).

**Key.** Find it in **Settings → API** (or set your own with `PLACARRD_API_KEY`). Send it as an `X-Api-Key` header, `Authorization: Bearer <key>`, or `?apikey=` for tools that only take an address. The API works with its key even when `PLACARRD_USERNAME`/`PLACARRD_PASSWORD` are set. `/api/v1/health` needs no key.

| Area | What you can do |
|---|---|
| System | `GET /health`, `GET /status` (run state, counts, service health: cheap enough to poll), test connections, field list, rotate the key |
| Overlays | List, add, change, switch on or off, reorder, delete, preview on any poster, check text is readable on a TV, share as a file or share code, look inside a shared set and import all or some of it. Set active dates (`active: {from, to}`) and add the seasonal pack |
| Library | List and search titles (by kind, overlay, label, TMDB/TVDB/IMDb id), read every field, get the clean or previewed poster, refresh one title now |
| Labels | Put a label on a title, with optional text and expiry, by Silo id or TMDB/TVDB/IMDb id |
| Runs | Start a run or dry run (everything, only Movies or Shows with `kind`, or one overlay with `overlay`), follow its progress, time left and log, restore every original poster |
| Settings | Read and change Silo, schedule, webhook and service settings |
| Placeholders, webhooks, images | List and remove placeholders, choose trailer quality and see where each trailer stands, see how placeholder plays are being cleared, get the webhook addresses and recent events, upload and delete images |
| Collections | List, add, change, delete, preview and sync collections |
| Backup | Export everything (settings, overlays, images, labels) as one file and restore it |

**Labels** let another program decide what a poster says. For example, when someone requests a movie:

```bash
curl -X PUT -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  http://placarrd:7272/api/v1/titles/movie/tmdb/603/labels/requested \
  -d '{"text": "Requested by Sam", "expires_in_days": 14}'
```

Give an overlay the rule **Labels set through the API contains requested** and the text `{api.text}` (or `{api.text.requested}`), and the poster is redrawn within seconds. A label can be set before the title is on Silo, and an expired one is dropped by the next run. `{api.expires_in|when}` shows how long it has left.

**Seasonal overlays.** An overlay's `active` field limits it to part of the year: `{"from": "12-01", "to": "12-31"}`, month-day, both days included. A `to` earlier in the year than `from` wraps the new year, and either end can be `easter`, `easter-2` or `easter+1`. Responses add `active_now`, and `GET /overlays?active_now=true` lists the ones in season today. `POST /overlays/presets/seasonal` adds the ready-made seasonal pack (`?names=Christmas,Halloween` for some of it):

```bash
curl -X PATCH -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  http://placarrd:7272/api/v1/overlays/a1b2c3d4 -d '{"active": {"from": "10-01", "to": "10-31"}}'
```

**Sharing overlays** works the same way as in the designer:

```bash
# a share code for two overlays
curl -H "X-Api-Key: $KEY" "http://placarrd:7272/api/v1/overlays/export?ids=a1b2c3d4,e5f6a7b8&name=Holiday%20pack&format=code"
# what a code (or {"url": ...}, or a file) holds, without adding anything
curl -X POST -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  http://placarrd:7272/api/v1/overlays/import/preview -d '{"code": "placarrd1:..."}'
# add the first and third of them
curl -X POST -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  http://placarrd:7272/api/v1/overlays/import -d '{"code": "placarrd1:...", "pick": [0, 2]}'
```

Within v1, endpoints and fields are only ever added, never renamed or removed.
