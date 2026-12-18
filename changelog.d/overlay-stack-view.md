### Added
- Designer: **With other overlays** above the poster opens a list of the other overlays to draw with the one being edited, so positions can be lined up for posters that get several. It starts with the ones the previewed title gets; tick any from other slots, or pick None. The choice is remembered per overlay in the browser.
- API: `GET /api/v1/overlays/{id}/preview` takes `with` (`auto`, or overlay ids separated by commas) to draw other overlays alongside it.
- Overlays: **Shows with** in an overlay's rules lists overlays that may still show with it when they share a slot. Pairs work both ways and are kept in a new `show_with` field (also in the API).

### Removed
- The designer's **Show stacked** checkbox, replaced by **With other overlays**.
