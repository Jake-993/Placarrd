# Releasing

Placarrd's version lives in [`app/version.py`](app/version.py) (`VERSION`). Every push to `main`
builds `ghcr.io/jake-993/placarrd:latest`, stamped with its commit, so Settings → Updates on a
`:latest` install lists the pull requests merged since that build.

To cut a release:

1. In a pull request, set `VERSION` in `app/version.py` (for example `1.1.0`), and in
   `CHANGELOG.md` rename **Unreleased** to that version and start a new empty **Unreleased** above it.
2. Merge it.
3. Tag the merge commit `v1.1.0` and push the tag (or create the release on GitHub with that tag).

The tag builds the `:1.1.0` image, and the **Release** workflow checks that the tag
matches `VERSION` and publishes a GitHub release with that version's changelog section as its
notes. Installs on a version tag see it in Settings → Updates.
