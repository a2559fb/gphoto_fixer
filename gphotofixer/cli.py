"""Command line interface for the Google Photos Takeout Fixer."""

from __future__ import annotations

import argparse
import datetime as _dt
import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from . import __version__
from .constants import (
    CATEGORY_CAMERA,
    CATEGORY_OTHER,
    CATEGORY_SCREENSHOTS,
    CATEGORY_WEIXIN,
    DEFAULT_OTHER_FOLDER,
    MEDIA_EXTENSIONS,
    NON_MEDIA_EXTENSIONS,
)
from .metadata import exiftool_available, ffmpeg_available, read_metadata, write_metadata
from .organizer import cleanup_empty_dirs, organize, plan_moves
from .sidecar import find_sidecars
from .utils import format_exif_datetime, human_size, parse_date_from_name

# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------


class Reporter:
    """Minimal progress reporter that stays quiet unless asked to talk."""

    def __init__(self, verbose: bool = False, quiet: bool = False) -> None:
        self.verbose = verbose
        self.quiet = quiet

    def info(self, message: str) -> None:
        if not self.quiet:
            print(message)

    def detail(self, message: str) -> None:
        if self.verbose and not self.quiet:
            print(message)

    def warn(self, message: str) -> None:
        if not self.quiet:
            print(f"warning: {message}", file=sys.stderr)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def _iter_media(root: str) -> List[str]:
    """Collect every media file below ``root``."""
    found: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for filename in sorted(filenames):
            extension = os.path.splitext(filename)[1].lower()
            if extension in NON_MEDIA_EXTENSIONS:
                continue
            if extension in MEDIA_EXTENSIONS:
                found.append(os.path.join(dirpath, filename))
    return found


def command_fix(args: argparse.Namespace) -> int:
    """Write sidecar metadata and filename-derived dates into media files."""
    root = os.path.abspath(args.directory)
    if not os.path.isdir(root):
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    reporter = Reporter(verbose=args.verbose, quiet=args.quiet)
    reporter.info(f"Scanning {root} ...")

    sidecars, unmatched = find_sidecars(root)
    reporter.info(f"Found {len(sidecars)} media file(s) with sidecar metadata")

    media_files = _iter_media(root)
    reporter.info(f"Found {len(media_files)} media file(s) in total")

    stats: Dict[str, int] = {
        "sidecar": 0,
        "filename": 0,
        "already": 0,
        "skipped": 0,
        "failed": 0,
        "no_date": 0,
    }
    failures: List[Tuple[str, str]] = []

    for index, path in enumerate(media_files, start=1):
        sidecar = sidecars.get(path)
        taken_at: Optional[_dt.datetime] = None
        source = ""

        if sidecar is not None and sidecar.best_datetime is not None:
            taken_at = sidecar.best_datetime
            source = "sidecar"
        elif not args.no_filename_fallback:
            taken_at = parse_date_from_name(path)
            if taken_at is not None:
                source = "filename"

        if taken_at is None and (
            sidecar is None
            or (not sidecar.has_gps and not sidecar.description)
        ):
            stats["no_date"] += 1
            reporter.detail(f"  [{index}/{len(media_files)}] no date: {path}")
            continue

        result = write_metadata(
            path,
            taken_at=taken_at,
            latitude=sidecar.latitude if sidecar else None,
            longitude=sidecar.longitude if sidecar else None,
            altitude=sidecar.altitude if sidecar else None,
            description=sidecar.description if sidecar else None,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
        )

        if result.written:
            if source == "sidecar":
                stats["sidecar"] += 1
            elif source == "filename":
                stats["filename"] += 1
            else:
                stats["sidecar"] += 1
            stamp = format_exif_datetime(taken_at) if taken_at else "-"
            reporter.detail(f"  [{index}/{len(media_files)}] {result.status}: {path} ({stamp})")
        elif result.skipped:
            if "already present" in result.reason:
                stats["already"] += 1
            else:
                stats["skipped"] += 1
            reporter.detail(f"  [{index}/{len(media_files)}] skipped: {path} ({result.reason})")
        else:
            stats["failed"] += 1
            failures.append((path, result.reason))
            reporter.warn(f"{path}: {result.reason}")

    reporter.info("")
    reporter.info("Metadata summary")
    reporter.info(f"  written from sidecar : {stats['sidecar']}")
    reporter.info(f"  written from filename: {stats['filename']}")
    reporter.info(f"  already up to date   : {stats['already']}")
    reporter.info(f"  skipped (unsupported): {stats['skipped']}")
    reporter.info(f"  failed               : {stats['failed']}")
    reporter.info(f"  no date available    : {stats['no_date']}")
    if unmatched:
        reporter.info(f"  unmatched sidecars   : {len(unmatched)}")
    if args.dry_run:
        reporter.info("  (dry run - no files were modified)")

    if failures and args.verbose:
        reporter.info("")
        reporter.info("Failures")
        for path, reason in failures[:50]:
            reporter.info(f"  {path}: {reason}")

    return 1 if stats["failed"] else 0


