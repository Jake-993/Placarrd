"""Coming-soon placeholders: what gets made, what gets removed, and what's never touched."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import placeholders as ph, sources, store  # noqa: E402
from app.designs import default_overlays  # noqa: E402
from app.templating import choose  # noqa: E402

NOW = datetime.now(timezone.utc)
D = lambda d: (NOW + timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path / "data")
    movies, tv = tmp_path / "ph" / "movies", tmp_path / "ph" / "tv"
    movies.mkdir(parents=True)
    tv.mkdir(parents=True)
    arr = {
        "movie": [
            {"title": "Soon: Part 2", "year": 2027, "tmdbId": 11, "imdbId": "tt11", "monitored": True, "hasFile": False,
             "inCinemas": D(-30), "digitalRelease": D(12)},
            {"title": "In Cinemas", "year": 2027, "tmdbId": 12, "monitored": True, "hasFile": False, "inCinemas": D(3)},
            {"title": "Far Away", "year": 2028, "tmdbId": 13, "monitored": True, "hasFile": False, "digitalRelease": D(300)},
            {"title": "Unmonitored", "year": 2027, "tmdbId": 14, "monitored": False, "hasFile": False, "digitalRelease": D(5)},
            {"title": "Already here", "year": 2026, "tmdbId": 15, "monitored": True, "hasFile": True, "digitalRelease": D(5)},
            {"title": "Out, not grabbed", "year": 2025, "tmdbId": 16, "monitored": True, "hasFile": False, "digitalRelease": D(-40)},
            {"title": "No dates", "year": 2029, "tmdbId": 17, "monitored": True, "hasFile": False},
            {"title": "Disc only", "year": 2027, "tmdbId": 18, "monitored": True, "hasFile": False, "physicalRelease": D(5)},
        ],
        "series": [
            {"title": "New Show", "year": 2027, "tvdbId": 21, "tmdbId": 210, "monitored": True, "firstAired": D(20),
             "statistics": {"episodeFileCount": 0}},
            {"title": "Old Show", "year": 2019, "tvdbId": 22, "monitored": True, "firstAired": D(-2000),
             "statistics": {"episodeFileCount": 30}},
            {"title": "Upcoming/no date", "year": 2027, "tvdbId": 23, "monitored": True, "status": "upcoming",
             "statistics": {"episodeFileCount": 0}},
        ],
    }
    fail = set()

    def fake_get(s, url, **params):
        if "radarr" in url:
            if "radarr" in fail:
                raise RuntimeError("radarr: HTTP 500")
            return arr["movie"]
        return arr["series"]
    monkeypatch.setattr(ph, "_get", fake_get)
    cfg = store.load_config()
    cfg["timezone"] = "UTC"
    cfg["sources"]["radarr"].update(enabled=True, url="http://radarr", api_key="k")
    cfg["sources"]["sonarr"].update(enabled=True, url="http://sonarr", api_key="k")
    cfg["sources"]["placeholders"].update(enabled=True, movies_dir=str(movies), tv_dir=str(tv))
    store.save_config(cfg)
    return store.load_config(), movies, tv, arr, fail


def test_defaults_and_meta():
    d = sources.default_source_settings()["placeholders"]
    assert d["enabled"] is False and d["movies_dir"] == "/placeholders/movies" and d["tv_dir"] == "/placeholders/tv"
    assert d["days_ahead"] == 90 and d["trailers"] is False


def test_makes_the_right_placeholders(env):
    cfg, movies, tv, _, _ = env
    c = ph.sync(cfg)
    assert c["created"] == 2
    st = ph.load_state()
    assert set(st) == {"movie:11", "series:21"}   # digital dates only: not the cinema or disc-only ones
    f = movies / "Soon Part 2 (2027) {tmdb-11}"
    assert (f / "Soon Part 2 (2027) {tmdb-11} {edition-Coming Soon}.mp4").stat().st_size == ph.CLIP.stat().st_size
    assert (f / ph.MARKER).is_file()
    assert (tv / "New Show (2027) {tvdb-21}" / "Specials" / "New Show S00E01 - Coming Soon.mp4").is_file()
    assert st["movie:11"]["release_type"] == "digital"


def test_include_cinema(env):
    cfg, *_ = env
    cfg["sources"]["placeholders"]["include_cinema"] = True
    ph.sync(cfg)
    st = ph.load_state()
    assert st["movie:12"]["release_type"] == "cinema" and st["movie:11"]["release_type"] == "digital"
    assert "movie:18" not in st


def test_include_released(env):
    cfg, *_ = env
    cfg["sources"]["placeholders"]["include_released"] = True
    ph.sync(cfg)
    assert "movie:16" in ph.load_state() and "movie:17" not in ph.load_state()


def test_removed_when_the_real_file_arrives(env):
    cfg, movies, _, arr, _ = env
    ph.sync(cfg)
    arr["movie"][0]["hasFile"] = True
    c = ph.sync(cfg)
    assert c["removed"] == 1 and "movie:11" not in ph.load_state()
    assert not (movies / "Soon Part 2 (2027) {tmdb-11}").exists()
    assert not list(movies.iterdir())


def test_kept_when_radarr_is_down(env):
    cfg, movies, _, arr, fail = env
    ph.sync(cfg)
    fail.add("radarr")
    arr["series"][0]["statistics"]["episodeFileCount"] = 1
    ph.sync(cfg)
    st = ph.load_state()
    assert "movie:11" in st   # unknown: left alone
    assert "series:21" not in st                     # Sonarr answered: show has a file now


def test_switching_off_removes_them(env):
    cfg, movies, tv, _, _ = env
    ph.sync(cfg)
    cfg["sources"]["placeholders"]["enabled"] = False
    ph.sync(cfg)
    assert ph.load_state() == {}
    assert list(movies.iterdir()) == [] and list(tv.iterdir()) == []


def test_never_deletes_folders_it_didnt_make(env, tmp_path):
    cfg, movies, _, arr, _ = env
    ph.sync(cfg)
    folder = movies / "Soon Part 2 (2027) {tmdb-11}"
    (folder / ph.MARKER).unlink()           # someone else's folder now
    st = ph.load_state()
    st["movie:99"] = {"kind": "movie", "title": "Escape", "path": str(tmp_path / "data")}  # outside the roots
    ph.save_state(st)
    arr["movie"][0]["hasFile"] = True
    ph.sync(cfg)
    assert folder.exists() and (tmp_path / "data").exists()


def test_missing_root_is_reported_not_created(env, tmp_path):
    cfg, *_ = env
    cfg["sources"]["placeholders"]["movies_dir"] = str(tmp_path / "nope")
    said = []
    ph.sync(cfg, say=said.append)
    assert not (tmp_path / "nope").exists()
    assert any("doesn't exist" in s for s in said)


def test_dry_run_touches_nothing(env):
    cfg, movies, _, _, _ = env
    said = []
    c = ph.sync(cfg, dry=True, say=said.append)
    assert c["created"] == 2 and list(movies.iterdir()) == [] and ph.load_state() == {}


def test_fields_and_starter_overlay(env):
    cfg, *_ = env
    ph.sync(cfg)
    idx = ph.fetch(cfg["sources"]["placeholders"], sources.Clock("UTC"))
    f = idx.get({"tmdb_id": "11"}, "movie")
    assert f["placeholder.active"] is True and f["placeholder.release_in"] == 12
    assert f["placeholder.release_label"] == "On digital"
    assert idx.get({"tvdb_id": "21"}, "series")["placeholder.release_label"] == "Premieres"
    assert idx.get({"tmdb_id": "210"}, "series")["placeholder.active"] is True
    assert not idx.get({"tmdb_id": "11"}, "series")  # kinds don't mix
    # the starter overlay wins the bottom band over the digital countdown
    fields = {**f, "radarr.digital_in": 12, "silo.title": "Soon"}
    names = [o["name"] for o in choose(default_overlays(), fields, "movie")]
    assert "Coming soon" in names and "Digital release countdown" not in names
    assert "On its way" in [o["name"] for o in choose(default_overlays(), {"placeholder.active": True}, "movie")]


def test_existing_installs_get_the_overlay_once(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    cfg = store.load_config()
    cfg["overlays"] = [o for o in cfg["overlays"] if o["name"] not in ("Coming soon", "On its way")]
    store.save_config(cfg)
    assert not any(o["name"] == "Coming soon" for o in store.load_config()["overlays"])
    cfg = store.load_config()
    cfg["sources"]["placeholders"]["enabled"] = True
    store.save_config(cfg)
    cfg = store.load_config()
    # after Not in library (list collections' placeholders), which must win the bottom band
    assert [o["name"] for o in cfg["overlays"][:3]] == ["Not in library", "Coming soon", "On its way"] and cfg["coming_soon_added"]
    cfg["overlays"] = cfg["overlays"][:1] + cfg["overlays"][3:]   # they deleted them: don't bring them back
    store.save_config(cfg)
    assert not any(o["name"] == "Coming soon" for o in store.load_config()["overlays"])


def test_trailer_failure_keeps_the_stock_clip(env, monkeypatch):
    cfg, movies, _, arr, _ = env
    cfg["sources"]["placeholders"]["trailers"] = True
    arr["movie"][0]["youTubeTrailerId"] = "abc"
    monkeypatch.setattr(ph, "fetch_trailer", lambda vid, dest, q: ("Sign in to confirm you're not a bot", None))
    said = []
    ph.sync(cfg, say=said.append)
    vid = movies / "Soon Part 2 (2027) {tmdb-11}" / "Soon Part 2 (2027) {tmdb-11} {edition-Coming Soon}.mp4"
    assert vid.stat().st_size == ph.CLIP.stat().st_size
    assert any("no trailer for Soon: Part 2: Sign in" in s for s in said), said   # the reason shows in the run log


def test_trailer_used_when_downloaded(env, monkeypatch):
    cfg, movies, _, arr, _ = env
    cfg["sources"]["placeholders"]["trailers"] = True
    arr["movie"][0]["youTubeTrailerId"] = "abc"
    got = []

    def fake(vid, dest, q):
        got.append((vid, q))
        dest.write_bytes(b"x" * 60000)
        return None, 720
    monkeypatch.setattr(ph, "fetch_trailer", fake)
    c = ph.sync(cfg)
    assert got == [("abc", "720p")] and c["trailers"] == 1   # 720p unless set otherwise
    ph.sync(cfg)
    assert got == [("abc", "720p")]  # not fetched again
    assert ph.load_state()["movie:11"]["trailer_state"]["height"] == 720


def test_changing_trailer_quality_swaps_existing_trailers(env, monkeypatch):
    cfg, movies, _, arr, _ = env
    c = cfg["sources"]["placeholders"]
    c["trailers"] = True
    arr["movie"][0]["youTubeTrailerId"] = "abc"
    vid = movies / "Soon Part 2 (2027) {tmdb-11}" / "Soon Part 2 (2027) {tmdb-11} {edition-Coming Soon}.mp4"
    got, result = [], [None]

    def fake(v, dest, q):
        got.append(q)
        if result[0]:
            return result[0], None
        dest.write_bytes(q.encode() * 30000)
        return None, int(q[:-1])
    monkeypatch.setattr(ph, "fetch_trailer", fake)
    ph.sync(cfg)
    c["trailer_quality"] = "1080p"
    ph.sync(cfg)
    assert got == ["720p", "1080p"] and vid.read_bytes().startswith(b"1080p")
    # a failed swap keeps the trailer that's there and waits a day before trying again
    c["trailer_quality"] = "480p"
    result[0] = "blocked"
    said = []
    ph.sync(cfg, say=said.append)
    ph.sync(cfg)
    assert got == ["720p", "1080p", "480p"] and vid.read_bytes().startswith(b"1080p")
    assert any("kept the 1080p trailer for Soon: Part 2: blocked" in s for s in said), said
    tr = ph.load_state()["movie:11"]["trailer_state"]
    assert tr["state"] == "done" and tr["quality"] == "1080p" and tr["want"] == "480p"


def test_trailers_from_before_the_setting_count_as_360p(env, monkeypatch):
    cfg, _, _, arr, _ = env
    cfg["sources"]["placeholders"].update(trailers=True, trailer_quality="360p")
    arr["movie"][0]["youTubeTrailerId"] = "abc"
    ph.sync(cfg)   # no trailer fetched yet: make the folder, then pretend an old run got the trailer
    st = ph.load_state()
    st["movie:11"]["trailer_state"] = {"state": "done", "tried": 0}
    ph.save_state(st)
    tries = []
    monkeypatch.setattr(ph, "fetch_trailer", lambda v, d, q: tries.append(q) or ("x", None))
    ph.sync(cfg)
    assert tries == []


def test_trailer_quality_setting():
    assert ph.trailer_quality({}) == "720p"
    assert ph.trailer_quality({"trailer_quality": "1080P"}) == "1080p"
    assert ph.trailer_quality({"trailer_quality": "8k"}) == "720p"
    assert sources.default_source_settings()["placeholders"]["trailer_quality"] == "720p"


def test_trailer_formats():
    # 360p is YouTube's one-file MP4; bigger sizes join separate video and audio, so they need ffmpeg
    assert ph.trailer_format("360p", "/ff")["format"].startswith("18/")
    f = ph.trailer_format("1080p", "/ff")
    assert f["format"] == "bv*+ba/b" and f["format_sort"][0] == "res:1080" and f["merge_output_format"] == "mp4"
    assert ph.trailer_format("best", "/ff")["format_sort"][0] == "res"
    no_ff = ph.trailer_format("1080p", None)
    assert "+" not in no_ff["format"] and "merge_output_format" not in no_ff


def test_trailer_format_picks_the_nearest_size():
    yt_dlp = pytest.importorskip("yt_dlp")

    def F(i, hgt, v, a, ext):
        return {"format_id": i, "height": hgt, "width": hgt and hgt * 16 // 9, "vcodec": v, "acodec": a, "ext": ext,
                "url": "https://x", "protocol": "https"}
    audio = [F("140", None, "none", "mp4a.40.2", "m4a"), F("251", None, "none", "opus", "webm")]
    video = [F("18", 360, "avc1", "mp4a.40.2", "mp4"), F("135", 480, "avc1", "none", "mp4"), F("244", 480, "vp9", "none", "webm"),
             F("136", 720, "avc1", "none", "mp4"), F("247", 720, "vp9", "none", "webm"), F("137", 1080, "avc1", "none", "mp4"),
             F("313", 2160, "vp9", "none", "webm")]

    def pick(q, formats):
        o = ph.trailer_format(q, "/ff")
        o.pop("ffmpeg_location", None)
        y = yt_dlp.YoutubeDL({"quiet": True, **o})
        info = {"formats": [dict(f) for f in formats]}
        y.sort_formats(info)
        sel = y.build_format_selector(o["format"])
        return [r["format_id"] for r in sel({"formats": info["formats"], "has_merged_format": False, "incomplete_formats": False})]
    assert pick("360p", audio + video) == ["18"]
    assert pick("480p", audio + video) == ["135+140"]     # H.264 and AAC at the same size
    assert pick("720p", audio + video) == ["136+140"]
    assert pick("1080p", audio + video) == ["137+140"]
    assert pick("best", audio + video) == ["313+140"]
    big = audio + [f for f in video if (f["height"] or 0) >= 720]
    assert pick("480p", big) == ["136+140"]              # nothing that small: the next size up


def test_failed_trailers_retry_after_a_ytdlp_update(env, monkeypatch):
    cfg, _, _, arr, _ = env
    cfg["sources"]["placeholders"]["trailers"] = True
    arr["movie"][0]["youTubeTrailerId"] = "abc"
    tries = []
    monkeypatch.setattr(ph, "fetch_trailer", lambda vid, dest, q: tries.append(vid) or ("blocked", None))
    monkeypatch.setattr(ph, "ytdlp_version", lambda: "2026.01.01")
    ph.sync(cfg)
    ph.sync(cfg)
    assert tries == ["abc"]            # not again the same day with the same yt-dlp
    monkeypatch.setattr(ph, "ytdlp_version", lambda: "2026.12.12")
    ph.sync(cfg)
    assert tries == ["abc", "abc"]     # a new yt-dlp gets a fresh try


def test_movie_trailer_falls_back_to_tmdb(env, monkeypatch):
    cfg, *_ = env
    cfg["sources"]["tmdb"].update(enabled=True, api_key="k")
    asked = []

    def fake_get(s, url, **params):
        asked.append(url)
        return {"results": [{"site": "YouTube", "key": "teaser", "type": "Teaser"},
                            {"site": "YouTube", "key": "trl", "type": "Trailer", "official": True}]}
    monkeypatch.setattr(ph, "_get", fake_get)
    item = {"kind": "movie", "trailer": {"youtube": None, "tmdb": 11, "tmdb_kind": "movie"}}
    assert ph._youtube_id(item, cfg) == "trl" and asked[0].endswith("/3/movie/11/videos")


def test_test_button(env, tmp_path):
    cfg, *_ = env
    r = ph.test(cfg)
    assert r["ok"] and "1 movie and 1 show" in r["detail"], r
    cfg["sources"]["placeholders"]["tv_dir"] = str(tmp_path / "missing")
    assert "doesn't exist" in ph.test(cfg)["detail"]
    cfg["sources"]["radarr"]["enabled"] = cfg["sources"]["sonarr"]["enabled"] = False
    assert "Radarr or Sonarr" in ph.test(cfg)["detail"]


def test_names_are_safe():
    assert ph.clean_name('A/B: "C"? {x}') == "AB C x"
    assert ph.clean_name("..") == "Untitled"


def test_old_stock_clips_are_updated_but_trailers_kept(env, monkeypatch):
    cfg, movies, tv, _, _ = env
    ph.sync(cfg)
    vid = movies / "Soon Part 2 (2027) {tmdb-11}" / "Soon Part 2 (2027) {tmdb-11} {edition-Coming Soon}.mp4"
    vid.write_bytes(b"old ten second clip")
    ph.sync(cfg)
    assert vid.read_bytes() == ph.CLIP.read_bytes()
    st = ph.load_state()
    st["movie:11"]["trailer_state"] = {"state": "done", "tried": 0}
    ph.save_state(st)
    vid.write_bytes(b"a real trailer")
    ph.sync(cfg)
    assert vid.read_bytes() == b"a real trailer"


class PlaySilo:
    def __init__(self):
        self.plays_by = {"m1": [{"user_id": "1", "profile_id": "p1", "ended_at": "2026-12-18T10:00:00Z"},
                                {"user_id": "2", "profile_id": "q1", "ended_at": "2026-12-18T11:00:00Z"}],
                         "s1": [{"user_id": "1", "profile_id": "p2", "ended_at": "2026-12-18T09:00:00Z"}]}
        self.calls, self.ended, self.asked = [], [], []

    def own_profiles(self):
        return {"p1", "p2"}

    def plays(self, cid, series=False, ended_after=None):
        self.asked.append((cid, series, ended_after))
        return [p for p in self.plays_by.get(cid, []) if not ended_after or p["ended_at"] > ended_after]

    def unwatch(self, cid, profile, token=None):
        self.calls.append((cid, profile, token))

    def impersonate(self, user):
        return f"tok-{user}"

    def end_impersonation(self, token):
        self.ended.append(token)


def test_clear_plays(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    silo = PlaySilo()
    rows = [{"content_id": "m1", "kind": "movie", "title": "M", "fields": {"placeholder.active": True}},
            {"content_id": "s1", "kind": "series", "title": "S", "fields": {"placeholder.active": True}},
            {"content_id": "x", "kind": "movie", "title": "Real", "fields": {}}]
    assert ph.clear_plays(silo, rows) == 3
    assert ("m1", "p1", None) in silo.calls and ("m1", "q1", "tok-2") in silo.calls and ("s1", "p2", None) in silo.calls
    assert silo.ended == ["tok-2"]
    assert ("s1", True, None) in silo.asked and not any(a[0] == "x" for a in silo.asked)
    # next run only looks at newer plays
    silo.calls.clear()
    assert ph.clear_plays(silo, rows) == 0
    assert ("m1", False, "2026-12-18T11:00:00Z") in silo.asked


def test_clear_plays_retries_after_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    silo = PlaySilo()

    def boom(user):
        raise RuntimeError("HTTP 403")
    silo.impersonate = boom
    rows = [{"content_id": "m1", "kind": "movie", "title": "M", "fields": {"placeholder.active": True}}]
    said = []
    ph.clear_plays(silo, rows, said.append)
    assert any("couldn't clear" in s for s in said)
    silo.impersonate = lambda u: "tok"
    silo.asked.clear()
    ph.clear_plays(silo, rows)
    assert silo.asked == [("m1", False, None)]  # watermark didn't move past the failed play


def test_fetch_trailer_keeps_the_joined_file_and_tidies_up(tmp_path, monkeypatch):
    pytest.importorskip("yt_dlp")
    import yt_dlp
    dest = tmp_path / "Soon {edition-Coming Soon}.mp4"
    dest.write_bytes(b"stock")
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen.update(opts)
            self.base = opts["outtmpl"].replace(".%(ext)s", "")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            Path(self.base + ".f137.mp4.part").write_bytes(b"p")
            Path(self.base + ".mp4").write_bytes(b"t" * 60000)
            return {"height": 1080}
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(ph, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    assert ph.fetch_trailer("abc", dest, "1080p") == (None, 1080)
    assert dest.read_bytes() == b"t" * 60000 and sorted(p.name for p in tmp_path.iterdir()) == [dest.name]
    assert seen["format_sort"][0] == "res:1080" and seen["ffmpeg_location"] == "/usr/bin/ffmpeg"
