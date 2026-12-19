"""Clear a placeholder's watched mark and resume point the moment someone stops playing it.

Silo announces every playback stop on its realtime events socket (`session.stopped` on the
admin `sessions` channel, carrying the play's history entry). Only an API key holding the
`admin:monitor:read` scope may open that socket, so Placarrd makes one for itself: a read-only
key with just that scope, on the account its main Silo key belongs to, kept in /data. Where
that isn't possible (a Silo without the events socket, or a main key that can't make keys),
it reads Silo's playback history every POLL seconds instead: one small request.

Either way only plays of placeholders are touched. The scheduled run still clears any play
this missed (socket delivery is at most once), so nothing depends on the listener alone.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timezone

from . import placeholders, store

log = logging.getLogger("placarrd")

STATE = "silo_events.json"
KEY_LABEL = "Placarrd (placeholder plays)"
SCOPE = "admin:monitor:read"
POLL = 15  # seconds between playback-history reads when the socket can't be used
AGAIN = 10  # seconds: clear once more, in case Silo saved the watched mark after announcing the stop
KEY_RETRY = 6 * 3600  # after Silo refused to make a key, try again this much later
MAX_LENGTH = 20 * 60  # a play of anything longer than this isn't a placeholder (the clip or a trailer)

STATUS: dict = {"mode": "off", "detail": "", "since": None, "cleared": 0, "last": None}
_wake = threading.Event()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _set(mode: str, detail: str = "") -> None:
    if STATUS["mode"] != mode or STATUS["detail"] != detail:
        STATUS.update(mode=mode, detail=detail, since=_now())


def wanted(cfg: dict) -> bool:
    c = (cfg.get("sources") or {}).get("placeholders") or {}
    s = cfg.get("silo") or {}
    return bool(c.get("enabled") and c.get("instant_unwatch", True) and s.get("url") and s.get("api_key"))


def _sig(cfg: dict) -> str:
    s = cfg.get("silo") or {}
    return hashlib.sha256(f"{s.get('url', '').rstrip('/')}\n{s.get('api_key', '')}".encode()).hexdigest()[:16]


def _state(cfg: dict) -> dict:
    st = store._read(STATE, {})
    st = st if isinstance(st, dict) else {}
    return st if st.get("for") == _sig(cfg) else {"for": _sig(cfg)}


def _save(st: dict) -> None:
    store._write(STATE, st)


def poke() -> None:
    """Settings changed: look again now instead of at the next check."""
    _wake.set()


# ------------------------------------------------------------------ what a play was
def series_of(content_id: str) -> str | None:
    """Silo's episode ids embed their series: episode-<provider>-<id>-<season>-<episode>."""
    parts = content_id.split("-")
    if len(parts) == 5 and parts[0] == "episode":
        return f"series-{parts[1]}-{parts[2]}"
    return None


def target(entry: dict, items: dict[str, str]) -> str | None:
    """The placeholder item a play was of, or None for anything else."""
    cid = str(entry.get("media_item_id") or "")
    if not cid or not entry.get("profile_id"):
        return None
    length = entry.get("duration_seconds")
    if isinstance(length, (int, float)) and length > MAX_LENGTH:
        return None  # the real file, played before the placeholder was taken down
    if cid in items:
        return cid
    series = series_of(cid)
    return series if series in items else None


def handle(silo, entries: list[dict], again: bool = True) -> int:
    """Clear the plays of placeholders among `entries` (playback history entries). Returns how many."""
    items = placeholders.silo_items()
    todo = {}
    for e in entries:
        cid = target(e, items)
        if cid:
            todo[(cid, str(e.get("user_id")), str(e["profile_id"]))] = e
    if not todo:
        return 0
    own, tokens, done = silo.own_profiles(), {}, 0
    try:
        for (cid, user, profile), e in todo.items():
            try:
                placeholders.unwatch_for(silo, cid, user, profile, own, tokens)
                done += 1
                STATUS["last"] = {"content_id": cid, "title": e.get("series_title") or e.get("media_title"), "at": _now()}
            except Exception as ex:
                log.warning("couldn't clear the placeholder play of %s: %s", cid, ex)
    finally:
        for t in tokens.values():
            silo.end_impersonation(t)
    STATUS["cleared"] += done
    if done:
        log.info("Placeholders: cleared %d play%s as soon as it ended", done, "s" if done != 1 else "")
    if again:
        # a player can save its last position just after the stop is announced
        threading.Timer(AGAIN, lambda: _quiet(handle, silo, list(todo.values()), False)).start()
    return done


