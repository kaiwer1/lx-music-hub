"""Self-owned direct Kuwo Music provider plugin (easy to maintain independently)."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

import httpx

from ..matcher import parse_duration_seconds, pick_best_candidate
from .base import BaseProvider, ProviderResult, TrackQuery

_QUALITY_FORMAT_MAP = {
    "flac24bit": ["flac", "320kmp3", "128kmp3"],
    "flac": ["flac", "320kmp3", "128kmp3"],
    "320k": ["320kmp3", "flac", "128kmp3"],
    "128k": ["128kmp3", "320kmp3"],
}

_SEARCH_URL = "https://search.kuwo.cn/r.s"
_PLAY_URL = "https://mobi.kuwo.cn/mobi.s"
_HEADERS = {
    "User-Agent": "okhttp/3.10.0",
    "Referer": "https://www.kuwo.cn/",
}


class KuwoDirectProvider(BaseProvider):
    """Self-owned Kuwo search & stream URL resolver."""

    id = "kuwo_direct"
    name = "自有酷我直连插件"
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

    def _fetch_stream_url(self, client: httpx.Client, rid: str, quality: str) -> tuple[str, str]:
        formats = _QUALITY_FORMAT_MAP.get(quality, ["320kmp3", "128kmp3"])
        for fmt in formats:
            try:
                resp = client.get(
                    _PLAY_URL,
                    params={
                        "f": "web",
                        "source": "kwplayer_ar_5.1.0.0_B_jiakong_vh.apk",
                        "type": "convert_url_with_sign",
                        "rid": rid,
                        "br": fmt,
                    },
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                url = ((data.get("data") or {}).get("url") or "").strip()
                if url.startswith(("http://", "https://")):
                    ext = "flac" if "flac" in fmt else "mp3"
                    return url, ext
            except Exception:
                continue
        return "", ""

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        if not query.name and not (query.source == "kw" and query.song_id):
            return None

        keyword = query.clean_keyword or f"{query.name} {query.singer}".strip()
        is_kw = query.source == "kw"

        try:
            with self._client(timeout=6.0) as client:
                if is_kw and query.song_id and not query.name:
                    url, ext = self._fetch_stream_url(client, query.song_id, query.quality)
                    if url:
                        return ProviderResult(
                            url=url,
                            provider="kuwo_direct",
                            matched_name=query.song_id,
                            ext=ext,
                            score=100.0,
                            fallback_used=False,
                        )
                    return None

                resp = client.get(
                    _SEARCH_URL,
                    params={
                        "all": keyword,
                        "ft": "music",
                        "itemset": "web_2013",
                        "client": "kt",
                        "pn": 0,
                        "rn": 3,
                        "rformat": "json",
                        "encoding": "utf8",
                    },
                )
                if resp.status_code != 200:
                    return None
                # Kuwo r.s returns single-quoted JSON-like payload in some responses
                raw_text = resp.text.strip().replace("'", '"')
                payload = json.loads(raw_text)
                abslist = payload.get("abslist") or []
                if not abslist:
                    return None

                candidates: list[dict[str, Any]] = []
                for item in abslist[:3]:
                    rid = str(item.get("MUSICRID", "") or item.get("DC_TARGETID", "")).replace("MUSIC_", "").strip()
                    if not rid:
                        continue
                    url, ext = self._fetch_stream_url(client, rid, query.quality)
                    if not url:
                        continue
                    candidates.append(
                        {
                            "identifier": rid,
                            "song_name": str(item.get("SONGNAME") or item.get("NAME") or "").strip(),
                            "singers": str(item.get("ARTIST") or "").strip(),
                            "album": str(item.get("ALBUM") or "").strip(),
                            "duration_s": parse_duration_seconds(item.get("DURATION")),
                            "download_url": url,
                            "ext": ext,
                            "file_size_bytes": None,
                            "source": "kuwo_direct",
                        }
                    )
        except Exception:
            return None

        best = pick_best_candidate(
            candidates,
            expected_id=query.song_id if is_kw else "",
            expected_name=query.name,
            expected_singer=query.singer,
            expected_duration_s=parse_duration_seconds(query.interval),
            is_same_platform=is_kw,
            requested_quality=query.quality,
            min_score=self.min_score,
        )
        if best is None:
            return None

        return ProviderResult(
            url=best["download_url"],
            provider="kuwo_direct",
            matched_name=best["song_name"],
            matched_singer=best["singers"],
            ext=best["ext"],
            score=best["_score"],
            fallback_used=not is_kw,
        )

    def health_check(self) -> dict[str, Any]:
        t0 = time.monotonic()
        res = self.resolve(TrackQuery(source="kw", name="晴天", singer="周杰伦", quality="320k", clean_keyword="晴天 周杰伦"))
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": res is not None,
            "latency_ms": elapsed_ms,
            "detail": f"直连正常 ({res.ext})" if res else "接口不可达或未返回音频直链",
        }
