# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Read photo metadata and build small cached thumbnails.

Original files are only read. Nothing here moves, renames or deletes them.
"""

from __future__ import annotations

import os
from datetime import datetime

from PIL import Image, ExifTags

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif"}
THUMB_SIZE = 128

_HEIF_READY = False


def register_heif() -> bool:
    global _HEIF_READY
    if _HEIF_READY:
        return True
    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
        _HEIF_READY = True
    except Exception:
        _HEIF_READY = False
    return _HEIF_READY


def is_photo(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in PHOTO_EXTENSIONS


def collect_photos(paths: list[str]) -> list[str]:
    found = []
    for path in paths:
        if os.path.isdir(path):
            for dirpath, _dirs, files in os.walk(path):
                for name in files:
                    candidate = os.path.join(dirpath, name)
                    if is_photo(candidate):
                        found.append(candidate)
        elif os.path.isfile(path) and is_photo(path):
            found.append(path)
    found.sort()
    return found


def _ratio(value) -> float:
    if isinstance(value, tuple) and len(value) == 2:
        num, den = value
        return float(num) / float(den) if den else 0.0
    return float(value)


def _dms_to_deg(values, ref: str | None) -> float | None:
    if not values or len(values) < 3:
        return None
    degrees = _ratio(values[0]) + _ratio(values[1]) / 60.0 + _ratio(values[2]) / 3600.0
    if ref in ("S", "W"):
        degrees = -degrees
    return degrees


def _gps_dict(exif) -> dict:
    raw = None
    try:
        raw = exif.get_ifd(0x8825)
    except Exception:
        raw = exif.get(0x8825)
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    return {}


def read_photo_metadata(path: str) -> dict:
    """Return GPS, heading and capture time. Missing fields stay None."""
    register_heif()
    result = {
        "gps": None,
        "headingDeg": None,
        "headingRef": None,
        "takenAt": None,
        "error": None,
    }
    try:
        with Image.open(path) as image:
            exif = image.getexif()
    except Exception as exc:
        result["error"] = str(exc)
        return result

    gps = _gps_dict(exif)
    lat = _dms_to_deg(gps.get(2), gps.get(1))
    lng = _dms_to_deg(gps.get(4), gps.get(3))
    if lat is not None and lng is not None:
        result["gps"] = {"lat": lat, "lng": lng}

    direction = gps.get(17)
    if direction is not None:
        result["headingDeg"] = _ratio(direction) % 360.0
        ref = gps.get(16)
        if isinstance(ref, bytes):
            ref = ref.decode("ascii", "replace")
        if ref in ("T", "M"):
            result["headingRef"] = "true" if ref == "T" else "magnetic"
        else:
            result["headingRef"] = "true"

    taken = exif.get(36867) or exif.get(306)
    offset = exif.get(36881)
    if taken:
        text = str(taken).replace(":", "-", 2)
        if offset:
            text = text + str(offset)
        result["takenAt"] = text
    return result


def thumbnail_path(cache_dir: str, media_id: str) -> str:
    return os.path.join(cache_dir, f"{media_id}.jpg")


def ensure_thumbnail(source: str, cache_dir: str, media_id: str, size: int = THUMB_SIZE) -> str | None:
    """Create a small JPEG thumbnail if needed. Uses draft decoding when possible."""
    os.makedirs(cache_dir, exist_ok=True)
    dest = thumbnail_path(cache_dir, media_id)
    try:
        source_mtime = os.path.getmtime(source)
    except OSError:
        return None
    if os.path.isfile(dest) and os.path.getmtime(dest) >= source_mtime:
        return dest
    register_heif()
    try:
        with Image.open(source) as image:
            image.draft("RGB", (size * 2, size * 2))
            image = image.convert("RGB")
            image.thumbnail((size, size))
            tmp = dest + ".tmp"
            image.save(tmp, format="JPEG", quality=80)
            os.replace(tmp, dest)
    except Exception:
        return None
    return dest


def heading_direction(heading: float | None) -> str | None:
    if heading is None:
        return None
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    index = int((heading % 360.0) / 45.0 + 0.5) % 8
    return names[index]
