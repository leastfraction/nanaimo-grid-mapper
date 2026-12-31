# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Engine-neutral game export: JSON, renamed photo copies and map images."""

from __future__ import annotations

import csv
import json
import math
import os
import shutil
from datetime import datetime

from PIL import Image, ImageDraw, ImageFilter

from app.contours import ContourIndex, load_level, metres_to_feet, room_elevation
from app.geo import utm_to_latlon
from app.grid import hex_corners, point_to_hex
from app.media import heading_direction, register_heif
from app.paths import end_position, path_points, refresh_all_paths
from app.project import derived_filler_cells, find_media, resolve_media_path
from app.validate import export_blocked, validate_project

EXPORT_FORMAT = "nanaimo-game-world"
EXPORT_SCHEMA = 2
MAP_LONG_SIDE = 1800
# Nanaimo magnetic declination is about 16 degrees east.
DECLINATION_DEG = 16.0
ATTRIBUTION = "Orthophotography: City of Nanaimo, 2026"


def heading_to_true(heading: float | None, heading_ref: str | None) -> float | None:
    if heading is None:
        return None
    value = float(heading)
    if heading_ref == "magnetic":
        value += DECLINATION_DEG
    return value % 360.0


def _area_code(project: dict, area_id: str | None) -> str:
    for area in project.get("areas", []):
        if area["id"] == area_id:
            return area.get("code") or "xx"
    return "xx"


def _map_xy(extent, easting: float, northing: float) -> list[float]:
    west, south, east, north = extent
    width = max(east - west, 1e-6)
    height = max(north - south, 1e-6)
    return [round((easting - west) / width, 6), round((north - northing) / height, 6)]


def _cell_id(project: dict, position) -> str | None:
    if not position:
        return None
    from app.project import cell_id_at

    return cell_id_at(project, position[0], position[1])


def build_game_world(
    project: dict,
    extent,
    view_files: dict[str, str],
    map_size: tuple[int, int],
    contour_index: ContourIndex | None = None,
) -> dict:
    refresh_all_paths(project)
    rooms_out = []
    exits_by_room: dict[str, list] = {room["id"]: [] for room in project["rooms"]}
    paths_out = []
    active_ids = {room["id"] for room in project["rooms"]}
    for path in project.get("paths", []):
        if path.get("from") and path["from"] not in active_ids:
            continue
        if path.get("to") and path["to"] not in active_ids:
            continue
        points = path_points(project, path)
        paths_out.append(
            {
                "id": path["id"],
                "from": path.get("from"),
                "to": path.get("to"),
                "fromPoint": None if path.get("from") else end_position(project, path, "from"),
                "toPoint": None if path.get("to") else end_position(project, path, "to"),
                "bidirectional": bool(path.get("bidirectional")),
                "type": path.get("type") or "trail",
                "locked": bool(path.get("locked")),
                "bends": [list(bend) for bend in path.get("bends") or []],
                "points": points,
                "mapPoints": [_map_xy(extent, point[0], point[1]) for point in points],
                "lengthM": path.get("lengthM"),
                "departureBearingDeg": path.get("departureBearingDeg"),
                "arrivalBearingDeg": path.get("arrivalBearingDeg"),
                "returnDepartureBearingDeg": path.get("returnDepartureBearingDeg"),
                "returnArrivalBearingDeg": path.get("returnArrivalBearingDeg"),
                "exitLabel": path.get("exitLabel"),
                "returnLabel": path.get("returnLabel"),
            }
        )
        if path.get("from") in exits_by_room and path.get("to"):
            bearing = path.get("departureBearingDeg")
            exits_by_room[path["from"]].append(
                {
                    "path": path["id"],
                    "to": path["to"],
                    "bearingDeg": bearing,
                    "arrivalBearingDeg": path.get("arrivalBearingDeg"),
                    "direction": heading_direction(bearing),
                    "label": path.get("exitLabel") or heading_direction(bearing),
                }
            )
        if path.get("bidirectional") and path.get("to") in exits_by_room and path.get("from"):
            bearing = path.get("returnDepartureBearingDeg")
            exits_by_room[path["to"]].append(
                {
                    "path": path["id"],
                    "to": path["from"],
                    "bearingDeg": bearing,
                    "arrivalBearingDeg": path.get("returnArrivalBearingDeg"),
                    "direction": heading_direction(bearing),
                    "label": path.get("returnLabel") or heading_direction(bearing),
                }
            )

    for room in project["rooms"]:
        position = room.get("position")
        lat_lng = None
        mapped = None
        if position:
            lat, lon = utm_to_latlon(position[0], position[1])
            lat_lng = [round(lat, 6), round(lon, 6)]
            mapped = _map_xy(extent, position[0], position[1])
        views = []
        for index, view in enumerate(room.get("views", []), start=1):
            heading = heading_to_true(view.get("headingDeg"), view.get("headingRef"))
            views.append(
                {
                    "id": view["id"],
                    "file": view_files.get(view["id"]),
                    "type": "photo",
                    "label": view.get("label"),
                    "headingDeg": None if heading is None else round(heading, 1),
                    "direction": heading_direction(heading),
                }
            )
        elevation, source = room_elevation(room, contour_index)
        rooms_out.append(
            {
                "id": room["id"],
                "name": room.get("name"),
                "area": room.get("area"),
                "position": list(position) if position else None,
                "latLng": lat_lng,
                "map": mapped,
                "cell": _cell_id(project, position),
                "views": views,
                "exits": exits_by_room.get(room["id"], []),
                "fast_travel": room.get("fast_travel") or "none",
                "elevationM": elevation,
                "elevationFt": None if elevation is None else round(metres_to_feet(elevation), 1),
                "elevationSource": source,
            }
        )

    from app.project import grid_kind

    prefix = "sq" if grid_kind(project) == "square" else "hex"
    filler = [f"{prefix}:{a},{b}" for a, b in sorted(derived_filler_cells(project))]
    return {
        "format": EXPORT_FORMAT,
        "schemaVersion": EXPORT_SCHEMA,
        "crs": "EPSG:3157",
        "attribution": ATTRIBUTION,
        "startRoom": project.get("startRoom"),
        "areas": project.get("areas", []),
        "extent": list(extent),
        "grid": project["grid"],
        "mapImage": {
            "file": "map-posterized.png",
            "referenceFile": "map-reference.png",
            "annotatedFile": "map-annotated.png",
            "width": map_size[0],
            "height": map_size[1],
        },
        "rooms": rooms_out,
        "paths": paths_out,
        "fillerCells": filler,
    }


