# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Validation checks for a mapper project before game export."""

from __future__ import annotations

import os

from app.paths import path_points
from app.project import find_media, find_room, resolve_media_path, unassigned_media


def _issue(severity: str, message: str, room=None, media=None, path=None, view=None) -> dict:
    return {
        "severity": severity,
        "message": message,
        "room": room,
        "media": media,
        "path": path,
        "view": view,
    }


def _walk_graph(project: dict) -> dict[str, set[str]]:
    graph: dict[str, set[str]] = {room["id"]: set() for room in project["rooms"]}
    for path in project.get("paths", []):
        start, end = path.get("from"), path.get("to")
        if start in graph and end in graph and start != end:
            graph[start].add(end)
            if path.get("bidirectional"):
                graph[end].add(start)
    return graph


def _reachable(graph: dict[str, set[str]], start: str | None) -> set[str]:
    if not start or start not in graph:
        return set()
    seen = {start}
    stack = [start]
    while stack:
        current = stack.pop()
        for nxt in graph[current]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def validate_project(project: dict, project_path: str | None = None, extent=None, contour_index=None) -> list[dict]:
    issues: list[dict] = []
    rooms = project.get("rooms", [])
    room_ids = [room["id"] for room in rooms]
    if len(room_ids) != len(set(room_ids)):
        issues.append(_issue("error", "Duplicate room IDs."))
    view_ids = [view["id"] for room in rooms for view in room.get("views", [])]
    if len(view_ids) != len(set(view_ids)):
        issues.append(_issue("error", "Duplicate view IDs."))
    path_ids = [path["id"] for path in project.get("paths", [])]
    if len(path_ids) != len(set(path_ids)):
        issues.append(_issue("error", "Duplicate path IDs."))
    media_ids = [item["id"] for item in project.get("media", [])]
    if len(media_ids) != len(set(media_ids)):
        issues.append(_issue("error", "Duplicate media IDs."))

    names: dict[str, list[str]] = {}
    for room in rooms:
        names.setdefault((room.get("name") or "").strip().lower(), []).append(room["id"])
    for name, ids in names.items():
        if name and len(ids) > 1:
            issues.append(_issue("warning", f"Duplicate room name '{name}'.", room=ids[0]))

    start_id = project.get("startRoom")
    start = find_room(project, start_id) if start_id else None
    inactive_ids = {room["id"] for room in project.get("inactiveRooms", [])}
    if not start_id or start is None:
        if start_id and start_id in inactive_ids:
            issues.append(_issue("error", "The starting room has been converted to filler."))
        else:
            issues.append(_issue("error", "No starting room is set."))
    elif start.get("fast_travel") == "fast_travel_only" or not start.get("position"):
        issues.append(_issue("error", "The starting room must be a map room.", room=start["id"]))

    media_by_id = {item["id"]: item for item in project.get("media", [])}
    for room in rooms:
        if not room.get("position") and room.get("fast_travel") != "fast_travel_only":
            issues.append(_issue("error", f"{room['name']} has no map position.", room=room["id"]))
        views = room.get("views") or []
        if not views:
            issues.append(_issue("warning", f"{room['name']} has no views or photos.", room=room["id"]))
        for view in views:
            if view.get("media") not in media_by_id:
                issues.append(_issue("error", f"View {view['id']} refers to a missing photo.", room=room["id"]))
            if view.get("headingDeg") is None:
                issues.append(
                    _issue(
                        "warning",
                        f"View {view['id']} has no heading.",
                        room=room["id"],
                        media=view.get("media"),
                        view=view["id"],
                    )
                )
        if room.get("position") and room.get("elevationSource") != "manual" and contour_index is not None:
            from app.contours import room_elevation

            elevation, _source = room_elevation(room, contour_index)
            if elevation is None:
                issues.append(_issue("warning", f"{room['name']} is outside contour coverage.", room=room["id"]))
        if extent and room.get("position"):
            easting, northing = room["position"]
            west, south, east, north = extent
            if not (west <= easting <= east and south <= northing <= north):
                issues.append(_issue("warning", f"{room['name']} is outside the imagery.", room=room["id"]))

    path_rooms = set()
    for path in project.get("paths", []):
        for end in ("from", "to"):
            room_id = path.get(end)
            if room_id and find_room(project, room_id) is None and room_id not in inactive_ids:
                issues.append(_issue("error", f"Path {path['id']} refers to a missing room.", path=path["id"]))
            if room_id:
                path_rooms.add(room_id)
                room = find_room(project, room_id)
                if room and room.get("fast_travel") == "fast_travel_only":
                    issues.append(
                        _issue("warning", f"Fast-travel-only room {room['name']} has a walking path.", room=room_id, path=path["id"])
                    )
        if not path.get("from") or not path.get("to"):
            issues.append(_issue("warning", f"Path {path['id']} has a loose end.", path=path["id"]))
        if path.get("from") and path.get("from") == path.get("to"):
            issues.append(_issue("warning", f"Path {path['id']} is a loop.", path=path["id"]))
        if path_points(project, path) == [] and (path.get("from") or path.get("to")):
            issues.append(_issue("warning", f"Path {path['id']} is missing an end position.", path=path["id"]))

    graph = _walk_graph(project)
    reached = _reachable(graph, start["id"] if start else None)
    reverse = {room_id: set() for room_id in graph}
    for src, dests in graph.items():
        for dest in dests:
            reverse[dest].add(src)
    can_return = _reachable(reverse, start["id"] if start else None)
    for room in rooms:
        if room.get("fast_travel") == "fast_travel_only":
            issues.append(_issue("info", f"{room['name']} is reached by fast travel.", room=room["id"]))
            continue
        if start and room["id"] not in reached:
            issues.append(_issue("warning", f"{room['name']} is unreachable by walking paths from the start.", room=room["id"]))
        elif start and room["id"] not in can_return:
            issues.append(_issue("warning", f"The player cannot walk back to the start from {room['name']}.", room=room["id"]))

    if project_path:
        for item in project.get("media", []):
            resolved = resolve_media_path(project_path, item["source"])
            if not os.path.isfile(resolved):
                issues.append(_issue("warning", f"Photo file is missing: {item.get('label') or item['id']}.", media=item["id"]))
    for item in unassigned_media(project):
        issues.append(_issue("warning", f"Photo is unassigned: {item.get('label') or item['id']}.", media=item["id"]))
    return issues


def export_blocked(issues: list[dict]) -> bool:
    return any(issue["severity"] == "error" for issue in issues)
