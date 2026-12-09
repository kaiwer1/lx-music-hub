"""Toggleable CharlesPikachu/musicdl fallback provider plugin."""

from __future__ import annotations

import concurrent.futures
import inspect
import logging
import time
from typing import Any, Optional

from ..config import LX_SOURCE_CLIENT_MAP, Settings
from ..matcher import (
    build_clean_search_keyword,
    extract_candidate,
    parse_duration_seconds,
    pick_best_candidate,
)
from ..store import StateStore
from .base import BaseProvider, ProviderResult, TrackQuery

logger = logging.getLogger(__name__)

HIGH_CONFIDENCE_SCORE = 0.78


class MusicDLFallbackProvider(BaseProvider):
    """Wraps CharlesPikachu/musicdl with 3.5s hedged primary + parallel batch fallback racing."""

    id = "musicdl_fallback"
    name = "musicdl 多平台并发兜底"
    kind = "fallback"

    def __init__(self, settings: Settings, store: StateStore) -> None:
        self.settings = settings
        self.store = store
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
        cookies_map = self.store.get_cookies_by_client()
        if client_name in cookies_map:
            cfg["default_cookies"] = cookies_map[client_name]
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
        if timeout_s <= 0:
            return [], True
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="musicdl-pri")
        fut = pool.submit(self._search_single_client, client_name, keyword)
        try:
            result = fut.result(timeout=timeout_s)
            pool.shutdown(wait=False)
            return result, False
        except concurrent.futures.TimeoutError:
            pool.shutdown(wait=False, cancel_futures=True)
            return [], True
        except Exception:
            pool.shutdown(wait=False, cancel_futures=True)
            return [], False

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        if self._musicdl_mod is None:
            return None

        lx_source = query.source.lower().strip()
        expected_duration_s = parse_duration_seconds(query.interval)
        clean_keyword = query.clean_keyword or (
            build_clean_search_keyword(query.name, query.singer) if query.name else query.song_id
        )
        clean_name_only = build_clean_search_keyword(query.name, "") if query.name else ""
        primary_client = LX_SOURCE_CLIENT_MAP.get(lx_source)

        deadline = query.deadline or (time.monotonic() + self.settings.request_timeout_seconds)
        tried_clients: set[str] = set()
        best_overall: Optional[dict[str, Any]] = None

        def _score_list(candidates: list[dict[str, Any]], client_name: str) -> Optional[dict[str, Any]]:
            is_primary = bool(primary_client and client_name == primary_client)
            return pick_best_candidate(
                candidates,
                expected_id=query.song_id if is_primary else "",
                expected_name=query.name,
                expected_singer=query.singer,
                expected_duration_s=expected_duration_s,
                is_same_platform=is_primary,
                requested_quality=query.quality,
                min_score=self.settings.min_match_score,
            )

        primary_pool: Optional[concurrent.futures.ThreadPoolExecutor] = None
        primary_fut: Optional[concurrent.futures.Future[list[dict[str, Any]]]] = None
        try:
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
                    if (query.allow_fallback and query.name)
                    else min(self.settings.primary_timeout_seconds, remaining)
                )
                done, _ = concurrent.futures.wait([primary_fut], timeout=wait_limit)

                if primary_fut in done:
                    try:
                        pri_candidates = primary_fut.result()
                    except Exception:
                        pri_candidates = []
                    primary_fut = None
                    best_pri = _score_list(pri_candidates, primary_client)

                    if (
                        best_pri is None
                        and not pri_candidates
                        and not query.allow_fallback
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
                            return self._to_result(best_pri, fallback_used=False)
                        best_overall = best_pri

            if query.allow_fallback and query.name:
                fallback_queue = [
                    c for c in self.settings.fallback_clients
                    if c not in tried_clients and self._is_client_available(c)
                ]
                batch_size = 4
                for i in range(0, len(fallback_queue), batch_size):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.5:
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
                            except Exception:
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
                        pass
                    finally:
                        batch_pool.shutdown(wait=False, cancel_futures=True)

                    if early_winner is not None:
                        return self._to_result(early_winner, fallback_used=early_winner_is_fb)
        finally:
            if primary_pool is not None:
                primary_pool.shutdown(wait=False, cancel_futures=True)

        if best_overall is not None:
            is_fb = bool(primary_client is None or best_overall.get("source") != primary_client)
            return self._to_result(best_overall, fallback_used=is_fb)
        return None

    @staticmethod
    def _to_result(candidate: dict[str, Any], *, fallback_used: bool) -> ProviderResult:
        return ProviderResult(
            url=candidate["download_url"],
            provider=candidate.get("source", "musicdl"),
            matched_name=candidate.get("song_name", ""),
            matched_singer=candidate.get("singers", ""),
            ext=candidate.get("ext", ""),
            score=float(candidate.get("_score", 0.0)),
            fallback_used=fallback_used,
        )

    def health_check(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": self._musicdl_mod is not None and len(self._registered_clients) > 0,
            "latency_ms": 0,
            "detail": f"musicdl {self._musicdl_version} ({len(self._registered_clients)} 客户端)"
            if self._musicdl_mod is not None
            else "musicdl 未安装",
        }