def command_organize(args: argparse.Namespace) -> int:
    """Sort media files into category folders."""
    root = os.path.abspath(args.directory)
    if not os.path.isdir(root):
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    reporter = Reporter(verbose=args.verbose, quiet=args.quiet)
    output_dir = os.path.abspath(args.output) if args.output else None

    records = plan_moves(
        root,
        output_dir=output_dir,
        other_folder=args.other_folder,
        strip_suffixes=not args.keep_suffixes,
        in_place=args.in_place,
    )

    if not records:
        reporter.info("Nothing to organise.")
        return 0

    renamed = [record for record in records if record.renamed]
    if renamed:
        reporter.info(f"Removing manual download suffixes from {len(renamed)} file(s):")
        for record in renamed[:20]:
            reporter.info(f"  {os.path.basename(record.source)} -> {os.path.basename(record.destination)}")
        if len(renamed) > 20:
            reporter.info(f"  ... and {len(renamed) - 20} more")

    result = organize(
        root,
        output_dir=output_dir,
        other_folder=args.other_folder,
        strip_suffixes=not args.keep_suffixes,
        in_place=args.in_place,
        dry_run=args.dry_run,
        move=not args.copy,
    )

    reporter.info("")
    reporter.info("Organise summary")
    for category in (CATEGORY_SCREENSHOTS, CATEGORY_WEIXIN, CATEGORY_CAMERA, CATEGORY_OTHER):
        count = result.counts.get(category, 0)
        if count:
            folder = args.other_folder if category == CATEGORY_OTHER else category
            reporter.info(f"  {folder:<12}: {count}")
    reporter.info(f"  renamed      : {result.renamed_count}")
    if result.skipped:
        reporter.info(f"  skipped      : {len(result.skipped)}")
    if result.errors:
        reporter.info(f"  errors       : {len(result.errors)}")
        for path, reason in result.errors[:20]:
            reporter.warn(f"{path}: {reason}")
    if args.dry_run:
        reporter.info("  (dry run - no files were moved)")

    if args.cleanup_empty_dirs and not args.dry_run:
        removed = cleanup_empty_dirs(root)
        if removed:
            reporter.info(f"  removed {len(removed)} empty director(ies)")

    return 1 if result.errors else 0


