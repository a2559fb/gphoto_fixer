"""Discovery and parsing of Google Takeout ``*.json`` sidecar files."""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .constants import MEDIA_EXTENSIONS, SIDECAR_SUFFIXES, TRUNCATED_SIDECAR_MARKERS


@dataclass
class SidecarData:
    """Metadata recovered from a single Takeout JSON sidecar."""

    path: str
    title: Optional[str] = None
    taken_at: Optional[_dt.datetime] = None
    created_at: Optional[_dt.datetime] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    altitude: Optional[float] = None
    description: Optional[str] = None
    favorited: bool = False
    people: List[str] = field(default_factory=list)
    raw: Dict = field(default_factory=dict)

    @property
    def has_gps(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def best_datetime(self) -> Optional[_dt.datetime]:
        """Prefer the capture time, falling back to the creation time."""
        return self.taken_at or self.created_at


def _parse_timestamp(value) -> Optional[_dt.datetime]:
    """Convert a Takeout timestamp (epoch seconds, as a string) to datetime."""
    if value in (None, "", "0", 0):
        return None
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    try:
        return _dt.datetime.fromtimestamp(seconds)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_float(value) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # Takeout writes 0.0 for "unknown"; treat it as absent.
    if number == 0.0:
        return None
    return number


def _extract_people(payload: Dict) -> List[str]:
    people = payload.get("people")
    if not isinstance(people, list):
        return []
    names: List[str] = []
    for entry in people:
        if isinstance(entry, dict):
            name = entry.get("name")
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
    return names


def parse_sidecar(path: str) -> Optional[SidecarData]:
    """Read a Takeout JSON sidecar.

    Returns ``None`` when the file is not valid JSON or carries no usable
    metadata.  Both the single-object and the list-of-objects layouts are
    supported.
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None

    if isinstance(payload, list):
        # Some exports wrap the metadata in a single-element list.
        payload = next((item for item in payload if isinstance(item, dict)), None)
    if not isinstance(payload, dict):
        return None

    data = SidecarData(path=path, raw=payload)

    title = payload.get("title")
    if isinstance(title, str) and title.strip():
        data.title = title.strip()

    taken = payload.get("photoTakenTime")
    if isinstance(taken, dict):
        data.taken_at = _parse_timestamp(taken.get("timestamp"))

    created = payload.get("creationTime")
    if isinstance(created, dict):
        data.created_at = _parse_timestamp(created.get("timestamp"))

    # ``geoData`` is the user-edited location, ``geoDataExif`` the one embedded
    # in the original file.  Prefer the edited value, fall back to the EXIF one.
    for key in ("geoData", "geoDataExif"):
        geo = payload.get(key)
        if not isinstance(geo, dict):
            continue
        latitude = _parse_float(geo.get("latitude"))
        longitude = _parse_float(geo.get("longitude"))
        if latitude is None or longitude is None:
            continue
        if data.latitude is None or data.longitude is None:
            data.latitude = latitude
            data.longitude = longitude
            data.altitude = _parse_float(geo.get("altitude"))

    description = payload.get("description")
    if isinstance(description, str) and description.strip():
        data.description = description.strip()

    data.favorited = bool(payload.get("favorited"))
    data.people = _extract_people(payload)

    if data.best_datetime is None and not data.has_gps and not data.description:
        return None
    return data


# --------------------------------------------------------------------------
# Matching sidecars to media files
# --------------------------------------------------------------------------


def _strip_sidecar_suffix(filename: str) -> Optional[str]:
    """Return the media filename a sidecar name refers to, if recognisable."""
    lowered = filename.lower()
    for suffix in SIDECAR_SUFFIXES:
        if lowered.endswith(suffix):
            base = filename[: -len(suffix)]
            if base:
                return base
    # Truncated ``.supplemental-metadat`` style suffixes.
    for marker in TRUNCATED_SIDECAR_MARKERS:
        if lowered.endswith(marker):
            base = filename[: -len(marker)]
            if base:
                return base
    return None


def _looks_like_media(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in MEDIA_EXTENSIONS


def build_media_index(root: str) -> Dict[str, List[str]]:
    """Index every media file below ``root`` by lower-cased basename."""
    index: Dict[str, List[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for filename in filenames:
            if not _looks_like_media(filename):
                continue
            index.setdefault(filename.lower(), []).append(os.path.join(dirpath, filename))
    return index


def _resolve_candidate(
    base: str,
    directory: str,
    media_index: Dict[str, List[str]],
) -> Optional[str]:
    """Find the media file that ``base`` refers to."""
    # 1. Exact match in the same directory.
    direct = os.path.join(directory, base)
    if os.path.isfile(direct):
        return direct

    # 2. Exact match anywhere in the tree (Takeout sometimes splits folders).
    matches = media_index.get(base.lower())
    if matches:
        return matches[0]

    # 3. Google truncates long names, so the sidecar base may be a prefix of the
    #    real filename (or vice versa).  Prefer the longest common prefix.
    lowered = base.lower()
    best: Optional[str] = None
    best_score = 0
    for name, paths in media_index.items():
        if name.startswith(lowered) or lowered.startswith(name):
            score = min(len(name), len(lowered))
            if score > best_score:
                best_score = score
                best = paths[0]
    return best


def find_sidecars(root: str) -> Tuple[Dict[str, SidecarData], List[str]]:
    """Map media file paths to their sidecar metadata.

    Returns ``(mapping, unmatched_sidecars)`` where ``unmatched_sidecars`` lists
    JSON files that could not be associated with any media file.
    """
    media_index = build_media_index(root)
    mapping: Dict[str, SidecarData] = {}
    unmatched: List[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for filename in sorted(filenames):
            if not filename.lower().endswith(".json"):
                continue
            sidecar_path = os.path.join(dirpath, filename)
            base = _strip_sidecar_suffix(filename)
            if base is None:
                unmatched.append(sidecar_path)
                continue

            target = _resolve_candidate(base, dirpath, media_index)
            if target is None:
                unmatched.append(sidecar_path)
                continue

            data = parse_sidecar(sidecar_path)
            if data is None:
                unmatched.append(sidecar_path)
                continue

            existing = mapping.get(target)
            if existing is None:
                mapping[target] = data
            else:
                # Merge: keep the first non-empty value for every field.
                if existing.taken_at is None:
                    existing.taken_at = data.taken_at
                if existing.created_at is None:
                    existing.created_at = data.created_at
                if not existing.has_gps and data.has_gps:
                    existing.latitude = data.latitude
                    existing.longitude = data.longitude
                    existing.altitude = data.altitude
                if existing.description is None:
                    existing.description = data.description
                existing.favorited = existing.favorited or data.favorited
                if not existing.people:
                    existing.people = data.people

    return mapping, unmatched


def sidecar_paths_for(media_path: str) -> List[str]:
    """Return the sidecar files that belong to ``media_path``."""
    directory, filename = os.path.split(media_path)
    candidates: List[str] = []
    for suffix in SIDECAR_SUFFIXES:
        candidate = os.path.join(directory, filename + suffix)
        if os.path.isfile(candidate):
            candidates.append(candidate)
    return candidates
