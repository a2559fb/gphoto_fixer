"""Small, dependency-free helpers shared across the package."""

from __future__ import annotations

import datetime as _dt
import os
import re
import unicodedata
from typing import Iterable, Iterator, Optional, Sequence, Tuple

from .constants import (
    CAMERA_PREFIXES,
    CATEGORY_CAMERA,
    CATEGORY_OTHER,
    CATEGORY_SCREENSHOTS,
    CATEGORY_WEIXIN,
    DEFAULT_OTHER_FOLDER,
    EXIF_DATETIME_FORMAT,
    MANUAL_SUFFIX_PATTERN,
    SCREENSHOT_PREFIXES,
    WEIXIN_PREFIXES,
)

# --------------------------------------------------------------------------
# Filename date extraction
# --------------------------------------------------------------------------

# Ordered list of (compiled regex, builder).  The first match wins, so the
# most specific / most reliable patterns come first.
_DATE_PATTERNS: list[Tuple[re.Pattern[str], str]] = [
    # 20230115_123456  /  20230115-123456  /  20230115123456
    (re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_\-T ]?(\d{2})(\d{2})(\d{2})(?!\d)"), "ymdhms"),
    # 2023-01-15 12.34.56 / 2023_01_15-12-34-56
    (
        re.compile(
            r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})[T _-]+(\d{2})[-_.:](\d{2})[-_.:](\d{2})(?!\d)"
        ),
        "ymdhms",
    ),
    # 2023-01-15_12-34  (no seconds)
    (
        re.compile(r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})[T _-]+(\d{2})[-_.:](\d{2})(?!\d)"),
        "ymdhm",
    ),
    # 20230115_1234
    (re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_\-T ](\d{2})(\d{2})(?!\d)"), "ymdhm"),
    # 2023-01-15 / 2023_01_15 / 2023.01.15
    (re.compile(r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})(?!\d)"), "ymd"),
    # 20230115
    (re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"), "ymd"),
    # 15-01-2023 (day first, only when unambiguous separators are present)
    (re.compile(r"(?<!\d)(\d{2})[-_.](\d{2})[-_.](\d{4})(?!\d)"), "dmy"),
    # 2023-01 (year-month only)
    (re.compile(r"(?<!\d)(\d{4})[-_.](\d{2})(?![\d])"), "ym"),
]

#: Unix epoch / millisecond timestamps: 13 digits (ms) or 10 digits (s).
_EPOCH_MS_RE = re.compile(r"(?<!\d)(1[0-9]{12})(?!\d)")
_EPOCH_S_RE = re.compile(r"(?<!\d)(1[0-9]{9})(?!\d)")

#: ``IMG_20230115_123456`` style prefixes that should be stripped before the
#: generic patterns run, so that ``IMG_2023`` is not mistaken for a year.
_LEADING_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*[_\- ]*")

#: ``PXL_20230115_123456789`` - Pixel adds a millisecond field.
_PIXEL_RE = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_\-T ](\d{2})(\d{2})(\d{2})(\d{3})(?!\d)")

#: ``Screenshot_20230115-123456`` / ``Screenrecorder-2023-01-15-12-34-56-123``
_SCREENSHOT_RE = re.compile(
    r"(?<!\d)(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})[-_.T ]?(\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2})(?!\d)"
)

#: ``mmexport1673740800000`` - WeChat export timestamps.
_MMEXPORT_RE = re.compile(r"mmexport(\d{10,13})(?!\d)", re.IGNORECASE)

#: ``wx_camera_1673740800000``
_WXCAMERA_RE = re.compile(r"wx_camera_(\d{10,13})(?!\d)", re.IGNORECASE)

#: ``VID_20230115_123456_001`` - trailing sequence numbers.
_TRAILING_SEQ_RE = re.compile(r"[-_ ]\d{1,4}$")


def _build_datetime(
    year: int,
    month: int,
    day: int,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
) -> Optional[_dt.datetime]:
    """Return a datetime, or ``None`` when the components are not a real date."""
    if not (1970 <= year <= 2200):
        return None
    try:
        return _dt.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _from_epoch(value: str) -> Optional[_dt.datetime]:
    """Convert a 10- or 13-digit epoch string to a local datetime."""
    try:
        number = int(value)
    except ValueError:
        return None
    if len(value) >= 13:
        number //= 1000
    try:
        # Google Takeout timestamps are UTC; present them in local time so the
        # result matches what a phone gallery would show.
        return _dt.datetime.fromtimestamp(number)
    except (OverflowError, OSError, ValueError):
        return None


