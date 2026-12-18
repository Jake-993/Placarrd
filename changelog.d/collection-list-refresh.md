### Changed
- Lists can be read again every 1, 3, 6, 12 or 24 hours, weekly, or every number of hours you enter (`list.hours`; the old `schedule` names still load).

### Fixed
- Lists that Silo imports itself are given a cron schedule Silo accepts, and changing how often they sync updates Silo in place instead of importing the list again.
