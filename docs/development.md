# Development

Pull requests describe their change in a new file in [`changelog.d/`](../changelog.d/README.md) rather than editing `CHANGELOG.md`; releases fold those in ([RELEASING.md](../RELEASING.md)).

```bash
pip install -r requirements.txt
python tests/mock_servers.py 9100 &          # fake Silo, Sonarr, Radarr, Maintainerr, Tautulli, Tracearr and TMDB
PLACARRD_DATA=./data uvicorn app.main:app --reload --port 7272
```

In Settings, point Silo at `http://127.0.0.1:9100` and each source at `http://127.0.0.1:9100/<source>` (for example `/sonarr`, `/tmdb`), with any key.

Tests:

```bash
pip install pytest httpx
pytest tests/                 # 160+ tests: templating, rules, every source parser, runs with injected failures, API, rendering edge cases
python tests/parity.py        # the editor's JS and the server's Python agree on ~950 template and rule cases
python tests/browser_check.py # drives every editor control in Chrome (needs the app + mock servers running, and Playwright)
python tests/wizard_check.py scratch  # walks the setup wizard and designs a first overlay (start with an empty data folder)
python tests/routes_check.py  # every page's address: clicking, refresh, Back and pasted links (needs a set-up app + mock servers)
MOCK_SCALE=3000 python tests/mock_servers.py 9100   # load test: 6,000+ titles
```

No build step: the UI is plain HTML, CSS and JS in `app/static`. Server rendering (`app/render.py`) uses cairo for shapes and Pillow for text with the same bundled fonts as the editor, so the two match.
