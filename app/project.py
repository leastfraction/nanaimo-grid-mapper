# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Project file: the source of truth for rooms, views and media."""

from __future__ import annotations

import copy
import json
import os
import shutil
from datetime import datetime, timezone

from app.geo import ORIGIN_E, ORIGIN_N, latlon_to_utm
from app.grid import DEFAULT_CELL_SIZE_M, hex_centre, point_to_hex
from app.media import heading_direction, read_photo_metadata

FORMAT = "nanaimo-grid-mapper-project"
SCHEMA_VERSION = 1
BACKUP_COUNT = 5
FAST_TRAVEL_MODES = ("none", "unlock_on_visit", "fast_travel_only")

DEFAULT_AREAS = [
    {"id": "bowen-park", "name": "Bowen Park", "code": "bp"},
    {"id": "waterfront", "name": "Waterfront", "code": "wf"},
    {"id": "saysutshun", "name": "Saysutshun (Newcastle Island)", "code": "ni"},
    {"id": "downtown", "name": "Downtown", "code": "dt"},
    {"id": "south-downtown", "name": "South downtown", "code": "sd"},
]


def new_project(tiles: str | None = "tiles/tiles.json") -> dict:
    return {
        "format": FORMAT,
        "schemaVersion": SCHEMA_VERSION,
        "crs": "EPSG:3157",
        "tiles": tiles,
        "grid": {
            "type": "hex",
            "orientation": "pointy",
            "cellSizeM": DEFAULT_CELL_SIZE_M,
            "originE": ORIGIN_E,
            "originN": ORIGIN_N,
        },
        "startRoom": None,
        "nextRoomNumber": 1,
        "nextViewNumber": 1,
        "nextMediaNumber": 1,
        "nextPathNumber": 1,
        "areas": copy.deepcopy(DEFAULT_AREAS),
        "rooms": [],
        "media": [],
        "paths": [],
        "filler": [],
        "inactiveRooms": [],
    }


def _room_id(number: int) -> str:
    return f"r{number:04d}"


def _view_id(number: int) -> str:
    return f"v{number:04d}"


def _media_id(number: int) -> str:
    return f"m{number:04d}"


def find_room(project: dict, room_id: str) -> dict | None:
    for room in project["rooms"]:
        if room["id"] == room_id:
            return room
    return None


def find_media(project: dict, media_id: str) -> dict | None:
    for item in project["media"]:
        if item["id"] == media_id:
            return item
    return None


def assigned_media_ids(project: dict) -> set[str]:
    ids = set()
    for room in project["rooms"]:
        for view in room.get("views", []):
            ids.add(view["media"])
    return ids


def unassigned_media(project: dict) -> list[dict]:
    used = assigned_media_ids(project)
    return [item for item in project["media"] if item["id"] not in used]


def media_position(item: dict) -> list[float] | None:
    capture = item.get("capturePosition")
    if not capture:
        return None
    correction = item.get("correctionM") or [0, 0]
    return [capture[0] + correction[0], capture[1] + correction[1]]


def cell_size(project: dict) -> float:
    return float(project["grid"]["cellSizeM"])


def grid_kind(project: dict) -> str:
    kind = (project.get("grid") or {}).get("type") or "hex"
    return "square" if kind == "square" else "hex"


def cell_coords(project: dict, easting: float, northing: float) -> tuple[int, int]:
    grid = project["grid"]
    size = cell_size(project)
    if grid_kind(project) == "square":
        from app.grid import square_cell

        return square_cell(easting, northing, size, grid["originE"], grid["originN"])
    return point_to_hex(easting, northing, size, grid["originE"], grid["originN"])


def cell_id_at(project: dict, easting: float, northing: float) -> str:
    a, b = cell_coords(project, easting, northing)
    if grid_kind(project) == "square":
        return f"sq:{a},{b}"
    return f"hex:{a},{b}"


def cell_centre_of(project: dict, cell: tuple[int, int]) -> tuple[float, float]:
    grid = project["grid"]
    size = cell_size(project)
    if grid_kind(project) == "square":
        from app.grid import square_centre

        return square_centre(cell[0], cell[1], size, grid["originE"], grid["originN"])
    return hex_centre(cell[0], cell[1], size, grid["originE"], grid["originN"])


def room_cell(project: dict, room: dict) -> str | None:
    position = room.get("position")
    if not position:
        return None
    return cell_id_at(project, position[0], position[1])


