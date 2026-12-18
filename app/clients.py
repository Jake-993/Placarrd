"""Thin HTTP clients for Sonarr and Silo."""
from __future__ import annotations

import requests

TIMEOUT = 30


class ApiError(RuntimeError):
    pass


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

    def download_poster(self, content_id: str, path: str) -> bytes:
        try:
            return self.download(path)
        except Exception:
            fresh = self.fresh_poster_url(content_id)
            if not fresh or fresh == path:
                raise
            return self.download(fresh)

    def download(self, path: str) -> bytes:
        r = self.s.get(self._abs(path), timeout=TIMEOUT)
        if not r.ok:
            raise ApiError(f"Silo image: HTTP {r.status_code}")
        return r.content

    def upload_poster(self, content_id: str, jpeg: bytes) -> None:
        r = self.s.post(self._abs(f"/api/v2/admin/items/{content_id}/images/upload"),
                        data={"type": "poster"},
                        files={"image": ("poster.jpg", jpeg, "image/jpeg")}, timeout=60)
        if not r.ok:
            raise ApiError(f"Silo upload {content_id}: HTTP {r.status_code} {r.text[:200]}")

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
