### Added
- **Sync Movie Overlays** and **Sync Shows Overlays** on the Library page apply overlays to one kind
  of title only, without touching the other, placeholders or collections.
- **Sync this overlay to Silo** in the designer runs just that overlay as a job: the titles it matches
  now and the ones whose poster still carries it.
- `POST /api/v1/runs` takes `kind` (`movie` or `series`) and `overlay` (an overlay id) for the same
  partial runs; `/runs/current` adds `scope`, plus `percent` and `eta_seconds` under `progress`.

### Changed
- The running chip at the top and the Activity page show percent done and roughly how long is left.

### Fixed
- Restoring every original poster now counts restored, skipped and failed posters as it goes, and its
  progress starts from zero instead of showing the last run's.