def command_scan(args: argparse.Namespace) -> int:
    """Report what the tool would do, without touching anything."""
    root = os.path.abspath(args.directory)
    if not os.path.isdir(root):
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    reporter = Reporter(verbose=args.verbose, quiet=args.quiet)
    sidecars, unmatched = find_sidecars(root)
    media_files = _iter_media(root)

    with_sidecar = 0
    with_filename_date = 0
    without_date = 0
    total_size = 0

    for path in media_files:
        try:
            total_size += os.path.getsize(path)
        except OSError:
            pass
        sidecar = sidecars.get(path)
        if sidecar is not None and sidecar.best_datetime is not None:
            with_sidecar += 1
        elif parse_date_from_name(path) is not None:
            with_filename_date += 1
        else:
            without_date += 1

    records = plan_moves(
        root,
        output_dir=os.path.abspath(args.output) if args.output else None,
        other_folder=args.other_folder,
        strip_suffixes=not args.keep_suffixes,
        in_place=args.in_place,
    )
    counts: Dict[str, int] = {}
    for record in records:
        counts[record.category] = counts.get(record.category, 0) + 1

    reporter.info(f"Directory      : {root}")
    reporter.info(f"Media files    : {len(media_files)} ({human_size(total_size)})")
    reporter.info(f"Sidecars       : {len(sidecars)} matched, {len(unmatched)} unmatched")
    reporter.info("")
    reporter.info("Date sources")
    reporter.info(f"  from sidecar : {with_sidecar}")
    reporter.info(f"  from filename: {with_filename_date}")
    reporter.info(f"  none         : {without_date}")
    reporter.info("")
    reporter.info("Categories")
    for category in (CATEGORY_SCREENSHOTS, CATEGORY_WEIXIN, CATEGORY_CAMERA, CATEGORY_OTHER):
        count = counts.get(category, 0)
        if count:
            folder = args.other_folder if category == CATEGORY_OTHER else category
            reporter.info(f"  {folder:<12}: {count}")
    reporter.info(f"  manual suffixes to strip: {sum(1 for r in records if r.renamed)}")

    if args.verbose and unmatched:
        reporter.info("")
        reporter.info("Unmatched sidecars")
        for path in unmatched[:50]:
            reporter.info(f"  {path}")

    return 0


def command_verify(args: argparse.Namespace) -> int:
    """Check how many media files carry a usable capture date."""
    root = os.path.abspath(args.directory)
    if not os.path.isdir(root):
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    reporter = Reporter(verbose=args.verbose, quiet=args.quiet)
    media_files = _iter_media(root)
    ok = 0
    missing: List[str] = []

    for path in media_files:
        info = read_metadata(path)
        if info.get("datetime"):
            ok += 1
            reporter.detail(f"  ok: {path} ({info['datetime']})")
        else:
            missing.append(path)

    reporter.info(f"Checked {len(media_files)} media file(s)")
    reporter.info(f"  with capture date: {ok}")
    reporter.info(f"  missing          : {len(missing)}")
    if missing and args.verbose:
        reporter.info("")
        reporter.info("Files without a capture date")
        for path in missing[:100]:
            reporter.info(f"  {path}")

    return 0 if not missing else 1


