### Changed
- The designer opens straight away on large libraries and fills in your own posters when they
  arrive, instead of waiting for Silo and every service to answer first.
- The library is fetched from Silo and each service at the same time, sent compressed (about
  30 times smaller for 10,000 titles), and kept in the background: once it's older than
  10 minutes the page shows what it has while a fresh copy loads behind it.
- Saving an overlay no longer re-reads all of Silo; only changing the Silo or service settings does.

### Fixed
- The designer showed a blank poster on first load until another poster was picked.
