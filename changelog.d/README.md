# Changelog fragments

Each pull request that adds, changes, fixes or removes something adds **one new file** here
instead of editing `CHANGELOG.md`, so pull requests never conflict over the changelog.

- Name it after the change, e.g. `settings-pages.md` or `pr-14.md`. Any name ending in `.md`
  except this README.
- Use only these headings, each followed by `- ` bullet lines (wrapped lines indented two spaces):

```markdown
### Added
- Something new. (#14)

### Changed
- Something that works differently now. (#14)
```

The headings are `Added`, `Changed`, `Fixed` and `Removed`; leave out the ones you don't need.

`python scripts/changelog.py` shows what the next release's notes will look like.
`python scripts/changelog.py release 1.1.0` folds every fragment (and anything still under
**Unreleased** in `CHANGELOG.md`) into a `## 1.1.0` section and deletes the fragments.
