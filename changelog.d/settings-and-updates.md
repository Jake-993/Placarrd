### Added
- Versioning: Settings → Updates shows the running version and the commit it was built from, with
  a **Check for updates** button (newer releases, or for `:latest` images the pull requests merged
  since the build) and how to update. Optional automatic check with an **Update available** badge.
  `GET /api/v1/version` and `GET /api/v1/updates` in the API. A `v*` tag now publishes a GitHub
  release with notes from the changelog. (#14)
- Changelog fragments: each pull request adds a file to `changelog.d/` instead of editing
  `CHANGELOG.md`, and a release folds them in (`scripts/changelog.py`). (#14)

### Changed
- Settings is laid out as a sidebar of pages in groups (General, Connections, Automation, System),
  one page at a time, each with its own address (`/settings/<page>`) and a status dot per service.
  The API key has its own page under System. (#14)
