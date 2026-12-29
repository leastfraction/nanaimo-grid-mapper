# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Build a native-UTM JPEG tile pyramid from Nanaimo orthophoto sheets.

Level 0 is 4 cm/px. Each higher level doubles the pixel size. The default
build writes 16 cm/px for the whole area, plus coarser overview levels.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from PIL import Image, ImageDraw

# Allow `python tiler/build_tiles.py` from the repository root.
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.focus import rects_intersect as focus_rects_intersect
from app.focus import union_area_m2
from app.geo import CRS, CRS_NAME, ORIGIN_E, ORIGIN_N, parse_focus_rect
from tiler.tiff_jpeg import TiledJpegSource, find_tiff_tfw_pairs

TILE_PX = 256
BASE_MPP = 0.04
JPEG_QUALITY = 85
DEFAULT_FINEST_CM = 16
DEFAULT_FOCUS_CM = 8
PROGRESS_NAME = "build-progress.json"
METADATA_NAME = "tiles.json"
# Rough average of JPEG and partial PNG tiles, used only for the printed estimate.
ESTIMATED_TILE_BYTES = 28_000
DEFAULT_WORKERS = 1
DEFAULT_STRIP_ROWS = 256


def cm_to_level(cm: float) -> int:
    mpp = cm / 100.0
    level = int(round(math.log2(mpp / BASE_MPP)))
    expected = BASE_MPP * (2 ** level)
    if abs(expected - mpp) > 1e-9:
        raise ValueError(f"{cm} cm/px is not a power-of-two step from 4 cm/px.")
    return level


def level_mpp(level: int) -> float:
    return BASE_MPP * (2 ** level)


def tile_metres(level: int) -> float:
    return TILE_PX * level_mpp(level)


def tile_path(out_dir: str, level: int, col: int, row: int, ext: str) -> str:
    return os.path.join(out_dir, str(level), str(col), f"{row}.{ext}")


