# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Path geometry: length and bearings from room positions, free ends and bends."""

from __future__ import annotations

import math

from app.geo import LON0_DEG, utm_to_latlon
from app.grid import point_to_hex, square_cell

PATH_TYPES = ("trail", "street", "bridge", "stairs", "ferry", "custom")


def segment_length(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def grid_bearing_deg(a, b) -> float:
    """Degrees clockwise from grid north."""
    return (math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) + 360.0) % 360.0


def meridian_convergence_deg(lat: float, lon: float) -> float:
    """Angle from true north to grid north, in degrees. Positive east of 123°W."""
    dlon = math.radians(lon - LON0_DEG)
    return math.degrees(math.atan(math.tan(dlon) * math.sin(math.radians(lat))))


def true_bearing_deg(a, b) -> float:
    """Degrees clockwise from true north, using convergence at the segment start."""
    lat, lon = utm_to_latlon(a[0], a[1])
    return (grid_bearing_deg(a, b) + meridian_convergence_deg(lat, lon) + 360.0) % 360.0


def _rooms_by_id(project: dict) -> dict:
    rooms = {room["id"]: room for room in project["rooms"]}
    for room in project.get("inactiveRooms", []):
        rooms.setdefault(room["id"], room)
    return rooms


def end_position(project: dict, path: dict, which: str) -> list[float] | None:
    """World position of the start (`from`) or finish (`to`) of a path."""
    room_id = path.get(which)
    if room_id:
        room = _rooms_by_id(project).get(room_id)
        if room and room.get("position"):
            return [float(room["position"][0]), float(room["position"][1])]
        return None
    point = path.get("fromPoint" if which == "from" else "toPoint")
    if point:
        return [float(point[0]), float(point[1])]
    return None


def path_points(project: dict, path: dict) -> list[list[float]]:
    start = end_position(project, path, "from")
    end = end_position(project, path, "to")
    if start is None or end is None:
        return []
    points = [start]
    for bend in path.get("bends") or []:
        points.append([float(bend[0]), float(bend[1])])
    points.append(end)
    return points


def path_length_m(points: list) -> float:
    return sum(segment_length(points[i], points[i + 1]) for i in range(len(points) - 1))


def refresh_path_metrics(project: dict, path: dict) -> dict:
    points = path_points(project, path)
    if len(points) < 2:
        path["lengthM"] = None
        path["departureBearingDeg"] = None
        path["arrivalBearingDeg"] = None
        path["returnDepartureBearingDeg"] = None
        path["returnArrivalBearingDeg"] = None
        return path
    path["lengthM"] = round(path_length_m(points), 2)
    path["departureBearingDeg"] = round(true_bearing_deg(points[0], points[1]), 1)
    path["arrivalBearingDeg"] = round(true_bearing_deg(points[-2], points[-1]), 1)
    if path.get("bidirectional"):
        reverse = list(reversed(points))
        path["returnDepartureBearingDeg"] = round(true_bearing_deg(reverse[0], reverse[1]), 1)
        path["returnArrivalBearingDeg"] = round(true_bearing_deg(reverse[-2], reverse[-1]), 1)
    else:
        path["returnDepartureBearingDeg"] = None
        path["returnArrivalBearingDeg"] = None
    return path


def refresh_all_paths(project: dict) -> None:
    for path in project.get("paths", []):
        refresh_path_metrics(project, path)


def path_block_reason(project: dict, room_id: str) -> str | None:
    room = next((item for item in project["rooms"] if item["id"] == room_id), None)
    if room is None:
        room = next((item for item in project.get("inactiveRooms", []) if item["id"] == room_id), None)
    if room is None:
        return "That room is missing."
    if room.get("fast_travel") == "fast_travel_only":
        return "A fast-travel-only room cannot have a walking path."
    if not room.get("position"):
        return "Give the room a map position before drawing a path."
    return None


def _point(value) -> list[float] | None:
    if not value:
        return None
    return [float(value[0]), float(value[1])]


def add_path(
    project: dict,
    from_id: str | None = None,
    to_id: str | None = None,
    bends: list | None = None,
    path_type: str = "trail",
    bidirectional: bool = True,
    exit_label: str | None = None,
    return_label: str | None = None,
    from_point: list | None = None,
    to_point: list | None = None,
) -> dict:
    if from_id:
        reason = path_block_reason(project, from_id)
        if reason:
            raise ValueError(reason)
    elif not from_point:
        raise ValueError("A path needs a starting room or a starting point.")
    if to_id:
        reason = path_block_reason(project, to_id)
        if reason:
            raise ValueError(reason)
    elif not to_point:
        raise ValueError("A path needs a destination room or a destination point.")
    number = int(project.get("nextPathNumber") or 1)
    path = {
        "id": f"p{number:04d}",
        "from": from_id,
        "to": to_id,
        "fromPoint": None if from_id else _point(from_point),
        "toPoint": None if to_id else _point(to_point),
        "bidirectional": bool(bidirectional),
        "type": path_type or "trail",
        "bends": [list(bend) for bend in (bends or [])],
        "exitLabel": exit_label,
        "returnLabel": return_label,
        "locked": False,
    }
    points = path_points(project, path)
    if len(points) < 2 or path_length_m(points) <= 0:
        raise ValueError("A path needs two distinct points.")
    project["nextPathNumber"] = number + 1
    refresh_path_metrics(project, path)
    project.setdefault("paths", []).append(path)
    return path


