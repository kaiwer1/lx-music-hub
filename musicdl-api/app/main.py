"""FastAPI HTTP server exposing musicdl for LX Music custom source scripts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import hmac
import json
import logging
from pathlib import Path
import re
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from .config import LX_SOURCE_CLIENT_MAP, Settings, load_settings
from .resolver import MusicDLResolver

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("musicdl-lx-api")

APP_ROOT = Path(__file__).resolve().parent.parent
SOURCE_JS_TEMPLATE_PATH = APP_ROOT / "musicdl-lx-source.js"


class UrlRequestBody(BaseModel):
    source: str
    id: str = ""
    name: str = ""
    singer: str = ""
    album: str = ""
    interval: str = ""
    quality: str = "320k"
    fallback: Optional[bool] = None


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_resolver(request: Request) -> MusicDLResolver:
    return request.app.state.resolver


def _get_executor(request: Request) -> ThreadPoolExecutor:
    return request.app.state.executor


def verify_api_key(request: Request) -> None:
    """Verify X-API-Key header or ?key= query param when API_KEY is configured."""
    settings = _get_settings(request)
    if not settings.auth_enabled:
        return

    provided = request.headers.get("X-API-Key") or request.query_params.get("key") or ""
    if not provided or not hmac.compare_digest(provided, settings.api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    if settings.is_weak_api_key:
        logger.warning(
            "API_KEY is empty or set to the default placeholder! "
            "Set a strong random API_KEY before exposing this service to the internet."
        )
    resolver = MusicDLResolver(settings)
    executor = ThreadPoolExecutor(max_workers=settings.max_workers, thread_name_prefix="musicdl")
    app.state.settings = settings
    app.state.resolver = resolver
    app.state.executor = executor
    logger.info(
        "musicdl-lx-api started (musicdl=%s, fallback=%s, auth=%s, clients=%d)",
        resolver.musicdl_version,
        settings.enable_fallback,
        settings.auth_enabled,
        len(resolver.available_clients),
    )
    try:
        yield
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(
    title="musicdl-lx-api",
    version="1.1.0",
    description="HTTP API wrapper around CharlesPikachu/musicdl for LX Music custom sources",
    lifespan=lifespan,
)


@app.get("/health")
async def health(request: Request) -> dict:
    settings = _get_settings(request)
    resolver = _get_resolver(request)
    return {
        "status": "ok",
        "musicdl_version": resolver.musicdl_version,
        "available_clients": resolver.available_clients,
        "fallback_enabled": settings.enable_fallback,
        "auth_enabled": settings.auth_enabled,
    }


async def _handle_resolve(
    request: Request,
    *,
    source: str,
    song_id: str,
    name: str,
    singer: str,
    album: str,
    interval: str,
    quality: str,
    fallback: Optional[bool],
) -> dict:
    lx_source = (source or "").strip().lower()
    if lx_source not in LX_SOURCE_CLIENT_MAP and not name.strip():
        raise HTTPException(status_code=400, detail=f"Unsupported source: {source!r}")
    if not song_id.strip() and not name.strip():
        raise HTTPException(status_code=400, detail="Either 'id' or 'name' is required")

    resolver = _get_resolver(request)
    executor = _get_executor(request)
    try:
        resolved = await resolver.resolve_async(
            executor=executor,
            source=lx_source,
            song_id=song_id,
            name=name,
            singer=singer,
            album=album,
            interval=interval,
            quality=quality,
            allow_fallback=fallback,
        )
        return {
            "code": 0,
            "url": resolved["url"],
            "matched_source": resolved["matched_source"],
            "matched_name": resolved["matched_name"],
            "matched_singer": resolved["matched_singer"],
            "ext": resolved["ext"],
            "fallback_used": resolved["fallback_used"],
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Music resolution timed out") from exc
    except Exception as exc:
        logger.exception("Unexpected error resolving track")
        raise HTTPException(status_code=500, detail=f"Internal error: {exc}") from exc


@app.get("/api/v1/url", dependencies=[Depends(verify_api_key)])
async def resolve_url_get(
    request: Request,
    source: str = Query(..., description="LX platform code: wy, tx, kw, kg, mg"),
    id: str = Query("", description="Track ID / songmid / hash / copyrightId"),
    name: str = Query("", description="Track name"),
    singer: str = Query("", description="Artist name"),
    album: str = Query("", description="Album name"),
    interval: str = Query("", description="Track duration (e.g. 04:15)"),
    quality: str = Query("320k", description="Requested quality: 128k, 320k, flac, flac24bit"),
    fallback: Optional[bool] = Query(None, description="Override ENABLE_FALLBACK"),
) -> dict:
    return await _handle_resolve(
        request,
        source=source,
        song_id=id,
        name=name,
        singer=singer,
        album=album,
        interval=interval,
        quality=quality,
        fallback=fallback,
    )


@app.post("/api/v1/url", dependencies=[Depends(verify_api_key)])
async def resolve_url_post(request: Request, body: UrlRequestBody) -> dict:
    return await _handle_resolve(
        request,
        source=body.source,
        song_id=body.id,
        name=body.name,
        singer=body.singer,
        album=body.album,
        interval=body.interval,
        quality=body.quality,
        fallback=body.fallback,
    )


def _infer_base_url(request: Request, settings: Settings) -> str:
    internal = request.query_params.get("internal", "").strip().lower()
    if internal in {"1", "true", "yes"}:
        return "http://musicdl-api:9528"

    if settings.public_base_url:
        return settings.public_base_url

    proto = (request.headers.get("X-Forwarded-Proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or request.url.netloc).split(",")[0].strip()
    prefix = (request.headers.get("X-Forwarded-Prefix") or "").split(",")[0].strip().rstrip("/")
    if prefix and not prefix.startswith("/"):
        prefix = f"/{prefix}"

    if host:
        return f"{proto}://{host}{prefix}".rstrip("/")
    return str(request.base_url).rstrip("/")


def _render_custom_source_js(request: Request) -> PlainTextResponse:
    """Render musicdl-lx-source.js with LF line endings and injected API_BASE_URL, API_KEY, and @homepage."""
    if not SOURCE_JS_TEMPLATE_PATH.is_file():
        raise HTTPException(status_code=404, detail="musicdl-lx-source.js template not found")

    settings = _get_settings(request)
    base_url = _infer_base_url(request, settings)
    content = SOURCE_JS_TEMPLATE_PATH.read_text(encoding="utf-8-sig").replace("\r\n", "\n")

    content = re.sub(
        r"(\*\s*@homepage\s+).*",
        lambda m: f"{m.group(1)}{base_url}",
        content,
        count=1,
    )
    content = re.sub(
        r"""API_BASE_URL:\s*(?:'[^']*'|"[^"]*")""",
        lambda _m: f"API_BASE_URL: {json.dumps(base_url)}",
        content,
        count=1,
    )
    content = re.sub(
        r"""API_KEY:\s*(?:'[^']*'|"[^"]*")""",
        lambda _m: f"API_KEY: {json.dumps(settings.api_key)}",
        content,
        count=1,
    )

    return PlainTextResponse(
        content=content,
        media_type="application/javascript; charset=utf-8",
    )


@app.get("/source.js", dependencies=[Depends(verify_api_key)])
async def get_custom_source_js(request: Request) -> PlainTextResponse:
    """Serve musicdl-lx-source.js with API_BASE_URL and API_KEY pre-filled for LX Music online import."""
    return _render_custom_source_js(request)


@app.get("/s/{api_key}/musicdl-lx-source.js")
async def get_custom_source_js_path_auth(request: Request, api_key: str) -> PlainTextResponse:
    """Serve musicdl-lx-source.js at a clean .js URL without query parameters."""
    settings = _get_settings(request)
    if settings.auth_enabled:
        if not api_key or not hmac.compare_digest(api_key, settings.api_key):
            raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return _render_custom_source_js(request)