def add_media_from_file(project: dict, source: str, stored_path: str | None = None) -> dict:
    meta = read_photo_metadata(source)
    capture = None
    if meta["gps"]:
        easting, northing = latlon_to_utm(meta["gps"]["lat"], meta["gps"]["lng"])
        capture = [easting, northing]
    item = {
        "id": _media_id(project["nextMediaNumber"]),
        "type": "photo",
        "source": (stored_path or source).replace("\\", "/"),
        "label": os.path.basename(source),
        "gps": meta["gps"],
        "capturePosition": capture,
        "correctionM": [0, 0],
        "headingDeg": meta["headingDeg"],
        "headingRef": meta["headingRef"],
        "takenAt": meta["takenAt"],
    }
    project["nextMediaNumber"] += 1
    project["media"].append(item)
    return item


def place_room(
    project: dict,
    name: str,
    position: list[float] | None,
    area: str,
    fast_travel: str = "unlock_on_visit",
) -> dict:
    if fast_travel not in FAST_TRAVEL_MODES:
        raise ValueError(f"Unknown fast-travel mode {fast_travel}")
    room = {
        "id": _room_id(project["nextRoomNumber"]),
        "name": name,
        "area": area,
        "position": position,
        "views": [],
        "notes": "",
        "fast_travel": fast_travel,
    }
    project["nextRoomNumber"] += 1
    project["rooms"].append(room)
    if (
        project.get("startRoom") is None
        and position is not None
        and fast_travel != "fast_travel_only"
    ):
        project["startRoom"] = room["id"]
    return room


def start_room_error(room: dict | None) -> str | None:
    if room is None:
        return "That room is not on the map."
    if room.get("fast_travel") == "fast_travel_only" or not room.get("position"):
        return "The starting room must be a map room, not a fast-travel-only room."
    return None


def set_start_room(project: dict, room_id: str) -> None:
    room = find_room(project, room_id)
    error = start_room_error(room)
    if error:
        raise ValueError(error)
    project["startRoom"] = room_id


def room_for_media(project: dict, media_id: str) -> dict | None:
    for room in project["rooms"]:
        for view in room.get("views", []):
            if view.get("media") == media_id:
                return room
    return None


def media_heading(project: dict, media_id: str) -> float | None:
    room = room_for_media(project, media_id)
    if room:
        for view in room.get("views", []):
            if view.get("media") == media_id and view.get("headingDeg") is not None:
                return float(view["headingDeg"])
    media = find_media(project, media_id)
    if media and media.get("headingDeg") is not None:
        return float(media["headingDeg"])
    return None


def add_view(project: dict, room: dict, media_id: str, heading: float | None = None, heading_ref: str | None = None) -> dict:
    media = find_media(project, media_id)
    if media is None:
        raise KeyError(media_id)
    # A photo belongs to only one room.
    for other in project["rooms"]:
        other["views"] = [view for view in other["views"] if view["media"] != media_id]
    if heading is None:
        heading = media.get("headingDeg")
        heading_ref = media.get("headingRef")
    elif heading_ref is None:
        heading_ref = "manual"
    view = {
        "id": _view_id(project["nextViewNumber"]),
        "media": media_id,
        "headingDeg": None if heading is None else float(heading) % 360.0,
        "headingRef": heading_ref,
        "direction": heading_direction(heading),
        "name": media.get("label") or "",
    }
    project["nextViewNumber"] += 1
    room["views"].append(view)
    return view


def set_view_heading(view: dict, heading: float | None) -> None:
    if heading is None:
        view["headingDeg"] = None
        view["headingRef"] = None
        view["direction"] = None
        return
    view["headingDeg"] = float(heading) % 360.0
    view["headingRef"] = "manual"
    view["direction"] = heading_direction(view["headingDeg"])


def remove_room(project: dict, room_id: str) -> None:
    room = find_room(project, room_id)
    position = list(room["position"]) if room and room.get("position") else None
    project["rooms"] = [item for item in project["rooms"] if item["id"] != room_id]
    if project.get("startRoom") == room_id:
        project["startRoom"] = None
    from app.paths import detach_room_paths

    detach_room_paths(project, room_id, position)