def existing_tile(out_dir: str, level: int, col: int, row: int) -> str | None:
    for ext in ("jpg", "png"):
        path = tile_path(out_dir, level, col, row, ext)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def load_progress(out_dir: str) -> dict:
    path = os.path.join(out_dir, PROGRESS_NAME)
    if not os.path.isfile(path):
        return {"completed": []}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save_progress(out_dir: str, progress: dict) -> None:
    path = os.path.join(out_dir, PROGRESS_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(progress, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def load_focus_rects(args) -> list[tuple[float, float, float, float]]:
    rects = []
    for text in args.focus_rect or []:
        rects.append(parse_focus_rect(text))
    if args.focus_json:
        with open(args.focus_json, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        items = data.get("rectangles", data if isinstance(data, list) else [])
        for item in items:
            if isinstance(item, dict):
                if "minE" in item:
                    rects.append(
                        (
                            float(item["minE"]),
                            float(item["minN"]),
                            float(item["maxE"]),
                            float(item["maxN"]),
                        )
                    )
                elif "lat1" in item:
                    rects.append(
                        parse_focus_rect(
                            f"{item['lat1']},{item['lng1']},{item['lat2']},{item['lng2']}"
                        )
                    )
            elif isinstance(item, (list, tuple)) and len(item) == 4:
                rects.append(parse_focus_rect(",".join(str(v) for v in item)))
    cleaned = []
    for min_e, min_n, max_e, max_n in rects:
        cleaned.append((min(min_e, max_e), min(min_n, max_n), max(min_e, max_e), max(min_n, max_n)))
    return cleaned


def open_sources(root: str) -> list[TiledJpegSource]:
    pairs = find_tiff_tfw_pairs(root)
    if not pairs:
        raise SystemExit(f"No TIFF+TFW pairs found under {root}")
    sources = []
    print(f"Found {len(pairs)} TIFF+TFW pairs.")
    for index, (tif_path, tfw_path) in enumerate(pairs, start=1):
        print(f"  [{index}/{len(pairs)}] {os.path.relpath(tif_path, root)}")
        sources.append(TiledJpegSource(tif_path, tfw_path))
    return sources


def coverage_bounds(sources: list[TiledJpegSource]) -> tuple[float, float, float, float]:
    west = min(src.west for src in sources)
    south = min(src.south for src in sources)
    east = max(src.east for src in sources)
    north = max(src.north for src in sources)
    return west, south, east, north


def pyramid_extent(
    sources: list[TiledJpegSource], origin_e: float, origin_n: float
) -> tuple[float, float, float, float]:
    west, south, east, north = coverage_bounds(sources)
    # Keep the design origin. Expand east/south if a sheet sits outside the
    # default Nanaimo box; north/west of the origin needs a shifted origin.
    if west < origin_e - 0.05 or north > origin_n + 0.05:
        raise SystemExit(
            "Imagery extends north or west of the pyramid origin. "
            "Rebuild with a shifted --origin-e / --origin-n."
        )
    max_e = max(east, origin_e)
    min_n = min(south, origin_n)
    return origin_e, min_n, max_e, origin_n


def tile_range_for_extent(
    extent: tuple[float, float, float, float], level: int
) -> tuple[int, int, int, int]:
    origin_e, min_n, max_e, origin_n = extent
    size = tile_metres(level)
    cols = max(1, math.ceil((max_e - origin_e) / size - 1e-9))
    rows = max(1, math.ceil((origin_n - min_n) / size - 1e-9))
    return 0, 0, cols, rows


def tile_bounds(level: int, col: int, row: int, origin_e: float, origin_n: float):
    size = tile_metres(level)
    west = origin_e + col * size
    north = origin_n - row * size
    return west, north - size, west + size, north


def rects_intersect(a, b) -> bool:
    return focus_rects_intersect(a, b)


def overlap_rect(a, b):
    west = max(a[0], b[0])
    south = max(a[1], b[1])
    east = min(a[2], b[2])
    north = min(a[3], b[3])
    if east <= west or north <= south:
        return None
    return west, south, east, north


def tile_is_empty(image: Image.Image) -> bool:
    alpha = image.getchannel("A")
    return alpha.getextrema()[1] == 0


def tile_is_partial(image: Image.Image) -> bool:
    alpha = image.getchannel("A")
    extrema = alpha.getextrema()
    return extrema[0] < 255


def write_tile(out_dir: str, level: int, col: int, row: int, image: Image.Image) -> str | None:
    if tile_is_empty(image):
        return None
    folder = os.path.join(out_dir, str(level), str(col))
    os.makedirs(folder, exist_ok=True)
    if tile_is_partial(image):
        path = tile_path(out_dir, level, col, row, "png")
        tmp = path + ".tmp"
        image.save(tmp, format="PNG")
        os.replace(tmp, path)
        return path
    path = tile_path(out_dir, level, col, row, "jpg")
    tmp = path + ".tmp"
    image.convert("RGB").save(tmp, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    os.replace(tmp, path)
    return path


def reduce_source(source, level: int, strip: int = DEFAULT_STRIP_ROWS) -> Image.Image:
    """Decode one source in strips and return an RGBA image at this level's scale."""
    mpp = level_mpp(level)
    out_w = max(1, int(round(source.width * source.pixel_size_x / mpp)))
    out_h = max(1, int(round(source.height * abs(source.pixel_size_y) / mpp)))
    reduced = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    strip = max(64, int(strip))
    for top in range(0, source.height, strip):
        bottom = min(source.height, top + strip)
        window = source.read_window(0, top, source.width, bottom).convert("RGBA")
        dest_top = int(round(top * abs(source.pixel_size_y) / mpp))
        dest_bottom = int(round(bottom * abs(source.pixel_size_y) / mpp))
        dest_bottom = min(out_h, max(dest_top + 1, dest_bottom))
        dest_top = min(dest_top, out_h - 1)
        piece = window.resize((out_w, dest_bottom - dest_top), Image.Resampling.BOX)
        reduced.paste(piece, (0, dest_top))
        print(
            f"    decoded rows {bottom}/{source.height}",
            end="\r",
            flush=True,
        )
    print()
    return reduced


def stamp_reduced_source(
    reduced: Image.Image,
    source,
    out_dir: str,
    level: int,
    origin_e: float,
    origin_n: float,
    clip_rects,
    skip_existing: bool,
    allowed_tiles: set[tuple[int, int]] | None = None,
) -> int:
    mpp = level_mpp(level)
    size = tile_metres(level)
    col0 = math.floor((source.west - origin_e) / size)
    col1 = math.floor((source.east - origin_e - 1e-9) / size)
    row0 = math.floor((origin_n - source.north) / size)
    row1 = math.floor((origin_n - source.south - 1e-9) / size)
    written = 0
    for row in range(row0, row1 + 1):
        for col in range(col0, col1 + 1):
            if allowed_tiles is not None and (col, row) not in allowed_tiles:
                continue
            bounds = tile_bounds(level, col, row, origin_e, origin_n)
            if clip_rects and not any(rects_intersect(bounds, rect) for rect in clip_rects):
                continue
            if skip_existing and existing_tile(out_dir, level, col, row):
                continue
            west, south, east, north = bounds
            canvas = Image.new("RGBA", (TILE_PX, TILE_PX), (0, 0, 0, 0))
            existing = existing_tile(out_dir, level, col, row)
            if existing:
                with Image.open(existing) as image:
                    canvas.paste(image.convert("RGBA"), (0, 0))

            overlap = overlap_rect(bounds, source.bounds())
            if overlap is None:
                continue
            ow, osouth, oe, on = overlap

            src_left = int(round((ow - source.west) / mpp))
            src_right = int(round((oe - source.west) / mpp))
            src_top = int(round((source.north - on) / mpp))
            src_bottom = int(round((source.north - osouth) / mpp))
            src_left = max(0, min(reduced.size[0], src_left))
            src_right = max(0, min(reduced.size[0], src_right))
            src_top = max(0, min(reduced.size[1], src_top))
            src_bottom = max(0, min(reduced.size[1], src_bottom))
            if src_right <= src_left or src_bottom <= src_top:
                continue
            dst_left = int(round((ow - west) / mpp))
            dst_top = int(round((north - on) / mpp))
            piece = reduced.crop((src_left, src_top, src_right, src_bottom))
            expected = (max(1, int(round((oe - ow) / mpp))), max(1, int(round((on - osouth) / mpp))))
            if piece.size != expected:
                piece = piece.resize(expected, Image.Resampling.BILINEAR)
            if clip_rects:
                mask = _union_mask(bounds, clip_rects, mpp)
                piece_mask = mask.crop(
                    (dst_left, dst_top, dst_left + piece.size[0], dst_top + piece.size[1])
                )
                canvas.paste(piece, (dst_left, dst_top), piece_mask)
            else:
                canvas.paste(piece, (dst_left, dst_top), piece)
            if write_tile(out_dir, level, col, row, canvas):
                written += 1
    return written


def _union_mask(tile_box, clip_rects, mpp: float) -> Image.Image:
    """White where the tile lies inside any focus rectangle."""
    mask = Image.new("L", (TILE_PX, TILE_PX), 0)
    draw = ImageDraw.Draw(mask)
    west, south, east, north = tile_box
    for rect in clip_rects:
        piece = overlap_rect(tile_box, rect)
        if piece is None:
            continue
        left = int(round((piece[0] - west) / mpp))
        right = int(round((piece[2] - west) / mpp))
        top = int(round((north - piece[3]) / mpp))
        bottom = int(round((north - piece[1]) / mpp))
        draw.rectangle((left, top, max(left, right - 1), max(top, bottom - 1)), fill=255)
    return mask


def focus_tile_indices(
    clip_rects,
    level: int,
    origin_e: float,
    origin_n: float,
    coverage: tuple[float, float, float, float],
) -> set[tuple[int, int]]:
    """Unique tile indices that meet both a focus rectangle and the imagery."""
    size = tile_metres(level)
    indices: set[tuple[int, int]] = set()
    cover_w, cover_s, cover_e, cover_n = coverage
    for rect in clip_rects:
        piece = overlap_rect(rect, (cover_w, cover_s, cover_e, cover_n))
        if piece is None:
            continue
        col0 = math.floor((piece[0] - origin_e) / size)
        col1 = math.floor((piece[2] - origin_e - 1e-9) / size)
        row0 = math.floor((origin_n - piece[3]) / size)
        row1 = math.floor((origin_n - piece[1] - 1e-9) / size)
        for row in range(row0, row1 + 1):
            for col in range(col0, col1 + 1):
                bounds = tile_bounds(level, col, row, origin_e, origin_n)
                if rects_intersect(bounds, piece):
                    indices.add((col, row))
    return indices


def estimate_focus_build(clip_rects, sources, focus_level, origin_e, origin_n) -> dict:
    coverage = coverage_bounds(sources)
    area_m2 = union_area_m2(clip_rects)
    indices = focus_tile_indices(clip_rects, focus_level, origin_e, origin_n, coverage)
    tile_count = len(indices)
    return {
        "rectangles": len(clip_rects),
        "areaKm2": area_m2 / 1_000_000.0,
        "tileCount": tile_count,
        "estimatedBytes": tile_count * ESTIMATED_TILE_BYTES,
        "level": focus_level,
        "cm": level_mpp(focus_level) * 100.0,
    }


def print_focus_estimate(estimate: dict) -> None:
    megabytes = estimate["estimatedBytes"] / (1024.0 * 1024.0)
    area = estimate["areaKm2"]
    area_text = f"{area:.3f} km²" if area >= 0.001 else f"{area * 1_000_000.0:.0f} m²"
    print(
        f"Focus rectangles: {estimate['rectangles']}; "
        f"union area {area_text}"
    )
    print(
        f"Focus level {estimate['level']} ({estimate['cm']:.0f} cm/px): "
        f"about {estimate['tileCount']} tiles, roughly {megabytes:.1f} MB"
    )


def lower_process_priority() -> None:
    if os.name == "nt":
        try:
            import ctypes

            below_normal = 0x00004000
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(handle, below_normal)
        except Exception:
            pass
        return
    try:
        os.nice(10)
    except OSError:
        pass


def build_level_from_sources(
    sources,
    out_dir,
    level,
    extent,
    origin_e,
    origin_n,
    clip_rects,
    progress,
    label,
    workers: int = DEFAULT_WORKERS,
    strip_rows: int = DEFAULT_STRIP_ROWS,
    allowed_tiles: set[tuple[int, int]] | None = None,
) -> dict:
    key = f"level-{level}"
    level_done = key in progress.get("completed", [])
    print(f"Level {level} ({level_mpp(level)*100:.0f} cm/px): {label}")
    if level_done:
        print("  already complete; skipping existing tiles.")
        return {"written": 0, "skipped": 1, "empty": 0, "candidates": 0}

    done_sources = set(progress.get("sources", {}).get(key, []))
    written = 0
    started = time.time()
    workers = max(1, int(workers))
    pending = []
    for index, source in enumerate(sources, start=1):
        source_id = os.path.abspath(source.tif_path)
        if source_id in done_sources:
            print(f"  [{index}/{len(sources)}] skip {os.path.basename(source.tif_path)}")
            continue
        if clip_rects and not any(rects_intersect(source.bounds(), rect) for rect in clip_rects):
            done_sources.add(source_id)
            continue
        pending.append((index, source, source_id))

    def decode(item):
        _index, source, _source_id = item
        return reduce_source(source, level, strip_rows)

    # Decode one source at a time by default. A second worker overlaps the next
    # decode with stamping, at the cost of another reduced image in memory.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future = None
        next_item = 0
        if pending:
            future = pool.submit(decode, pending[0])
            next_item = 1
        while future is not None:
            index, source, source_id = pending[next_item - 1]
            print(f"  [{index}/{len(sources)}] {os.path.basename(source.tif_path)}")
            reduced = future.result()
            future = pool.submit(decode, pending[next_item]) if next_item < len(pending) else None
            if future is not None:
                next_item += 1
            written += stamp_reduced_source(
                reduced,
                source,
                out_dir,
                level,
                origin_e,
                origin_n,
                clip_rects,
                skip_existing=False,
                allowed_tiles=allowed_tiles,
            )
            reduced.close()
            done_sources.add(source_id)
            progress.setdefault("sources", {})[key] = sorted(done_sources)
            save_progress(out_dir, progress)
            print(f"    wrote/updated tiles, {time.time() - started:.1f}s elapsed")

    if key not in progress["completed"]:
        progress["completed"].append(key)
    save_progress(out_dir, progress)
    return {"written": written, "skipped": 0, "empty": 0, "candidates": 0}


def load_child_tile(out_dir: str, level: int, col: int, row: int) -> Image.Image | None:
    path = existing_tile(out_dir, level, col, row)
    if not path:
        return None
    with Image.open(path) as image:
        return image.convert("RGBA")


def build_coarser_level(out_dir, level, extent, origin_e, origin_n, progress) -> dict:
    finer = level - 1
    col0, row0, cols, rows = tile_range_for_extent(extent, level)
    written = skipped = empty = 0
    total = cols * rows
    done = 0
    print(f"Level {level} ({level_mpp(level)*100:.0f} cm/px): combining level {finer}.")
    for row in range(rows):
        for col in range(cols):
            done += 1
            if existing_tile(out_dir, level, col, row):
                skipped += 1
                continue
            mosaic = Image.new("RGBA", (TILE_PX * 2, TILE_PX * 2), (0, 0, 0, 0))
            any_child = False
            for dy in range(2):
                for dx in range(2):
                    child = load_child_tile(out_dir, finer, col * 2 + dx, row * 2 + dy)
                    if child is None:
                        continue
                    mosaic.paste(child, (dx * TILE_PX, dy * TILE_PX))
                    any_child = True
            if not any_child:
                empty += 1
                continue
            reduced = mosaic.resize((TILE_PX, TILE_PX), Image.Resampling.BOX)
            path = write_tile(out_dir, level, col, row, reduced)
            if path is None:
                empty += 1
            else:
                written += 1
            if done % 25 == 0 or done == total:
                print(f"  {done}/{total} tiles, wrote {written}, skipped {skipped}, empty {empty}")
    key = f"level-{level}"
    if key not in progress["completed"]:
        progress["completed"].append(key)
    save_progress(out_dir, progress)
    return {"written": written, "skipped": skipped, "empty": empty, "candidates": total}


def coarsest_level(extent) -> int:
    origin_e, min_n, max_e, origin_n = extent
    width = max_e - origin_e
    height = origin_n - min_n
    level = 0
    while True:
        size = tile_metres(level)
        cols = math.ceil(width / size - 1e-9)
        rows = math.ceil(height / size - 1e-9)
        if cols <= 2 and rows <= 2:
            return level
        level += 1
        if level > 20:
            return level


def write_metadata(
    out_dir,
    sources,
    extent,
    origin_e,
    origin_n,
    built_levels,
    focus_rects,
    finest_level,
    focus_level,
) -> str:
    west, south, east, north = coverage_bounds(sources)
    levels = {}
    for level in built_levels:
        levels[str(level)] = {
            "metresPerPixel": level_mpp(level),
            "cmPerPixel": level_mpp(level) * 100.0,
            "tileMetres": tile_metres(level),
        }
    meta = {
        "crs": CRS,
        "crsName": CRS_NAME,
        "originE": origin_e,
        "originN": origin_n,
        "tileSize": TILE_PX,
        "baseMetresPerPixel": BASE_MPP,
        "jpegQuality": JPEG_QUALITY,
        "extent": [extent[0], extent[1], extent[2], extent[3]],
        "coverage": [west, south, east, north],
        "finestLevel": finest_level,
        "focusLevel": focus_level,
        "focusRectangles": [
            {"minE": r[0], "minN": r[1], "maxE": r[2], "maxN": r[3]} for r in focus_rects
        ],
        "levels": levels,
        "sources": [
            {
                "file": os.path.basename(src.tif_path),
                "west": src.west,
                "south": src.south,
                "east": src.east,
                "north": src.north,
                "width": src.width,
                "height": src.height,
            }
            for src in sources
        ],
        "builtAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    path = os.path.join(out_dir, METADATA_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(meta, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)
    return path


def _focus_signature(rects) -> list:
    return [[round(v, 3) for v in rect] for rect in rects]


def build(args) -> None:
    source_root = os.path.abspath(args.source)
    out_dir = os.path.abspath(args.out)

    finest_level = cm_to_level(args.finest_cm)
    focus_level = cm_to_level(args.focus_cm)
    focus_rects = load_focus_rects(args)
    origin_e = args.origin_e
    origin_n = args.origin_n
    workers = max(1, int(getattr(args, "workers", DEFAULT_WORKERS)))
    strip_rows = max(64, int(getattr(args, "strip_rows", DEFAULT_STRIP_ROWS)))

    if not args.normal_priority:
        lower_process_priority()

    sources = open_sources(source_root)
    try:
        extent = pyramid_extent(sources, origin_e, origin_n)
        print(
            f"Pyramid origin E {origin_e:.3f} N {origin_n:.3f}; "
            f"extent E {extent[0]:.3f}-{extent[2]:.3f} N {extent[1]:.3f}-{extent[3]:.3f}"
        )
        print(f"Workers: {workers}; strip rows: {strip_rows}")

        focus_tiles = None
        if focus_rects and focus_level < finest_level:
            estimate = estimate_focus_build(
                focus_rects, sources, focus_level, origin_e, origin_n
            )
            print_focus_estimate(estimate)
            focus_tiles = focus_tile_indices(
                focus_rects, focus_level, origin_e, origin_n, coverage_bounds(sources)
            )

        if args.dry_run:
            print("Dry run: no files written.")
            return

        os.makedirs(out_dir, exist_ok=True)
        progress = load_progress(out_dir)
        progress.setdefault("completed", [])
        progress["source"] = source_root
        progress["out"] = out_dir

        built_levels = []

        stats = build_level_from_sources(
            sources,
            out_dir,
            finest_level,
            extent,
            origin_e,
            origin_n,
            None,
            progress,
            "full area",
            workers=workers,
            strip_rows=strip_rows,
        )
        print(f"  done: {stats}")
        built_levels.append(finest_level)

        last = coarsest_level(extent)
        for level in range(finest_level + 1, last + 1):
            stats = build_coarser_level(out_dir, level, extent, origin_e, origin_n, progress)
            print(f"  done: {stats}")
            built_levels.append(level)

        if focus_rects and focus_level < finest_level:
            signature = _focus_signature(focus_rects)
            if progress.get("focusSignature") != signature:
                key = f"level-{focus_level}"
                if key in progress["completed"]:
                    progress["completed"].remove(key)
                progress.setdefault("sources", {}).pop(key, None)
            stats = build_level_from_sources(
                sources,
                out_dir,
                focus_level,
                extent,
                origin_e,
                origin_n,
                focus_rects,
                progress,
                "focus areas",
                workers=workers,
                strip_rows=strip_rows,
                allowed_tiles=focus_tiles,
            )
            progress["focusSignature"] = signature
            save_progress(out_dir, progress)
            print(f"  done: {stats}")
            built_levels.append(focus_level)

        meta_path = write_metadata(
            out_dir,
            sources,
            extent,
            origin_e,
            origin_n,
            sorted(set(built_levels)),
            focus_rects,
            finest_level,
            focus_level if focus_rects and focus_level < finest_level else None,
        )
        print(f"Wrote {meta_path}")
    finally:
        for source in sources:
            source.close()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Build a native-UTM tile pyramid from Nanaimo orthophoto sheets."
    )
    parser.add_argument("source", help="Orthophoto root folder, searched recursively for TIFF+TFW pairs.")
    parser.add_argument("--out", required=True, help="Output folder for the tile pyramid.")
    parser.add_argument(
        "--finest-cm",
        type=float,
        default=DEFAULT_FINEST_CM,
        help="Finest full-area level in cm/px. Default 16. Use 4 for full 4 cm detail.",
    )
    parser.add_argument(
        "--focus-cm",
        type=float,
        default=DEFAULT_FOCUS_CM,
        help="Focus-area level in cm/px. Default 8.",
    )
    parser.add_argument(
        "--focus-rect",
        action="append",
        help="Focus rectangle as minE,minN,maxE,maxN or lat1,lng1,lat2,lng2. Repeatable.",
    )
    parser.add_argument("--focus-json", help="JSON file of focus rectangles drawn in the viewer.")
    parser.add_argument("--origin-e", type=float, default=ORIGIN_E)
    parser.add_argument("--origin-n", type=float, default=ORIGIN_N)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the focus-area estimate and exit without writing tiles.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="Source images to decode at once. Default 1, to keep memory down.",
    )
    parser.add_argument(
        "--strip-rows",
        type=int,
        default=DEFAULT_STRIP_ROWS,
        help="Source rows decoded at a time. Default 256.",
    )
    parser.add_argument(
        "--normal-priority",
        action="store_true",
        help="Leave the process at normal priority. The default is below normal.",
    )
    return parser.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    build(args)


if __name__ == "__main__":
    main()
