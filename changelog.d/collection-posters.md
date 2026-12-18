### Added
- Collection posters: each collection Placarrd keeps on Silo gets a generated Placarrd poster with its name (in a colour picked from the name), or an image you upload, or Silo's own. Set it under **Poster** in the collection editor, or with `poster` (`auto`, `custom`, `silo`) and `PUT /collections/{id}/poster` in the API. Posters are only sent to Silo when they change.

### Fixed
- Titles weren't added to Silo collections: Silo needs a position for each one. Collections synced before this fix fill in on the next sync.
- An empty collection now says why in the activity log.
- The header showed a stray "null" next to the service status.