def render_reference(tiles_folder: str, long_side: int = MAP_LONG_SIDE) -> tuple[Image.Image, list[float]]:
    with open(os.path.join(tiles_folder, "tiles.json"), "r", encoding="utf-8") as handle:
        meta = json.load(handle)
    extent = [float(v) for v in meta["extent"]]
    west, south, east, north = extent
    width_m = max(east - west, 1e-6)
    height_m = max(north - south, 1e-6)
    if width_m >= height_m:
        out_w = long_side
        out_h = max(1, int(round(long_side * height_m / width_m)))
    else:
        out_h = long_side
        out_w = max(1, int(round(long_side * width_m / height_m)))
    target_mpp = width_m / out_w
    levels = {int(level): info for level, info in meta.get("levels", {}).items()}
    level = min(levels, key=lambda item: abs(math.log(float(levels[item]["metresPerPixel"]) / target_mpp)))
    mpp = float(levels[level]["metresPerPixel"])
    tile_size = int(meta["tileSize"])
    tile_m = tile_size * mpp
    origin_e = float(meta["originE"])
    origin_n = float(meta["originN"])
    canvas = Image.new("RGB", (out_w, out_h), (32, 36, 40))
    col0 = math.floor((west - origin_e) / tile_m)
    col1 = math.floor((east - origin_e) / tile_m)
    row0 = math.floor((origin_n - north) / tile_m)
    row1 = math.floor((origin_n - south) / tile_m)
    for row in range(row0, row1 + 1):
        for col in range(col0, col1 + 1):
            tile = None
            for ext in ("jpg", "png"):
                candidate = os.path.join(tiles_folder, str(level), str(col), f"{row}.{ext}")
                if os.path.isfile(candidate):
                    tile = Image.open(candidate).convert("RGB")
                    break
            if tile is None:
                continue
            tile_west = origin_e + col * tile_m
            tile_north = origin_n - row * tile_m
            x = int(round((tile_west - west) / width_m * out_w))
            y = int(round((north - tile_north) / height_m * out_h))
            draw_w = max(1, int(round(tile_m / width_m * out_w)))
            draw_h = max(1, int(round(tile_m / height_m * out_h)))
            canvas.paste(tile.resize((draw_w, draw_h), Image.Resampling.BILINEAR), (x, y))
            tile.close()
    return canvas, extent


def posterize_image(image: Image.Image, colours: int = 16, blur: float = 0.0) -> Image.Image:
    work = image.convert("RGB")
    if blur and blur > 0:
        work = work.filter(ImageFilter.GaussianBlur(radius=float(blur)))
    colours = max(2, min(256, int(colours)))
    return work.quantize(colors=colours, method=Image.Quantize.MEDIANCUT).convert("RGB")


