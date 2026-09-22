"""Google Photos Takeout Fixer.

Restores metadata from Google Takeout ``*.json`` sidecars into the original
media files, infers capture dates from filenames when metadata is missing,
and sorts everything into category folders.
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
