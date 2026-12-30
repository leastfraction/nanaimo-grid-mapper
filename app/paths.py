# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Path geometry: length and bearings from room positions and bends."""

from __future__ import annotations

import math

from app.geo import LON0_DEG, utm_to_latlon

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


def path_points(project: dict, path: dict) -> list[list[float]]:
    rooms = {room["id"]: room for room in project["rooms"]}
    for room in project.get("inactiveRooms", []):
        rooms.setdefault(room["id"], room)
    start = rooms.get(path["from"])
    end = rooms.get(path["to"])
    if not start or not end or not start.get("position") or not end.get("position"):
        return []
    points = [list(start["position"])]
    for bend in path.get("bends") or []:
        points.append([float(bend[0]), float(bend[1])])
    points.append(list(end["position"]))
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
        return "That room is missing."
    if room.get("fast_travel") == "fast_travel_only":
        return "A fast-travel-only room cannot have a walking path."
    if not room.get("position"):
        return "Give the room a map position before drawing a path."
    return None


def add_path(
    project: dict,
    from_id: str,
    to_id: str,
    bends: list | None = None,
    path_type: str = "trail",
    bidirectional: bool = True,
    exit_label: str | None = None,
    return_label: str | None = None,
) -> dict:
    for room_id in (from_id, to_id):
        reason = path_block_reason(project, room_id)
        if reason:
            raise ValueError(reason)
    if from_id == to_id:
        raise ValueError("A path needs two different rooms.")
    number = int(project.get("nextPathNumber") or 1)
    path = {
        "id": f"p{number:04d}",
        "from": from_id,
        "to": to_id,
        "bidirectional": bool(bidirectional),
        "type": path_type or "trail",
        "bends": [list(bend) for bend in (bends or [])],
        "exitLabel": exit_label,
        "returnLabel": return_label,
        "locked": False,
    }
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
    path["from"], path["to"] = path["to"], path["from"]
    path["bends"] = list(reversed(path.get("bends") or []))
    path["exitLabel"], path["returnLabel"] = path.get("returnLabel"), path.get("exitLabel")
    refresh_path_metrics(project, path)


def distance_to_segment(px, py, a, b) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))
