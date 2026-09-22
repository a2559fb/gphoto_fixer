#!/usr/bin/env python3
"""Convenience launcher so the tool can be run without installing it.

Usage::

    python gphoto_fixer.py scan  ~/Takeout/Google\\ Photos
    python gphoto_fixer.py fix   ~/Takeout/Google\\ Photos
    python gphoto_fixer.py organize ~/Takeout/Google\\ Photos -o ~/Pictures/Sorted
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gphotofixer.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
