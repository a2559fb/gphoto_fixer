"""Tests for metadata writing dispatch and the exiftool fallback."""

from __future__ import annotations

import datetime as _dt
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gphotofixer import metadata
from gphotofixer.constants import (
    IMAGE_EXTENSIONS,
    MEDIA_EXTENSIONS,
    RAW_EXTENSIONS,
    RAW_READ_ONLY_EXTENSIONS,
    RAW_WRITABLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
)
from gphotofixer.metadata import (
    _EXIFTOOL_WRITABLE,
    _NO_METADATA_SUPPORT,
    _PILLOW_WRITABLE,
    _is_unsupported_format_error,
    _parse_iso6709,
    _exiftool_arguments,
    _exiftool_existing,
    _format_gps,
    _gps_altitude,
    _dms_to_degrees,
    exiftool_available,
    ffmpeg_available,
    read_metadata,
    write_metadata,
)

TAKEN_AT = _dt.datetime(2023, 1, 15, 12, 34, 56)


class ExtensionCoverageTests(unittest.TestCase):
    def test_heic_family_is_writable(self):
        for extension in (".heic", ".heif", ".hif", ".avif", ".avifs"):
            self.assertIn(extension, _EXIFTOOL_WRITABLE, extension)

    def test_common_extra_formats_are_writable(self):
        for extension in (".gif", ".jxl", ".jp2", ".j2k", ".psd", ".mpo"):
            self.assertIn(extension, _EXIFTOOL_WRITABLE, extension)

    def test_raw_formats_are_writable(self):
        for extension in RAW_WRITABLE_EXTENSIONS:
            self.assertIn(extension, _EXIFTOOL_WRITABLE, extension)

    def test_read_only_raw_formats_are_skipped_not_failed(self):
        for extension in RAW_READ_ONLY_EXTENSIONS:
            self.assertNotIn(extension, _EXIFTOOL_WRITABLE, extension)
            self.assertIn(extension, _NO_METADATA_SUPPORT, extension)
            self.assertIn(extension, MEDIA_EXTENSIONS, extension)

    def test_raw_sets_partition_the_raw_extensions(self):
        self.assertEqual(
            RAW_WRITABLE_EXTENSIONS | RAW_READ_ONLY_EXTENSIONS, RAW_EXTENSIONS
        )
        self.assertEqual(RAW_WRITABLE_EXTENSIONS & RAW_READ_ONLY_EXTENSIONS, frozenset())

    def test_every_media_extension_has_exactly_one_write_path(self):
        paths = {
            "pillow": _PILLOW_WRITABLE,
            "exiftool": _EXIFTOOL_WRITABLE,
            "none": _NO_METADATA_SUPPORT,
            "video": VIDEO_EXTENSIONS,
        }
        covered = frozenset().union(*paths.values())
        self.assertEqual(covered, MEDIA_EXTENSIONS)
        for name, extensions in paths.items():
            for other, others in paths.items():
                if name < other:
                    self.assertEqual(extensions & others, frozenset(), f"{name}/{other}")

    def test_pillow_and_exiftool_sets_do_not_overlap(self):
        self.assertEqual(_PILLOW_WRITABLE & _EXIFTOOL_WRITABLE, frozenset())

    def test_new_formats_are_media(self):
        for extension in (".heic", ".avif", ".gif", ".jxl", ".jp2", ".dng", ".cr3", ".raf"):
            self.assertIn(extension, MEDIA_EXTENSIONS, extension)

    def test_image_extensions_include_new_formats(self):
        for extension in (".jxl", ".jp2", ".gif", ".avifs", ".hif"):
            self.assertIn(extension, IMAGE_EXTENSIONS, extension)


class ReadmeCoverageTests(unittest.TestCase):
    """Keep the documented extension lists in step with the code."""

    def _documented(self) -> dict:
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md"
        )
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        section = text.split("## Recognised formats", 1)[1]
        blocks = re.findall(r"- \*\*(.+?)\*\* —(.*?)(?=\n- \*\*|\Z)", section, re.S)
        return {
            label: set(re.findall(r"`(\.[a-z0-9]+)`", body)) for label, body in blocks
        }

    def test_documented_extensions_match_constants(self):
        documented = self._documented()
        self.assertEqual(documented["Images"], set(IMAGE_EXTENSIONS))
        self.assertEqual(documented["Camera raw"], set(RAW_EXTENSIONS))
        self.assertEqual(documented["Video"], set(VIDEO_EXTENSIONS))
        self.assertEqual(documented["No metadata support"], {".bmp", ".svg"})