# --------------------------------------------------------------------------
# Argument parsing
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gphoto-fixer",
        description=(
            "Restore Google Photos Takeout metadata into media files and sort "
            "them into category folders."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  gphoto-fixer scan ~/Takeout/Google\\ Photos\n"
            "  gphoto-fixer fix ~/Takeout/Google\\ Photos --dry-run\n"
            "  gphoto-fixer fix ~/Takeout/Google\\ Photos\n"
            "  gphoto-fixer organize ~/Takeout/Google\\ Photos -o ~/Pictures/Sorted\n"
            "  gphoto-fixer all ~/Takeout/Google\\ Photos -o ~/Pictures/Sorted\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("directory", help="directory containing the Takeout export")
        sub.add_argument("-v", "--verbose", action="store_true", help="print per-file details")
        sub.add_argument("-q", "--quiet", action="store_true", help="only print errors")

    scan = subparsers.add_parser("scan", help="report what would be done, change nothing")
    add_common(scan)
    scan.add_argument("-o", "--output", help="destination directory for the organise step")
    scan.add_argument(
        "--other-folder",
        default=DEFAULT_OTHER_FOLDER,
        help=f"folder name for uncategorised files (default: {DEFAULT_OTHER_FOLDER})",
    )
    scan.add_argument("--keep-suffixes", action="store_true", help="do not strip -00X suffixes")
    scan.add_argument("--in-place", action="store_true", help="organise inside the source directory")
    scan.set_defaults(func=command_scan)

    fix = subparsers.add_parser("fix", help="write metadata into media files")
    add_common(fix)
    fix.add_argument("--overwrite", action="store_true", help="replace existing metadata")
    fix.add_argument("--dry-run", action="store_true", help="show what would change")
    fix.add_argument(
        "--no-filename-fallback",
        action="store_true",
        help="do not infer dates from filenames",
    )
    fix.set_defaults(func=command_fix)

    org = subparsers.add_parser("organize", help="sort media files into category folders")
    add_common(org)
    org.add_argument("-o", "--output", help="destination directory (default: <directory>/organized)")
    org.add_argument(
        "--other-folder",
        default=DEFAULT_OTHER_FOLDER,
        help=f"folder name for uncategorised files (default: {DEFAULT_OTHER_FOLDER})",
    )
    org.add_argument("--keep-suffixes", action="store_true", help="do not strip -00X suffixes")
    org.add_argument("--in-place", action="store_true", help="organise inside the source directory")
    org.add_argument("--copy", action="store_true", help="copy instead of move")
    org.add_argument("--dry-run", action="store_true", help="show what would be moved")
    org.add_argument(
        "--cleanup-empty-dirs",
        action="store_true",
        help="remove directories left empty after moving",
    )
    org.set_defaults(func=command_organize)

    verify = subparsers.add_parser("verify", help="check which files carry a capture date")
    add_common(verify)
    verify.set_defaults(func=command_verify)

    all_cmd = subparsers.add_parser("all", help="run fix followed by organize")
    add_common(all_cmd)
    all_cmd.add_argument("-o", "--output", help="destination directory for the organise step")
    all_cmd.add_argument(
        "--other-folder",
        default=DEFAULT_OTHER_FOLDER,
        help=f"folder name for uncategorised files (default: {DEFAULT_OTHER_FOLDER})",
    )
    all_cmd.add_argument("--overwrite", action="store_true", help="replace existing metadata")
    all_cmd.add_argument("--keep-suffixes", action="store_true", help="do not strip -00X suffixes")
    all_cmd.add_argument("--in-place", action="store_true", help="organise inside the source directory")
    all_cmd.add_argument("--copy", action="store_true", help="copy instead of move")
    all_cmd.add_argument("--dry-run", action="store_true", help="show what would happen")
    all_cmd.add_argument(
        "--cleanup-empty-dirs",
        action="store_true",
        help="remove directories left empty after moving",
    )
    all_cmd.set_defaults(func=command_all)

    return parser


def command_all(args: argparse.Namespace) -> int:
    """Run the metadata fix, then organise the result."""
    fix_args = argparse.Namespace(
        directory=args.directory,
        verbose=args.verbose,
        quiet=args.quiet,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
        no_filename_fallback=False,
    )
    status = command_fix(fix_args)
    if status not in (0, 1):
        return status

    print()
    org_args = argparse.Namespace(
        directory=args.directory,
        verbose=args.verbose,
        quiet=args.quiet,
        output=args.output,
        other_folder=args.other_folder,
        keep_suffixes=args.keep_suffixes,
        in_place=args.in_place,
        copy=args.copy,
        dry_run=args.dry_run,
        cleanup_empty_dirs=args.cleanup_empty_dirs,
    )
    org_status = command_organize(org_args)
    return max(status, org_status)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entry point used by both the console script and ``python -m``."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, "command", None):
        parser.print_help()
        return 0

    if not args.quiet and args.command in ("fix", "all") and not ffmpeg_available():
        print(
            "note: ffmpeg was not found, video metadata will be skipped "
            "(install it with: pkg install ffmpeg)",
            file=sys.stderr,
        )

    if not args.quiet and args.command in ("fix", "all") and not exiftool_available():
        print(
            "note: exiftool was not found, HEIC/HEIF/AVIF, GIF, JPEG 2000 and raw "
            "metadata will be skipped (install it with: pkg install exiftool)",
            file=sys.stderr,
        )

    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
