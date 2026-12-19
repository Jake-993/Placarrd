### Fixed
- Posters are now backed up and overlaid at full size. Silo's catalog list only links a 300 px card copy,
  and that copy was being saved as the clean original, so overlaid and restored posters came out as
  thumbnails. The full-size poster is read from Silo's catalog as the account's main profile.
- A thumbnail-sized backup left by an earlier version is swapped for the full-size poster once Silo has a
  clean one (pick the poster again in Silo). Until then the title is skipped rather than overlaid again,
  and a restore never puts a thumbnail over a poster picked in Silo since.
- Posters too small to overlay (under 500 px wide) are skipped with a note in the log.
