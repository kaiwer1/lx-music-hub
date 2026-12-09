"""Base interfaces and data structures for musicdl-api provider plugins."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

ALLOWED_AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".wav", ".ogg", ".aac", ".opus"}


@dataclass
class TrackQuery:
    """Normalized incoming resolution query passed down the provider pipeline."""

    source: str
    song_id: str = ""
    name: str = ""
    singer: str = ""
    album: str = ""
    interval: str = ""
    quality: str = "320k"
    clean_keyword: str = ""
    base_url: str = ""
    api_key: str = ""
    allow_fallback: bool = True
    cookie: str = ""
    deadline: float = 0.0


@dataclass
class ProviderResult:
    """Resolved playable track result from a provider."""

    url: str
    provider: str
    matched_name: str = ""
    matched_singer: str = ""
    ext: str = ""
    score: float = 0.0
    fallback_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "matched_source": self.provider,
            "matched_name": self.matched_name,
            "matched_singer": self.matched_singer,
            "ext": self.ext,
            "fallback_used": self.fallback_used,
            "score": self.score,
        }


class BaseProvider:
    """Base class for self-owned and external music providers."""

    id: str = "base"
    name: str = "Base Provider"
    kind: str = "builtin"

    def supports_source(self, lx_source: str, *, allow_fallback: bool) -> bool:
        return True

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        raise NotImplementedError

    def health_check(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": True,
            "latency_ms": 0,
            "detail": "ready",
        }
