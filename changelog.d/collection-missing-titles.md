### Added

- List collections can add a placeholder for each title on the list that isn't on Silo, tagged with a label such as "Not in library" or "Request needed". Placeholders sit in the collection in the list's order and go when the real title arrives.
- New overlay field "Why it's a placeholder" (`placeholder.reason`) and a "Not in library" overlay that shows it.
- List collections can add missing titles to Radarr and Sonarr, with an optional search, a chosen quality profile and root folder, and a cap per run.
- `GET /api/v1/collections/arr/{radarr|sonarr}` lists quality profiles and root folders.
