"""Pure-Python track matching, trial-clip filtering, and quality scoring."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Optional

VARIANT_KEYWORDS: tuple[str, ...] = (
    "live",
    "现场",
    "翻唱",
    "cover",
    "dj",
    "remix",
    "伴奏",
    "纯音乐",
    "instrumental",
    "片段",
    "铃声",
    "加速",
    "降调",
    "升调",
    "电台版",
    "demo",
)

LOSSLESS_EXTS = {"flac", "wav", "ape", "alac", "dsf", "dff"}
HIGH_LOSSY_EXTS = {"mp3", "m4a", "aac", "ogg", "opus"}

_BALANCED_BRACKET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\([^()]*\)"),
    re.compile(r"（[^（）]*）"),
    re.compile(r"\[[^\[\]]*\]"),
    re.compile(r"【[^【】]*】"),
    re.compile(r"《[^《》]*》"),
    re.compile(r"<[^<>]*>"),
)
_KEEP_VERSION_KEYWORDS: tuple[str, ...] = (
    "live",
    "现场",
    "dj",
    "remix",
    "伴奏",
    "纯音乐",
    "instrumental",
    "翻唱",
    "cover",
    "acoustic",
    "unplugged",
)
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]+")
_LATIN_PATTERN = re.compile(r"[A-Za-z]+")
_PUNCT_PATTERN = re.compile(r"[^\w\u4e00-\u9fff\s]+")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_ARTIST_SPLIT_PATTERN = re.compile(
    r"\s*(?:/|、|&|,|，|;|；|\bfeat\.?\b|\bft\.?\b|\bvs\.?\b)\s*",
    flags=re.IGNORECASE,
)


def _strip_brackets(text: str, *, keep_version_tags: bool = False) -> str:
    """Iteratively strip same-type bracketed segments (handling nested pairs like (《...》...))."""
    def _replace(match: re.Match[str]) -> str:
        seg = match.group(0)
        if keep_version_tags and any(kw in seg.lower() for kw in _KEEP_VERSION_KEYWORDS):
            return seg
        return " "

    cleaned = text
    for _ in range(3):
        prev = cleaned
        for pat in _BALANCED_BRACKET_PATTERNS:
            cleaned = pat.sub(_replace, cleaned)
        if cleaned == prev:
            break
    return _WHITESPACE_PATTERN.sub(" ", cleaned).strip()


def build_clean_search_keyword(name: Optional[str], singer: Optional[str] = "") -> str:
    """Build a search-friendly keyword by stripping movie/OST subtitles and normalizing bilingual artist names."""
    raw_name = unicodedata.normalize("NFKC", str(name or "")).strip()
    if raw_name:
        cleaned_name = _strip_brackets(raw_name, keep_version_tags=True)
        if not cleaned_name:
            cleaned_name = raw_name
    else:
        cleaned_name = ""

    raw_singer = unicodedata.normalize("NFKC", str(singer or "")).strip()
    cleaned_singer = ""
    if raw_singer:
        first_artist = _ARTIST_SPLIT_PATTERN.split(raw_singer)[0].strip()
        if first_artist:
            if _CJK_PATTERN.search(first_artist) and _LATIN_PATTERN.search(first_artist):
                cjk_parts = _CJK_PATTERN.findall(first_artist)
                cleaned_singer = " ".join(cjk_parts).strip()
            else:
                cleaned_singer = first_artist

    return f"{cleaned_name} {cleaned_singer}".strip()


def parse_duration_seconds(value: Any) -> Optional[float]:
    """Parse duration like '04:15', '1:02:03', '255', or 255.0 into seconds."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = str(value).strip()
    if not text:
        return None
    if ":" in text:
        parts = text.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 2:
            total = nums[0] * 60 + nums[1]
            return total if total > 0 else None
        if len(nums) == 3:
            total = nums[0] * 3600 + nums[1] * 60 + nums[2]
            return total if total > 0 else None
        return None
    try:
        num = float(text)
        return num if num > 0 else None
    except ValueError:
        return None


