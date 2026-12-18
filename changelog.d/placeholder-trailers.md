### Fixed
- Placeholder trailers download again: the image now includes the JavaScript runtime (Deno) and yt-dlp's
  challenge scripts that YouTube requires. Movies without a trailer in Radarr fall back to TMDB's.

### Changed
- The run log says why a trailer couldn't be downloaded, and failed trailers are retried the next day or as
  soon as yt-dlp is updated, instead of after a week.
