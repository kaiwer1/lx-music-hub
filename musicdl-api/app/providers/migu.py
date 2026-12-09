"""Self-owned direct Migu Music provider plugin (easy to maintain independently)."""

from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from ..matcher import parse_duration_seconds, pick_best_candidate
from .base import BaseProvider, ProviderResult, TrackQuery

_SEARCH_URL = "https://pd.musicapp.migu.cn/MIGUM3.0/v1.0/content/search_all.do"
_LISTEN_URL = "https://app.c.nf.migu.cn/MIGUM2.0/strategy/listen-url/v2.4"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36",
    "Referer": "https://music.migu.cn/",
    "channel": "0146921",
}

_TONE_ORDER = {
    "flac24bit": ["ZQ", "SQ", "HQ", "PQ"],
    "flac": ["SQ", "HQ", "PQ"],
    "320k": ["HQ", "SQ", "PQ"],
    "128k": ["PQ", "HQ"],
}


class MiguDirectProvider(BaseProvider):
    """Self-owned Migu search & stream URL resolver."""

    id = "migu_direct"
    name = "自有咪咕直连插件"
    kind = "builtin"

    def __init__(self, *, proxies: Optional[dict[str, str]] = None, min_score: float = 0.55) -> None:
        self.proxies = proxies or {}
        self.min_score = min_score

    def _client(self, timeout: float = 6.0) -> httpx.Client:
        kwargs: dict[str, Any] = {"timeout": timeout, "headers": _HEADERS, "follow_redirects": True}
        proxy_url = self.proxies.get("https") or self.proxies.get("http")
        if proxy_url:
            kwargs["proxy"] = proxy_url
        return httpx.Client(**kwargs)

    def _fetch_stream_url(self, client: httpx.Client, content_id: str, copyright_id: str, quality: str) -> tuple[str, str]:
        for tone in _TONE_ORDER.get(quality, ["HQ", "PQ"]):
            try:
                resp = client.get(
                    _LISTEN_URL,
                    params={
                        "netType": "01",
                        "resourceType": "2",
                        "songId": content_id or copyright_id,
                        "copyrightId": copyright_id,
                        "toneFlag": tone,
                    },
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                url = (((data.get("data") or {}).get("url")) or "").strip()
                if url.startswith(("http://", "https://")):
                    ext = "flac" if tone in {"SQ", "ZQ"} else "mp3"
                    return url, ext
            except Exception:
                continue
        return "", ""

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        if not query.name:
            return None

        keyword = query.clean_keyword or f"{query.name} {query.singer}".strip()
        is_mg = query.source == "mg"

        try:
            with self._client(timeout=6.0) as client:
                resp = client.get(
                    _SEARCH_URL,
                    params={
                        "text": keyword,
                        "pageNo": 1,
                        "pageSize": 3,
                        "searchSwitch": '{"song":1}',
                    },
                )
                if resp.status_code != 200:
                    return None
                payload = resp.json()
                songs = ((payload.get("songResultData") or {}).get("result")) or []
                if not songs:
                    return None

                candidates: list[dict[str, Any]] = []
                for item in songs[:3]:
                    copyright_id = str(item.get("copyrightId") or "").strip()
                    content_id = str(item.get("contentId") or "").strip()
                    if not copyright_id and not content_id:
                        continue
                    url, ext = self._fetch_stream_url(client, content_id, copyright_id, query.quality)
                    if not url:
                        continue
                    singers = " / ".join(
                        str(s.get("name", "")).strip()
                        for s in (item.get("singers") or [])
                        if s.get("name")
                    )
                    candidates.append(
                        {
                            "identifier": copyright_id or content_id,
                            "song_name": str(item.get("name") or "").strip(),
                            "singers": singers,
                            "album": "",
                            "duration_s": None,
                            "download_url": url,
                            "ext": ext,
                            "file_size_bytes": None,
                            "source": "migu_direct",
                        }
                    )
        except Exception:
            return None

        best = pick_best_candidate(
            candidates,
            expected_id=query.song_id if is_mg else "",
            expected_name=query.name,
            expected_singer=query.singer,
            expected_duration_s=parse_duration_seconds(query.interval),
            is_same_platform=is_mg,
            requested_quality=query.quality,
            min_score=self.min_score,
        )
        if best is None:
            return None

        return ProviderResult(
            url=best["download_url"],
            provider="migu_direct",
            matched_name=best["song_name"],
            matched_singer=best["singers"],
            ext=best["ext"],
            score=best["_score"],
            fallback_used=not is_mg,
        )

    def health_check(self) -> dict[str, Any]:
        t0 = time.monotonic()
        res = self.resolve(TrackQuery(source="mg", name="晴天", singer="周杰伦", quality="320k", clean_keyword="晴天 周杰伦"))
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": res is not None,
            "latency_ms": elapsed_ms,
            "detail": f"直连正常 ({res.ext})" if res else "接口不可达或未返回音频直链",
        }
