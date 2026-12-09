"""Unified resolution pipeline orchestrating overrides, local library, self-owned plugins, custom HTTP sources, and toggleable musicdl fallback."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import concurrent.futures
import logging
from pathlib import Path
import threading
import time
from typing import Any, Optional

from .config import Settings
from .matcher import build_clean_search_keyword
from .providers.base import BaseProvider, ProviderResult, TrackQuery
from .providers.custom_http import CustomHttpProvider
from .providers.kuwo import KuwoDirectProvider
from .providers.local_library import LocalLibraryProvider, build_media_url, resolve_safe_media_path
from .providers.migu import MiguDirectProvider
from .providers.musicdl_fallback import MusicDLFallbackProvider
from .store import StateStore

logger = logging.getLogger(__name__)


class TTLCache:
    """Thread-safe in-memory LRU+TTL cache."""

    def __init__(self, ttl_seconds: int = 300, max_items: int = 500) -> None:
        self.ttl_seconds = max(0, ttl_seconds)
        self.max_items = max(1, max_items)
        self._lock = threading.Lock()
        self._data: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()

    def get(self, key: tuple[Any, ...]) -> Optional[dict[str, Any]]:
        if self.ttl_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= now:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return dict(value)

    def set(self, key: tuple[Any, ...], value: dict[str, Any]) -> None:
        if self.ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = (expires_at, dict(value))
            while len(self._data) > self.max_items:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class PipelineResolver:
    """Orchestrates overrides, self-owned providers, custom HTTP sources, and optional musicdl fallback."""

    def __init__(self, settings: Settings, store: Optional[StateStore] = None) -> None:
        self.settings = settings
        self.store = store or StateStore(settings)
        self.cache = TTLCache(
            ttl_seconds=settings.cache_ttl_seconds,
            max_items=settings.cache_max_items,
        )
        self._inflight_lock = asyncio.Lock()
        self._inflight: dict[tuple[Any, ...], asyncio.Future[dict[str, Any]]] = {}

        self.local_provider = LocalLibraryProvider(settings.local_music_dir)
        self.kuwo_provider = KuwoDirectProvider(proxies=settings.proxies, min_score=settings.min_match_score)
        self.migu_provider = MiguDirectProvider(proxies=settings.proxies, min_score=settings.min_match_score)
        self.musicdl_provider = MusicDLFallbackProvider(settings, self.store)

        self._builtin_map: dict[str, BaseProvider] = {
            "local_library": self.local_provider,
            "kuwo_direct": self.kuwo_provider,
            "migu_direct": self.migu_provider,
            "musicdl_fallback": self.musicdl_provider,
        }

    @property
    def available_clients(self) -> list[str]:
        return self.musicdl_provider.available_clients

    @property
    def musicdl_version(self) -> str:
        return self.musicdl_provider.musicdl_version

    def invalidate_cache(self) -> None:
        self.cache.clear()
        self.local_provider.invalidate_cache()

    def _ordered_providers(self, lx_source: str, *, allow_fallback: bool) -> list[BaseProvider]:
        """Build ordered list of enabled providers: native-platform providers first, then cross-platform fallbacks."""
        provider_cfg = self.store.get_providers()
        native_entries: list[tuple[int, int, BaseProvider]] = []
        fallback_entries: list[tuple[int, int, BaseProvider]] = []
        idx = 0

        # Built-in providers
        for pid, provider in self._builtin_map.items():
            cfg = provider_cfg.get(pid, {})
            if not cfg.get("enabled", True):
                continue
            prio = int(cfg.get("priority", 50))
            if pid == "local_library":
                native_entries.append((prio, idx, provider))
            elif pid == "kuwo_direct":
                if lx_source == "kw":
                    native_entries.append((prio, idx, provider))
                elif allow_fallback:
                    fallback_entries.append((prio, idx, provider))
            elif pid == "migu_direct":
                if lx_source == "mg":
                    native_entries.append((prio, idx, provider))
                elif allow_fallback:
                    fallback_entries.append((prio, idx, provider))
            elif pid == "musicdl_fallback":
                native_entries.append((prio, idx, provider))
            idx += 1

        # User-configured HTTP providers
        for custom_cfg in self.store.get_custom_providers():
            if not custom_cfg.get("enabled", True):
                continue
            provider = CustomHttpProvider(custom_cfg, proxies=self.settings.proxies)
            prio = int(custom_cfg.get("priority", 15))
            if not provider.sources or lx_source in provider.sources:
                native_entries.append((prio, idx, provider))
            elif allow_fallback:
                fallback_entries.append((prio, idx, provider))
            idx += 1

        native_entries.sort(key=lambda t: (t[0], t[1]))
        fallback_entries.sort(key=lambda t: (t[0], t[1]))
        return [p for _, _, p in native_entries] + [p for _, _, p in fallback_entries]

    def _apply_override(
        self,
        override: dict[str, Any],
        *,
        name: str,
        singer: str,
        base_url: str,
    ) -> Optional[ProviderResult]:
        mode = override.get("mode", "")
        value = str(override.get("value", "") or "").strip()

        if mode == "url" and value.startswith(("http://", "https://")):
            return ProviderResult(
                url=value,
                provider="override:url",
                matched_name=name or override.get("match_name", ""),
                matched_singer=singer or override.get("match_singer", ""),
                ext="",
                score=200.0,
                fallback_used=False,
            )

        if mode == "local_file" and value:
            safe_path = resolve_safe_media_path(self.settings.local_music_dir, value)
            if safe_path is not None:
                url = build_media_url(value, base_url=base_url, api_key=self.settings.api_key)
                return ProviderResult(
                    url=url,
                    provider="override:local_file",
                    matched_name=name or safe_path.stem,
                    matched_singer=singer,
                    ext=safe_path.suffix.lower().lstrip("."),
                    score=200.0,
                    fallback_used=False,
                )

        return None

    def resolve(
        self,
        *,
        source: str,
        song_id: str = "",
        name: str = "",
        singer: str = "",
        album: str = "",
        interval: str = "",
        quality: str = "320k",
        allow_fallback: Optional[bool] = None,
        base_url: str = "",
    ) -> dict[str, Any]:
        """Synchronously resolve a playable audio URL through the ordered self-owned pipeline."""
        t0 = time.monotonic()
        lx_source = (source or "").strip().lower()
        song_id = (song_id or "").strip()
        name = (name or "").strip()
        singer = (singer or "").strip()
        quality = (quality or "320k").strip().lower()
        use_fallback = self.settings.enable_fallback if allow_fallback is None else allow_fallback

        if not song_id and not name:
            raise ValueError("Either 'id' or 'name' must be provided")

        def _record_success(res_dict: dict[str, Any]) -> dict[str, Any]:
            self.store.add_history(
                {
                    "source": lx_source,
                    "id": song_id,
                    "name": name,
                    "singer": singer,
                    "quality": quality,
                    "status": "ok",
                    "provider": res_dict.get("matched_source", ""),
                    "matched_name": res_dict.get("matched_name", ""),
                    "ext": res_dict.get("ext", ""),
                    "fallback_used": bool(res_dict.get("fallback_used")),
                    "elapsed_ms": int((time.monotonic() - t0) * 1000),
                    "error": "",
                }
            )
            return res_dict

        # Step 1: Check manual single-track overrides first (always live, never stale)
        override = self.store.match_override(source=lx_source, song_id=song_id, name=name, singer=singer)
        clean_keyword = build_clean_search_keyword(name, singer) if name else song_id
        if override is not None:
            if override.get("mode") == "keyword":
                clean_keyword = str(override.get("value", "") or clean_keyword).strip()
            else:
                direct_override = self._apply_override(override, name=name, singer=singer, base_url=base_url)
                if direct_override is not None:
                    return _record_success(direct_override.to_dict())

        # Step 2: Check TTL cache (skip cache when keyword override is active)
        cache_key = (lx_source, song_id, name, singer, quality, use_fallback, base_url)
        if override is None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return _record_success(cached)

        # Step 3: Ordered provider pipeline
        deadline = time.monotonic() + self.settings.request_timeout_seconds
        query = TrackQuery(
            source=lx_source,
            song_id=song_id,
            name=name,
            singer=singer,
            album=album,
            interval=interval,
            quality=quality,
            clean_keyword=clean_keyword,
            base_url=base_url,
            api_key=self.settings.api_key,
            allow_fallback=use_fallback,
            cookie=self.store.get_cookie_for_source(lx_source),
            deadline=deadline,
        )

        for provider in self._ordered_providers(lx_source, allow_fallback=use_fallback):
            if time.monotonic() >= deadline:
                break
            try:
                res = provider.resolve(query)
            except Exception as exc:
                logger.warning("Provider %s failed: %s", provider.id, exc)
                res = None
            if res is not None:
                res_dict = res.to_dict()
                if override is None:
                    self.cache.set(cache_key, res_dict)
                return _record_success(res_dict)

        self.store.add_history(
            {
                "source": lx_source,
                "id": song_id,
                "name": name,
                "singer": singer,
                "quality": quality,
                "status": "fail",
                "provider": "",
                "matched_name": "",
                "ext": "",
                "fallback_used": False,
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "error": "No playable audio URL found",
            }
        )
        raise LookupError(f"No playable audio URL found for source={lx_source!r} name={name!r} id={song_id!r}")

    async def resolve_async(
        self,
        *,
        executor: Any,
        source: str,
        song_id: str = "",
        name: str = "",
        singer: str = "",
        album: str = "",
        interval: str = "",
        quality: str = "320k",
        allow_fallback: Optional[bool] = None,
        base_url: str = "",
    ) -> dict[str, Any]:
        """Async wrapper with in-flight request deduplication."""
        lx_source = (source or "").strip().lower()
        song_id_s = (song_id or "").strip()
        name_s = (name or "").strip()
        singer_s = (singer or "").strip()
        quality_s = (quality or "320k").strip().lower()
        use_fallback = self.settings.enable_fallback if allow_fallback is None else allow_fallback

        if not song_id_s and not name_s:
            raise ValueError("Either 'id' or 'name' must be provided")

        dedup_key = (lx_source, song_id_s, name_s, singer_s, quality_s, use_fallback, base_url)
        loop = asyncio.get_running_loop()
        is_owner = False
        async with self._inflight_lock:
            fut = self._inflight.get(dedup_key)
            if fut is None:
                fut = loop.create_future()
                self._inflight[dedup_key] = fut
                is_owner = True

        if not is_owner:
            return dict(await asyncio.shield(fut))

        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(
                    executor,
                    lambda: self.resolve(
                        source=lx_source,
                        song_id=song_id_s,
                        name=name_s,
                        singer=singer_s,
                        album=album,
                        interval=interval,
                        quality=quality_s,
                        allow_fallback=use_fallback,
                        base_url=base_url,
                    ),
                ),
                timeout=self.settings.request_timeout_seconds + 2.0,
            )
            if not fut.done():
                fut.set_result(result)
            return dict(result)
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            async with self._inflight_lock:
                if self._inflight.get(dedup_key) is fut:
                    self._inflight.pop(dedup_key, None)

    def run_health_checks(self) -> list[dict[str, Any]]:
        """Run concurrent health checks on all built-in and custom providers."""
        providers_to_check: list[BaseProvider] = list(self._builtin_map.values())
        for custom_cfg in self.store.get_custom_providers():
            providers_to_check.append(CustomHttpProvider(custom_cfg, proxies=self.settings.proxies))

        results: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(providers_to_check)))) as pool:
            futs = [pool.submit(p.health_check) for p in providers_to_check]
            for fut in futs:
                try:
                    results.append(fut.result(timeout=10.0))
                except Exception as exc:
                    results.append({"id": "unknown", "name": "unknown", "ok": False, "latency_ms": 0, "detail": str(exc)})
        return results


# Backward-compatible alias
MusicDLResolver = PipelineResolver