def annotate_map(image: Image.Image, project: dict, extent) -> Image.Image:
    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)
    width, height = annotated.size
    west, south, east, north = extent

    def xy(point):
        mapped = _map_xy(extent, point[0], point[1])
        return mapped[0] * width, mapped[1] * height

    grid = project["grid"]
    size = float(grid["cellSizeM"])
    # Draw a light grid around room cells only, so a large map stays cheap.
    seen = set()
    for room in project["rooms"]:
        if not room.get("position"):
            continue
        q, r = point_to_hex(room["position"][0], room["position"][1], size, grid["originE"], grid["originN"])
        if (q, r) in seen:
            continue
        seen.add((q, r))
        corners = hex_corners(q, r, size, grid["originE"], grid["originN"])
        draw.line([xy(corner) for corner in corners] + [xy(corners[0])], fill=(240, 208, 128), width=1)
    for path in project.get("paths", []):
        points = path_points(project, path)
        if len(points) >= 2:
            draw.line([xy(point) for point in points], fill=(255, 220, 120), width=2)
    for room in project["rooms"]:
        if not room.get("position"):
            continue
        x, y = xy(room["position"])
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(255, 179, 71), outline=(20, 20, 20))
    return annotated


def _copy_view(source: str, dest: str) -> None:
    ext = os.path.splitext(source)[1].lower()
    if ext in {".heic", ".heif"}:
        register_heif()
        with Image.open(source) as image:
            image.convert("RGB").save(dest, quality=90)
        return
    shutil.copy2(source, dest)


def export_world(
    project: dict,
    project_path: str,
    tiles_folder: str | None,
    exports_dir: str,
    colours: int = 16,
    blur: float = 0.0,
    long_side: int = MAP_LONG_SIDE,
    contours_folder: str | None = None,
) -> str:
    extent = None
    if tiles_folder and os.path.isfile(os.path.join(tiles_folder, "tiles.json")):
        with open(os.path.join(tiles_folder, "tiles.json"), "r", encoding="utf-8") as handle:
            extent = [float(v) for v in json.load(handle)["extent"]]
    contour_index = None
    if contours_folder and os.path.isfile(os.path.join(contours_folder, "contours.json")):
        contour_index = ContourIndex(load_level(contours_folder, 0))
    issues = validate_project(project, project_path, extent, contour_index)
    if export_blocked(issues):
        messages = "; ".join(issue["message"] for issue in issues if issue["severity"] == "error")
        raise ValueError(messages)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final_dir = os.path.join(exports_dir, stamp)
    tmp_dir = final_dir + ".tmp"
    if os.path.isdir(tmp_dir):
        shutil.rmtree(tmp_dir)
    os.makedirs(os.path.join(tmp_dir, "media"), exist_ok=True)

    view_files = {}
    log_rows = []
    for room in project["rooms"]:
        code = _area_code(project, room.get("area"))
        for index, view in enumerate(room.get("views", []), start=1):
            media = find_media(project, view["media"])
            if media is None:
                continue
            source = resolve_media_path(project_path, media["source"])
            if not os.path.isfile(source):
                continue
            ext = os.path.splitext(source)[1].lower()
            out_ext = ".jpg" if ext in {".heic", ".heif", ".jpeg"} else ext or ".jpg"
            name = f"{code}_{room['id']}_{index:02d}{out_ext}"
            dest = os.path.join(tmp_dir, "media", name)
            before = os.path.getsize(source)
            _copy_view(source, dest)
            if os.path.getsize(source) != before:
                raise RuntimeError(f"Export changed the original photo {source}")
            view_files[view["id"]] = "media/" + name
            log_rows.append((source, "media/" + name))

    if tiles_folder and extent:
        reference, extent = render_reference(tiles_folder, long_side)
    else:
        reference = Image.new("RGB", (long_side, long_side), (32, 36, 40))
        extent = extent or [0, 0, 1, 1]
    annotated = annotate_map(reference, project, extent)
    poster = posterize_image(reference, colours=colours, blur=blur)
    reference.save(os.path.join(tmp_dir, "map-reference.png"))
    annotated.save(os.path.join(tmp_dir, "map-annotated.png"))
    poster.save(os.path.join(tmp_dir, "map-posterized.png"))

    world = build_game_world(project, extent, view_files, reference.size, contour_index)
    with open(os.path.join(tmp_dir, "game-world.json"), "w", encoding="utf-8") as handle:
        json.dump(world, handle, indent=2)
        handle.write("\n")
    with open(os.path.join(tmp_dir, "rename-log.csv"), "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["original", "exported"])
        writer.writerows(log_rows)

    os.makedirs(exports_dir, exist_ok=True)
    os.replace(tmp_dir, final_dir)
    return final_dir
