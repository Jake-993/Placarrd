"""Placeholder plays cleared as soon as they end (app/live.py)."""
import asyncio
import json
import threading

import pytest

from app import live, placeholders as ph, store
from app.clients import ApiError


class FakeSilo:
    def __init__(self, history=None):
        self.history = history or []
        self.calls, self.ended, self.keys, self.asked = [], [], [], []
        self.refuse_keys = None

    def own_profiles(self):
        return {"p1"}

    def unwatch(self, cid, profile, token=None):
        self.calls.append((cid, profile, token))

    def impersonate(self, user):
        return f"tok-{user}"

    def end_impersonation(self, token):
        self.ended.append(token)

    def plays_since(self, ended_after, limit=200):
        self.asked.append(ended_after)
        return [e for e in self.history if e["ended_at"] > ended_after]

    def create_api_key(self, label, scopes):
        if self.refuse_keys:
            raise ApiError("no", status=self.refuse_keys)
        self.keys.append((label, scopes))
        return {"id": "7", "key": "sa_monitor"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.setattr(live, "AGAIN", 0.01)
    live._wake.clear()
    live.STATUS.update(mode="off", detail="", since=None, cleared=0, last=None)
    ph.save_state({"movie:11": {"kind": "movie", "title": "Soon", "ids": {"tmdb_id": "11", "imdb_id": "tt0011"}},
                   "series:22": {"kind": "series", "title": "Show", "ids": {"tvdb_id": "22"}}})
    return tmp_path


def entry(cid, user="1", profile="p1", ended="2026-12-19T04:00:00.000Z", length=2.0):
    return {"media_item_id": cid, "user_id": user, "profile_id": profile, "ended_at": ended,
            "duration_seconds": length, "media_title": cid}


def test_placeholder_ids_come_from_state_and_last_run(data):
    ph.remember_items([{"content_id": "local-abc", "kind": "movie"}])
    items = ph.silo_items()
    assert items["movie-tmdb-11"] == "movie" and items["movie-imdb-tt0011"] == "movie"
    assert items["series-tvdb-22"] == "series" and items["local-abc"] == "movie"


def test_targets():
    items = {"movie-tmdb-11": "movie", "series-tvdb-22": "series"}
    assert live.target(entry("movie-tmdb-11"), items) == "movie-tmdb-11"
    assert live.target(entry("episode-tvdb-22-0-1"), items) == "series-tvdb-22"
    assert live.target(entry("movie-tmdb-99"), items) is None
    assert live.target(entry("episode-tvdb-99-1-1"), items) is None
    # the real film, played before the placeholder was taken down, is left alone
    assert live.target(entry("movie-tmdb-11", length=7200), items) is None
    assert live.target({**entry("movie-tmdb-11"), "profile_id": ""}, items) is None


def test_handle_clears_now_and_again(data):
    silo = FakeSilo()
    n = live.handle(silo, [entry("movie-tmdb-11"), entry("episode-tvdb-22-0-1", user="2", profile="q1"),
                           entry("movie-tmdb-99")])
    assert n == 2
    assert ("movie-tmdb-11", "p1", None) in silo.calls and ("series-tvdb-22", "q1", "tok-2") in silo.calls
    assert not any(c[0] == "movie-tmdb-99" for c in silo.calls)
    assert silo.ended == ["tok-2"]
    import time
    time.sleep(0.2)
    assert len(silo.calls) == 4  # the second pass, after Silo has saved the last position
    assert live.STATUS["cleared"] == 4 and live.STATUS["last"]["content_id"]


def test_poll_starts_from_now_then_reads_newer(data):
    silo = FakeSilo([entry("movie-tmdb-11", ended="2000-01-01T00:00:00.000Z")])
    st = {"for": "x"}
    assert live.poll_once(silo, st) == 0 and st["polled"]  # old plays are the scheduled run's job
    assert silo.calls == []
    silo.history.append(entry("movie-tmdb-11", ended="2999-01-01T00:00:00.000Z"))
    assert live.poll_once(silo, st) == 1
    assert st["polled"] == "2999-01-01T00:00:00.000Z"
    assert live.poll_once(silo, st) == 0


def test_monitor_key_made_once_and_refusal_remembered(data):
    silo, st = FakeSilo(), {"for": "x"}
    assert live.monitor_key(silo, st) == "sa_monitor"
    assert live.monitor_key(silo, st) == "sa_monitor"
    assert silo.keys == [(live.KEY_LABEL, ["admin:monitor:read"])]
    assert json.loads((data / live.STATE).read_text())["key"] == "sa_monitor"
    silo2, st2 = FakeSilo(), {"for": "x"}
    silo2.refuse_keys = 403
    assert live.monitor_key(silo2, st2) is None and st2["refused"]
    silo2.refuse_keys = None
    assert live.monitor_key(silo2, st2) is None  # not asked again for a while
    assert silo2.keys == []


def test_state_belongs_to_one_silo_and_key(data):
    cfg = {"silo": {"url": "http://silo", "api_key": "a"}}
    live._save({**live._state(cfg), "key": "k"})
    assert live._state(cfg)["key"] == "k"
    assert "key" not in live._state({"silo": {"url": "http://silo", "api_key": "b"}})


def test_wanted():
    on = {"silo": {"url": "http://s", "api_key": "k"}, "sources": {"placeholders": {"enabled": True}}}
    assert live.wanted(on)
    assert not live.wanted({**on, "sources": {"placeholders": {"enabled": True, "instant_unwatch": False}}})
    assert not live.wanted({**on, "sources": {"placeholders": {"enabled": False}}})
    assert live.series_of("episode-imdb-tt123-1-2") == "series-imdb-tt123"
    assert live._ws_url("https://silo.example/") == "wss://silo.example/api/v2/events/ws"


def test_listen_over_a_real_socket(data, monkeypatch):
    """A stop announced on Silo's events socket clears the play straight away."""
    websockets = pytest.importorskip("websockets")
    from websockets.asyncio.server import serve

    got, ready, port = [], threading.Event(), {}

    async def handler(ws):
        got.append(ws.request.headers.get("Sec-WebSocket-Protocol"))
        await ws.send(json.dumps({"type": "hello", "available_channels": ["sessions"]}))
        sub = json.loads(await ws.recv())
        got.append(sub)
        await ws.send(json.dumps({"type": "subscribed", "channels": ["sessions"]}))
        await ws.send(json.dumps({"type": "event", "channel": "sessions", "event": "session.started", "data": {}}))
        await ws.send(json.dumps({"type": "event", "channel": "sessions", "event": "session.stopped",
                                  "data": {"history": entry("movie-tmdb-11", ended="2999-01-01T00:00:00.000Z")}}))
        await ws.close(4003, "lifetime_ended")

    def run():
        async def main():
            async with serve(handler, "127.0.0.1", 0, subprotocols=["silo.events.v2"]) as srv:
                port["n"] = srv.sockets[0].getsockname()[1]
                ready.set()
                await asyncio.sleep(5)
        asyncio.run(main())
    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(5)

    cfg = {"silo": {"url": f"http://127.0.0.1:{port['n']}", "api_key": "main"},
           "sources": {"placeholders": {"enabled": True}}}
    monkeypatch.setattr(store, "load_config", lambda: cfg)
    silo = FakeSilo()
    silo.events_ticket = lambda key: "T1"
    st = {"for": live._sig(cfg), "polled": "2026-01-01T00:00:00.000Z"}
    why = live.listen(cfg, silo, st, "sa_monitor")
    assert why == "closed"
    assert got[0].replace(" ", "") == "silo.events.v2,silo.ticket.T1"
    assert got[1] == {"type": "subscribe", "channels": ["sessions"]}
    assert ("movie-tmdb-11", "p1", None) in silo.calls
    assert st["polled"] == "2999-01-01T00:00:00.000Z"
    assert silo.asked == ["2026-01-01T00:00:00.000Z"]  # caught up on connect


def test_listen_drops_a_deleted_key(data, monkeypatch):
    silo = FakeSilo()

    def refused(key):
        raise ApiError("gone", status=401)
    silo.events_ticket = refused
    cfg = {"silo": {"url": "http://127.0.0.1:9", "api_key": "main"}}
    assert live.listen(cfg, silo, {}, "sa_old") == "key"
