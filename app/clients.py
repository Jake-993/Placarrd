"""Thin HTTP clients for Sonarr and Silo."""
from __future__ import annotations

import io
import os
import re
from urllib.parse import quote

import requests

TIMEOUT = 30


# Where provider poster references point. Silo's list gives plugin paths such as
# "tmdb://poster/abc.jpg" (or TMDB's raw "/abc.jpg"); these are the CDNs its own plugins resolve them
# to. Overridable for tests against a mock.
TMDB_IMAGES = os.environ.get("PLACARRD_TMDB_IMAGES", "https://image.tmdb.org/t/p/original")
TVDB_IMAGES = os.environ.get("PLACARRD_TVDB_IMAGES", "https://artworks.thetvdb.com")
MIN_WIDTH = 500  # Silo's card-size copy is 300 px; a real poster is 1000 px or more
_TMDB_SIZED = re.compile(r"^(https?://image\.tmdb\.org/t/p/)[a-z]+\d*(/.+)$")


def provider_image_url(ref) -> str:
    """A full-size, fetchable address for a poster reference from Silo's image list, or ""."""
    ref = str(ref or "")
    if ref.startswith("tmdb://"):
        _, _, file = ref[len("tmdb://"):].partition("/")
        return f"{TMDB_IMAGES}/{file.lstrip('/')}" if file else ""
    if ref.startswith("tvdb://"):
        return f"{TVDB_IMAGES}/{ref[len('tvdb://'):].lstrip('/')}"
    if ref.startswith("/") and not ref.startswith("//"):
        return f"{TMDB_IMAGES}{ref}"  # TMDB's own file_path
    m = _TMDB_SIZED.match(ref)
    if m:
        return f"{m.group(1)}original{m.group(2)}"  # a sized TMDB link: ask for the original
    return ref if ref.startswith(("http://", "https://")) else ""


def image_width(data: bytes | None) -> int:
    try:
        from PIL import Image
        return Image.open(io.BytesIO(data)).size[0]
    except Exception:
        return 0


class ApiError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


def _why(r) -> str:
    """A failed answer in one readable line: Silo's problem title and detail, not its raw JSON
    (whose "type" is only a link to Silo's error docs)."""
    try:
        body = r.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and (body.get("detail") or body.get("title")):
        parts = [str(body.get("title") or "").strip(), str(body.get("detail") or "").strip()]
        errs = body.get("errors")
        if isinstance(errs, list):
            parts += [str(e.get("message") or "") for e in errs if isinstance(e, dict)]
        return f"HTTP {r.status_code}: " + " — ".join(dict.fromkeys(p for p in parts if p))
    return f"HTTP {r.status_code} {r.text[:300]}".strip()


