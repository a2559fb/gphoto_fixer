"""Shared constants: EXIF tag ids, file extensions and category rules."""

from __future__ import annotations

# --------------------------------------------------------------------------
# EXIF tag ids (TIFF tag numbers)
# --------------------------------------------------------------------------
TAG_IMAGE_DESCRIPTION = 0x010E
TAG_MAKE = 0x010F
TAG_MODEL = 0x0110
TAG_ORIENTATION = 0x0112
TAG_SOFTWARE = 0x0131
TAG_DATETIME = 0x0132
TAG_EXIF_IFD = 0x8769
TAG_GPS_IFD = 0x8825
TAG_DATETIME_ORIGINAL = 0x9003
TAG_DATETIME_DIGITIZED = 0x9004
TAG_OFFSET_TIME = 0x9010
TAG_OFFSET_TIME_ORIGINAL = 0x9011
TAG_OFFSET_TIME_DIGITIZED = 0x9012

# GPS sub-IFD tags
GPS_LAT_REF = 1
GPS_LAT = 2
GPS_LON_REF = 3
GPS_LON = 4
GPS_ALT_REF = 5
GPS_ALT = 6

# --------------------------------------------------------------------------
# File extensions
# --------------------------------------------------------------------------
#: Still-image extensions, including the ones only ``exiftool`` can write.
IMAGE_EXTENSIONS = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".jpe",
        ".jfif",
        ".png",
        ".apng",
        ".webp",
        ".tif",
        ".tiff",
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

#: Extensions that are treated as video.
VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".m4v",
        ".mov",
        ".qt",
        ".mqv",
        ".3gp",
        ".3g2",
        ".avi",
        ".divx",
        ".mkv",
        ".webm",
        ".mpg",
        ".mpeg",
        ".m2v",
        ".wmv",
        ".asf",
        ".flv",
        ".f4v",
        ".ts",
        ".mts",
        ".m2ts",
        ".ogv",
        ".ogm",
        ".vob",
        ".rmvb",
        ".mxf",
        ".dv",
    }
)

#: Camera raw formats.  ``exiftool`` can write these, Pillow cannot.
RAW_EXTENSIONS = frozenset(
    {
        ".dng",
        ".raw",
        ".cr2",
        ".cr3",
        ".crw",
        ".nef",
        ".nrw",
        ".arw",
        ".sr2",
        ".srf",
        ".srw",
        ".orf",
        ".ori",
        ".rw2",
        ".rwl",
        ".raf",
        ".pef",
        ".mrw",
        ".erf",
        ".kdc",
        ".dcr",
        ".3fr",
        ".fff",
        ".iiq",
        ".mos",
        ".x3f",
        ".gpr",
        ".mef",
        ".arq",
        ".rwz",
        ".insp",
        ".dr4",
        ".crm",
        ".cs1",
        ".dcp",
        ".vr",
    }
)

#: Raw formats ``exiftool`` refuses to write (verified against exiftool 13.x).
#: They are still detected and organised, but reported as skipped rather than
#: failed so a library full of them does not look like a broken run.
RAW_READ_ONLY_EXTENSIONS = frozenset(
    {
        ".3fr",
        ".cr3",
        ".crm",
        ".crw",
        ".cs1",
        ".dcr",
        ".dr4",
        ".insp",
        ".kdc",
        ".mrw",
        ".raf",
        ".rwz",
        ".srf",
        ".x3f",
    }
)

#: Raw formats that can actually be written.
RAW_WRITABLE_EXTENSIONS = RAW_EXTENSIONS - RAW_READ_ONLY_EXTENSIONS

#: Extensions that are neither image nor video but still belong to the library.
OTHER_MEDIA_EXTENSIONS = frozenset({".bmp", ".svg"}) | RAW_EXTENSIONS

MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | OTHER_MEDIA_EXTENSIONS

#: Extensions that are never media and are skipped entirely.
NON_MEDIA_EXTENSIONS = frozenset(
    {
        ".json",
        ".html",
        ".htm",
        ".txt",
        ".csv",
        ".pdf",
        ".zip",
        ".db",
        ".ini",
        ".log",
        ".xml",
        ".md",
        ".py",
        ".part",
        ".crdownload",
        ".tmp",
    }
)

# --------------------------------------------------------------------------
# Google Takeout sidecar suffixes
# --------------------------------------------------------------------------
#: ``IMG_1234.jpg.json`` / ``IMG_1234.jpg.supplemental-metadata.json``
SIDECAR_SUFFIXES = (
    ".supplemental-metadata.json",
    ".supplemental-metadata",
    ".json",
)

#: Google truncates long sidecar names; these are the known truncation markers.
TRUNCATED_SIDECAR_MARKERS = (
    ".supplemental-metadat",
    ".supplemental-metada",
    ".supplemental-metad",
    ".supplemental-meta",
    ".supplemental-met",
    ".supplemental-me",
    ".supplemental-m",
    ".supplemental-",
    ".supplemental",
    ".supplemen",
    ".suppleme",
    ".supplem",
    ".supple",
    ".suppl",
    ".supp",
    ".sup",
    ".su",
    ".s",
)

# --------------------------------------------------------------------------
# Categories
# --------------------------------------------------------------------------
CATEGORY_SCREENSHOTS = "Screenshots"
CATEGORY_WEIXIN = "Weixin"
CATEGORY_CAMERA = "Camera"
CATEGORY_OTHER = "Other"

#: Lower-cased filename prefixes that map to a category.
SCREENSHOT_PREFIXES = (
    "screenshot",
    "screenrecorder",
    "screen_recorder",
    "screen-record",
    "screenrecord",
    "screen_shot",
    "screen-shot",
    "screencap",
    "screen_capture",
    "screen-capture",
    "screencapture",
    "scrnshot",
    "scr_",
)

WEIXIN_PREFIXES = (
    "mmexport",
    "wx_camera",
    "weixin",
    "wechat",
    "micromsg",
    "mm_img",
    "mm_video",
    "wx_video",
    "wxvideo",
)

CAMERA_PREFIXES = (
    "img",
    "vid",
    "dsc",
    "dscn",
    "dji",
    "gopr",
    "pano",
    "mvimg",
    "mvi",
    "vivo",
    "pict",
    "picture",
)

#: Default folder name used for files that match no category rule.
DEFAULT_OTHER_FOLDER = "Others"

# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------
#: Suffix appended to a filename when the target already exists.
DEDUPE_SEPARATOR = "_dup"

#: ``-001``, ``-01``, ``-1`` style suffixes added by manual downloads.
MANUAL_SUFFIX_PATTERN = r"[-_ ]\d{1,4}$"

#: Default EXIF datetime layout.
EXIF_DATETIME_FORMAT = "%Y:%m:%d %H:%M:%S"
