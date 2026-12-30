# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Contour cache load, zoom simplification lookup, and elevation interpolation.

The cache is built by tiler/build_contours.py. Source shapefiles are only read.
"""

from __future__ import annotations

import json
import math
import os
import struct

CACHE_META = "contours.json"
LEVEL_TOLERANCE_M = (0.4, 1.5, 4.0, 12.0)
INTERVALS_M = (0.5, 1.0, 2.0, 5.0, 10.0)
COVERAGE_M = 150.0


def cache_paths(folder: str) -> tuple[str, str]:
    return os.path.join(folder, CACHE_META), folder


def load_meta(folder: str) -> dict:
    path = os.path.join(folder, CACHE_META)
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def level_for_zoom(metres_per_pixel: float) -> int:
    if metres_per_pixel <= 0.5:
        return 0
    if metres_per_pixel <= 2.0:
        return 1
    if metres_per_pixel <= 8.0:
        return 2
    return 3


def load_level(folder: str, level: int) -> list[dict]:
    path = os.path.join(folder, f"level-{level}.bin")
    with open(path, "rb") as handle:
        data = handle.read()
    lines = []
    offset = 0
    (count,) = struct.unpack_from("<I", data, offset)
    offset += 4
    for _ in range(count):
        elevation, npoints, depression = struct.unpack_from("<fIB", data, offset)
        offset += 9
        points = []
        for _point in range(npoints):
            easting, northing = struct.unpack_from("<ff", data, offset)
            offset += 8
            points.append((easting, northing))
        lines.append({"z": elevation, "points": points, "depression": bool(depression)})
    return lines


def write_level(path: str, lines: list[dict]) -> None:
    with open(path, "wb") as handle:
        handle.write(struct.pack("<I", len(lines)))
        for line in lines:
            points = line["points"]
            handle.write(struct.pack("<fIB", float(line["z"]), len(points), 1 if line.get("depression") else 0))
            for easting, northing in points:
                handle.write(struct.pack("<ff", float(easting), float(northing)))


def simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    if len(points) <= 2 or tolerance <= 0:
        return list(points)
    stack = [(0, len(points) - 1)]
    keep = {0, len(points) - 1}
    while stack:
        start, end = stack.pop()
        ax, ay = points[start]
        bx, by = points[end]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy) or 1.0
        worst = -1.0
        worst_i = None
        for index in range(start + 1, end):
            px, py = points[index]
            dist = abs(dy * px - dx * py + bx * ay - by * ax) / length
            if dist > worst:
                worst = dist
                worst_i = index
        if worst_i is not None and worst > tolerance:
            keep.add(worst_i)
            stack.append((start, worst_i))
            stack.append((worst_i, end))
    return [points[index] for index in sorted(keep)]


def _segment_distance(px, py, a, b) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


class ContourIndex:
    """Bucketed contour segments for elevation lookup."""

    def __init__(self, lines: list[dict], cell_m: float = 50.0):
        self.cell_m = cell_m
        self.buckets: dict[tuple[int, int], list] = {}
        for line in lines:
            points = line["points"]
            for index in range(len(points) - 1):
                a, b = points[index], points[index + 1]
                segment = (a, b, float(line["z"]))
                min_e = min(a[0], b[0])
                max_e = max(a[0], b[0])
                min_n = min(a[1], b[1])
                max_n = max(a[1], b[1])
                for col in range(int(min_e // cell_m), int(max_e // cell_m) + 1):
                    for row in range(int(min_n // cell_m), int(max_n // cell_m) + 1):
                        self.buckets.setdefault((col, row), []).append(segment)

    def elevation_at(self, easting: float, northing: float, radius: float = COVERAGE_M) -> float | None:
        col = int(easting // self.cell_m)
        row = int(northing // self.cell_m)
        reach = int(math.ceil(radius / self.cell_m))
        best: dict[float, float] = {}
        for dc in range(-reach, reach + 1):
            for dr in range(-reach, reach + 1):
                for a, b, elevation in self.buckets.get((col + dc, row + dr), []):
                    dist = _segment_distance(easting, northing, a, b)
                    if dist <= radius and (elevation not in best or dist < best[elevation]):
                        best[elevation] = dist
        if not best:
            return None
        nearest_z = min(best, key=best.get)
        if best[nearest_z] <= 1.0 or len(best) == 1:
            return round(nearest_z, 2)
        other_z = min((z for z in best if z != nearest_z), key=lambda z: best[z])
        d1 = max(best[nearest_z], 0.01)
        d2 = max(best[other_z], 0.01)
        value = (nearest_z / d1 + other_z / d2) / (1.0 / d1 + 1.0 / d2)
        return round(value, 2)


def metres_to_feet(metres: float) -> float:
    return metres / 0.3048


def room_elevation(room: dict, index: ContourIndex | None) -> tuple[float | None, str | None]:
    if room.get("elevationSource") == "manual" and room.get("elevationM") is not None:
        return float(room["elevationM"]), "manual"
    if not room.get("position") or index is None:
        return None, None
    value = index.elevation_at(room["position"][0], room["position"][1])
    if value is None:
        return None, None
    return value, "contours"
