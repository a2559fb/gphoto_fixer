"""Sort media files into category folders and clean manual download suffixes."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from .constants import (
    CATEGORY_CAMERA,
    CATEGORY_OTHER,
    CATEGORY_SCREENSHOTS,
    CATEGORY_WEIXIN,
    DEFAULT_OTHER_FOLDER,
    MEDIA_EXTENSIONS,
    NON_MEDIA_EXTENSIONS,
)
from .utils import categorise, category_folder, strip_manual_suffix, unique_path


@dataclass
class MoveRecord:
    """A single file move performed by the organiser."""

    source: str
    destination: str
    category: str
    renamed_from: Optional[str] = None

    @property
    def renamed(self) -> bool:
        return self.renamed_from is not None


@dataclass
class OrganizeResult:
    """Aggregate outcome of an organise run."""

    moves: List[MoveRecord] = field(default_factory=list)
    skipped: List[Tuple[str, str]] = field(default_factory=list)
    errors: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for move in self.moves:
            counts[move.category] = counts.get(move.category, 0) + 1
        return counts

    @property
    def renamed_count(self) -> int:
        return sum(1 for move in self.moves if move.renamed)


def _is_media(filename: str) -> bool:
    extension = os.path.splitext(filename)[1].lower()
    if extension in NON_MEDIA_EXTENSIONS:
        return False
    return extension in MEDIA_EXTENSIONS


def _is_inside(path: str, directory: str) -> bool:
    """Return ``True`` when ``path`` lives inside ``directory``."""
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(directory)]) == os.path.abspath(
            directory
        )
    except ValueError:
        return False


def plan_moves(
    root: str,
    output_dir: Optional[str] = None,
    other_folder: str = DEFAULT_OTHER_FOLDER,
    strip_suffixes: bool = True,
    in_place: bool = False,
) -> List[MoveRecord]:
    """Compute the moves needed to organise the library.

    When ``in_place`` is true the category folders are created inside ``root``;
    otherwise files are moved into ``output_dir``.
    """
    destination_root = root if in_place else (output_dir or os.path.join(root, "organized"))
    destination_root = os.path.abspath(destination_root)

    records: List[MoveRecord] = []
    reserved: Set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        # Never descend into the destination tree, otherwise a second run would
        # re-organise already sorted files.
        dirnames[:] = [
            name
            for name in dirnames
            if destination_root == os.path.abspath(root)
            or not _is_inside(os.path.join(dirpath, name), destination_root)
        ]
        for filename in sorted(filenames):
            if not _is_media(filename):
                continue
            source = os.path.join(dirpath, filename)
            if _is_inside(source, destination_root) and not in_place:
                continue

            stem, extension = os.path.splitext(filename)
            new_stem = stem
            renamed_from: Optional[str] = None
            if strip_suffixes:
                cleaned = strip_manual_suffix(stem)
                if cleaned:
                    new_stem = cleaned
                    renamed_from = filename

            category = categorise(new_stem + extension)
            folder = category_folder(category, other_folder)
            target_dir = os.path.join(destination_root, folder)
            target = unique_path(os.path.join(target_dir, new_stem + extension), reserved)
            reserved.add(target)

            records.append(
                MoveRecord(
                    source=source,
                    destination=target,
                    category=category,
                    renamed_from=renamed_from,
                )
            )

    return records


def apply_moves(
    records: List[MoveRecord],
    dry_run: bool = False,
    move: bool = True,
) -> OrganizeResult:
    """Execute the planned moves.

    ``move=False`` copies instead of moving, which is useful when the source is
    a read-only or removable volume.
    """
    result = OrganizeResult()
    for record in records:
        if os.path.abspath(record.source) == os.path.abspath(record.destination):
            result.skipped.append((record.source, "already in place"))
            continue
        if dry_run:
            result.moves.append(record)
            continue
        try:
            os.makedirs(os.path.dirname(record.destination), exist_ok=True)
            if move:
                shutil.move(record.source, record.destination)
            else:
                shutil.copy2(record.source, record.destination)
            result.moves.append(record)
        except (OSError, shutil.Error) as exc:
            result.errors.append((record.source, f"{type(exc).__name__}: {exc}"))
    return result


def organize(
    root: str,
    output_dir: Optional[str] = None,
    other_folder: str = DEFAULT_OTHER_FOLDER,
    strip_suffixes: bool = True,
    in_place: bool = False,
    dry_run: bool = False,
    move: bool = True,
) -> OrganizeResult:
    """Plan and apply the organisation step in one call."""
    records = plan_moves(
        root,
        output_dir=output_dir,
        other_folder=other_folder,
        strip_suffixes=strip_suffixes,
        in_place=in_place,
    )
    return apply_moves(records, dry_run=dry_run, move=move)


def cleanup_empty_dirs(root: str, dry_run: bool = False) -> List[str]:
    """Remove empty directories left behind after moving files out of ``root``."""
    removed: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        if os.path.abspath(dirpath) == os.path.abspath(root):
            continue
        try:
            if not os.listdir(dirpath):
                removed.append(dirpath)
                if not dry_run:
                    os.rmdir(dirpath)
        except OSError:
            continue
    return removed