class Silo:
    def __init__(self, url: str, api_key: str, header: str = "Authorization", prefix: str = "Bearer "):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.headers[header or "Authorization"] = f"{prefix or ''}{api_key}"

    def _abs(self, path: str) -> str:
        return path if path.startswith("http") else f"{self.url}{path}"

    def ping(self) -> bool:
        r = self.s.get(self._abs("/api/v1/health"), timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo health: HTTP {r.status_code}")
        self.list_items("series", limit=1, max_pages=1)  # proves the key has admin catalog access
        return True

    def list_items(self, kind: str = "series", library_id: str | None = None, limit: int = 200, max_pages: int = 500) -> list[dict]:
        items, cursor = [], None
        for _ in range(max_pages):
            params = {"type": kind, "limit": limit}
            if cursor:
                params["cursor"] = cursor
            if library_id:
                params["library_id"] = library_id
            r = self.s.get(self._abs("/api/v2/admin/catalog/items"), params=params, timeout=TIMEOUT)
            if not r.ok:
                raise ApiError(f"Silo catalog: HTTP {r.status_code} {r.text[:200]}")
            data = r.json()
            items.extend(data.get("items", []))
            page = data.get("page") or {}
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return items

    def fresh_poster_url(self, content_id: str) -> str | None:
        """Poster links are signed and expire; ask Silo for a current one."""
        r = self.s.get(self._abs("/api/v2/admin/catalog/items"), params={"content_ids": content_id, "limit": 1}, timeout=TIMEOUT)
        if not r.ok:
            return None
        items = r.json().get("items") or []
        return items[0].get("poster_url") if items else None

    def get_item(self, content_id: str) -> dict | None:
        """One catalog item by its Silo id (None if it's gone)."""
        r = self.s.get(self._abs("/api/v2/admin/catalog/items"), params={"content_ids": content_id, "limit": 1}, timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo catalog: HTTP {r.status_code} {r.text[:200]}")
        items = [i for i in r.json().get("items") or [] if str(i.get("content_id")) == str(content_id)]
        return items[0] if items else None

    def _viewer(self) -> str | None:
        """A profile on the key's own account to read the full catalog as: the household parent's,
        which is never limited to some libraries, else any without a PIN."""
        if getattr(self, "_viewer_id", None) is None:
            r = self.s.get(self._abs("/api/v2/profiles"), timeout=TIMEOUT)
            if not r.ok:
                raise ApiError(f"Silo profiles: HTTP {r.status_code}")
            items = [p for p in r.json().get("items") or [] if isinstance(p, dict) and p.get("id") is not None]
            items.sort(key=lambda p: (not p.get("is_primary"), bool(p.get("has_pin")), bool(p.get("is_child"))))
            self._viewer_id = str(items[0]["id"]) if items else ""
        return self._viewer_id or None

    def original_poster(self, content_id: str) -> bytes:
        """The poster at full size. The admin catalog's poster_url is only the card-size (300 px)
        copy, which is fine for a preview but not for a backup that gets overlaid and uploaded."""
        viewer = self._viewer()
        if not viewer:
            raise ApiError("Silo has no profile on this API key's account to read full-size posters as")
        r = self.s.get(self._abs(f"/api/v2/catalog/items/{quote(str(content_id), safe='')}"),
                       params={"image_size": "original"}, headers={"X-Profile-Id": viewer}, timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo item {content_id}: {_why(r)}", r.status_code)
        url = (r.json() or {}).get("poster_url")
        if not url:
            raise ApiError(f"Silo has no full-size poster for {content_id}")
        return self.download(url)

    def provider_posters(self, content_id: str, max_pages: int = 3) -> list[dict]:
        """Posters Silo's metadata providers (and a local poster file) offer for an item, best first,
        leaving out uploaded images: those may be our own overlaid ones."""
        out, cursor = [], None
        for _ in range(max_pages):
            params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
            r = self.s.get(self._abs(f"/api/v2/admin/items/{quote(str(content_id), safe='')}/images"), params=params, timeout=60)
            if not r.ok:
                raise ApiError(f"Silo images {content_id}: {_why(r)}", r.status_code)
            data = r.json() or {}
            out += [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("type") == "poster"
                    and i.get("original_url") and not str(i["original_url"]).startswith("upload://")]
            page = data.get("page") or {}
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return out

    def apply_image(self, content_id: str, image: dict) -> None:
        """Make one of provider_posters() the item's poster, as picking it in Silo does."""
        body = {"original_url": image["original_url"], "type": image.get("type") or "poster"}
        if image.get("provider_id"):
            body["provider_id"] = image["provider_id"]
        r = self.s.post(self._abs(f"/api/v2/admin/items/{quote(str(content_id), safe='')}/images/apply"), json=body, timeout=60)
        if not r.ok:
            raise ApiError(_why(r), r.status_code)

    def fetch_image(self, image: dict) -> bytes | None:
        """Download one of provider_posters() at full size ourselves, straight from the provider's
        CDN (see provider_image_url), else from the preview Silo links, which is often small.
        Returns the first image at least MIN_WIDTH wide, else the widest one got. None when
        nothing could be downloaded."""
        best, last = None, None
        for u in (provider_image_url(image.get("original_url")), image.get("url")):
            u = str(u or "")
            if not (u.startswith(("http://", "https://")) or (u.startswith("/") and not u.startswith("//"))):
                continue
            try:
                data = self.download(u)
            except Exception as e:  # try the next address
                last = e
                continue
            w = image_width(data)
            if w >= MIN_WIDTH:
                return data
            if best is None or w > image_width(best):
                best = data
        if best is None and last:
            raise last
        return best

    def download_poster(self, content_id: str, path: str) -> bytes:
        try:
            return self.download(path)
        except Exception:
            fresh = self.fresh_poster_url(content_id)
            if not fresh or fresh == path:
                raise
            return self.download(fresh)

    def download(self, path: str) -> bytes:
        url = self._abs(path)
        if url.startswith(self.url + "/"):
            r = self.s.get(url, timeout=TIMEOUT)
        else:  # a presigned object-storage link: it carries its own signature, so no API key with it
            r = requests.get(url, timeout=TIMEOUT)
        if not r.ok:
            where = "Silo image" if url.startswith(self.url + "/") else f"image from {requests.utils.urlparse(url).hostname}"
            raise ApiError(f"{where}: HTTP {r.status_code}", r.status_code)
        return r.content

    def upload_poster(self, content_id: str, jpeg: bytes) -> None:
        r = self.s.post(self._abs(f"/api/v2/admin/items/{content_id}/images/upload"),
                        data={"type": "poster"},
                        files={"image": ("poster.jpg", jpeg, "image/jpeg")}, timeout=60)
        if not r.ok:
            raise ApiError(f"Silo upload {content_id}: {_why(r)}", r.status_code)

    # ---- watch state (used to keep coming-soon placeholders unwatched) ----
    def own_profiles(self) -> set[str]:
        """Profile ids on the account the API key belongs to."""
        r = self.s.get(self._abs("/api/v2/profiles"), timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo profiles: HTTP {r.status_code}")
        return {str(p.get("id")) for p in r.json().get("items") or [] if p.get("id") is not None}

    def plays(self, content_id: str, series: bool = False, ended_after: str | None = None) -> list[dict]:
        """Finished playback attempts of a title (any account, any profile)."""
        out, cursor = [], None
        for _ in range(20):
            params = {"series_id" if series else "media_item_id": content_id, "completed": "all", "limit": 200}
            if ended_after:
                params["ended_after"] = ended_after
            if cursor:
                params["cursor"] = cursor
            r = self.s.get(self._abs("/api/v2/admin/playback-history"), params=params, timeout=TIMEOUT)
            if not r.ok:
                raise ApiError(f"Silo playback history: HTTP {r.status_code} {r.text[:200]}")
            data = r.json()
            out.extend(data.get("items") or [])
            page = data.get("page") or {}
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return out

    def plays_since(self, ended_after: str | None, limit: int = 200) -> list[dict]:
        """Playback attempts of anything that ended after a time, oldest first (one page)."""
        params = {"completed": "all", "limit": limit}
        if ended_after:
            params["ended_after"] = ended_after
        r = self.s.get(self._abs("/api/v2/admin/playback-history"), params=params, timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo playback history: HTTP {r.status_code} {r.text[:200]}")
        return r.json().get("items") or []

    def create_api_key(self, label: str, scopes: list[str]) -> dict:
        """A new key on the same account, limited to `scopes`. Its secret is only in this answer."""
        r = self.s.post(self._abs("/api/v2/admin/api-keys"), json={"label": label, "scopes": scopes}, timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo create API key: HTTP {r.status_code} {r.text[:200]}", status=r.status_code)
        return r.json()

    def events_ticket(self, key: str) -> str:
        """A single-use ticket for Silo's realtime events socket, minted with a monitoring key."""
        r = requests.post(self._abs("/api/v2/events/ws-ticket"), headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo events ticket: HTTP {r.status_code} {r.text[:200]}", status=r.status_code)
        return r.json()["ticket"]

    def unwatch(self, content_id: str, profile_id: str, token: str | None = None) -> None:
        """Clear watched state and resume position for one profile (a series clears every episode)."""
        headers = {"X-Profile-Id": str(profile_id)}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = self.s.delete(self._abs(f"/api/v2/watched/{content_id}"), headers=headers, timeout=TIMEOUT)
        if not r.ok and r.status_code != 404:
            raise ApiError(f"Silo unwatch: HTTP {r.status_code} {r.text[:200]}")

    def impersonate(self, user_id: str) -> str:
        """A short session acting as another account, for its profiles' watch state."""
        r = self.s.post(self._abs(f"/api/v2/admin/users/{user_id}/impersonate"), timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo impersonate: HTTP {r.status_code} {r.text[:200]}")
        return r.json()["access_token"]

    def end_impersonation(self, token: str) -> None:
        try:
            self.s.post(self._abs("/api/v2/auth/impersonation/end"), headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
        except Exception:
            pass

    # ---- server collections (only ever touches the ones tagged as Placarrd's) ----
    def _call(self, method: str, path: str, ok404: bool = False, **kw):
        headers = kw.pop("headers", {})
        if method in ("PATCH", "DELETE") or (method == "PUT" and path.split("?")[0].endswith("/order")):
            headers.setdefault("If-Match", "*")  # Placarrd owns these collections: overwrite deliberately
        r = self.s.request(method, self._abs(path), headers=headers, timeout=kw.pop("timeout", TIMEOUT), **kw)
        if ok404 and r.status_code == 404:
            return None
        if not r.ok:
            detail = ""
            try:
                body = r.json()
                detail = body.get("detail") or body.get("title") or ""
            except Exception:
                detail = r.text[:200]
            err = ApiError(f"Silo {method} {path.split('?')[0]}: HTTP {r.status_code} {detail}".strip())
            err.status = r.status_code
            raise err
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else None

    def libraries(self) -> list[dict]:
        data = self._call("GET", "/api/v2/libraries") or {}
        return [{"id": str(l.get("id")), "name": l.get("name") or "", "type": l.get("type") or ""}
                for l in data.get("items") or [] if l.get("id") is not None]

    def admin_collections(self) -> list[dict]:
        data = self._call("GET", "/api/v2/admin/collections") or {}
        return data.get("items") or []

    def create_collection(self, body: dict) -> dict:
        return self._call("POST", "/api/v2/admin/collections", json=body)

    def update_collection(self, cid: str, body: dict) -> dict:
        return self._call("PATCH", f"/api/v2/admin/collections/{cid}", json=body)

    def delete_collection(self, cid: str) -> None:
        self._call("DELETE", f"/api/v2/admin/collections/{cid}", ok404=True)

    def collection_members(self, cid: str) -> list[str]:
        out, cursor = [], None
        for _ in range(200):
            params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
            data = self._call("GET", f"/api/v2/admin/collections/{cid}/items", params=params) or {}
            out += [str(m.get("media_item_id")) for m in data.get("items") or [] if m.get("media_item_id")]
            page = data.get("page") or {}
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return out

    def add_member(self, cid: str, item_id: str, position: int = 0) -> None:
        self._call("PUT", f"/api/v2/admin/collections/{cid}/items/{item_id}", json={"position": int(position)})

    def set_collection_poster(self, cid: str, jpeg: bytes) -> None:
        self._call("PUT", f"/api/v2/admin/collections/{cid}/poster", timeout=60,
                   files={"image": ("poster.jpg", jpeg, "image/jpeg")})

    def clear_collection_poster(self, cid: str) -> None:
        """Back to Silo's own poster (its collage of the titles)."""
        self._call("DELETE", f"/api/v2/admin/collections/{cid}/image", params={"type": "poster"}, ok404=True)

    def remove_member(self, cid: str, item_id: str) -> None:
        self._call("DELETE", f"/api/v2/admin/collections/{cid}/items/{item_id}", ok404=True)

    def order_members(self, cid: str, ids: list[str]) -> None:
        self._call("PUT", f"/api/v2/admin/collections/{cid}/items/order", json={"ordered_ids": ids})

    def import_collection(self, kind: str, body: dict) -> dict:
        """kind: tmdb (a chart preset), tmdb-list or mdblist. Silo keeps these in sync itself."""
        res = self._call("POST", f"/api/v2/admin/collections/import/{kind}", json=body, timeout=90) or {}
        return res.get("collection") or res

    # ---- Home and library page rows ("sections") ----
    @staticmethod
    def _scope(scope: str, library_id: str | None) -> dict:
        return {"scope": scope, **({"library_id": library_id} if scope == "library" and library_id else {})}

    def sections(self, scope: str = "home", library_id: str | None = None) -> list[dict]:
        data = self._call("GET", "/api/v2/admin/sections", params=self._scope(scope, library_id)) or {}
        return data.get("items") or []

    def create_section(self, body: dict) -> dict:
        return self._call("POST", "/api/v2/admin/sections", json=body)

    def update_section(self, sid: str, body: dict) -> dict:
        return self._call("PATCH", f"/api/v2/admin/sections/{sid}", json=body)

    def delete_section(self, sid: str) -> None:
        self._call("DELETE", f"/api/v2/admin/sections/{sid}", ok404=True)

    def section_order(self, scope: str, library_id: str | None = None) -> list[str]:
        data = self._call("GET", "/api/v2/admin/sections/order", params=self._scope(scope, library_id)) or {}
        return [str(x) for x in data.get("ordered_ids") or []]

    def set_section_order(self, scope: str, library_id: str | None, ids: list[str]) -> None:
        self._call("PUT", "/api/v2/admin/sections/order", params=self._scope(scope, library_id), json={"ordered_ids": ids})
