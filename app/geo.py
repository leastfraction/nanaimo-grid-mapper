# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""NAD83(CSRS) / UTM zone 10N (EPSG:3157) conversions on the GRS80 ellipsoid.

Phone GPS is treated as WGS 84. In Nanaimo the difference from NAD83(CSRS) is
generally smaller than phone GPS error, and smaller than about a metre.
"""

from __future__ import annotations

import math

# GRS80
_A = 6378137.0
_F = 1.0 / 298.257222101
_E2 = _F * (2.0 - _F)
_EP2 = _E2 / (1.0 - _E2)

# UTM zone 10N
ZONE = 10
LON0_DEG = -123.0
K0 = 0.9996
FALSE_EASTING = 500000.0
FALSE_NORTHING = 0.0
CRS = "EPSG:3157"
CRS_NAME = "NAD83(CSRS) / UTM zone 10N"

# Design map origin and default extent
ORIGIN_E = 429000.0
ORIGIN_N = 5450500.0
EXTENT = (429000.0, 5444500.0, 433000.0, 5450500.0)  # minE, minN, maxE, maxN

METRES_PER_FOOT = 0.3048


def metres_to_feet(metres: float) -> float:
    return metres / METRES_PER_FOOT


def feet_to_metres(feet: float) -> float:
    return feet * METRES_PER_FOOT


def format_metres_feet(metres: float, metre_digits: int = 0) -> str:
    feet = metres_to_feet(metres)
    if metre_digits <= 0:
        return f"{metres:.0f} m ({feet:.0f} ft)"
    return f"{metres:.{metre_digits}f} m ({feet:.0f} ft)"


def _meridian_arc(lat_rad: float) -> float:
    e2 = _E2
    e4 = e2 * e2
    e6 = e4 * e2
    return _A * (
        (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0) * lat_rad
        - (3.0 * e2 / 8.0 + 3.0 * e4 / 32.0 + 45.0 * e6 / 1024.0) * math.sin(2.0 * lat_rad)
        + (15.0 * e4 / 256.0 + 45.0 * e6 / 1024.0) * math.sin(4.0 * lat_rad)
        - (35.0 * e6 / 3072.0) * math.sin(6.0 * lat_rad)
    )


def latlon_to_utm(lat_deg: float, lon_deg: float) -> tuple[float, float]:
    """Convert latitude/longitude in degrees to UTM zone 10N easting/northing."""
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    lon0 = math.radians(LON0_DEG)

    sin_lat = math.sin(lat)
    cos_lat = math.cos(lat)
    tan_lat = math.tan(lat)

    n = _A / math.sqrt(1.0 - _E2 * sin_lat * sin_lat)
    t = tan_lat * tan_lat
    c = _EP2 * cos_lat * cos_lat
    a = (lon - lon0) * cos_lat
    m = _meridian_arc(lat)

    a2 = a * a
    a3 = a2 * a
    a4 = a2 * a2
    a5 = a4 * a
    a6 = a3 * a3

    easting = FALSE_EASTING + K0 * n * (
        a
        + (1.0 - t + c) * a3 / 6.0
        + (5.0 - 18.0 * t + t * t + 72.0 * c - 58.0 * _EP2) * a5 / 120.0
    )
    northing = FALSE_NORTHING + K0 * (
        m
        + n
        * tan_lat
        * (
            a2 / 2.0
            + (5.0 - t + 9.0 * c + 4.0 * c * c) * a4 / 24.0
            + (61.0 - 58.0 * t + t * t + 600.0 * c - 330.0 * _EP2) * a6 / 720.0
        )
    )
    return easting, northing


def utm_to_latlon(easting: float, northing: float) -> tuple[float, float]:
    """Convert UTM zone 10N easting/northing to latitude/longitude in degrees."""
    x = easting - FALSE_EASTING
    y = northing - FALSE_NORTHING

    e2 = _E2
    e4 = e2 * e2
    e6 = e4 * e2
    m = y / K0
    mu = m / (_A * (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0))

    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))
    e12 = e1 * e1
    e13 = e12 * e1
    e14 = e12 * e12

    fp = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * e13 / 32.0) * math.sin(2.0 * mu)
        + (21.0 * e12 / 16.0 - 55.0 * e14 / 32.0) * math.sin(4.0 * mu)
        + (151.0 * e13 / 96.0) * math.sin(6.0 * mu)
        + (1097.0 * e14 / 512.0) * math.sin(8.0 * mu)
    )

    sin_fp = math.sin(fp)
    cos_fp = math.cos(fp)
    tan_fp = math.tan(fp)

    c1 = _EP2 * cos_fp * cos_fp
    t1 = tan_fp * tan_fp
    n1 = _A / math.sqrt(1.0 - e2 * sin_fp * sin_fp)
    r1 = _A * (1.0 - e2) / (1.0 - e2 * sin_fp * sin_fp) ** 1.5
    d = x / (n1 * K0)
    d2 = d * d
    d3 = d2 * d
    d4 = d2 * d2
    d5 = d4 * d
    d6 = d3 * d3

    lat = fp - (n1 * tan_fp / r1) * (
        d2 / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * _EP2) * d4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1 - 252.0 * _EP2 - 3.0 * c1 * c1)
        * d6
        / 720.0
    )
    lon = math.radians(LON0_DEG) + (
        d
        - (1.0 + 2.0 * t1 + c1) * d3 / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1 + 8.0 * _EP2 + 24.0 * t1 * t1)
        * d5
        / 120.0
    ) / cos_fp
    return math.degrees(lat), math.degrees(lon)


def format_distance(metres: float) -> str:
    return format_metres_feet(metres, metre_digits=1)


def parse_focus_rect(text: str) -> tuple[float, float, float, float]:
    """Parse 'minE,minN,maxE,maxN' in metres or 'lat1,lng1,lat2,lng2' in degrees.

    Latitude/longitude pairs are detected when every value has an absolute
    size typical of Nanaimo degrees rather than UTM metres.
    """
    parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError("A focus rectangle needs four numbers.")
    values = [float(p) for p in parts]
    if all(abs(v) < 1000.0 for v in values):
        lat1, lng1, lat2, lng2 = values
        e1, n1 = latlon_to_utm(lat1, lng1)
        e2, n2 = latlon_to_utm(lat2, lng2)
        return (min(e1, e2), min(n1, n2), max(e1, e2), max(n1, n2))
    min_e, min_n, max_e, max_n = values
    return (min(min_e, max_e), min(min_n, max_n), max(min_e, max_e), max(min_n, max_n))
