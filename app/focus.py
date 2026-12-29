# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Focus-area rectangles: geometry, safe save and load."""

from __future__ import annotations

import json
import os
import shutil

Rect = tuple[float, float, float, float]


def normalize_rect(rect) -> Rect:
    min_e, min_n, max_e, max_n = (float(v) for v in rect)
    return (min(min_e, max_e), min(min_n, max_n), max(min_e, max_e), max(min_n, max_n))


def rect_size_m(rect: Rect) -> tuple[float, float]:
    min_e, min_n, max_e, max_n = rect
    return max_e - min_e, max_n - min_n


def rect_area_m2(rect: Rect) -> float:
    width, height = rect_size_m(rect)
    return max(0.0, width) * max(0.0, height)


def point_in_rect(easting: float, northing: float, rect: Rect) -> bool:
    min_e, min_n, max_e, max_n = rect
    return min_e <= easting <= max_e and min_n <= northing <= max_n


def rects_intersect(a: Rect, b: Rect) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def hit_rect(easting: float, northing: float, rects: list[Rect]) -> int | None:
    """Return the smallest rectangle under the point, so a nested one can be picked."""
    hits = [i for i, rect in enumerate(rects) if point_in_rect(easting, northing, rect)]
    if not hits:
        return None
    return min(hits, key=lambda i: rect_area_m2(rects[i]))


def union_area_m2(rects: list[Rect]) -> float:
    """Area of the union of axis-aligned rectangles, in square metres."""
    cleaned = [normalize_rect(rect) for rect in rects if rect_area_m2(normalize_rect(rect)) > 0]
    if not cleaned:
        return 0.0
    xs = sorted({rect[0] for rect in cleaned} | {rect[2] for rect in cleaned})
    ys = sorted({rect[1] for rect in cleaned} | {rect[3] for rect in cleaned})
    area = 0.0
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            cx = (xs[i] + xs[i + 1]) / 2.0
            cy = (ys[j] + ys[j + 1]) / 2.0
            if any(point_in_rect(cx, cy, rect) for rect in cleaned):
                area += (xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j])
    return area


def load_focus_file(path: str) -> list[Rect]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    items = data.get("rectangles", data if isinstance(data, list) else [])
    rects = []
    for item in items:
        if isinstance(item, dict) and "minE" in item:
            rects.append(
                normalize_rect((item["minE"], item["minN"], item["maxE"], item["maxN"]))
            )
        elif isinstance(item, (list, tuple)) and len(item) == 4:
            rects.append(normalize_rect(item))
    return rects


def save_focus_file(path: str, rects: list[Rect]) -> None:
    """Write focus-areas.json through a temp file and keep the previous copy as .bak."""
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    data = {
        "rectangles": [
            {"minE": r[0], "minN": r[1], "maxE": r[2], "maxN": r[3]} for r in rects
        ]
    }
    tmp = path + ".tmp"
    bak = path + ".bak"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    if os.path.isfile(path):
        shutil.copy2(path, bak)
    os.replace(tmp, path)


def format_rect_label(index: int, rect: Rect) -> str:
    width, height = rect_size_m(rect)
    area_m2 = rect_area_m2(rect)
    if area_m2 < 1000.0:
        area_text = f"{area_m2:.0f} m²"
    else:
        area_text = f"{area_m2 / 1_000_000.0:.3f} km²"
    return f"{index + 1}: {width:.0f} × {height:.0f} m, {area_text}"
