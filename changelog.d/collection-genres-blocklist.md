### Added
- Collections can include only some genres and leave others out. The list's own genres (Trakt, Simkl) are used where it gives them, otherwise Silo's. Titles with no genre data are kept.
- Title blocklist: block a title from any collection's preview, for just that collection or for every one. A new **Blocklist** tab (`/collections/blocklist`) lists blocked titles: search them, change which collections they're kept out of, or let them back in. In the API: `GET/POST /blocklist`, `PATCH/DELETE /blocklist/{id}`.
