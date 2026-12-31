# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Pointy-top hex grid and optional square grid in UTM metres."""

from __future__ import annotations

import math

from app.geo import ORIGIN_E, ORIGIN_N, format_metres_feet

DEFAULT_CELL_SIZE_M = 100.0
SQRT3 = math.sqrt(3.0)


def cube_round(q: float, r: float, s: float) -> tuple[int, int, int]:
    rq = round(q)
    rr = round(r)
    rs = round(s)
    dq = abs(rq - q)
    dr = abs(rr - r)
    ds = abs(rs - s)
    if dq > dr and dq > ds:
        rq = -rr - rs
    elif dr > ds:
        rr = -rq - rs
    else:
        rs = -rq - rr
    return int(rq), int(rr), int(rs)


def hex_centre(
    q: int,
    r: int,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> tuple[float, float]:
    """Centre of axial cell (q, r). q increases east; r increases southwest."""
    easting = origin_e + cell_size_m * (q + r / 2.0)
    northing = origin_n - cell_size_m * (SQRT3 / 2.0) * r
    return easting, northing


def hex_axial_fraction(
    easting: float,
    northing: float,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> tuple[float, float]:
    r = (origin_n - northing) / (cell_size_m * (SQRT3 / 2.0))
    q = (easting - origin_e) / cell_size_m - r / 2.0
    return q, r


def point_to_hex(
    easting: float,
    northing: float,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> tuple[int, int]:
    q, r = hex_axial_fraction(easting, northing, cell_size_m, origin_e, origin_n)
    rq, rr, _rs = cube_round(q, r, -q - r)
    return rq, rr


def hex_id(q: int, r: int) -> str:
    return f"hex:{q},{r}"


def hex_neighbours(q: int, r: int) -> list[tuple[int, int]]:
    return [
        (q + 1, r),
        (q + 1, r - 1),
        (q, r - 1),
        (q - 1, r),
        (q - 1, r + 1),
        (q, r + 1),
    ]


def hex_corners(
    q: int,
    r: int,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> list[tuple[float, float]]:
    """Pointy-top vertices, starting at the top and going clockwise."""
    cx, cy = hex_centre(q, r, cell_size_m, origin_e, origin_n)
    radius = cell_size_m / SQRT3  # centre to vertex
    corners = []
    for i in range(6):
        angle = math.radians(90.0 - 60.0 * i)
        corners.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return corners


def square_cell(
    easting: float,
    northing: float,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> tuple[int, int]:
    """Columns increase east; rows increase north from the origin."""
    col = math.floor((easting - origin_e) / cell_size_m)
    row = math.floor((northing - origin_n) / cell_size_m)
    return int(col), int(row)


def square_id(col: int, row: int) -> str:
    return f"sq:{col},{row}"


def square_centre(
    col: int,
    row: int,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> tuple[float, float]:
    return origin_e + (col + 0.5) * cell_size_m, origin_n + (row + 0.5) * cell_size_m


def square_corners(
    col: int,
    row: int,
    cell_size_m: float = DEFAULT_CELL_SIZE_M,
    origin_e: float = ORIGIN_E,
    origin_n: float = ORIGIN_N,
) -> list[tuple[float, float]]:
    west = origin_e + col * cell_size_m
    south = origin_n + row * cell_size_m
    east = west + cell_size_m
    north = south + cell_size_m
    return [(west, south), (east, south), (east, north), (west, north)]


def cell_label(cell_size_m: float) -> str:
    return format_metres_feet(cell_size_m)
