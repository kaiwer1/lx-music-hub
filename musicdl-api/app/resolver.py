"""Resolver wrapping CharlesPikachu/musicdl with TTL caching, dedup, and fallback."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import concurrent.futures
import inspect
import logging
import threading
import time
from typing import Any, Optional

from .config import LX_SOURCE_CLIENT_MAP, Settings
from .matcher import (
    build_clean_search_keyword,
    extract_candidate,
    parse_duration_seconds,
    pick_best_candidate,
)

logger = logging.getLogger(__name__)

HIGH_CONFIDENCE_SCORE = 0.78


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


class MusicDLResolver:
    """Resolves playable audio URLs using CharlesPikachu/musicdl with cross-platform fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.cache = TTLCache(
            ttl_seconds=settings.cache_ttl_seconds,
            max_items=settings.cache_max_items,
        )
        self._inflight_lock = asyncio.Lock()
        self._inflight: dict[tuple[Any, ...], asyncio.Future[dict[str, Any]]] = {}

        self._musicdl_mod: Any = None
        self._musicdl_version: str = "unknown"
        self._registered_clients: list[str] = []
        self._load_musicdl_metadata()

    @property
    def available_clients(self) -> list[str]:
        return list(self._registered_clients)

    @property
    def musicdl_version(self) -> str:
        return self._musicdl_version

    def _load_musicdl_metadata(self) -> None:
        try:
            import musicdl as pkg  # type: ignore
            from musicdl import musicdl as musicdl_mod  # type: ignore

            self._musicdl_mod = musicdl_mod
            self._musicdl_version = getattr(pkg, "__version__", "installed")
        except Exception as exc:
            logger.warning("Failed to import musicdl package: %s", exc)
            return

        try:
            from musicdl.modules import MusicClientBuilder  # type: ignore

            registered = getattr(MusicClientBuilder, "REGISTERED_MODULES", {})
            if isinstance(registered, dict):
                self._registered_clients = list(registered.keys())
        except Exception as exc:
            logger.warning("Could not inspect MusicClientBuilder.REGISTERED_MODULES: %s", exc)

        if not self._registered_clients:
            self._registered_clients = list(
                dict.fromkeys([*LX_SOURCE_CLIENT_MAP.values(), *self.settings.fallback_clients])
            )

    def _is_client_available(self, client_name: str) -> bool:
        if not self._registered_clients:
            return True
        return client_name in self._registered_clients

    def _build_client_cfg(self, client_name: str) -> dict[str, dict[str, Any]]:
        cfg: dict[str, Any] = {
            "search_size_per_source": self.settings.search_size_per_source,
            "disable_print": True,
        }
        if client_name in self.settings.cookies_by_client:
            cfg["default_cookies"] = self.settings.cookies_by_client[client_name]
        if self.settings.proxies:
            cfg["proxies"] = self.settings.proxies
        return {client_name: cfg}

    def _instantiate_client(self, client_name: str) -> Any:
        if self._musicdl_mod is None:
            raise RuntimeError("musicdl is not installed or failed to import")

        music_client_cls = getattr(self._musicdl_mod, "MusicClient", None)
        if music_client_cls is None:
            raise RuntimeError("musicdl.MusicClient not found")

        init_cfg = self._build_client_cfg(client_name)
        try:
            sig = inspect.signature(music_client_cls.__init__)
            params = sig.parameters
            kwargs: dict[str, Any] = {"music_sources": [client_name]}
            if "init_music_clients_cfg" in params:
                kwargs["init_music_clients_cfg"] = init_cfg
            if "disable_print" in params:
                kwargs["disable_print"] = True
            return music_client_cls(**kwargs)
        except TypeError:
            pass

        try:
            return music_client_cls(
                music_sources=[client_name],
                init_music_clients_cfg={client_name: {"search_size_per_source": self.settings.search_size_per_source}},
            )
        except TypeError:
            return music_client_cls(music_sources=[client_name])

    def _search_single_client(self, client_name: str, keyword: str) -> list[dict[str, Any]]:
        if not keyword:
            return []
        try:
            client = self._instantiate_client(client_name)
            try:
                raw_results = client.search(keyword=keyword)
            except TypeError:
                raw_results = client.search(keyword)
        except Exception as exc:
            logger.warning("musicdl search failed for client=%s keyword=%r: %s", client_name, keyword, exc)
            return []

        items: list[Any] = []
        if isinstance(raw_results, dict):
            for source_items in raw_results.values():
                if isinstance(source_items, list):
                    items.extend(source_items)
        elif isinstance(raw_results, list):
            items.extend(raw_results)

        candidates: list[dict[str, Any]] = []
        for item in items:
            cand = extract_candidate(item, default_source=client_name)
            if cand is not None:
                candidates.append(cand)
        return candidates

    def _search_with_timeout(
        self,
        client_name: str,
        keyword: str,
        timeout_s: float,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Run a single client search with a hard wall-clock timeout without blocking on slow threads."""
        if timeout_s <= 0:
            return [], True
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="musicdl-pri")
        fut = pool.submit(self._search_single_client, client_name, keyword)
        try:
            result = fut.result(timeout=timeout_s)
            pool.shutdown(wait=False)
            return result, False
        except concurrent.futures.TimeoutError:
            logger.info("Primary search timed out after %.1fs for client=%s keyword=%r", timeout_s, client_name, keyword)
            pool.shutdown(wait=False, cancel_futures=True)
            return [], True
        except Exception as exc:
            logger.warning("Primary search errored for client=%s: %s", client_name, exc)
            pool.shutdown(wait=False, cancel_futures=True)
            return [], False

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
    ) -> dict[str, Any]:
        """Synchronously resolve a playable audio URL with 3.5s hedged primary + parallel fallback racing."""
        lx_source = (source or "").strip().lower()
        song_id = (song_id or "").strip()
        name = (name or "").strip()
        singer = (singer or "").strip()
        quality = (quality or "320k").strip().lower()
        use_fallback = self.settings.enable_fallback if allow_fallback is None else allow_fallback

        if not song_id and not name:
            raise ValueError("Either 'id' or 'name' must be provided")

        cache_key = (lx_source, song_id, name, singer, quality, use_fallback)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        expected_duration_s = parse_duration_seconds(interval)
        clean_keyword = build_clean_search_keyword(name, singer) if name else song_id
        clean_name_only = build_clean_search_keyword(name, "") if name else ""
        primary_client = LX_SOURCE_CLIENT_MAP.get(lx_source)

        deadline = time.monotonic() + self.settings.request_timeout_seconds
        tried_clients: set[str] = set()
        best_overall: Optional[dict[str, Any]] = None

        def _score_list(candidates: list[dict[str, Any]], client_name: str) -> Optional[dict[str, Any]]:
            is_primary = bool(primary_client and client_name == primary_client)
            return pick_best_candidate(
                candidates,
                expected_id=song_id if is_primary else "",
                expected_name=name,
                expected_singer=singer,
                expected_duration_s=expected_duration_s,
                is_same_platform=is_primary,
                requested_quality=quality,
                min_score=self.settings.min_match_score,
            )

        primary_pool: Optional[concurrent.futures.ThreadPoolExecutor] = None
        primary_fut: Optional[concurrent.futures.Future[list[dict[str, Any]]]] = None
        try:
            # Step 1: Launch primary platform and wait up to hedge_delay_seconds (3.5s)
            if primary_client and self._is_client_available(primary_client):
                tried_clients.add(primary_client)
                primary_pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="musicdl-pri",
                )
                primary_fut = primary_pool.submit(self._search_single_client, primary_client, clean_keyword)

                remaining = max(0.5, deadline - time.monotonic())
                wait_limit = (
                    min(self.settings.hedge_delay_seconds, remaining)
                    if (use_fallback and name)
                    else min(self.settings.primary_timeout_seconds, remaining)
                )
                done, _ = concurrent.futures.wait([primary_fut], timeout=wait_limit)

                if primary_fut in done:
                    try:
                        pri_candidates = primary_fut.result()
                    except Exception as exc:
                        logger.warning("Primary client=%s failed: %s", primary_client, exc)
                        pri_candidates = []
                    primary_fut = None
                    best_pri = _score_list(pri_candidates, primary_client)

                    # Secondary search with song name only if fallback is disabled and primary returned empty fast
                    if (
                        best_pri is None
                        and not pri_candidates
                        and not use_fallback
                        and clean_name_only
                        and clean_name_only != clean_keyword
                        and (deadline - time.monotonic()) > 2.0
                    ):
                        more_candidates, _ = self._search_with_timeout(
                            primary_client,
                            clean_name_only,
                            min(self.settings.primary_timeout_seconds, deadline - time.monotonic()),
                        )
                        best_pri = _score_list(more_candidates, primary_client)

                    if best_pri is not None:
                        if best_pri["_score"] >= HIGH_CONFIDENCE_SCORE:
                            result = self._format_result(best_pri, fallback_used=False)
                            self.cache.set(cache_key, result)
                            return result
                        best_overall = best_pri

            # Step 2: Staggered parallel fallback racing (4 clients per batch + still-running primary_fut)
            if use_fallback and name:
                fallback_queue = [
                    c for c in self.settings.fallback_clients
                    if c not in tried_clients and self._is_client_available(c)
                ]
                batch_size = 4
                for i in range(0, len(fallback_queue), batch_size):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.5:
                        logger.info("Deadline reached during fallback resolution for %r", clean_keyword)
                        break

                    batch = fallback_queue[i : i + batch_size]
                    for c in batch:
                        tried_clients.add(c)

                    batch_timeout = min(9.0, remaining)
                    batch_pool = concurrent.futures.ThreadPoolExecutor(
                        max_workers=len(batch),
                        thread_name_prefix="musicdl-fb",
                    )
                    active_futures: dict[concurrent.futures.Future[list[dict[str, Any]]], str] = {
                        batch_pool.submit(self._search_single_client, c, clean_keyword): c
                        for c in batch
                    }
                    if primary_fut is not None and primary_client:
                        active_futures[primary_fut] = primary_client

                    early_winner: Optional[dict[str, Any]] = None
                    early_winner_is_fb = True
                    try:
                        for fut in concurrent.futures.as_completed(list(active_futures.keys()), timeout=batch_timeout):
                            client_name = active_futures[fut]
                            if fut is primary_fut:
                                primary_fut = None
                            try:
                                candidates = fut.result()
                            except Exception as exc:
                                logger.warning("Client=%s raised: %s", client_name, exc)
                                continue

                            best_cand = _score_list(candidates, client_name)
                            if best_cand is None:
                                continue

                            is_fb = not (primary_client and client_name == primary_client)
                            if best_cand["_score"] >= HIGH_CONFIDENCE_SCORE:
                                early_winner = best_cand
                                early_winner_is_fb = is_fb
                                break

                            if best_overall is None or best_cand["_score"] > best_overall["_score"]:
                                best_overall = best_cand
                    except concurrent.futures.TimeoutError:
                        logger.info("Fallback batch %s timed out after %.1fs", batch, batch_timeout)
                    finally:
                        batch_pool.shutdown(wait=False, cancel_futures=True)

                    if early_winner is not None:
                        result = self._format_result(early_winner, fallback_used=early_winner_is_fb)
                        self.cache.set(cache_key, result)
                        return result
        finally:
            if primary_pool is not None:
                primary_pool.shutdown(wait=False, cancel_futures=True)

        if best_overall is not None:
            is_fb = bool(primary_client is None or best_overall.get("source") != primary_client)
            result = self._format_result(best_overall, fallback_used=is_fb)
            self.cache.set(cache_key, result)
            return result

        raise LookupError(f"No playable audio URL found for source={lx_source!r} name={name!r} id={song_id!r}")

    @staticmethod
    def _format_result(candidate: dict[str, Any], *, fallback_used: bool) -> dict[str, Any]:
        return {
            "url": candidate["download_url"],
            "matched_source": candidate.get("source", ""),
            "matched_name": candidate.get("song_name", ""),
            "matched_singer": candidate.get("singers", ""),
            "ext": candidate.get("ext", ""),
            "fallback_used": fallback_used,
            "score": candidate.get("_score", 0.0),
        }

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

        cache_key = (lx_source, song_id_s, name_s, singer_s, quality_s, use_fallback)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        loop = asyncio.get_running_loop()
        is_owner = False
        async with self._inflight_lock:
            fut = self._inflight.get(cache_key)
            if fut is None:
                fut = loop.create_future()
                self._inflight[cache_key] = fut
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
                if self._inflight.get(cache_key) is fut:
                    self._inflight.pop(cache_key, None)
