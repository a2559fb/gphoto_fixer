# Google Photos Takeout Fixer

**此项目由DeepSeek V4.1 Flash完成，未经过人工审查与测试**

A small Python tool for cleaning up a Google Photos Takeout export:

1. Reads Takeout JSON sidecars and writes capture time, GPS and descriptions
   into the original files.
2. Falls back to dates found in common camera, Pixel, screenshot and WeChat
   filenames when a sidecar has no capture time.
3. Sorts files into `Screenshots`, `Weixin`, `Camera` and `Others`.
4. Removes manual-download suffixes such as `-001` from split large videos
   (and from similarly named media files).

The implementation is intentionally dependency-light and works on desktop
Python and Android Termux. Pillow is needed for image metadata. `exiftool` and
`ffmpeg` are optional but needed to write metadata into HEIC/HEIF/AVIF, GIF,
JPEG 2000, camera raw files and videos.

## Installation

```sh
python3 -m pip install Pillow
```

On Termux:

```sh
pkg update
pkg install python
python -m pip install Pillow
# Optional, for HEIC/HEIF/AVIF, GIF, JPEG 2000 and raw metadata:
pkg install exiftool
# Optional, for video metadata:
pkg install ffmpeg
```

No installation is required when running the included launcher directly.

## Usage

Always preview an export first:

```sh
python3 gphoto_fixer.py scan "/path/to/Takeout/Google Photos"
```

Write metadata without moving anything:

```sh
python3 gphoto_fixer.py fix "/path/to/Takeout/Google Photos"
```

Use `--dry-run` to preview metadata changes, or `--overwrite` to replace
metadata that is already present. By default existing metadata is preserved.

Sort into a separate output directory:

```sh
python3 gphoto_fixer.py organize \
  "/path/to/Takeout/Google Photos" \
  --output "/path/to/Sorted Photos"
```

The default output is `<source>/organized`. To create category folders in the
source tree instead, use `--in-place`. Use `--copy` to preserve the source
files, `--keep-suffixes` to disable `-001` cleanup, and
`--cleanup-empty-dirs` to remove directories emptied by a move.

Run both phases:

```sh
python3 gphoto_fixer.py all \
  "/path/to/Takeout/Google Photos" \
  --output "/path/to/Sorted Photos"
```

Verify capture dates after processing:

```sh
python3 gphoto_fixer.py verify "/path/to/Sorted Photos" --verbose
```

The same commands are available as a module:

```sh
python3 -m gphotofixer --help
```

## Supported metadata

| Format | Writer | Notes |
| --- | --- | --- |
| JPEG, PNG, WebP, TIFF | Pillow | EXIF tags, no extra tools needed |
| HEIC, HEIF, AVIF, GIF, JPEG 2000, JXL, PSD, MPO | `exiftool` | EXIF + XMP tags |
| Camera raw (DNG, CR2, NEF, ARW, ORF, RW2, ...) | `exiftool` | EXIF tags |
| MP4, MOV, MKV, WebM, AVI, 3GP, ... | `ffmpeg` | container `creation_time`, location and description |

`exiftool` and `ffmpeg` are optional. When one of them is missing, the formats
it handles are left untouched and reported as `skipped` with the reason
`exiftool not available` / `ffmpeg not available`; everything else still works.

Some formats cannot hold metadata at all and are always skipped with a reason
explaining why:

- BMP and SVG have no metadata container.
- Read-only camera raw files (`.3fr`, `.cr3`, `.crm`, `.crw`, `.cs1`, `.dcr`,
  `.dr4`, `.insp`, `.kdc`, `.mrw`, `.raf`, `.rwz`, `.srf`, `.x3f`) are
  recognised and organised, but `exiftool` refuses to write them.
- A few containers are refused per file rather than per extension, for example
  a bare JPEG 2000 codestream (`.j2k`) as opposed to a boxed `.jp2` file.

The tool is idempotent by default: existing capture dates and GPS values are
not replaced, and files are only moved once. Use `--overwrite` to replace
metadata that is already present.

## Recognised formats

96 extensions are detected and organised:

- **Images** — `.jpg` `.jpeg` `.jpe` `.jfif` `.png` `.apng` `.webp` `.tif`
  `.tiff` `.heic` `.heif` `.hif` `.avif` `.avifs` `.gif` `.jxl` `.jp2` `.j2k`
  `.jpx` `.jpf` `.jph` `.jpm` `.psd` `.psb` `.mpo` `.jxr` `.wdp` `.exv`
  `.flif` `.mng` `.jng`
- **Camera raw** — `.dng` `.cr2` `.cr3` `.crw` `.nef` `.nrw` `.arw` `.sr2`
  `.srf` `.srw` `.raf` `.orf` `.ori` `.rw2` `.rwl` `.raw` `.pef` `.mrw`
  `.mef` `.mos` `.erf` `.fff` `.iiq` `.gpr` `.arq` `.dcp` `.kdc` `.dcr`
  `.3fr` `.cs1` `.dr4` `.insp` `.rwz` `.x3f` `.crm` `.vr`
- **Video** — `.mp4` `.m4v` `.mov` `.qt` `.mqv` `.mkv` `.webm` `.avi` `.divx`
  `.wmv` `.asf` `.flv` `.f4v` `.3gp` `.3g2` `.mts` `.m2ts` `.ts` `.mpg`
  `.mpeg` `.m2v` `.ogv` `.ogm` `.vob` `.rmvb` `.mxf` `.dv`
- **No metadata support** — `.bmp` `.svg`
