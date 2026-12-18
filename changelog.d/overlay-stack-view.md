### Added
- Overlays: **Shows with** in an overlay's rules is a list of other overlays to tick. Ticked overlays still show with it when they share a slot: a link works both ways, and any match linked to the overlay that won the slot shows with it, and the designer draws them on the poster with it so positions can be lined up. Kept in a new `show_with` field, also in the API.
- API: `GET /api/v1/overlays/{id}/preview` takes `with` (`auto`, or overlay ids separated by commas) to draw other overlays alongside it.

### Removed
- The designer's **Show stacked** checkbox. The preview now draws the overlays ticked under **Shows with**.
