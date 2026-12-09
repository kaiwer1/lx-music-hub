"""Thread-safe persistent configuration, overrides, cookies, and live history store."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Optional
import uuid

from .config import LX_SOURCE_CLIENT_MAP, Settings
from .matcher import normalize_text

logger = logging.getLogger(__name__)

VALID_LX_SOURCES = ("wy", "tx", "kw", "kg", "mg")


def _default_providers(settings: Settings) -> dict[str, dict[str, Any]]:
    return {
        "local_library": {
            "enabled": settings.enable_local_library,
            "priority": 10,
            "label": "NAS 本地曲库自动匹配",
        },
        "kuwo_direct": {
            "enabled": True,
            "priority": 20,
            "label": "自有酷我直连插件 (kuwo.py)",
        },
        "migu_direct": {
            "enabled": True,
            "priority": 25,
            "label": "自有咪咕直连插件 (migu.py)",
        },
        "musicdl_fallback": {
            "enabled": settings.enable_musicdl_fallback,
            "priority": 50,
            "label": "musicdl 多平台并发兜底 (可关闭)",
        },
    }


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


class StateStore:
    """Manages provider switches, custom HTTP providers, cookies, single-track overrides, and recent resolve logs."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._state_path = Path(settings.data_dir) / "state.json"
        self._disk_writable = True

        self._providers: dict[str, dict[str, Any]] = _default_providers(settings)
        self._custom_providers: list[dict[str, Any]] = []
        self._cookies: dict[str, str] = {}
        self._overrides: list[dict[str, Any]] = []
        self._history: deque[dict[str, Any]] = deque(maxlen=50)

        # Seed initial cookies from environment variables
        for lx_src, client_name in LX_SOURCE_CLIENT_MAP.items():
            env_val = settings.cookies_by_client.get(client_name, "")
            if env_val:
                self._cookies[lx_src] = env_val

        self._load()

    def _load(self) -> None:
        if not self._state_path.is_file():
            self._save_locked()
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return

            saved_providers = raw.get("providers")
            if isinstance(saved_providers, dict):
                for pid, cfg in saved_providers.items():
                    if pid in self._providers and isinstance(cfg, dict):
                        if "enabled" in cfg:
                            self._providers[pid]["enabled"] = bool(cfg["enabled"])
                        if isinstance(cfg.get("priority"), (int, float)):
                            self._providers[pid]["priority"] = int(cfg["priority"])

            saved_custom = raw.get("custom_providers")
            if isinstance(saved_custom, list):
                self._custom_providers = [c for c in saved_custom if isinstance(c, dict)]

            saved_cookies = raw.get("cookies")
            if isinstance(saved_cookies, dict):
                for src, val in saved_cookies.items():
                    if src in VALID_LX_SOURCES and isinstance(val, str) and val.strip():
                        self._cookies[src] = val.strip()

            saved_overrides = raw.get("overrides")
            if isinstance(saved_overrides, list):
                self._overrides = [o for o in saved_overrides if isinstance(o, dict)]
        except Exception as exc:
            logger.warning("Failed to load %s: %s", self._state_path, exc)

    def _save_locked(self) -> None:
        if not self._disk_writable:
            return
        payload = {
            "providers": {
                k: {"enabled": v["enabled"], "priority": v["priority"]}
                for k, v in self._providers.items()
            },
            "custom_providers": self._custom_providers,
            "cookies": self._cookies,
            "overrides": self._overrides,
        }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self._state_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_path.replace(self._state_path)
        except Exception as exc:
            self._disk_writable = False
            logger.warning("State path %s is not writable, keeping changes in memory only: %s", self._state_path, exc)

    def get_providers(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._providers.items()}

    def update_providers(self, updates: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        with self._lock:
            for pid, cfg in updates.items():
                if pid not in self._providers or not isinstance(cfg, dict):
                    continue
                if "enabled" in cfg:
                    self._providers[pid]["enabled"] = bool(cfg["enabled"])
                if "priority" in cfg:
                    try:
                        self._providers[pid]["priority"] = max(1, min(999, int(cfg["priority"])))
                    except (TypeError, ValueError):
                        pass
            self._save_locked()
            return {k: dict(v) for k, v in self._providers.items()}

    def get_custom_providers(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._custom_providers]

    def upsert_custom_provider(self, item: dict[str, Any]) -> dict[str, Any]:
        url_template = str(item.get("url_template", "") or "").strip()
        if not (url_template.startswith("http://") or url_template.startswith("https://")):
            raise ValueError("url_template must start with http:// or https://")

        name = str(item.get("name", "") or "").strip()
        if not name:
            raise ValueError("name is required")

        raw_sources = item.get("sources") or list(VALID_LX_SOURCES)
        if isinstance(raw_sources, str):
            raw_sources = [s.strip().lower() for s in raw_sources.split(",") if s.strip()]
        sources = [s for s in raw_sources if s in VALID_LX_SOURCES] or list(VALID_LX_SOURCES)

        try:
            priority = max(1, min(999, int(item.get("priority", 15))))
        except (TypeError, ValueError):
            priority = 15

        try:
            timeout = max(2.0, min(30.0, float(item.get("timeout", 8.0))))
        except (TypeError, ValueError):
            timeout = 8.0

        method = str(item.get("method", "GET") or "GET").upper().strip()
        if method not in {"GET", "POST"}:
            method = "GET"

        headers = item.get("headers") if isinstance(item.get("headers"), dict) else {}
        clean_headers = {str(k): str(v) for k, v in headers.items() if str(k).strip()}

        pid = str(item.get("id", "") or "").strip() or f"custom_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": pid,
            "name": name,
            "enabled": bool(item.get("enabled", True)),
            "priority": priority,
            "sources": sources,
            "url_template": url_template,
            "method": method,
            "headers": clean_headers,
            "json_path": str(item.get("json_path", "data.url") or "data.url").strip(),
            "timeout": timeout,
            "redirect_as_url": bool(item.get("redirect_as_url", False)),
        }

        with self._lock:
            idx = next((i for i, cur in enumerate(self._custom_providers) if cur.get("id") == pid), None)
            if idx is not None:
                self._custom_providers[idx] = entry
            else:
                self._custom_providers.append(entry)
            self._save_locked()
        return dict(entry)

    def delete_custom_provider(self, provider_id: str) -> bool:
        with self._lock:
            before = len(self._custom_providers)
            self._custom_providers = [c for c in self._custom_providers if c.get("id") != provider_id]
            removed = len(self._custom_providers) < before
            if removed:
                self._save_locked()
            return removed

    def get_cookies_by_client(self) -> dict[str, str]:
        with self._lock:
            result: dict[str, str] = {}
            for lx_src, val in self._cookies.items():
                client_name = LX_SOURCE_CLIENT_MAP.get(lx_src)
                if client_name and val:
                    result[client_name] = val
            return result

    def get_cookie_for_source(self, lx_source: str) -> str:
        with self._lock:
            return self._cookies.get(lx_source, "")

    def get_masked_cookies(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                src: {
                    "set": bool(self._cookies.get(src)),
                    "preview": _mask_secret(self._cookies.get(src, "")),
                }
                for src in VALID_LX_SOURCES
            }

    def update_cookies(self, updates: dict[str, str]) -> dict[str, dict[str, Any]]:
        with self._lock:
            for src, val in updates.items():
                if src not in VALID_LX_SOURCES:
                    continue
                cleaned = str(val or "").strip()
                if cleaned:
                    self._cookies[src] = cleaned
                else:
                    self._cookies.pop(src, None)
            self._save_locked()
        return self.get_masked_cookies()

    def get_overrides(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._overrides]

    def add_override(self, item: dict[str, Any]) -> dict[str, Any]:
        mode = str(item.get("mode", "") or "").strip().lower()
        if mode not in {"url", "local_file", "keyword"}:
            raise ValueError("mode must be one of: url, local_file, keyword")

        value = str(item.get("value", "") or "").strip()
        if not value:
            raise ValueError("value is required")
        if mode == "url" and not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError("Fixed URL override must start with http:// or https://")

        match_source = str(item.get("match_source", "") or "").strip().lower()
        match_id = str(item.get("match_id", "") or "").strip()
        match_name = str(item.get("match_name", "") or "").strip()
        match_singer = str(item.get("match_singer", "") or "").strip()

        if not match_id and not match_name:
            raise ValueError("Either match_id or match_name must be provided")

        oid = str(item.get("id", "") or "").strip() or f"ovr_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": oid,
            "match_source": match_source,
            "match_id": match_id,
            "match_name": match_name,
            "match_singer": match_singer,
            "mode": mode,
            "value": value,
            "note": str(item.get("note", "") or "").strip(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with self._lock:
            self._overrides.insert(0, entry)
            self._save_locked()
        return dict(entry)

    def delete_override(self, override_id: str) -> bool:
        with self._lock:
            before = len(self._overrides)
            self._overrides = [o for o in self._overrides if o.get("id") != override_id]
            removed = len(self._overrides) < before
            if removed:
                self._save_locked()
            return removed

    def match_override(
        self,
        *,
        source: str,
        song_id: str = "",
        name: str = "",
        singer: str = "",
    ) -> Optional[dict[str, Any]]:
        norm_source = (source or "").strip().lower()
        norm_id = (song_id or "").strip().lower()
        norm_name = normalize_text(name)
        norm_singer = normalize_text(singer)

        with self._lock:
            overrides = list(self._overrides)

        for ovr in overrides:
            m_src = (ovr.get("match_source") or "").strip().lower()
            if m_src and m_src != norm_source:
                continue

            m_id = (ovr.get("match_id") or "").strip().lower()
            if m_id and norm_id and m_id == norm_id:
                return dict(ovr)

            m_name = normalize_text(ovr.get("match_name"))
            if m_name and norm_name and m_name == norm_name:
                m_singer = normalize_text(ovr.get("match_singer"))
                if not m_singer or not norm_singer or m_singer in norm_singer or norm_singer in m_singer:
                    return dict(ovr)

        return None

    def add_history(self, entry: dict[str, Any]) -> None:
        item = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **entry,
        }
        with self._lock:
            self._history.appendleft(item)

    def get_history(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._history]

    def get_public_state(self) -> dict[str, Any]:
        return {
            "providers": self.get_providers(),
            "custom_providers": self.get_custom_providers(),
            "cookies": self.get_masked_cookies(),
            "overrides": self.get_overrides(),
            "disk_writable": self._disk_writable,
        }
