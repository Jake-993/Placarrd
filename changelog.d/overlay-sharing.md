### Added
- Share codes: **Share → Share overlays** copies any set of overlays (one, a few or all) as one line of text starting
  with `placarrd1:`, ready to paste into a chat or forum post, or downloads it as a file. Sets have a name, and
  "Shows with" pairs inside the set go with it.
- **Share → Import overlays** takes a share code, a link to a shared file or gist, or a file you choose or drop. It
  previews each overlay on a poster, says which ones need a service you haven't set up, and lets you untick any
  before importing.
- API: `GET /overlays/export?format=code&name=`, `POST /overlays/import/preview`, and `POST /overlays/import` now also
  takes `{"code": ...}` or `{"url": ...}` with an optional `pick` list.

### Changed
- Importing an image that's identical to one you already have reuses it instead of saving a copy.
