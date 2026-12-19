### Changed
- A play of a coming-soon placeholder has its watched mark and resume point cleared as soon as it ends,
  not on the next run. Placarrd hears about the stop from Silo's realtime events (with a read-only
  monitoring key it makes for itself), or reads Silo's playback history every 15 seconds where that
  isn't available. New setting to turn it off, and `GET /api/v1/placeholders/live` shows which is in use.
