"""Tests for filename date parsing and categorisation."""

from __future__ import annotations

import datetime as _dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gphotofixer.constants import (
    CATEGORY_CAMERA,
    CATEGORY_OTHER,
    CATEGORY_SCREENSHOTS,
    CATEGORY_WEIXIN,
)
from gphotofixer.utils import (
    categorise,
    has_manual_suffix,
    parse_date_from_name,
    strip_manual_suffix,
)


class ParseDateTests(unittest.TestCase):
    def test_compact_datetime(self):
        self.assertEqual(
            parse_date_from_name("IMG_20230115_123456.jpg"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )

    def test_dashed_datetime(self):
        self.assertEqual(
            parse_date_from_name("2023-01-15 12.34.56.jpg"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )

    def test_date_only(self):
        self.assertEqual(parse_date_from_name("2023-01-15.jpg"), _dt.datetime(2023, 1, 15))

    def test_compact_date_only(self):
        self.assertEqual(parse_date_from_name("20230115.jpg"), _dt.datetime(2023, 1, 15))

    def test_pixel_style(self):
        self.assertEqual(
            parse_date_from_name("PXL_20230115_123456789.jpg"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )

    def test_screenshot_style(self):
        self.assertEqual(
            parse_date_from_name("Screenshot_20230115-123456.png"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )

    def test_screenrecorder_style(self):
        self.assertEqual(
            parse_date_from_name("Screenrecorder-2023-01-15-12-34-56-123.mp4"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )

    def test_mmexport_epoch(self):
        parsed = parse_date_from_name("mmexport1673740800000.jpg")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.year, 2023)

    def test_wx_camera_epoch(self):
        parsed = parse_date_from_name("wx_camera_1673740800000.jpg")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.year, 2023)

    def test_day_first(self):
        self.assertEqual(parse_date_from_name("15-01-2023.jpg"), _dt.datetime(2023, 1, 15))

    def test_no_date(self):
        self.assertIsNone(parse_date_from_name("IMG_1234.jpg"))
        self.assertIsNone(parse_date_from_name("random.jpg"))

    def test_invalid_date_rejected(self):
        self.assertIsNone(parse_date_from_name("2023-13-45.jpg"))

    def test_path_is_accepted(self):
        self.assertEqual(
            parse_date_from_name("/tmp/a/b/2023-01-15.jpg"), _dt.datetime(2023, 1, 15)
        )

    def test_video_extension(self):
        self.assertEqual(
            parse_date_from_name("VID_20230115_123456.mp4"),
            _dt.datetime(2023, 1, 15, 12, 34, 56),
        )


class ManualSuffixTests(unittest.TestCase):
    def test_strip_three_digits(self):
        self.assertEqual(strip_manual_suffix("VID_20230115_123456-001"), "VID_20230115_123456")

    def test_strip_two_digits(self):
        self.assertEqual(strip_manual_suffix("IMG_1234-01"), "IMG_1234")

    def test_strip_underscore(self):
        self.assertEqual(strip_manual_suffix("IMG_1234_001"), "IMG_1234")

    def test_no_suffix(self):
        self.assertIsNone(strip_manual_suffix("IMG_1234"))

    def test_date_fragment_not_stripped(self):
        self.assertIsNone(strip_manual_suffix("2023-01"))

    def test_has_manual_suffix(self):
        self.assertTrue(has_manual_suffix("IMG_1234-001"))
        self.assertFalse(has_manual_suffix("IMG_1234"))


class CategoriseTests(unittest.TestCase):
    def test_screenshots(self):
        for name in (
            "Screenshot_20230115-123456.png",
            "screenshot.png",
            "Screenrecorder-2023-01-15-12-34-56-123.mp4",
            "ScreenRecorder_20230115.mp4",
        ):
            self.assertEqual(categorise(name), CATEGORY_SCREENSHOTS, name)

    def test_weixin(self):
        for name in (
            "mmexport1673740800000.jpg",
            "wx_camera_1673740800000.jpg",
            "MMExport123.jpg",
        ):
            self.assertEqual(categorise(name), CATEGORY_WEIXIN, name)

    def test_camera(self):
        for name in ("IMG_1234.jpg", "VID_1234.mp4", "img_0001.png", "DSC_0001.jpg"):
            self.assertEqual(categorise(name), CATEGORY_CAMERA, name)

    def test_other(self):
        for name in ("random.jpg", "download.png", "photo_of_cat.jpg"):
            self.assertEqual(categorise(name), CATEGORY_OTHER, name)

    def test_camera_with_manual_suffix(self):
        self.assertEqual(categorise("IMG_1234-001.jpg"), CATEGORY_CAMERA)

    def test_screenshot_with_manual_suffix(self):
        self.assertEqual(categorise("Screenshot_20230115-123456-001.png"), CATEGORY_SCREENSHOTS)


if __name__ == "__main__":
    unittest.main()