class ExiftoolArgumentTests(unittest.TestCase):
    def test_datetime_arguments(self):
        arguments, fields = _exiftool_arguments(
            TAKEN_AT, None, None, None, None, False, (False, False, False)
        )
        self.assertEqual(fields, ["datetime"])
        self.assertIn("-DateTimeOriginal=2023:01:15 12:34:56", arguments)
        self.assertIn("-CreateDate=2023:01:15 12:34:56", arguments)
        self.assertIn("-ModifyDate=2023:01:15 12:34:56", arguments)
        self.assertIn("-Software=GooglePhotosTakeoutFixer", arguments)

    def test_positive_gps_uses_north_east(self):
        arguments, fields = _exiftool_arguments(
            None, 31.2, 121.4, 12.5, None, False, (False, False, False)
        )
        self.assertEqual(fields, ["gps"])
        self.assertIn("-GPSLatitude=31.2", arguments)
        self.assertIn("-GPSLatitudeRef=N", arguments)
        self.assertIn("-GPSLongitude=121.4", arguments)
        self.assertIn("-GPSLongitudeRef=E", arguments)
        self.assertIn("-GPSAltitude=12.5", arguments)
        self.assertIn("-GPSAltitudeRef=Above", arguments)

    def test_negative_gps_keeps_sign_and_sets_refs(self):
        arguments, _ = _exiftool_arguments(
            None, -33.8688, -151.2093, -7.25, False, False, (False, False, False)
        )
        # Signed values are required: GIF derives the hemisphere from the sign.
        self.assertIn("-GPSLatitude=-33.8688", arguments)
        self.assertIn("-GPSLatitudeRef=S", arguments)
        self.assertIn("-GPSLongitude=-151.2093", arguments)
        self.assertIn("-GPSLongitudeRef=W", arguments)
        self.assertIn("-GPSAltitude=-7.25", arguments)
        self.assertIn("-GPSAltitudeRef=Below", arguments)

    def test_description_arguments(self):
        arguments, fields = _exiftool_arguments(
            None, None, None, None, "hello", False, (False, False, False)
        )
        self.assertEqual(fields, ["description"])
        self.assertIn("-ImageDescription=hello", arguments)
        self.assertIn("-Description=hello", arguments)

    def test_existing_metadata_is_preserved(self):
        arguments, fields = _exiftool_arguments(
            TAKEN_AT, 31.2, 121.4, 12.5, "hello", False, (True, True, True)
        )
        self.assertEqual(fields, [])
        self.assertEqual(arguments, [])

    def test_overwrite_replaces_existing_metadata(self):
        _, fields = _exiftool_arguments(
            TAKEN_AT, 31.2, 121.4, 12.5, "hello", True, (True, True, True)
        )
        self.assertEqual(fields, ["datetime", "gps", "description"])

    def test_partial_existing_metadata_only_fills_gaps(self):
        _, fields = _exiftool_arguments(
            TAKEN_AT, 31.2, 121.4, 12.5, "hello", False, (True, False, True)
        )
        self.assertEqual(fields, ["gps"])

    def test_no_arguments_when_nothing_to_write(self):
        arguments, fields = _exiftool_arguments(None, None, None, None, None, False, (False, False, False))
        self.assertEqual(fields, [])
        self.assertEqual(arguments, [])


class ExiftoolExistingTests(unittest.TestCase):
    def test_empty_tags(self):
        self.assertEqual(_exiftool_existing({}), (False, False, False))

    def test_full_tags(self):
        tags = {
            "DateTimeOriginal": "2023:01:15 12:34:56",
            "GPSLatitude": 31.2,
            "GPSLongitude": 121.4,
            "ImageDescription": "hello",
        }
        self.assertEqual(_exiftool_existing(tags), (True, True, True))

    def test_blank_strings_are_not_metadata(self):
        tags = {"DateTimeOriginal": "   ", "ImageDescription": ""}
        self.assertEqual(_exiftool_existing(tags), (False, False, False))

    def test_latitude_without_longitude_is_not_gps(self):
        self.assertEqual(_exiftool_existing({"GPSLatitude": 31.2}), (False, False, False))

    def test_xmp_description_counts(self):
        self.assertEqual(_exiftool_existing({"Description": "x"}), (False, False, True))


