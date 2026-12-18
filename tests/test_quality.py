"""Quality from Silo's file versions: movies take their best file, shows what most episodes have."""
from app import quality
from app.designs import default_overlays
from app.templating import choose


def V(res, dr="sdr", atmos=False, audio="aac", ch=2, video="h264"):
    return {"file_id": "1", "library_id": "1", "file_size": 1, "resolution": res, "dynamic_range": dr,
            "atmos": atmos, "codec_audio": audio, "audio_channels": ch, "codec_video": video}


def test_movie_takes_its_best_version():
    f = quality.title_fields([V("1080p"), V("2160p", "dolby_vision", True, "truehd", 8, "hevc"), V("2160p", "hdr10")])
    assert f["silo.resolution"] == 2160 and f["silo.quality"] == "4K"
    assert f["silo.hdr"] == "Dolby Vision" and f["silo.dolby_vision"] is True and f["silo.atmos"] is True
    assert f["silo.audio"] == "TrueHD" and f["silo.channels"] == "7.1" and f["silo.video_codec"] == "HEVC"
    assert f["silo.format"] == "4K DV Atmos" and f["silo.versions"] == 3


def test_sdr_and_odd_crops():
    f = quality.title_fields([V("1920x800")])
    assert f["silo.resolution"] == 1080 and "silo.hdr" not in f and f["silo.format"] == "1080p"
    assert quality.title_fields([V("480p")])["silo.quality"] == "SD"
    assert quality.title_fields([]) == {}
    assert quality.title_fields([{"file_id": "1", "atmos": False}]).get("silo.resolution") is None


def test_show_takes_what_most_episodes_have():
    eps = [{"series_id": "s1", "versions": [V("2160p", "hdr10", atmos=True)]},
           {"series_id": "s1", "versions": [V("2160p", "hdr10")]},
           {"series_id": "s1", "versions": [V("1080p")]},
           {"series_id": "s2", "versions": [V("720p")]},
           {"series_id": "s2", "versions": [V("1080p")]},  # a tie goes to the better one
           {"type": "episode"}]  # no series: skipped
    got = quality.by_series(eps)
    assert got["s1"]["silo.quality"] == "4K" and got["s1"]["silo.hdr"] == "HDR10" and got["s1"]["silo.atmos"] is False
    assert got["s2"]["silo.resolution"] == 1080 and got["s2"]["silo.dolby_vision"] is False


def test_episodes_are_read_only_when_a_show_overlay_needs_them():
    cfg = {"overlays": default_overlays(), "collections": {}}
    assert not quality.needs_episodes(cfg)  # the quality starters are off
    for o in cfg["overlays"]:
        if o["name"] == "Quality":
            o["enabled"] = True
    assert quality.needs_episodes(cfg)
    for o in cfg["overlays"]:
        if o["name"] == "Quality":
            o["applies"] = "movie"
    assert not quality.needs_episodes(cfg)


def test_starters_show_quality_and_ratings():
    ovs = [dict(o, enabled=True) for o in default_overlays()]
    f = quality.title_fields([V("2160p", "dolby_vision", True)]) | {"silo.rating_imdb": 8.1, "silo.rating_rt_critic": 94}
    names = [o["name"] for o in choose(ovs, f, "movie")]
    assert "Quality" in names and "4K tag" not in names  # same badge slot, quality comes first
    assert "IMDb rating" in names and "Rotten Tomatoes" not in names  # one rating at a time
    assert "Quality" not in [o["name"] for o in choose(ovs, quality.title_fields([V("1080p")]), "movie")]
