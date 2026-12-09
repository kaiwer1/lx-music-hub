"""Local NAS music directory provider and safe media path resolver."""

from __future__ import annotations

from pathlib import Path
import threading
import time
from typing import Any, Optional
import urllib.parse

from ..matcher import parse_duration_seconds, score_candidate
from .base import ALLOWED_AUDIO_EXTS, BaseProvider, ProviderResult, TrackQuery


def resolve_safe_media_path(base_dir: str | Path, rel_path: str) -> Optional[Path]:
    """Safely resolve a relative audio file path under base_dir, preventing path traversal."""
    if not rel_path:
        return None
    root = Path(base_dir).resolve()
    cleaned_rel = urllib.parse.unquote(rel_path).lstrip("/\\")
    if not cleaned_rel:
        return None
    try:
        candidate = (root / cleaned_rel).resolve()
    except (OSError, ValueError):
        return None

    if not candidate.is_relative_to(root):
        return None
    if candidate.suffix.lower() not in ALLOWED_AUDIO_EXTS:
        return None
    if not candidate.is_file():
        return None
    return candidate


def build_media_url(rel_path: str, *, base_url: str, api_key: str) -> str:
    """Build a playback URL for a local NAS audio file."""
    posix_rel = rel_path.replace("\\", "/").lstrip("/")
    encoded_rel = urllib.parse.quote(posix_rel, safe="/")
    root = (base_url or "").rstrip("/")
    url = f"{root}/media/{encoded_rel}"
    if api_key:
        url = f"{url}?key={urllib.parse.quote(api_key, safe='')}"
    return url


def _parse_filename_metadata(path: Path) -> tuple[str, str]:
    """Infer (song_name, singers) from filenames like '晴天 - 周杰伦.flac' or '周杰伦 - 晴天.mp3'."""
    stem = path.stem.strip()
    if " - " in stem:
        left, right = stem.split(" - ", 1)
        return left.strip(), right.strip()
    return stem, ""


class LocalLibraryProvider(BaseProvider):
    """Matches tracks against local audio files stored on the NAS."""

    id = "local_library"
    name = "NAS 本地曲库"
    kind = "local"

    def __init__(self, local_music_dir: str, scan_ttl_seconds: int = 60) -> None:
        self.root = Path(local_music_dir)
        self.scan_ttl_seconds = scan_ttl_seconds
        self._lock = threading.Lock()
        self._last_scan = 0.0
        self._index: list[dict[str, Any]] = []

    def invalidate_cache(self) -> None:
        with self._lock:
            self._last_scan = 0.0

    def _scan_files(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            if (now - self._last_scan) < self.scan_ttl_seconds and self._index:
                return list(self._index)

        items: list[dict[str, Any]] = []
        if self.root.is_dir():
            root_resolved = self.root.resolve()
            for path in root_resolved.rglob("*"):
                if not path.is_file() or path.suffix.lower() not in ALLOWED_AUDIO_EXTS:
                    continue
                try:
                    rel_path = path.relative_to(root_resolved).as_posix()
                    size_bytes = path.stat().st_size
                except OSError:
                    continue
                if size_bytes < 50_000:
                    continue
                song_name, singers = _parse_filename_metadata(path)
                items.append(
                    {
                        "rel_path": rel_path,
                        "song_name": song_name,
                        "singers": singers,
                        "ext": path.suffix.lower().lstrip("."),
                        "file_size_bytes": size_bytes,
                    }
                )

        with self._lock:
            self._index = items
            self._last_scan = now
        return list(items)

    def list_audio_files(self, limit: int = 200) -> list[dict[str, Any]]:
        files = self._scan_files()
        return [
            {
                "rel_path": item["rel_path"],
                "ext": item["ext"],
                "size_bytes": item["file_size_bytes"],
            }
            for item in files[:limit]
        ]

    def resolve(self, query: TrackQuery) -> Optional[ProviderResult]:
        if not query.name:
            return None
        files = self._scan_files()
        if not files:
            return None

        expected_duration_s = parse_duration_seconds(query.interval)
        best_item: Optional[dict[str, Any]] = None
        best_score = 0.0

        for item in files:
            # Try both 'song - singer' and 'singer - song' filename conventions
            variants = [(item["song_name"], item["singers"])]
            if item["singers"]:
                variants.append((item["singers"], item["song_name"]))

            for cand_name, cand_singer in variants:
                cand = {
                    "identifier": item["rel_path"],
                    "song_name": cand_name,
                    "singers": cand_singer,
                    "duration_s": None,
                    "ext": item["ext"],
                    # Local NAS files are never remote 30s VIP preview clips
                    "file_size_bytes": None,
                    "download_url": "http://local",
                }
                score = score_candidate(
                    cand,
                    expected_name=query.name,
                    expected_singer=query.singer,
                    expected_duration_s=expected_duration_s,
                    is_same_platform=False,
                    requested_quality=query.quality,
                )
                if score >= 0.80 and score > best_score:
                    best_score = score
                    best_item = {
                        **item,
                        "matched_name": cand_name,
                        "matched_singer": cand_singer,
                    }

        if best_item is None:
            return None

        url = build_media_url(best_item["rel_path"], base_url=query.base_url, api_key=query.api_key)
        return ProviderResult(
            url=url,
            provider="local_library",
            matched_name=best_item["matched_name"],
            matched_singer=best_item["matched_singer"],
            ext=best_item["ext"],
            score=best_score,
            fallback_used=False,
        )

    def health_check(self) -> dict[str, Any]:
        t0 = time.monotonic()
        exists = self.root.is_dir()
        files = self._scan_files() if exists else []
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "ok": exists,
            "latency_ms": elapsed_ms,
            "detail": f"{len(files)} 个本地音频文件" if exists else f"目录不存在: {self.root}",
        }
