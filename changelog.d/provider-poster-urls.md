### Fixed
- When Silo can't apply a provider poster, Placarrd now downloads the poster at full size straight from
  the provider (TMDB's original, from the `tmdb://` reference in Silo's list) instead of Silo's small
  preview, so titles with a thumbnail backup actually recover.
- Silo's apply step is tried once per run, with the other workers waiting for that answer, so a failure is
  reported once instead of once per worker.
- When no poster can be found, the log says why (no downloadable link, download failed, or too small).
