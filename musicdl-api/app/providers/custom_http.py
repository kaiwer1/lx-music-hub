"""User-configurable HTTP provider plugin (editable from Admin UI without code changes)."""

from __future__ import annotations

import time
from typing import Any, Optional
import urllib.parse

import httpx

from .base import BaseProvider, ProviderResult, TrackQuery


def _extract_json_path(data: Any, path: str) -> Any:
    cur = data
    for segment in [s.strip() for s in path.split(".") if s.strip()]:
        if isinstance(cur, dict):
            cur = cur.get(segment)
        elif isinstance(cur, list) and segment.isdigit():
            idx = int(segment)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
    return cur


class CustomHttpProvider(BaseProvider):
    """Calls a user-defined HTTP/JSON endpoint template to resolve a track URL."""

    kind = "custom_http"

    def __init__(self, cfg: dict[str, Any], *, proxies: Optional[dict[str, str]] = None) -> None:
        self.cfg = cfg
        self.id = str(cfg.get("id", "custom"))
        self.name = str(cfg.get("name", self.id))
        self.sources = [str(s).lower() for s in (cfg.get("sources") or [])]
        self.proxies = proxies or {}

    def supports_source(self, lx_source: str, *, allow_fallback: bool) -> bool:
        if not self.sources:
            return True
        if lx_source.lower() in self.sources:
            return True
        return allow_fallback

    def _build_url(self, query: TrackQuery) -> str:
        tmpl = str(self.cfg.get("url_template", "")).strip()
        tokens = {
            "source": urllib.parse.quote(query.source or "", safe=""),
            "id": urllib.parse.quote(query.song_id or "", safe=""),
            "name": urllib.parse.quote(query.name or "", safe=""),
            "singer": urllib.parse.quote(query.singer or "", safe=""),
            "album": urllib.parse.quote(query.album or "", safe=""),
            "quality": urllib.parse.quote(query.quality or "320k", safe=""),
            "keyword": urllib.parse.quote(query.clean_keyword or f"{query.name} {query.singer}".strip(), safe=""),
        }
        url = tmpl
        for k, v in tokens.items():
            url = url.replace(f"{{{k}}}", v)
        return url

    def _client_kwargs(self, timeout: float, follow_redirects: bool) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "timeout": timeout,
            "follow_redirects": follow_redirects,
        }
        proxy_url = self.proxies.get("https") or self.proxies.get("http")
        if proxy_url:
            kwargs["proxy"] = proxy_url
        return kwargs

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        url = self._build_url(query)
        if not (url.startswith("http://") or url.startswith("https://")):
            return None

        method = str(self.cfg.get("method", "GET") or "GET").upper()
        headers = dict(self.cfg.get("headers") or {})
        timeout = float(self.cfg.get("timeout", 8.0) or 8.0)
        redirect_as_url = bool(self.cfg.get("redirect_as_url", False))
        json_path = str(self.cfg.get("json_path", "data.url") or "data.url")

        try:
            with httpx.Client(**self._client_kwargs(timeout, not redirect_as_url)) as client:
                resp = client.request(method, url, headers=headers)
        except Exception:
            return None

        if redirect_as_url and resp.is_redirect:
            loc = resp.headers.get("Location", "").strip()
            if loc.startswith(("http://", "https://")):
                return ProviderResult(
                    url=loc,
                    provider=self.name,
                    matched_name=query.name,
                    matched_singer=query.singer,
                    ext="",
                    score=0.90,
                    fallback_used=(query.source not in self.sources) if self.sources else False,
                )

        if resp.status_code >= 400:
            return None

        try:
            payload = resp.json()
        except Exception:
            return None

        audio_url = _extract_json_path(payload, json_path)
        if not isinstance(audio_url, str) or not audio_url.startswith(("http://", "https://")):
            return None

        ext = ""
        lower_path = urllib.parse.urlparse(audio_url).path.lower()
        for candidate_ext in ("flac", "mp3", "m4a", "wav", "ogg", "aac", "opus"):
            if lower_path.endswith(f".{candidate_ext}"):
                ext = candidate_ext
                break

        return ProviderResult(
            url=audio_url.strip(),
            provider=self.name,
            matched_name=query.name,
            matched_singer=query.singer,
            ext=ext,
            score=0.90,
            fallback_used=(query.source not in self.sources) if self.sources else False,
        )

    def health_check(self) -> dict[str, Any]:
        t0 = time.monotonic()
        probe = TrackQuery(
            source=(self.sources[0] if self.sources else "tx"),
            song_id="0039MnYb0qxYhV",
            name="晴天",
            singer="周杰伦",
            quality="320k",
            clean_keyword="晴天 周杰伦",
        )
        res = self.resolve(probe)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": res is not None,
            "latency_ms": elapsed_ms,
            "detail": f"返回直链 ({res.ext or 'audio'})" if res else "未返回有效直链",
        }