def find_path(project: dict, path_id: str) -> dict | None:
    for path in project.get("paths", []):
        if path["id"] == path_id:
            return path
    return None


def remove_path(project: dict, path_id: str) -> None:
    project["paths"] = [path for path in project.get("paths", []) if path["id"] != path_id]


def reverse_path(project: dict, path_id: str) -> None:
    path = find_path(project, path_id)
    if path is None:
        return
    path["from"], path["to"] = path.get("to"), path.get("from")
    path["fromPoint"], path["toPoint"] = path.get("toPoint"), path.get("fromPoint")
    path["bends"] = list(reversed(path.get("bends") or []))
    path["exitLabel"], path["returnLabel"] = path.get("returnLabel"), path.get("exitLabel")
    refresh_path_metrics(project, path)


def attach_end(project: dict, path_id: str, which: str, room_id: str) -> None:
    path = find_path(project, path_id)
    if path is None:
        raise ValueError("That path is missing.")
    reason = path_block_reason(project, room_id)
    if reason:
        raise ValueError(reason)
    path[which] = room_id
    if which == "from":
        path["fromPoint"] = None
    else:
        path["toPoint"] = None
    refresh_path_metrics(project, path)


def detach_end(project: dict, path_id: str, which: str) -> None:
    path = find_path(project, path_id)
    if path is None or not path.get(which):
        return
    position = end_position(project, path, which)
    if position is None:
        raise ValueError("That end has no map position to detach.")
    path[which] = None
    if which == "from":
        path["fromPoint"] = position
    else:
        path["toPoint"] = position
    refresh_path_metrics(project, path)


def move_free_end(project: dict, path_id: str, which: str, point: list[float]) -> None:
    path = find_path(project, path_id)
    if path is None or path.get(which):
        return
    if which == "from":
        path["fromPoint"] = [float(point[0]), float(point[1])]
    else:
        path["toPoint"] = [float(point[0]), float(point[1])]
    refresh_path_metrics(project, path)


def detach_room_paths(project: dict, room_id: str, position: list[float] | None) -> None:
    """Turn every path end attached to a room into a free point."""
    if not position:
        project["paths"] = [
            path
            for path in project.get("paths", [])
            if path.get("from") != room_id and path.get("to") != room_id
        ]
        return
    for path in project.get("paths", []):
        if path.get("from") == room_id:
            path["from"] = None
            path["fromPoint"] = [float(position[0]), float(position[1])]
        if path.get("to") == room_id:
            path["to"] = None
            path["toPoint"] = [float(position[0]), float(position[1])]
        refresh_path_metrics(project, path)


def distance_to_segment(px, py, a, b) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def cell_of_point(project: dict, easting: float, northing: float, grid_type: str = "hex") -> tuple:
    grid = project["grid"]
    size = float(grid["cellSizeM"])
    if grid_type == "square":
        return square_cell(easting, northing, size, grid["originE"], grid["originN"])
    return point_to_hex(easting, northing, size, grid["originE"], grid["originN"])


def cells_crossed_by_path(project: dict, path: dict, grid_type: str = "hex") -> set[tuple]:
    points = path_points(project, path)
    cells = set()
    if not points:
        return cells
    size = float(project["grid"]["cellSizeM"])
    step = max(5.0, size / 4.0)
    for point in points:
        cells.add(cell_of_point(project, point[0], point[1], grid_type))
    for index in range(len(points) - 1):
        a, b = points[index], points[index + 1]
        length = segment_length(a, b)
        samples = max(1, int(length / step))
        for sample in range(samples + 1):
            t = sample / samples
            easting = a[0] + (b[0] - a[0]) * t
            northing = a[1] + (b[1] - a[1]) * t
            cells.add(cell_of_point(project, easting, northing, grid_type))
    return cells


def build_path_cell_index(project: dict, grid_type: str = "hex") -> dict[tuple, list[str]]:
    """Map each cell to the path IDs that pass through it or end in it."""
    index: dict[tuple, list[str]] = {}
    for path in project.get("paths", []):
        for cell in cells_crossed_by_path(project, path, grid_type):
            index.setdefault(cell, []).append(path["id"])
    return index
