# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Import the old HTML mapper export, game-world-grid.json."""

from __future__ import annotations

import json
import os

from app.geo import latlon_to_utm
from app.project import add_view, place_room


def import_html_export(project: dict, path: str, area: str = "bowen-park") -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    grid = data.get("grid") or {}
    cell_lat = float(grid.get("cellLatDegrees") or 0)
    cell_lng = float(grid.get("cellLngDegrees") or 0)
    created_rooms = 0
    created_media = 0
    for cell in data.get("cells", []):
        if not cell.get("occupied"):
            if cell.get("center"):
                easting, northing = latlon_to_utm(cell["center"]["lat"], cell["center"]["lng"])
                project.setdefault("filler", []).append({"position": [easting, northing]})
            continue
        photos = cell.get("photos") or []
        positions = []
        media_ids = []
        for photo in photos:
            gps = photo.get("gps") or {}
            lat = float(gps["lat"])
            lng = float(gps["lng"])
            nudge = photo.get("nudgedCells") or {}
            lat += float(nudge.get("rows") or 0) * cell_lat
            lng += float(nudge.get("cols") or 0) * cell_lng
            easting, northing = latlon_to_utm(lat, lng)
            positions.append((easting, northing))
            item = {
                "id": f"m{project['nextMediaNumber']:04d}",
                "type": "photo",
                "source": photo.get("file") or "",
                "label": photo.get("file") or "",
                "gps": {"lat": float(gps["lat"]), "lng": float(gps["lng"])},
                "capturePosition": list(latlon_to_utm(float(gps["lat"]), float(gps["lng"]))),
                "correctionM": [easting - latlon_to_utm(float(gps["lat"]), float(gps["lng"]))[0],
                                northing - latlon_to_utm(float(gps["lat"]), float(gps["lng"]))[1]],
                "headingDeg": None,
                "headingRef": None,
                "takenAt": None,
            }
            project["nextMediaNumber"] += 1
            project["media"].append(item)
            media_ids.append(item["id"])
            created_media += 1
        if positions:
            easting = sum(p[0] for p in positions) / len(positions)
            northing = sum(p[1] for p in positions) / len(positions)
        elif cell.get("center"):
            easting, northing = latlon_to_utm(cell["center"]["lat"], cell["center"]["lng"])
        else:
            continue
        room = place_room(project, f"Imported {cell.get('id', created_rooms + 1)}", [easting, northing], area)
        for media_id in media_ids:
            add_view(project, room, media_id)
        created_rooms += 1
    return {"rooms": created_rooms, "media": created_media, "file": os.path.basename(path)}
