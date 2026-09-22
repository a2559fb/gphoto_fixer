"""Write capture metadata into media files.

Images are handled with Pillow (pure Python, works on Termux).  Formats Pillow
cannot rewrite (HEIC/HEIF/AVIF, GIF, JPEG 2000, camera raw, ...) fall back to
``exiftool`` when it is installed.  Videos are handled with ``ffmpeg`` when it
is available.  Missing helpers never abort a run: the affected files are
reported as skipped.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .constants import (
    EXIF_DATETIME_FORMAT,
    GPS_ALT,
    GPS_ALT_REF,
    GPS_LAT,
    GPS_LAT_REF,
    GPS_LON,
    GPS_LON_REF,
    IMAGE_EXTENSIONS,
    RAW_READ_ONLY_EXTENSIONS,
    RAW_WRITABLE_EXTENSIONS,
    TAG_DATETIME,
    TAG_DATETIME_DIGITIZED,
    TAG_DATETIME_ORIGINAL,
    TAG_IMAGE_DESCRIPTION,
    TAG_OFFSET_TIME,
    TAG_OFFSET_TIME_DIGITIZED,
    TAG_OFFSET_TIME_ORIGINAL,
    TAG_SOFTWARE,
    VIDEO_EXTENSIONS,
)
from .utils import format_exif_datetime, format_offset

#: Marker written into the Software tag so re-runs are idempotent.
SOFTWARE_TAG = "GooglePhotosTakeoutFixer"

#: Extensions Pillow can actually write EXIF into.
_PILLOW_WRITABLE = frozenset({".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".tif", ".tiff"})

#: Extensions handled by ``exiftool`` when it is installed.  These are formats
#: Pillow either cannot open or cannot rewrite without losing image data.
_EXIFTOOL_WRITABLE = (
    frozenset(
        {
            ".heic",
            ".heif",
            ".hif",
            ".avif",
            ".avifs",
            ".gif",
            ".jxl",
            ".jp2",
            ".j2k",
            ".jpx",
            ".jpf",
            ".jph",
            ".jpm",
            ".apng",
            ".mpo",
            ".psd",
            ".psb",
            ".jxr",
            ".wdp",
            ".exv",
            ".flif",
            ".mng",
            ".jng",
        }
    )
    | RAW_WRITABLE_EXTENSIONS
)

#: Formats that have no EXIF container at all, so they are always skipped.
_NO_METADATA_SUPPORT = frozenset({".bmp", ".svg"}) | RAW_READ_ONLY_EXTENSIONS


@dataclass
class WriteResult:
    """Outcome of a metadata write attempt."""

    path: str
    written: bool = False
    skipped: bool = False
    reason: str = ""
    fields: Tuple[str, ...] = ()

    @property
    def status(self) -> str:
        if self.written:
            return "written"
        if self.skipped:
            return "skipped"
        return "failed"


# --------------------------------------------------------------------------
# EXIF helpers
# --------------------------------------------------------------------------


def _to_rational(value: float):
    """Convert a float to an ``IFDRational`` for GPS tags."""
    from PIL.TiffImagePlugin import IFDRational

    return IFDRational(value)


def _degrees_to_dms(value: float) -> Tuple:
    """Split a decimal degree value into (degrees, minutes, seconds)."""
    value = abs(value)
    degrees = int(value)
    minutes_float = (value - degrees) * 60
    minutes = int(minutes_float)
    seconds = round((minutes_float - minutes) * 60, 4)
    return (_to_rational(degrees), _to_rational(minutes), _to_rational(seconds))


def _existing_datetime(exif) -> Optional[str]:
    """Return an already-present capture datetime string, if any."""
    from PIL.ExifTags import IFD

    for tag in (TAG_DATETIME_ORIGINAL, TAG_DATETIME_DIGITIZED):
        value = exif.get_ifd(IFD.Exif).get(tag)
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = exif.get(TAG_DATETIME)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _has_gps(exif) -> bool:
    from PIL.ExifTags import IFD

    gps = exif.get_ifd(IFD.GPSInfo)
    return bool(gps.get(GPS_LAT) and gps.get(GPS_LON))


def _apply_exif(
    exif,
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    longitude: Optional[float],
    altitude: Optional[float],
    description: Optional[str],
    overwrite: bool,
) -> List[str]:
    """Populate ``exif`` in place and return the list of fields that changed."""
    from PIL.ExifTags import IFD

    changed: List[str] = []
    sub = exif.get_ifd(IFD.Exif)

    if taken_at is not None:
        stamp = format_exif_datetime(taken_at)
        offset = format_offset(taken_at)
        existing = _existing_datetime(exif)
        if existing is None or overwrite:
            exif[TAG_DATETIME] = stamp
            sub[TAG_DATETIME_ORIGINAL] = stamp
            sub[TAG_DATETIME_DIGITIZED] = stamp
            sub[TAG_OFFSET_TIME_ORIGINAL] = offset
            sub[TAG_OFFSET_TIME_DIGITIZED] = offset
            exif[TAG_OFFSET_TIME] = offset
            changed.append("datetime")

    if latitude is not None and longitude is not None:
        if overwrite or not _has_gps(exif):
            gps = exif.get_ifd(IFD.GPSInfo)
            gps[GPS_LAT_REF] = "N" if latitude >= 0 else "S"
            gps[GPS_LAT] = _degrees_to_dms(latitude)
            gps[GPS_LON_REF] = "E" if longitude >= 0 else "W"
            gps[GPS_LON] = _degrees_to_dms(longitude)
            if altitude is not None:
                gps[GPS_ALT_REF] = 0 if altitude >= 0 else 1
                gps[GPS_ALT] = _to_rational(abs(altitude))
            changed.append("gps")

    if description:
        if overwrite or not exif.get(TAG_IMAGE_DESCRIPTION):
            exif[TAG_IMAGE_DESCRIPTION] = description
            changed.append("description")

    if changed:
        exif[TAG_SOFTWARE] = SOFTWARE_TAG
    return changed


def _write_image(
    path: str,
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    longitude: Optional[float],
    altitude: Optional[float],
    description: Optional[str],
    overwrite: bool,
    dry_run: bool,
) -> WriteResult:
    """Write EXIF metadata into an image file."""
    from PIL import Image

    extension = os.path.splitext(path)[1].lower()

    try:
        with Image.open(path) as image:
            image.load()
            exif = image.getexif()
            changed = _apply_exif(
                exif, taken_at, latitude, longitude, altitude, description, overwrite
            )
            if not changed:
                return WriteResult(path, skipped=True, reason="metadata already present")

            if dry_run:
                return WriteResult(path, written=True, reason="dry-run", fields=tuple(changed))

            payload = exif.tobytes()
            save_kwargs: Dict = {"exif": payload}

            # Preserve the original encoding parameters where Pillow exposes them.
            if extension in (".jpg", ".jpeg", ".jpe", ".jfif"):
                save_kwargs["quality"] = "keep"
                save_kwargs["subsampling"] = "keep"
                save_kwargs["format"] = "JPEG"
            elif extension == ".png":
                save_kwargs["format"] = "PNG"
            elif extension == ".webp":
                save_kwargs["format"] = "WEBP"
                save_kwargs["quality"] = 95
            elif extension in (".tif", ".tiff"):
                save_kwargs["format"] = "TIFF"

            _atomic_save(image, path, save_kwargs)
    except Exception as exc:  # noqa: BLE001 - report, never abort the batch
        return WriteResult(path, reason=f"{type(exc).__name__}: {exc}")

    return WriteResult(path, written=True, fields=tuple(changed))


def _atomic_save(image, path: str, save_kwargs: Dict) -> None:
    """Save ``image`` to ``path`` via a temporary file in the same directory."""
    directory = os.path.dirname(os.path.abspath(path))
    handle, temp_path = tempfile.mkstemp(
        dir=directory, prefix=".gpf-", suffix=os.path.splitext(path)[1]
    )
    os.close(handle)
    try:
        image.save(temp_path, **save_kwargs)
        shutil.copystat(path, temp_path)
        os.replace(temp_path, path)
    except Exception:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise


# --------------------------------------------------------------------------
# exiftool fallback (HEIC/HEIF/AVIF, GIF, JPEG 2000, camera raw, ...)
# --------------------------------------------------------------------------

#: Tags read back from a file before deciding what still has to be written.
_EXIFTOOL_READ_TAGS = (
    "-DateTimeOriginal",
    "-CreateDate",
    "-ModifyDate",
    "-GPSLatitude",
    "-GPSLongitude",
    "-GPSAltitude",
    "-ImageDescription",
    "-Description",
    "-Software",
)


def exiftool_available() -> bool:
    """Return ``True`` when ``exiftool`` can be executed."""
    return shutil.which("exiftool") is not None


def _run_exiftool(arguments: List[str]) -> Tuple[int, str, str]:
    """Run ``exiftool`` with ``arguments`` and return (code, stdout, stderr)."""
    completed = subprocess.run(
        ["exiftool", *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    return (
        completed.returncode,
        completed.stdout.decode("utf-8", "replace"),
        completed.stderr.decode("utf-8", "replace"),
    )


def _is_unsupported_format_error(message: str) -> bool:
    """Return ``True`` when exiftool refused the container rather than the data.

    exiftool reports these as errors, but they mean "this file type cannot hold
    metadata", which is a skip rather than a failure.  Only the unambiguous
    "not yet supported" wording is matched: "Not a valid X" and "Format error"
    mean the file itself is wrong, which the caller should still see as a
    failure.
    """
    return "is not yet supported" in message.lower()


def _exiftool_read(path: str) -> Dict[str, object]:
    """Return the raw exiftool tags of ``path`` as a dict (empty on failure)."""
    code, stdout, _ = _run_exiftool(
        ["-j", "-s", "-n", "-charset", "filename=UTF8", *_EXIFTOOL_READ_TAGS, path]
    )
    if code != 0 or not stdout.strip():
        return {}
    try:
        payload = json.loads(stdout)
    except ValueError:
        return {}
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def _exiftool_existing(tags: Dict[str, object]) -> Tuple[bool, bool, bool]:
    """Return ``(has_datetime, has_gps, has_description)`` for read-back tags."""
    has_datetime = any(
        isinstance(tags.get(key), str) and str(tags[key]).strip()
        for key in ("DateTimeOriginal", "CreateDate", "ModifyDate")
    )
    has_gps = tags.get("GPSLatitude") is not None and tags.get("GPSLongitude") is not None
    has_description = any(
        isinstance(tags.get(key), str) and str(tags[key]).strip()
        for key in ("ImageDescription", "Description")
    )
    return has_datetime, has_gps, has_description


def _exiftool_arguments(
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    longitude: Optional[float],
    altitude: Optional[float],
    description: Optional[str],
    overwrite: bool,
    existing: Tuple[bool, bool, bool],
) -> Tuple[List[str], List[str]]:
    """Build the exiftool tag arguments and the list of fields they set."""
    has_datetime, has_gps, has_description = existing
    arguments: List[str] = []
    fields: List[str] = []

    if taken_at is not None and (overwrite or not has_datetime):
        stamp = format_exif_datetime(taken_at)
        offset = format_offset(taken_at)
        arguments += [
            f"-DateTimeOriginal={stamp}",
            f"-CreateDate={stamp}",
            f"-ModifyDate={stamp}",
            f"-OffsetTimeOriginal={offset}",
            f"-OffsetTimeDigitized={offset}",
            f"-OffsetTime={offset}",
        ]
        fields.append("datetime")

    if latitude is not None and longitude is not None and (overwrite or not has_gps):
        # Pass signed values *and* the reference tags: some writers (GIF) derive
        # the hemisphere from the value's sign and ignore the reference, while
        # others (HEIC/AVIF) need the reference to keep the sign.
        arguments += [
            f"-GPSLatitude={latitude}",
            f"-GPSLatitudeRef={'N' if latitude >= 0 else 'S'}",
            f"-GPSLongitude={longitude}",
            f"-GPSLongitudeRef={'E' if longitude >= 0 else 'W'}",
        ]
        if altitude is not None:
            arguments += [
                f"-GPSAltitude={altitude}",
                f"-GPSAltitudeRef={'Above' if altitude >= 0 else 'Below'}",
            ]
        fields.append("gps")

    if description and (overwrite or not has_description):
        arguments += [f"-ImageDescription={description}", f"-Description={description}"]
        fields.append("description")

    if fields:
        arguments.append(f"-Software={SOFTWARE_TAG}")
    return arguments, fields


def _write_with_exiftool(
    path: str,
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    longitude: Optional[float],
    altitude: Optional[float],
    description: Optional[str],
    overwrite: bool,
    dry_run: bool,
) -> WriteResult:
    """Write metadata into a file using ``exiftool``."""
    if not exiftool_available():
        return WriteResult(path, skipped=True, reason="exiftool not available")

    try:
        existing = _exiftool_existing(_exiftool_read(path))
    except OSError as exc:
        return WriteResult(path, reason=f"{type(exc).__name__}: {exc}")

    arguments, fields = _exiftool_arguments(
        taken_at, latitude, longitude, altitude, description, overwrite, existing
    )
    if not fields:
        return WriteResult(path, skipped=True, reason="metadata already present")

    if dry_run:
        return WriteResult(path, written=True, reason="dry-run", fields=tuple(fields))

    command = [
        "-overwrite_original",
        "-P",  # keep the original file modification time
        "-m",  # ignore minor warnings instead of failing the whole write
        "-charset",
        "filename=UTF8",
        *arguments,
        path,
    ]
    # ``-P`` restores the modification time at one-second resolution, so the
    # sub-second part is captured here and reapplied afterwards.
    try:
        original_times = (os.stat(path).st_atime, os.stat(path).st_mtime)
    except OSError:
        original_times = None

    try:
        code, _, stderr = _run_exiftool(command)
    except OSError as exc:
        return WriteResult(path, reason=f"{type(exc).__name__}: {exc}")

    if code != 0:
        detail = [line for line in stderr.strip().splitlines() if line.strip()]
        message = detail[-1] if detail else f"exiftool exited {code}"
        if _is_unsupported_format_error(message):
            # exiftool refuses some containers (raw JPEG 2000 codestreams, for
            # example) even though the extension is listed as writable.  That is
            # a format limitation, not a broken file, so report it as skipped.
            return WriteResult(path, skipped=True, reason=f"exiftool cannot write this file: {message}")
        return WriteResult(path, reason=f"exiftool: {message}")

    if original_times is not None:
        try:
            os.utime(path, original_times)
        except OSError:
            pass

    return WriteResult(path, written=True, fields=tuple(fields))


# --------------------------------------------------------------------------
# Video handling
# --------------------------------------------------------------------------


def ffmpeg_available() -> bool:
    """Return ``True`` when ``ffmpeg`` can be executed."""
    return shutil.which("ffmpeg") is not None


def _ffmpeg_datetime(value: _dt.datetime) -> str:
    """Format a datetime for the ``creation_time`` metadata key (UTC, ISO 8601)."""
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def _video_has_metadata(
    path: str,
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    description: Optional[str],
) -> bool:
    """Return ``True`` when every requested field is already present.

    ``ffmpeg`` rewrites the whole container on every run, so this check keeps
    repeated runs from touching files that are already up to date.
    """
    try:
        completed = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format_tags=creation_time:format_tags=location:format_tags=description",
                "-of",
                "json",
                path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError:
        return False
    if completed.returncode != 0:
        return False
    try:
        tags = json.loads(completed.stdout.decode("utf-8", "replace"))
    except ValueError:
        return False
    tags = tags.get("format", {}).get("tags", {}) or {}
    tags = {key.lower(): value for key, value in tags.items()}

    if taken_at is not None and not tags.get("creation_time"):
        return False
    if latitude is not None and not tags.get("location"):
        return False
    if description and not tags.get("description"):
        return False
    return True


def _write_video(
    path: str,
    taken_at: Optional[_dt.datetime],
    latitude: Optional[float],
    longitude: Optional[float],
    altitude: Optional[float],
    description: Optional[str],
    overwrite: bool,
    dry_run: bool,
) -> WriteResult:
    """Write metadata into a video container using ``ffmpeg``."""
    if taken_at is None and latitude is None and description is None:
        return WriteResult(path, skipped=True, reason="no metadata to write")

    if not ffmpeg_available():
        return WriteResult(path, skipped=True, reason="ffmpeg not available")

    if not overwrite and _video_has_metadata(path, taken_at, latitude, description):
        return WriteResult(path, skipped=True, reason="metadata already present")

    if dry_run:
        return WriteResult(path, written=True, reason="dry-run", fields=("video",))

    directory = os.path.dirname(os.path.abspath(path))
    handle, temp_path = tempfile.mkstemp(
        dir=directory, prefix=".gpf-", suffix=os.path.splitext(path)[1]
    )
    os.close(handle)
    os.unlink(temp_path)

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        path,
        "-map_metadata",
        "0",
        "-c",
        "copy",
    ]
    if taken_at is not None:
        stamp = _ffmpeg_datetime(taken_at)
        command += ["-metadata", f"creation_time={stamp}", "-metadata", f"date={stamp}"]
    if latitude is not None and longitude is not None:
        location = f"{latitude:+.6f}{longitude:+.6f}/"
        if altitude is not None:
            location += f"{altitude:.3f}"
        command += ["-metadata", f"location={location}"]
        command += ["-metadata", f"location-eng={location}"]
    if description:
        command += ["-metadata", f"description={description}"]
    command += ["-metadata", f"comment={SOFTWARE_TAG}"]
    command.append(temp_path)

    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", "replace").strip().splitlines()
            message = detail[-1] if detail else f"ffmpeg exited {completed.returncode}"
            return WriteResult(path, reason=f"ffmpeg: {message}")
        if not os.path.exists(temp_path) or os.path.getsize(temp_path) == 0:
            return WriteResult(path, reason="ffmpeg produced no output")
        shutil.copystat(path, temp_path)
        os.replace(temp_path, path)
    except OSError as exc:
        return WriteResult(path, reason=f"{type(exc).__name__}: {exc}")
    finally:
        if os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    return WriteResult(path, written=True, fields=("video",))


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------


def write_metadata(
    path: str,
    taken_at: Optional[_dt.datetime] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    altitude: Optional[float] = None,
    description: Optional[str] = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> WriteResult:
    """Write capture metadata into ``path``.

    ``overwrite`` replaces existing values; otherwise only missing fields are
    filled in.  Unsupported formats are reported as skipped rather than failed.
    """
    if not os.path.isfile(path):
        return WriteResult(path, reason="file not found")

    extension = os.path.splitext(path)[1].lower()
    if extension in _PILLOW_WRITABLE:
        return _write_image(
            path, taken_at, latitude, longitude, altitude, description, overwrite, dry_run
        )
    if extension in VIDEO_EXTENSIONS:
        return _write_video(
            path, taken_at, latitude, longitude, altitude, description, overwrite, dry_run
        )
    if extension in _EXIFTOOL_WRITABLE:
        return _write_with_exiftool(
            path, taken_at, latitude, longitude, altitude, description, overwrite, dry_run
        )
    if extension in _NO_METADATA_SUPPORT:
        if extension in RAW_READ_ONLY_EXTENSIONS:
            return WriteResult(
                path, skipped=True, reason=f"exiftool cannot write {extension} files"
            )
        return WriteResult(path, skipped=True, reason=f"format has no metadata support {extension}")
    if extension in IMAGE_EXTENSIONS:
        return WriteResult(path, skipped=True, reason=f"unsupported image format {extension}")
    return WriteResult(path, skipped=True, reason=f"unsupported format {extension}")


def _format_gps(latitude: float, longitude: float, altitude: Optional[float] = None) -> str:
    """Render decimal degrees as a compact ``31.200000, 121.400000`` string."""
    text = f"{latitude:.6f}, {longitude:.6f}"
    if altitude is not None:
        text += f" ({altitude:.1f}m)"
    return text


def _read_with_pillow(path: str) -> Dict[str, Optional[str]]:
    """Read capture datetime and GPS from an image Pillow understands."""
    result: Dict[str, Optional[str]] = {"datetime": None, "gps": None}
    try:
        from PIL import Image
        from PIL.ExifTags import IFD

        with Image.open(path) as image:
            exif = image.getexif()
            stamp = _existing_datetime(exif)
            if stamp:
                result["datetime"] = stamp
            gps = exif.get_ifd(IFD.GPSInfo)
            latitude = gps.get(GPS_LAT)
            longitude = gps.get(GPS_LON)
            if latitude is not None and longitude is not None:
                result["gps"] = _format_gps(
                    _dms_to_degrees(latitude, gps.get(GPS_LAT_REF)),
                    _dms_to_degrees(longitude, gps.get(GPS_LON_REF)),
                    _gps_altitude(gps),
                )
    except Exception:  # noqa: BLE001 - read-back is best effort
        pass
    return result


def _dms_to_degrees(value, reference) -> float:
    """Convert an EXIF GPS value (rational or DMS sequence) to decimal degrees."""
    if isinstance(value, (tuple, list)):
        parts = [float(part) for part in value]
        degrees = parts[0] if parts else 0.0
        minutes = parts[1] if len(parts) > 1 else 0.0
        seconds = parts[2] if len(parts) > 2 else 0.0
        result = degrees + minutes / 60 + seconds / 3600
    else:
        result = float(value)
    if isinstance(reference, bytes):
        reference = reference.decode("ascii", "replace")
    if isinstance(reference, str) and reference.strip().upper() in ("S", "W"):
        result = -result
    return result


def _gps_altitude(gps) -> Optional[float]:
    """Return the signed GPS altitude from a GPS IFD, if present."""
    value = gps.get(GPS_ALT)
    if value is None:
        return None
    try:
        altitude = float(value)
    except (TypeError, ValueError):
        return None
    # Pillow exposes the reference as a raw byte (b"\x01"), an int or a string.
    reference = gps.get(GPS_ALT_REF)
    if isinstance(reference, bytes):
        reference = reference[0] if reference else 0
    elif isinstance(reference, str):
        reference = reference.strip()
        reference = int(reference) if reference.isdigit() else reference
    if reference == 1:
        altitude = -altitude
    return altitude


def _read_with_exiftool(path: str) -> Dict[str, Optional[str]]:
    """Read capture datetime and GPS from any file exiftool understands."""
    result: Dict[str, Optional[str]] = {"datetime": None, "gps": None}
    try:
        tags = _exiftool_read(path)
    except OSError:
        return result

    for key in ("DateTimeOriginal", "CreateDate", "ModifyDate"):
        value = tags.get(key)
        if isinstance(value, str) and value.strip():
            result["datetime"] = value.strip()
            break

    latitude = tags.get("GPSLatitude")
    longitude = tags.get("GPSLongitude")
    if isinstance(latitude, (int, float)) and isinstance(longitude, (int, float)):
        altitude = tags.get("GPSAltitude")
        result["gps"] = _format_gps(
            float(latitude),
            float(longitude),
            float(altitude) if isinstance(altitude, (int, float)) else None,
        )
    return result


def _parse_iso6709(value: str) -> Optional[str]:
    """Parse an ISO 6709 location tag such as ``+37.774900-122.419400/``."""
    match = re.match(
        r"^([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)(?:([+-]\d+(?:\.\d+)?))?/?$",
        value.strip(),
    )
    if not match:
        return None
    latitude = float(match.group(1))
    longitude = float(match.group(2))
    text = f"{latitude:.6f}, {longitude:.6f}"
    if match.group(3) is not None:
        text += f" ({float(match.group(3)):.1f}m)"
    return text


def read_metadata(path: str) -> Dict[str, Optional[str]]:
    """Read back the capture datetime and GPS coordinates from a media file."""
    result: Dict[str, Optional[str]] = {"datetime": None, "gps": None}
    extension = os.path.splitext(path)[1].lower()

    if extension in _PILLOW_WRITABLE:
        result = _read_with_pillow(path)
    elif extension in _EXIFTOOL_WRITABLE and exiftool_available():
        result = _read_with_exiftool(path)
    elif extension in VIDEO_EXTENSIONS and ffmpeg_available():
        try:
            completed = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format_tags=creation_time:format_tags=location",
                    "-of",
                    "json",
                    path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            if completed.returncode == 0:
                payload = json.loads(completed.stdout.decode("utf-8", "replace"))
                tags = payload.get("format", {}).get("tags", {}) or {}
                tags = {key.lower(): value for key, value in tags.items()}
                if tags.get("creation_time"):
                    result["datetime"] = tags["creation_time"]
                if tags.get("location"):
                    result["gps"] = _parse_iso6709(tags["location"])
        except (OSError, ValueError):
            pass

    return result
