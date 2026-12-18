### Added
- Collections: a setup wizard for new collections. "+ New collection" asks one question per step, starting with what kind of collection (your library by rules, Trakt, Simkl, Seerr, IMDb, Letterboxd, a TMDB chart or a list link). Each step explains what it does and the next questions depend on the answers. Finishing saves it and opens the edit screen.
- Collections: previews show the real poster (from TMDB, or Radarr/Sonarr's lookup) for titles that aren't on Silo yet, with the placeholder label as a badge. New API endpoint `GET /collections/art`.

### Changed
- Collections: titles you don't have are one choice of three: leave them out, show them as placeholders, or add them to Radarr and Sonarr (with an option to show a placeholder until each arrives). The label setting now shows an example of what it does.
- Collections: "Keep" is now "Limit titles".