class GpsFormattingTests(unittest.TestCase):
    def test_decimal_degrees(self):
        self.assertEqual(_format_gps(31.2, 121.4), "31.200000, 121.400000")

    def test_altitude_is_appended(self):
        self.assertEqual(_format_gps(31.2, 121.4, 12.5), "31.200000, 121.400000 (12.5m)")

    def test_dms_tuple_to_degrees(self):
        self.assertAlmostEqual(_dms_to_degrees((31.0, 12.0, 0.0), "N"), 31.2, places=6)

    def test_southern_and_western_refs_are_negative(self):
        self.assertAlmostEqual(_dms_to_degrees((33.0, 52.0, 7.68), "S"), -33.8688, places=4)
        self.assertAlmostEqual(_dms_to_degrees((151.0, 12.0, 33.48), "W"), -151.2093, places=4)

    def test_bytes_reference_is_accepted(self):
        self.assertAlmostEqual(_dms_to_degrees((31.0, 12.0, 0.0), b"S"), -31.2, places=6)

    def test_altitude_reference_byte_marks_below_sea_level(self):
        self.assertEqual(_gps_altitude({6: 7.25, 5: b"\x01"}), -7.25)

    def test_altitude_reference_int_marks_below_sea_level(self):
        self.assertEqual(_gps_altitude({6: 7.25, 5: 1}), -7.25)

    def test_altitude_above_sea_level(self):
        self.assertEqual(_gps_altitude({6: 7.25, 5: b"\x00"}), 7.25)

    def test_missing_altitude(self):
        self.assertIsNone(_gps_altitude({}))


class UnsupportedFormatErrorTests(unittest.TestCase):
    def test_matches_not_yet_supported(self):
        self.assertTrue(
            _is_unsupported_format_error("Error: Writing of J2C files is not yet supported")
        )

    def test_ignores_broken_file_errors(self):
        for message in (
            "Error: Not a valid JP2 (looks more like a TXT)",
            "Error: Format error in file",
            "Error: Truncated JPEG 2000 box",
        ):
            self.assertFalse(_is_unsupported_format_error(message), message)


class DispatchTests(unittest.TestCase):
    def test_missing_file_fails(self):
        result = write_metadata("/nonexistent/IMG_0001.heic")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.reason, "file not found")

    def test_bmp_is_reported_as_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "IMG_0001.bmp")
            with open(path, "wb") as handle:
                handle.write(b"BM")
            result = write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(result.skipped)
            self.assertIn("no metadata support", result.reason)

    def test_unknown_extension_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "notes.xyz")
            with open(path, "wb") as handle:
                handle.write(b"x")
            result = write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(result.skipped)
            self.assertIn("unsupported format", result.reason)

    def test_exiftool_formats_skip_when_unavailable(self):
        real_which = shutil.which
        metadata.shutil.which = lambda name, *a, **k: (
            None if name == "exiftool" else real_which(name, *a, **k)
        )
        try:
            self.assertFalse(exiftool_available())
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "IMG_0001.heic")
                with open(path, "wb") as handle:
                    handle.write(b"\x00" * 16)
                result = write_metadata(path, taken_at=TAKEN_AT)
                self.assertTrue(result.skipped)
                self.assertEqual(result.reason, "exiftool not available")
        finally:
            metadata.shutil.which = real_which

    def test_read_only_raw_is_reported_as_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "IMG_0001.cr3")
            with open(path, "wb") as handle:
                handle.write(b"\x00" * 16)
            result = write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(result.skipped)
            self.assertEqual(result.reason, "exiftool cannot write .cr3 files")

    def test_read_metadata_of_missing_file_is_empty(self):
        self.assertEqual(
            read_metadata("/nonexistent/IMG_0001.heic"), {"datetime": None, "gps": None}
        )


