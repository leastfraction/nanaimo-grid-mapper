# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Build a compact contour cache from City of Nanaimo PolylineZ shapefiles.

Reads every "<sheet>SHP" folder under the orthophoto root. Source files are
never modified. The viewer loads the cache, not the shapefiles.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.contours import LEVEL_TOLERANCE_M, simplify, write_level

ELEVATION_FIELDS = ("ELEVATION", "ELEV", "CONTOUR", "HEIGHT", "Z", "ALTITUDE")
DEPRESSION_FIELDS = ("DEPRESS", "DEPRESSION", "SINK", "DEP")


def find_shapefiles(root: str) -> list[str]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        folder = os.path.basename(dirpath).upper()
        if not folder.endswith("SHP"):
            continue
        for name in filenames:
            if name.lower().endswith(".shp"):
                found.append(os.path.join(dirpath, name))
    return sorted(found)


def _field_map(reader) -> dict[str, int]:
    names = [field[0] for field in reader.fields[1:]]
    return {name.upper(): index for index, name in enumerate(names)}


def _elevation(shape, record, fields) -> float | None:
    for name in ELEVATION_FIELDS:
        if name in fields and record[fields[name]] not in (None, ""):
            try:
                return float(record[fields[name]])
            except (TypeError, ValueError):
                pass
    if getattr(shape, "z", None):
        return float(shape.z[0])
    return None


def _depression(record, fields) -> bool:
    for name in DEPRESSION_FIELDS:
        if name not in fields:
            continue
        value = str(record[fields[name]]).strip().upper()
        if value in {"1", "Y", "YES", "TRUE", "D"}:
            return True
    return False


def read_lines(paths: list[str]) -> tuple[list[dict], list[str]]:
    import shapefile

    lines = []
    sheets = []
    for path in paths:
        sheets.append(os.path.basename(os.path.dirname(path)))
        try:
            reader = shapefile.Reader(path)
        except Exception as error:
            print(f"Skipping unreadable shapefile {path}: {error}")
            continue
        fields = _field_map(reader)
        for shape_record in reader.iterShapeRecords():
            shape = shape_record.shape
            if shape.shapeType not in (shapefile.POLYLINEZ, shapefile.POLYLINE, 13, 3):
                continue
            elevation = _elevation(shape, shape_record.record, fields)
            if elevation is None or len(shape.points) < 2:
                continue
            parts = list(shape.parts) + [len(shape.points)]
            for start, end in zip(parts, parts[1:]):
                points = [(float(x), float(y)) for x, y in shape.points[start:end]]
                if len(points) >= 2:
                    lines.append(
                        {
                            "z": elevation,
                            "points": points,
                            "depression": _depression(shape_record.record, fields),
                        }
                    )
        reader.close()
    return lines, sheets


def build_cache(source: str, out_dir: str) -> dict:
    paths = find_shapefiles(source)
    if not paths:
        raise FileNotFoundError(f"No contour shapefiles found under {source}")
    lines, sheets = read_lines(paths)
    os.makedirs(out_dir, exist_ok=True)
    bounds = None
    for line in lines:
        for easting, northing in line["points"]:
            if bounds is None:
                bounds = [easting, northing, easting, northing]
            else:
                bounds[0] = min(bounds[0], easting)
                bounds[1] = min(bounds[1], northing)
                bounds[2] = max(bounds[2], easting)
                bounds[3] = max(bounds[3], northing)
    for level, tolerance in enumerate(LEVEL_TOLERANCE_M):
        simplified = []
        for line in lines:
            points = simplify(line["points"], tolerance)
            if len(points) >= 2:
                simplified.append({"z": line["z"], "points": points, "depression": line["depression"]})
        write_level(os.path.join(out_dir, f"level-{level}.bin"), simplified)
    meta = {
        "format": "nanaimo-contour-cache",
        "crs": "EPSG:3157",
        "verticalDatum": "CGVD28",
        "sheets": sheets,
        "lineCount": len(lines),
        "bounds": bounds,
        "levels": [{"level": i, "toleranceM": tol} for i, tol in enumerate(LEVEL_TOLERANCE_M)],
    }
    with open(os.path.join(out_dir, "contours.json"), "w", encoding="utf-8") as handle:
        json.dump(meta, handle, indent=2)
        handle.write("\n")
    return meta


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Cache Nanaimo contour shapefiles for the mapper.")
    parser.add_argument("source", help="Orthophoto root containing <sheet>SHP folders.")
    parser.add_argument("--out", required=True, help="Output folder for the contour cache.")
    args = parser.parse_args(argv)
    meta = build_cache(args.source, args.out)
    print(f"Cached {meta['lineCount']} contour lines from {', '.join(meta['sheets'])} into {args.out}")


if __name__ == "__main__":
    main()
