### Added
- List collections can hold **what's on Silo** or **the whole list**. With the whole list, titles you don't have yet are in the collection as placeholders, and the title limit counts them too.
- If Silo already has a collection with the same name that Placarrd didn't make, the collection editor offers to use it or to rename yours. The choice is saved (`adopt` in the API), so scheduled syncs never wait on it. `GET /collections/on-silo` lists Silo's collections and says which ones Placarrd keeps.

### Changed
- The list preview shows exactly what the collection will hold after the limit, language and sort. Titles cut by the limit are under "Not making this collection".

### Fixed
- Placarrd recognises its own collections on Silo again. Silo ignores the management tags it was relying on, so every sync tried to create the collection again and Silo refused the duplicate name. Collections now carry a `placarrd-<id>` slug, and ones made by an earlier version are picked up by the Silo id saved when they were created.
