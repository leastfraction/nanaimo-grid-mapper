# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import json
import os
import tempfile
import unittest

from app.html_import import import_html_export
from app.media import read_photo_metadata
from app.project import (
    add_media_from_file,
    add_view,
    convert_filler_to_room,
    convert_room_to_filler,
    copy_into_project,
    load_project,
    new_project,
    place_room,
    save_project,
    set_view_heading,
    unassigned_media,
)
from tests.make_photos import write_jpeg


class ProjectTests(unittest.TestCase):
    def test_exif_gps_heading_and_time(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-exif-")
        path = write_jpeg(os.path.join(folder, "park.jpg"))
        meta = read_photo_metadata(path)
        self.assertIsNone(meta["error"])
        self.assertAlmostEqual(meta["gps"]["lat"], 49.1746, places=4)
        self.assertAlmostEqual(meta["gps"]["lng"], -123.9595, places=4)
        self.assertAlmostEqual(meta["headingDeg"], 55.0, places=3)
        self.assertEqual(meta["headingRef"], "true")
        self.assertTrue(meta["takenAt"].startswith("2026-12-20"))

    def test_photo_without_gps(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-nogps-")
        path = write_jpeg(os.path.join(folder, "plain.jpg"), lat=None, lng=None, heading=None)
        meta = read_photo_metadata(path)
        self.assertIsNone(meta["gps"])
        self.assertIsNone(meta["headingDeg"])

    def test_heic_metadata_if_available(self):
        try:
            from pillow_heif import from_pillow
        except Exception:
            self.skipTest("pillow-heif is not available")
        folder = tempfile.mkdtemp(prefix="nanaimo-heic-")
        jpeg = write_jpeg(os.path.join(folder, "src.jpg"), heading=120.0)
        from PIL import Image

        heic = os.path.join(folder, "src.heic")
        with Image.open(jpeg) as image:
            from_pillow(image).save(heic)
        meta = read_photo_metadata(heic)
        self.assertIsNone(meta["error"])
        self.assertAlmostEqual(meta["gps"]["lat"], 49.1746, places=4)
        self.assertAlmostEqual(meta["headingDeg"], 120.0, places=3)

    def test_save_load_round_trip(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-project-")
        photo = write_jpeg(os.path.join(folder, "a.jpg"))
        project_path = os.path.join(folder, "world.project.json")
        project = new_project()
        media = add_media_from_file(project, photo, "media/originals/a.jpg")
        room = place_room(project, "Park entrance", [430066.0, 5447309.0], "bowen-park")
        view = add_view(project, room, media["id"])
        set_view_heading(view, 40)
        save_project(project_path, project)
        save_project(project_path, project)
        loaded = load_project(project_path)
        self.assertEqual(loaded["rooms"][0]["name"], "Park entrance")
        self.assertEqual(loaded["rooms"][0]["views"][0]["id"], view["id"])
        self.assertEqual(loaded["rooms"][0]["views"][0]["headingDeg"], 40)
        self.assertEqual(loaded["media"][0]["id"], media["id"])
        self.assertEqual(loaded["startRoom"], room["id"])
        self.assertTrue(os.path.isdir(os.path.join(folder, "backups")))
        self.assertEqual(unassigned_media(loaded), [])

    def test_start_room_must_be_a_map_room(self):
        from app.project import set_start_room

        project = new_project()
        first = place_room(project, "Park entrance", [430066.0, 5447309.0], "bowen-park")
        second = place_room(project, "River path", [430092.0, 5447330.0], "bowen-park")
        shop = place_room(project, "Shop", None, "downtown", "fast_travel_only")
        self.assertEqual(project["startRoom"], first["id"])
        set_start_room(project, second["id"])
        self.assertEqual(project["startRoom"], second["id"])
        with self.assertRaises(ValueError):
            set_start_room(project, shop["id"])
        self.assertEqual(project["startRoom"], second["id"])

    def test_copy_leaves_original_unchanged(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-copy-")
        photo = write_jpeg(os.path.join(folder, "orig.jpg"))
        with open(photo, "rb") as handle:
            before = handle.read()
        project_path = os.path.join(folder, "world", "world.project.json")
        os.makedirs(os.path.dirname(project_path), exist_ok=True)
        stored = copy_into_project(project_path, photo)
        with open(photo, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertTrue(stored.startswith("media/originals/"))
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(project_path), stored)))

    def test_filler_conversion_restores_room(self):
        project = new_project()
        room = place_room(project, "River path", [430092.0, 5447330.0], "bowen-park", "none")
        convert_room_to_filler(project, room["id"])
        self.assertEqual(project["rooms"], [])
        self.assertEqual(len(project["inactiveRooms"]), 1)
        restored = convert_filler_to_room(project, [430092.0, 5447330.0], "bowen-park")
        self.assertEqual(restored["id"], room["id"])
        self.assertEqual(project["inactiveRooms"], [])

    def test_html_import_preserves_nudge(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-html-")
        export = {
            "tool": "Bowen Park Grid Mapper",
            "grid": {"cellLatDegrees": 0.0001, "cellLngDegrees": 0.0001},
            "cells": [
                {
                    "id": "1,2",
                    "occupied": True,
                    "center": {"lat": 49.1746, "lng": -123.9595},
                    "photos": [
                        {
                            "file": "IMG_1.jpg",
                            "gps": {"lat": 49.1746, "lng": -123.9595},
                            "nudgedCells": {"rows": 1, "cols": 0},
                        }
                    ],
                }
            ],
        }
        path = os.path.join(folder, "game-world-grid.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(export, handle)
        project = new_project()
        result = import_html_export(project, path)
        self.assertEqual(result["rooms"], 1)
        self.assertEqual(len(project["rooms"][0]["views"]), 1)
        # A north nudge moves the room north of the original GPS position.
        self.assertGreater(project["rooms"][0]["position"][1], project["media"][0]["capturePosition"][1])


if __name__ == "__main__":
    unittest.main()
