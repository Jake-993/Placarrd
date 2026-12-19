### Added
- **Cancel** on the Activity page (and `POST /api/v1/runs/cancel`) stops a running overlay run or
  restore. Titles already being worked on finish, what's done is kept, and the rest wait for the next run.

### Fixed
- When Silo can't apply a provider poster itself (it answers "Failed to apply image" for some titles),
  Placarrd downloads that poster and uploads it instead. After the first such failure in a run it goes
  straight to downloading, so the same error isn't repeated for every title and poster choice.
- Errors from Silo show its readable title and detail instead of a cut-off chunk of raw JSON.
