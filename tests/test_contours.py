# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import hashlib
import json
import os
import shutil
import tempfile
import unittest

import shapefile

from app.contours import ContourIndex, load_level, room_elevation
from app.export import export_world
from app.project import add_media_from_file, add_view, new_project, place_room, save_project
from app.validate import validate_project
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_contours import build_cache
from tiler.build_tiles import main as build_main


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read())
    return digest.hexdigest()


def write_contours(folder: str) -> str:
    sheet = os.path.join(folder, "552BSHP")
    os.makedirs(sheet, exist_ok=True)
    path = os.path.join(sheet, "contours.shp")
    writer = shapefile.Writer(path, shapeType=shapefile.POLYLINEZ)
    writer.field("ELEVATION", "N", 10, 2)
    writer.linez([[(429000, 5447480, 10.0), (429060, 5447480, 10.0), (429080, 5447490, 10.0)]])
    writer.record(10.0)
    writer.linez([[(429000, 5447500, 12.0), (429060, 5447500, 12.0)]])
    writer.record(12.0)
    writer.close()
    return path


class ContourTests(unittest.TestCase):
    def test_cache_interpolation_and_source_unchanged(self):
        work = tempfile.mkdtemp(prefix="nanaimo-contours-")
        try:
            shp = write_contours(work)
            before = _sha256(shp)
            out = os.path.join(work, "cache")
            meta = build_cache(work, out)
            self.assertEqual(_sha256(shp), before)
            self.assertEqual(meta["lineCount"], 2)
            self.assertEqual(meta["sheets"], ["552BSHP"])
            lines = load_level(out, 0)
            index = ContourIndex(lines)
            middle = index.elevation_at(429030.0, 5447490.0)
            self.assertIsNotNone(middle)
            self.assertGreater(middle, 10.0)
            self.assertLess(middle, 12.0)
            self.assertIsNone(index.elevation_at(429030.0, 5447800.0))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_export_elevation_and_manual_override(self):
        work = tempfile.mkdtemp(prefix="nanaimo-elev-")
        try:
            source = os.path.join(work, "ortho")
            tiles = os.path.join(work, "tiles")
            project_dir = os.path.join(work, "world")
            os.makedirs(project_dir)
            write_synthetic_dataset(source)
            build_main([source, "--out", tiles, "--normal-priority"])
            contour_source = os.path.join(work, "contours-src")
            write_contours(contour_source)
            cache = os.path.join(work, "cache")
            build_cache(contour_source, cache)
            photo = write_jpeg(os.path.join(work, "park.jpg"))
            project = new_project()
            room = place_room(project, "Park", [429030.0, 5447490.0], "bowen-park")
            outside = place_room(project, "Far", [429030.0, 5447800.0], "bowen-park")
            shop = place_room(project, "Shop", None, "downtown", "fast_travel_only")
            project["startRoom"] = room["id"]
            media = add_media_from_file(project, photo)
            add_view(project, room, media["id"], 55, "true")
            add_view(project, outside, media["id"], 10, "true")
            project_path = os.path.join(project_dir, "world.project.json")
            save_project(project_path, project)
            issues = validate_project(project, project_path, contour_index=ContourIndex(load_level(cache, 0)))
            self.assertTrue(any(issue["room"] == outside["id"] and "contour coverage" in issue["message"] for issue in issues))
            self.assertFalse(any(issue["room"] == shop["id"] and "contour coverage" in issue["message"] for issue in issues))

            folder = export_world(
                project,
                project_path,
                tiles,
                os.path.join(project_dir, "exports"),
                long_side=120,
                contours_folder=cache,
            )
            with open(os.path.join(folder, "game-world.json"), "r", encoding="utf-8") as handle:
                world = json.load(handle)
            rooms = {item["id"]: item for item in world["rooms"]}
            self.assertEqual(world["schemaVersion"], 2)
            self.assertEqual(rooms[room["id"]]["elevationSource"], "contours")
            self.assertIsNotNone(rooms[room["id"]]["elevationM"])
            self.assertIsNotNone(rooms[room["id"]]["elevationFt"])
            self.assertIsNone(rooms[outside["id"]]["elevationM"])
            self.assertIsNone(rooms[shop["id"]]["elevationM"])

            room["elevationM"] = 15.5
            room["elevationSource"] = "manual"
            elevation, source = room_elevation(room, ContourIndex(load_level(cache, 0)))
            self.assertEqual((elevation, source), (15.5, "manual"))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
