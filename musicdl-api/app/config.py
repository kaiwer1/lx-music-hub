"""Configuration management for musicdl-lx-api."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


PLACEHOLDER_API_KEY = "change-me-to-a-strong-random-key"

LX_SOURCE_CLIENT_MAP: dict[str, str] = {
    "wy": "NeteaseMusicClient",
    "tx": "QQMusicClient",
    "kw": "KuwoMusicClient",
    "kg": "KugouMusicClient",
    "mg": "MiguMusicClient",
}

DEFAULT_FALLBACK_CLIENTS: tuple[str, ...] = (
    "QQMusicClient",
    "KuwoMusicClient",
    "MiguMusicClient",
    "TuneHubMusicClient",
    "BodianMusicClient",
    "MyFreeMP3MusicClient",
    "GDStudioMusicClient",
    "SodaMusicClient",
    "GequbaoMusicClient",
    "FangpiMusicClient",
    "NeteaseMusicClient",
    "KugouMusicClient",
    "QianqianMusicClient",
)


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int, min_val: int | None = None, max_val: int | None = None) -> int:
    if value is None or value.strip() == "":
        parsed = default
    else:
        try:
            parsed = int(value.strip())
        except ValueError:
            parsed = default
    if min_val is not None:
        parsed = max(min_val, parsed)
    if max_val is not None:
        parsed = min(max_val, parsed)
    return parsed


def _parse_float(value: str | None, default: float, min_val: float | None = None, max_val: float | None = None) -> float:
    if value is None or value.strip() == "":
        parsed = default
    else:
        try:
            parsed = float(value.strip())
        except ValueError:
            parsed = default
    if min_val is not None:
        parsed = max(min_val, parsed)
    if max_val is not None:
        parsed = min(max_val, parsed)
    return parsed


def _parse_csv(value: str | None, default: tuple[str, ...]) -> list[str]:
    if value is None or value.strip() == "":
        return list(default)
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or list(default)


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    api_key: str = ""
    public_base_url: str = ""
    data_dir: str = "/data"
    local_music_dir: str = "/local-music"
    enable_local_library: bool = True
    enable_musicdl_fallback: bool = True
    enable_fallback: bool = True
    search_size_per_source: int = 2
    cache_ttl_seconds: int = 300
    cache_max_items: int = 500
    hedge_delay_seconds: float = 3.5
    primary_timeout_seconds: float = 8.0
    request_timeout_seconds: float = 28.0
    max_workers: int = 8
    min_match_score: float = 0.55
    fallback_clients: list[str] = field(default_factory=lambda: list(DEFAULT_FALLBACK_CLIENTS))
    cookies_by_client: dict[str, str] = field(default_factory=dict)
    http_proxy: str = ""
    https_proxy: str = ""

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_key)

    @property
    def is_weak_api_key(self) -> bool:
        return not self.api_key or self.api_key == PLACEHOLDER_API_KEY

    @property
    def proxies(self) -> dict[str, str]:
        result: dict[str, str] = {}
        if self.http_proxy:
            result["http"] = self.http_proxy
        if self.https_proxy:
            result["https"] = self.https_proxy
        elif self.http_proxy:
            result["https"] = self.http_proxy
        return result


def load_settings() -> Settings:
    """Load Settings from the current environment."""
    cookies: dict[str, str] = {}
    env_cookie_map = {
        "wy": "COOKIE_WY",
        "tx": "COOKIE_TX",
        "kw": "COOKIE_KW",
        "kg": "COOKIE_KG",
        "mg": "COOKIE_MG",
    }
    for lx_source, env_name in env_cookie_map.items():
        cookie_val = os.getenv(env_name, "").strip()
        if cookie_val:
            cookies[LX_SOURCE_CLIENT_MAP[lx_source]] = cookie_val

    return Settings(
        api_key=os.getenv("API_KEY", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        data_dir=os.getenv("DATA_DIR", "/data").strip() or "/data",
        local_music_dir=os.getenv("LOCAL_MUSIC_DIR", "/local-music").strip() or "/local-music",
        enable_local_library=_parse_bool(os.getenv("ENABLE_LOCAL_LIBRARY"), True),
        enable_musicdl_fallback=_parse_bool(os.getenv("ENABLE_MUSICDL_FALLBACK"), True),
        enable_fallback=_parse_bool(os.getenv("ENABLE_FALLBACK"), True),
        search_size_per_source=_parse_int(os.getenv("SEARCH_SIZE_PER_SOURCE"), 2, min_val=1, max_val=15),
        cache_ttl_seconds=_parse_int(os.getenv("CACHE_TTL_SECONDS"), 300, min_val=0, max_val=86400),
        cache_max_items=_parse_int(os.getenv("CACHE_MAX_ITEMS"), 500, min_val=10, max_val=10000),
        hedge_delay_seconds=_parse_float(os.getenv("HEDGE_DELAY_SECONDS"), 3.5, min_val=0.5, max_val=15.0),
        primary_timeout_seconds=_parse_float(os.getenv("PRIMARY_TIMEOUT_SECONDS"), 8.0, min_val=2.0, max_val=30.0),
        request_timeout_seconds=_parse_float(os.getenv("REQUEST_TIMEOUT_SECONDS"), 28.0, min_val=3.0, max_val=120.0),
        max_workers=_parse_int(os.getenv("MAX_WORKERS"), 8, min_val=1, max_val=16),
        min_match_score=_parse_float(os.getenv("MIN_MATCH_SCORE"), 0.55, min_val=0.1, max_val=1.0),
        fallback_clients=_parse_csv(os.getenv("FALLBACK_CLIENTS"), DEFAULT_FALLBACK_CLIENTS),
        cookies_by_client=cookies,
        http_proxy=os.getenv("HTTP_PROXY", "").strip() or os.getenv("http_proxy", "").strip(),
        https_proxy=os.getenv("HTTPS_PROXY", "").strip() or os.getenv("https_proxy", "").strip(),
    )