def parse_date_from_name(name: str) -> Optional[_dt.datetime]:
    """Best-effort extraction of a capture date from a filename.

    ``name`` may be a bare filename or a full path; only the stem is inspected.
    Returns ``None`` when no plausible date can be found.
    """
    stem = os.path.splitext(os.path.basename(name))[0]
    if not stem:
        return None

    # WeChat exports encode the timestamp as an epoch value.
    for pattern in (_MMEXPORT_RE, _WXCAMERA_RE):
        match = pattern.search(stem)
        if match:
            parsed = _from_epoch(match.group(1))
            if parsed:
                return parsed

    # Pixel-style names carry a trailing millisecond field.
    match = _PIXEL_RE.search(stem)
    if match:
        year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
        parsed = _build_datetime(year, month, day, hour, minute, second)
        if parsed:
            return parsed

    # Screenshot / screen-recorder names use a compact, separator-free layout.
    lowered = stem.lower()
    if lowered.startswith(SCREENSHOT_PREFIXES):
        match = _SCREENSHOT_RE.search(stem)
        if match:
            year, month, day, hour, minute, second = (int(g) for g in match.groups())
            parsed = _build_datetime(year, month, day, hour, minute, second)
            if parsed:
                return parsed

    # Strip a leading ``IMG_``/``VID_`` style token so the year is not confused
    # with a camera prefix, then try the generic patterns.
    candidates = [stem]
    stripped = _LEADING_TOKEN_RE.sub("", stem, count=1)
    if stripped and stripped != stem:
        candidates.append(stripped)

    for candidate in candidates:
        for pattern, kind in _DATE_PATTERNS:
            match = pattern.search(candidate)
            if not match:
                continue
            groups = [int(g) for g in match.groups()]
            if kind == "ymdhms":
                parsed = _build_datetime(*groups[:6])
            elif kind == "ymdhm":
                parsed = _build_datetime(*groups[:5])
            elif kind == "ymd":
                parsed = _build_datetime(*groups[:3])
            elif kind == "dmy":
                day, month, year = groups[:3]
                parsed = _build_datetime(year, month, day)
            elif kind == "ym":
                parsed = _build_datetime(groups[0], groups[1], 1)
            else:  # pragma: no cover - defensive
                parsed = None
            if parsed:
                return parsed

    # Bare epoch timestamps, e.g. ``1673740800000.jpg``.
    for pattern in (_EPOCH_MS_RE, _EPOCH_S_RE):
        match = pattern.search(stem)
        if match:
            parsed = _from_epoch(match.group(1))
            if parsed:
                return parsed

    return None


# --------------------------------------------------------------------------
# Manual download suffixes
# --------------------------------------------------------------------------


def strip_manual_suffix(stem: str) -> Optional[str]:
    """Remove a trailing ``-001`` style suffix from ``stem``.

    Returns the cleaned stem, or ``None`` when there is nothing to strip or the
    result would no longer look like a media filename.
    """
    match = _TRAILING_SEQ_RE.search(stem)
    if not match:
        return None
    cleaned = stem[: match.start()]
    if not cleaned:
        return None
    # A plain ``IMG_1234``/``VID_1234`` camera name is not a manually split
    # download.  The suffix convention applies to names that already contain a
    # timestamp/sequence, not to the camera's own numeric identifier.
    if cleaned.lower() in {"img", "vid", "dsc", "dscn", "mvi"}:
        return None
    # Refuse to strip when the remainder is only a date fragment, e.g. the
    # ``-01`` of ``2023-01``; such names are not manual-download suffixes.
    if re.fullmatch(r"\d{4}[-_.]\d{1,2}", stem):
        return None
    return cleaned


def has_manual_suffix(stem: str) -> bool:
    """Return ``True`` when ``stem`` ends with a manual-download suffix."""
    return strip_manual_suffix(stem) is not None


# --------------------------------------------------------------------------
# Categorisation
# --------------------------------------------------------------------------


def _normalise(name: str) -> str:
    """Lower-case and strip accents so prefix matching is predictable."""
    return unicodedata.normalize("NFKD", name).lower()


def categorise(filename: str) -> str:
    """Return the category folder name for ``filename``.

    Screenshots and screen recordings go to ``Screenshots``, WeChat exports to
    ``Weixin``, camera output to ``Camera`` and everything else to ``Others``.
    """
    stem = _normalise(os.path.splitext(os.path.basename(filename))[0])
    if not stem:
        return CATEGORY_OTHER

    # ``IMG_20230115_123456_001`` should still be recognised as camera output,
    # so compare against the stem with any manual suffix removed as well.
    candidates = [stem]
    cleaned = strip_manual_suffix(stem)
    if cleaned:
        candidates.append(cleaned)

    for candidate in candidates:
        if candidate.startswith(SCREENSHOT_PREFIXES):
            return CATEGORY_SCREENSHOTS
        if candidate.startswith(WEIXIN_PREFIXES):
            return CATEGORY_WEIXIN
        if candidate.startswith(CAMERA_PREFIXES):
            return CATEGORY_CAMERA
    return CATEGORY_OTHER


def category_folder(category: str, other_folder: str = DEFAULT_OTHER_FOLDER) -> str:
    """Map a category name to its destination folder name."""
    if category == CATEGORY_OTHER:
        return other_folder
    return category


# --------------------------------------------------------------------------
# Filesystem helpers
# --------------------------------------------------------------------------


def iter_files(root: str, follow_symlinks: bool = False) -> Iterator[str]:
    """Yield every regular file below ``root`` in a deterministic order."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
        dirnames.sort()
        for filename in sorted(filenames):
            yield os.path.join(dirpath, filename)


def unique_path(path: str, taken: Optional[set] = None) -> str:
    """Return ``path`` or a ``_dupN`` variant that does not exist yet."""
    if taken is None:
        taken = set()

    def _free(candidate: str) -> bool:
        return candidate not in taken and not os.path.exists(candidate)

    if _free(path):
        return path

    stem, ext = os.path.splitext(path)
    index = 1
    while True:
        candidate = f"{stem}_{index}{ext}"
        if _free(candidate):
            return candidate
        index += 1


def format_exif_datetime(value: _dt.datetime) -> str:
    """Format a datetime the way EXIF expects it."""
    return value.strftime(EXIF_DATETIME_FORMAT)


def format_offset(value: _dt.datetime) -> str:
    """Format a UTC offset as ``+HH:MM`` for EXIF offset tags."""
    offset = value.utcoffset()
    if offset is None:
        return "+00:00"
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def human_size(num_bytes: int) -> str:
    """Render a byte count in a compact human readable form."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"  # pragma: no cover - unreachable


def chunked(items: Sequence, size: int) -> Iterable[Sequence]:
    """Yield ``items`` in slices of at most ``size`` elements."""
    for start in range(0, len(items), size):
        yield items[start : start + size]
