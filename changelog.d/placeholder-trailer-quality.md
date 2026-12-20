### Added
- Choose the quality of placeholder trailers in Settings → Coming soon: 360p, 480p, 720p, 1080p or the best
  available. The nearest size YouTube has is used when a trailer doesn't come in the chosen one, and trailers
  already downloaded are swapped for the new size a few each run. Also in the API at
  `GET`/`PATCH /api/v1/placeholders/trailers`, which lists where each placeholder's trailer stands.

### Changed
- Placeholder trailers now default to 720p instead of 360p. The image includes ffmpeg to join YouTube's
  separate video and audio for sizes above 360p.