def normalize_text(text: Optional[str], *, strip_brackets: bool = False) -> str:
    """NFKC normalize text, lowercase, optionally strip bracketed tags, collapse whitespace."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", str(text)).lower().strip()
    if strip_brackets:
        norm = _strip_brackets(norm, keep_version_tags=False)
    norm = _PUNCT_PATTERN.sub(" ", norm)
    norm = _WHITESPACE_PATTERN.sub(" ", norm).strip()
    return norm


def split_artists(text: Optional[str]) -> set[str]:
    """Split singer string into normalized artist tokens."""
    if not text:
        return set()
    raw = unicodedata.normalize("NFKC", str(text)).lower().strip()
    parts = _ARTIST_SPLIT_PATTERN.split(raw)
    result: set[str] = set()
    for part in parts:
        cleaned = normalize_text(part)
        if cleaned:
            result.add(cleaned)
    return result


def _get_field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _parse_int_optional(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = int(value)
        return num if num > 0 else None
    except (TypeError, ValueError):
        return None


def _is_http_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    lowered = url.strip().lower()
    return lowered.startswith("http://") or lowered.startswith("https://")


def extract_candidate(item: Any, default_source: str = "") -> Optional[dict[str, Any]]:
    """Defensively extract normalized candidate metadata from a musicdl SongInfo or dict."""
    if item is None:
        return None

    with_valid = _get_field(item, "with_valid_download_url", None)
    if with_valid is False:
        return None

    download_url = _get_field(item, "download_url", None)
    if not _is_http_url(download_url):
        return None

    identifier = _get_field(item, "identifier", None)
    if identifier is None:
        identifier = _get_field(item, "song_id", "")

    duration_s = parse_duration_seconds(_get_field(item, "duration_s", None))
    if duration_s is None:
        duration_s = parse_duration_seconds(_get_field(item, "duration", None))

    ext_raw = _get_field(item, "ext", "") or ""
    ext = str(ext_raw).lower().lstrip(".").strip()

    file_size_bytes = _parse_int_optional(_get_field(item, "file_size_bytes", None))
    source_raw = _get_field(item, "source", None) or default_source or ""

    return {
        "identifier": str(identifier).strip() if identifier is not None else "",
        "song_name": str(_get_field(item, "song_name", "") or "").strip(),
        "singers": str(_get_field(item, "singers", "") or "").strip(),
        "album": str(_get_field(item, "album", "") or "").strip(),
        "duration_s": duration_s,
        "download_url": str(download_url).strip(),
        "ext": ext,
        "file_size_bytes": file_size_bytes,
        "source": str(source_raw).strip(),
    }


def is_likely_trial_clip(
    candidate: dict[str, Any],
    expected_duration_s: Optional[float] = None,
) -> bool:
    """Detect likely 30-second VIP preview / broken tiny audio clips."""
    file_size_bytes = candidate.get("file_size_bytes")
    if isinstance(file_size_bytes, int) and 0 < file_size_bytes < 300_000:
        return True

    cand_dur = candidate.get("duration_s")
    if cand_dur is not None and expected_duration_s is not None:
        if expected_duration_s >= 90 and cand_dur < 45:
            return True

    return False


def _quality_bonus(candidate: dict[str, Any], requested_quality: str) -> float:
    """Compute a small tie-breaker bonus [0, 0.08] matching requested quality & graceful downgrade."""
    req = (requested_quality or "320k").lower().strip()
    ext = (candidate.get("ext") or "").lower()
    size_bytes = candidate.get("file_size_bytes") or 0
    duration_s = candidate.get("duration_s") or 0

    approx_kbps = 0.0
    if size_bytes > 0 and duration_s and duration_s > 0:
        approx_kbps = (size_bytes * 8.0) / (duration_s * 1000.0)

    is_lossless = ext in LOSSLESS_EXTS
    is_lossy = ext in HIGH_LOSSY_EXTS

    if req in {"flac24bit", "flac"}:
        if is_lossless:
            return 0.08 if req == "flac" or approx_kbps >= 1200 else 0.07
        if approx_kbps >= 250:
            return 0.04
        if is_lossy:
            return 0.02
        return 0.01

    if req == "320k":
        if is_lossy and approx_kbps >= 250:
            return 0.08
        if is_lossless:
            return 0.06
        if is_lossy:
            return 0.04
        return 0.01

    if is_lossy and 0 < approx_kbps < 220:
        return 0.08
    if is_lossy:
        return 0.06
    if is_lossless:
        return 0.04
    return 0.01


def _variant_mismatch_penalty(expected_name: str, candidate_name: str) -> float:
    exp_lower = unicodedata.normalize("NFKC", expected_name or "").lower()
    cand_lower = unicodedata.normalize("NFKC", candidate_name or "").lower()
    for kw in VARIANT_KEYWORDS:
        if kw in cand_lower and kw not in exp_lower:
            return 0.35
    return 0.0


def _title_similarity(expected_name: str, candidate_name: str) -> float:
    exp_full = normalize_text(expected_name, strip_brackets=False)
    cand_full = normalize_text(candidate_name, strip_brackets=False)
    if not exp_full or not cand_full:
        return 0.0
    if exp_full == cand_full:
        return 1.0

    ratio_full = SequenceMatcher(None, exp_full, cand_full).ratio()
    exp_stripped = normalize_text(expected_name, strip_brackets=True)
    cand_stripped = normalize_text(candidate_name, strip_brackets=True)
    if exp_stripped and cand_stripped:
        if exp_stripped == cand_stripped:
            return max(ratio_full, 0.92)
        ratio_stripped = SequenceMatcher(None, exp_stripped, cand_stripped).ratio()
        return max(ratio_full, ratio_stripped * 0.95)
    return ratio_full


def _artist_similarity(expected_singer: str, candidate_singer: str) -> float:
    if not expected_singer:
        return 0.5
    exp_set = split_artists(expected_singer)
    cand_set = split_artists(candidate_singer)
    if not exp_set or not cand_set:
        return 0.0
    if exp_set & cand_set:
        overlap = len(exp_set & cand_set) / max(len(exp_set), 1)
        return min(1.0, 0.8 + 0.2 * overlap)

    best = 0.0
    for e in exp_set:
        for c in cand_set:
            if e in c or c in e:
                best = max(best, 0.85)
            else:
                best = max(best, SequenceMatcher(None, e, c).ratio())
    return best


def score_candidate(
    candidate: dict[str, Any],
    *,
    expected_id: str = "",
    expected_name: str = "",
    expected_singer: str = "",
    expected_duration_s: Optional[float] = None,
    is_same_platform: bool = False,
    requested_quality: str = "320k",
) -> float:
    """Score a candidate track; >= 100 indicates exact same-platform ID match, < 0 indicates trial clip."""
    if is_likely_trial_clip(candidate, expected_duration_s):
        return -1.0

    q_bonus = _quality_bonus(candidate, requested_quality)
    cand_id = (candidate.get("identifier") or "").strip()
    exp_id = (expected_id or "").strip()

    if is_same_platform and exp_id and cand_id and cand_id.lower() == exp_id.lower():
        return 100.0 + q_bonus

    title_sim = _title_similarity(expected_name, candidate.get("song_name", ""))
    artist_sim = _artist_similarity(expected_singer, candidate.get("singers", ""))

    if expected_name:
        if expected_singer:
            base_score = 0.62 * title_sim + 0.30 * artist_sim
        else:
            base_score = 0.90 * title_sim
    else:
        return 0.0

    cand_dur = candidate.get("duration_s")
    if expected_duration_s is not None and cand_dur is not None:
        diff = abs(expected_duration_s - cand_dur)
        if diff <= 3:
            base_score += 0.08
        elif diff <= 8:
            base_score += 0.04
        elif diff > 30:
            base_score -= 0.20

    base_score -= _variant_mismatch_penalty(expected_name, candidate.get("song_name", ""))
    return round(base_score + q_bonus, 6)


def pick_best_candidate(
    candidates: list[dict[str, Any]],
    *,
    expected_id: str = "",
    expected_name: str = "",
    expected_singer: str = "",
    expected_duration_s: Optional[float] = None,
    is_same_platform: bool = False,
    requested_quality: str = "320k",
    min_score: float = 0.55,
) -> Optional[dict[str, Any]]:
    """Return the highest-scoring non-trial candidate meeting min_score, with '_score' attached."""
    best: Optional[dict[str, Any]] = None
    best_score = -1.0

    for cand in candidates:
        s = score_candidate(
            cand,
            expected_id=expected_id,
            expected_name=expected_name,
            expected_singer=expected_singer,
            expected_duration_s=expected_duration_s,
            is_same_platform=is_same_platform,
            requested_quality=requested_quality,
        )
        if s < min_score:
            continue
        if s > best_score:
            best_score = s
            best = dict(cand)
            best["_score"] = s

    return best