def convert_room_to_filler(project: dict, room_id: str) -> None:
    room = find_room(project, room_id)
    if room is None or not room.get("position"):
        return
    project["rooms"] = [item for item in project["rooms"] if item["id"] != room_id]
    if project.get("startRoom") == room_id:
        project["startRoom"] = None
    project.setdefault("inactiveRooms", []).append(room)
    project.setdefault("filler", []).append({"position": list(room["position"]), "roomId": room_id})


def convert_filler_to_room(project: dict, position: list[float], area: str) -> dict:
    cell = cell_coords(project, position[0], position[1])
    centre = list(cell_centre_of(project, cell))
    # Restore an inactive room that was converted from this cell, if one exists.
    for index, room in enumerate(project.get("inactiveRooms", [])):
        if room.get("position") and cell_coords(project, room["position"][0], room["position"][1]) == cell:
            project["inactiveRooms"].pop(index)
            project["rooms"].append(room)
            project["filler"] = [
                item
                for item in project.get("filler", [])
                if cell_coords(project, item["position"][0], item["position"][1]) != cell
            ]
            return room
    project["filler"] = [
        item
        for item in project.get("filler", [])
        if cell_coords(project, item["position"][0], item["position"][1]) != cell
    ]
    return place_room(project, f"Room {project['nextRoomNumber']}", centre, area)


def derived_filler_cells(project: dict) -> set[tuple[int, int]]:
    occupied = set()
    generators = set()
    for room in project["rooms"]:
        if not room.get("position"):
            continue
        cell = cell_coords(project, room["position"][0], room["position"][1])
        occupied.add(cell)
        if room.get("fast_travel") != "fast_travel_only":
            generators.add(cell)
    filler = set()
    from app.grid import hex_neighbours

    square = grid_kind(project) == "square"
    for a, b in generators:
        if square:
            neighbours = ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1))
        else:
            neighbours = hex_neighbours(a, b)
        for neighbour in neighbours:
            if neighbour not in occupied:
                filler.add(neighbour)
    for item in project.get("filler", []):
        filler.add(cell_coords(project, item["position"][0], item["position"][1]))
    from app.paths import cells_crossed_by_path

    for path in project.get("paths", []):
        filler.update(cells_crossed_by_path(project, path, grid_kind(project)))
    return filler - occupied


def save_project(path: str, project: dict) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    backup_dir = os.path.join(folder, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    from app.paths import refresh_all_paths

    refresh_all_paths(project)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(project, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    if os.path.isfile(path):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = os.path.join(backup_dir, f"world.project.{stamp}.json")
        shutil.copy2(path, backup)
        backups = sorted(
            name for name in os.listdir(backup_dir) if name.startswith("world.project.") and name.endswith(".json")
        )
        for old in backups[:-BACKUP_COUNT]:
            os.remove(os.path.join(backup_dir, old))
    os.replace(tmp, path)


def load_project(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        project = json.load(handle)
    if project.get("format") != FORMAT:
        raise ValueError(f"{path} is not a Nanaimo grid mapper project.")
    if int(project.get("schemaVersion", 0)) != SCHEMA_VERSION:
        raise ValueError(f"Unsupported project schema {project.get('schemaVersion')}.")
    project.setdefault("nextViewNumber", 1)
    project.setdefault("nextMediaNumber", 1)
    project.setdefault("inactiveRooms", [])
    project.setdefault("filler", [])
    project.setdefault("paths", [])
    project.setdefault("nextPathNumber", 1)
    project.setdefault("view", {"contours": False, "contourIntervalM": 2.0})
    from app.paths import refresh_all_paths

    refresh_all_paths(project)
    return project


def copy_into_project(project_path: str, source: str) -> str:
    """Copy a photo into media/originals. The source file is left unchanged."""
    folder = os.path.join(os.path.dirname(os.path.abspath(project_path)), "media", "originals")
    os.makedirs(folder, exist_ok=True)
    name = os.path.basename(source)
    dest = os.path.join(folder, name)
    stem, ext = os.path.splitext(name)
    index = 2
    while os.path.exists(dest) and os.path.abspath(dest) != os.path.abspath(source):
        dest = os.path.join(folder, f"{stem}_{index}{ext}")
        index += 1
    if os.path.abspath(dest) != os.path.abspath(source):
        shutil.copy2(source, dest)
    rel = os.path.relpath(dest, os.path.dirname(os.path.abspath(project_path)))
    return rel.replace("\\", "/")


def resolve_media_path(project_path: str, source: str) -> str:
    if os.path.isabs(source):
        return source
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(project_path)), source))
