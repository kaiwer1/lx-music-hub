"""Self-owned music provider plugins for musicdl-api."""

from .base import ALLOWED_AUDIO_EXTS, BaseProvider, ProviderResult, TrackQuery
from .custom_http import CustomHttpProvider
from .kuwo import KuwoDirectProvider
from .local_library import LocalLibraryProvider, resolve_safe_media_path
from .migu import MiguDirectProvider
from .musicdl_fallback import MusicDLFallbackProvider

__all__ = [
    "ALLOWED_AUDIO_EXTS",
    "BaseProvider",
    "CustomHttpProvider",
    "KuwoDirectProvider",
    "LocalLibraryProvider",
    "MiguDirectProvider",
    "MusicDLFallbackProvider",
    "ProviderResult",
    "TrackQuery",
    "resolve_safe_media_path",
]
