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