def _quiet(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        log.warning("placeholder plays: %s", e)


# ------------------------------------------------------------------ polling (fallback, and catching up)
def poll_once(silo, st: dict) -> int:
    """Read the plays that ended since the last look. The first look only sets the starting point:
    older plays are the scheduled run's job."""
    since = st.get("polled")
    if not since:
        st["polled"] = _now()
        _save(st)
        return 0
    done = 0
    for _ in range(10):
        entries = silo.plays_since(since)
        if not entries:
            break
        done += handle(silo, entries)
        newest = max((e.get("ended_at") or "" for e in entries), default="")
        if not newest or newest <= since:
            break
        since = newest
        if len(entries) < 200:
            break
    st["polled"] = since
    _save(st)
    return done


# ------------------------------------------------------------------ the events socket
def monitor_key(silo, st: dict) -> str | None:
    """Placarrd's own read-only monitoring key, made once. None when Silo won't make one."""
    if time.time() - (st.get("refused") or 0) < KEY_RETRY:
        return None
    if st.get("key"):
        return st["key"]
    from .clients import ApiError
    try:
        made = silo.create_api_key(KEY_LABEL, [SCOPE])
    except ApiError as e:
        if e.status in (400, 401, 403, 404, 405, 422, 501):
            st["refused"], st["why"] = time.time(), str(e)[:200]
            _save(st)
            return None
        raise
    st.update(key=made["key"], key_id=str(made.get("id") or ""), refused=None, why=None)
    _save(st)
    log.info("Placeholders: made a read-only Silo key (%s) to hear about plays as they end", KEY_LABEL)
    return st["key"]


def _ws_url(base: str) -> str:
    base = base.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):] + "/api/v2/events/ws"
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):] + "/api/v2/events/ws"
    return base + "/api/v2/events/ws"


def listen(cfg: dict, silo, st: dict, key: str) -> str:
    """Hold the events socket open until it ends or the settings change. Returns why it ended:
    'changed', 'key' (the key is gone: make a new one), 'refused' (no playback events for it) or 'closed'."""
    import websocket  # websocket-client

    from .clients import ApiError
    try:
        ticket = silo.events_ticket(key)
    except ApiError as e:
        if e.status in (401, 403):
            return "key"
        raise
    sig = _sig(cfg)
    ws = websocket.create_connection(_ws_url(cfg["silo"]["url"]), timeout=30,
                                     subprotocols=["silo.events.v2", f"silo.ticket.{ticket}"])
    try:
        _set("live")
        poll_once(silo, st)  # catch up on anything that ended while the socket was down
        while True:
            try:
                op, raw = ws.recv_data()
            except websocket.WebSocketTimeoutException:
                op, raw = None, None
            except websocket.WebSocketConnectionClosedException:
                return "closed"
            if op == websocket.ABNF.OPCODE_CLOSE:
                code = int.from_bytes(raw[:2], "big") if raw and len(raw) >= 2 else None
                return "key" if code == 4002 else "closed"  # 4002: the key was deleted
            if _wake.is_set() or _sig(store.load_config()) != sig:
                return "changed"
            if op not in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY):
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "hello":
                ws.send(json.dumps({"type": "subscribe", "channels": ["sessions"]}))
            elif kind == "subscribed" and "sessions" not in (msg.get("channels") or []):
                return "refused"  # the account isn't an admin, or Silo is too old for playback events
            elif kind == "access_changed":
                return "closed"
            elif kind == "event" and msg.get("event") == "session.stopped":
                entry = (msg.get("data") or {}).get("history")
                if isinstance(entry, dict):
                    handle(silo, [entry])
                    if entry.get("ended_at") and entry["ended_at"] > (st.get("polled") or ""):
                        st["polled"] = entry["ended_at"]
                        _save(st)
    finally:
        try:
            ws.close()
        except Exception:
            pass


def worker() -> None:
    """Runs for the life of the app."""
    from .engine import short_error, silo_client
    backoff = 1
    while True:
        _wake.clear()
        cfg = store.load_config()
        if not wanted(cfg):
            _set("off")
            _wake.wait(30)
            continue
        silo, st = silo_client(cfg), _state(cfg)
        try:
            key = monitor_key(silo, st)
            if key:
                why = listen(cfg, silo, st, key)
                if why == "key":
                    st.pop("key", None)
                    _save(st)
                elif why == "refused":
                    st["refused"], st["why"] = time.time(), "Silo didn't offer playback events to the key"
                    _save(st)
                backoff = 1 if why == "changed" else min(backoff * 2, 60)
                _wake.wait(0 if why == "changed" else backoff)
                continue
            _set("polling", st.get("why") or "")
            poll_once(silo, st)
            backoff = 1
            _wake.wait(POLL)
        except Exception as e:
            _set("polling" if not st.get("key") else "retrying", short_error(e))
            try:
                poll_once(silo, st)
            except Exception:
                pass
            backoff = min(backoff * 2, 60)
            _wake.wait(max(backoff, POLL))


def status() -> dict:
    return dict(STATUS)
