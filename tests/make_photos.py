# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Write small JPEG photos with GPS and compass heading for tests."""

from __future__ import annotations

import os

from PIL import Image


def _dms(value: float):
    value = abs(value)
    degrees = int(value)
    minutes_full = (value - degrees) * 60.0
    minutes = int(minutes_full)
    seconds = (minutes_full - minutes) * 60.0
    return (degrees, minutes, seconds)


def write_jpeg(
    path: str,
    colour=(180, 60, 60),
    lat: float | None = 49.1746,
    lng: float | None = -123.9595,
    heading: float | None = 55.0,
    heading_ref: str = "T",
    taken: str | None = "2026:12:20 13:42:10",
) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    image = Image.new("RGB", (80, 60), colour)
    exif = Image.Exif()
    if taken:
        exif[36867] = taken
        exif[36881] = "-08:00"
    if lat is not None and lng is not None:
        exif[0x8825] = {
            1: "N" if lat >= 0 else "S",
            2: _dms(lat),
            3: "E" if lng >= 0 else "W",
            4: _dms(lng),
        }
        if heading is not None:
            gps = dict(exif[0x8825])
            gps[16] = heading_ref
            gps[17] = float(heading)
            exif[0x8825] = gps
    image.save(path, format="JPEG", quality=90, exif=exif)
    return path