@unittest.skipUnless(exiftool_available(), "exiftool is not installed")
class ExiftoolRoundTripTests(unittest.TestCase):
    """End-to-end checks against real files, skipped without exiftool."""

    def _make_gif(self, directory: str, name: str = "IMG_0001.gif") -> str:
        from PIL import Image

        path = os.path.join(directory, name)
        Image.new("RGB", (16, 16), (30, 30, 200)).save(path)
        return path

    def test_raw_jpeg2000_codestream_is_skipped(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            buffer = io.BytesIO()
            Image.new("RGB", (16, 16), (10, 20, 30)).save(buffer, format="JPEG2000")
            data = buffer.getvalue()
            # Strip the JP2 boxes to leave a bare codestream, which exiftool
            # lists as writable but always refuses.
            start = data.find(b"\xff\x4f\xff\x51")
            self.assertGreater(start, 0)
            path = os.path.join(directory, "IMG_0001.j2k")
            with open(path, "wb") as handle:
                handle.write(data[start:])
            result = write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(result.skipped, result.reason)
            self.assertIn("cannot write this file", result.reason)

    def test_boxed_jpeg2000_is_written(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "IMG_0001.jp2")
            Image.new("RGB", (16, 16), (10, 20, 30)).save(path, format="JPEG2000")
            result = write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertTrue(result.written, result.reason)
            self.assertEqual(read_metadata(path)["datetime"], "2023:01:15 12:34:56")

    def test_gif_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            result = write_metadata(
                path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4, altitude=12.5
            )
            self.assertTrue(result.written, result.reason)
            info = read_metadata(path)
            self.assertEqual(info["datetime"], "2023:01:15 12:34:56")
            self.assertEqual(info["gps"], "31.200000, 121.400000 (12.5m)")

    def test_negative_gps_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            write_metadata(
                path, taken_at=TAKEN_AT, latitude=-33.8688, longitude=-151.2093, altitude=-7.25
            )
            info = read_metadata(path)
            self.assertEqual(info["gps"], "-33.868800, -151.209300 (-7.2m)")

    def test_second_write_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            again = write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertTrue(again.skipped)
            self.assertEqual(again.reason, "metadata already present")

    def test_overwrite_replaces_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            later = _dt.datetime(2024, 5, 6, 7, 8, 9)
            result = write_metadata(
                path, taken_at=later, latitude=1.5, longitude=2.5, overwrite=True
            )
            self.assertTrue(result.written, result.reason)
            info = read_metadata(path)
            self.assertEqual(info["datetime"], "2024:05:06 07:08:09")
            self.assertEqual(info["gps"], "1.500000, 2.500000")

    def test_dry_run_does_not_modify_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            before = os.path.getsize(path)
            result = write_metadata(path, taken_at=TAKEN_AT, dry_run=True)
            self.assertTrue(result.written)
            self.assertEqual(result.reason, "dry-run")
            self.assertEqual(os.path.getsize(path), before)
            self.assertIsNone(read_metadata(path)["datetime"])

    def test_modification_time_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            os.utime(path, (1_600_000_000, 1_600_000_000))
            write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertEqual(int(os.stat(path).st_mtime), 1_600_000_000)

    def test_sub_second_modification_time_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            os.utime(path, (1_600_000_000.123456, 1_600_000_000.654321))
            before = os.stat(path).st_mtime
            write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertAlmostEqual(os.stat(path).st_mtime, before, places=6)

    def test_non_ascii_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory, "照片 测试.gif")
            result = write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(result.written, result.reason)
            self.assertEqual(read_metadata(path)["datetime"], "2023:01:15 12:34:56")

    def test_description_is_written(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_gif(directory)
            write_metadata(path, taken_at=TAKEN_AT, description="hello world")
            tags = metadata._exiftool_read(path)
            self.assertEqual(tags.get("ImageDescription"), "hello world")


@unittest.skipUnless(ffmpeg_available(), "ffmpeg is not installed")
class VideoRoundTripTests(unittest.TestCase):
    """Video writes go through ffmpeg, which rewrites the whole container."""

    def _make_video(self, directory: str, name: str = "VID_0001.mp4") -> str:
        path = os.path.join(directory, name)
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=32x32:d=1",
                "-pix_fmt", "yuv420p", path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return path

    def test_second_write_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            first = write_metadata(
                path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4, description="d"
            )
            self.assertTrue(first.written, first.reason)
            again = write_metadata(
                path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4, description="d"
            )
            self.assertTrue(again.skipped)
            self.assertEqual(again.reason, "metadata already present")

    def test_missing_field_is_still_written(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            write_metadata(path, taken_at=TAKEN_AT)
            result = write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertTrue(result.written, result.reason)

    def test_overwrite_rewrites_the_container(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            write_metadata(path, taken_at=TAKEN_AT)
            result = write_metadata(path, taken_at=TAKEN_AT, overwrite=True)
            self.assertTrue(result.written, result.reason)

    def test_capture_date_is_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            write_metadata(path, taken_at=TAKEN_AT)
            self.assertTrue(read_metadata(path)["datetime"].startswith("2023-01-15T"))

    def test_location_is_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            write_metadata(path, taken_at=TAKEN_AT, latitude=31.2, longitude=121.4)
            self.assertEqual(read_metadata(path)["gps"], "31.200000, 121.400000")

    def test_negative_location_is_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._make_video(directory)
            write_metadata(path, taken_at=TAKEN_AT, latitude=-33.8688, longitude=-151.2093)
            self.assertEqual(read_metadata(path)["gps"], "-33.868800, -151.209300")


class Iso6709Tests(unittest.TestCase):
    def test_parses_latitude_and_longitude(self):
        self.assertEqual(_parse_iso6709("+37.774900-122.419400/"), "37.774900, -122.419400")

    def test_parses_altitude(self):
        self.assertEqual(
            _parse_iso6709("+37.774900-122.419400+12.500/"), "37.774900, -122.419400 (12.5m)"
        )

    def test_parses_negative_values(self):
        self.assertEqual(_parse_iso6709("-33.868800+151.209300/"), "-33.868800, 151.209300")

    def test_rejects_unparsable_values(self):
        for value in ("", "garbage", "+37.7749", "37.7749-122.4194"):
            self.assertIsNone(_parse_iso6709(value), value)


if __name__ == "__main__":
    unittest.main()
