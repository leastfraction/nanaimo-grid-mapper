# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import hashlib
import json
import os
import shutil
import tempfile
import unittest

from PIL import Image

from app.export import export_world, posterize_image
from app.paths import add_path
from app.project import add_view, new_project, place_room, save_project
from app.validate import export_blocked, validate_project
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read())
    return digest.hexdigest()


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="nanaimo-m4-")
        self.source = os.path.join(self.work, "ortho")
        self.tiles = os.path.join(self.work, "tiles")
        self.project_dir = os.path.join(self.work, "world")
        os.makedirs(self.project_dir)
        write_synthetic_dataset(self.source)
        build_main([self.source, "--out", self.tiles, "--normal-priority"])
        self.photo = write_jpeg(os.path.join(self.work, "park.jpg"), lat=49.1746, lng=-123.9595, heading=55)
        self.photo_b = write_jpeg(os.path.join(self.work, "river.jpg"), lat=49.1747, lng=-123.9594, heading=235, colour=(40, 90, 160))
        self.project_path = os.path.join(self.project_dir, "world.project.json")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _project(self):
        project = new_project()
        start = place_room(project, "Park entrance", [429010.0, 5447490.0], "bowen-park")
        other = place_room(project, "River path", [429040.0, 5447480.0], "bowen-park")
        project["startRoom"] = start["id"]
        from app.project import add_media_from_file

        media = add_media_from_file(project, self.photo)
        media_b = add_media_from_file(project, self.photo_b)
        add_view(project, start, media["id"], 55, "true")
        add_view(project, other, media_b["id"], 235, "true")
        add_path(project, start["id"], other["id"], path_type="trail", bidirectional=True)
        save_project(self.project_path, project)
        return project, start, other

    def test_export_schema_round_trip_and_original_unchanged(self):
        project, start, other = self._project()
        before = _sha256(self.photo)
        folder = export_world(project, self.project_path, self.tiles, os.path.join(self.project_dir, "exports"), colours=8, long_side=180)
        self.assertEqual(_sha256(self.photo), before)
        self.assertTrue(os.path.isfile(self.photo))
        with open(os.path.join(folder, "game-world.json"), "r", encoding="utf-8") as handle:
            world = json.load(handle)
        self.assertEqual(world["format"], "nanaimo-game-world")
        self.assertEqual(world["schemaVersion"], 1)
        self.assertEqual(world["startRoom"], start["id"])
        rooms = {room["id"]: room for room in world["rooms"]}
        self.assertEqual(rooms[start["id"]]["fast_travel"], "unlock_on_visit")
        self.assertEqual(rooms[start["id"]]["views"][0]["id"], project["rooms"][0]["views"][0]["id"])
        self.assertEqual(rooms[start["id"]]["views"][0]["file"], "media/bp_r0001_01.jpg")
        self.assertTrue(rooms[start["id"]]["exits"])
        self.assertEqual(world["paths"][0]["type"], "trail")
        self.assertTrue(world["paths"][0]["bidirectional"])
        self.assertIsNotNone(world["paths"][0]["departureBearingDeg"])
        self.assertIsNotNone(world["paths"][0]["returnArrivalBearingDeg"])
        self.assertTrue(os.path.isfile(os.path.join(folder, "media", "bp_r0001_01.jpg")))
        self.assertTrue(os.path.isfile(os.path.join(folder, "rename-log.csv")))
        for name in ("map-reference.png", "map-annotated.png", "map-posterized.png"):
            with Image.open(os.path.join(folder, name)) as image:
                self.assertEqual(max(image.size), 180)
        with open(os.path.join(folder, "rename-log.csv"), "r", encoding="utf-8") as handle:
            log = handle.read()
        self.assertIn("park.jpg", log)
        self.assertIn("bp_r0001_01.jpg", log)

    def test_posterize_reduces_colours(self):
        image = Image.new("RGB", (40, 20))
        pixels = image.load()
        for x in range(40):
            for y in range(20):
                pixels[x, y] = (x * 6, y * 12, 80)
        poster = posterize_image(image, colours=4, blur=0.5)
        self.assertEqual(poster.size, (40, 20))
        self.assertLessEqual(len(poster.getcolors(1000)), 4)

    def test_validation_rules(self):
        project = new_project()
        issues = validate_project(project, self.project_path)
        self.assertTrue(export_blocked(issues))
        self.assertTrue(any(issue["message"] == "No starting room is set." for issue in issues))

        start = place_room(project, "Start", [429010.0, 5447490.0], "bowen-park")
        lonely = place_room(project, "Lonely", [429040.0, 5447480.0], "bowen-park")
        shop = place_room(project, "Shop", None, "downtown", "fast_travel_only")
        project["startRoom"] = start["id"]
        add_path(project, start["id"], None, to_point=[429020.0, 5447488.0])
        add_path(project, lonely["id"], lonely["id"], bends=[[429044.0, 5447484.0], [429036.0, 5447484.0]])
        issues = validate_project(project, self.project_path)
        messages = [issue["message"] for issue in issues]
        self.assertFalse(export_blocked(issues))
        self.assertTrue(any("loose end" in message for message in messages))
        self.assertTrue(any("loop" in message for message in messages))
        self.assertTrue(any("no views" in message for message in messages))
        self.assertTrue(any(issue["severity"] == "info" and issue["room"] == shop["id"] for issue in issues))
        self.assertTrue(any(issue["room"] == lonely["id"] and "unreachable" in issue["message"] for issue in issues))

        start["views"].append({"id": "v0099", "media": "missing", "headingDeg": None})
        issues = validate_project(project, self.project_path)
        self.assertTrue(any("no heading" in issue["message"] for issue in issues))
        self.assertTrue(export_blocked(issues))

    def test_validation_click_selects_path(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("tkinter is not available")
        try:
            root = tk.Tk()
            root.withdraw()
            root.destroy()
        except tk.TclError:
            self.skipTest("no display available")
        project, start, _other = self._project()
        loose = add_path(project, start["id"], None, to_point=[429020.0, 5447488.0])
        from app.mapper import MapperApp

        root = tk.Tk()
        root.geometry("1100x740")
        app = MapperApp(root, self.tiles)
        root.update()
        editor = app.editor
        editor.project = project
        editor.project_path = self.project_path
        editor.run_validation()
        index = next(i for i, issue in enumerate(editor._validation_issues) if issue.get("path") == loose["id"])
        editor.validation_list.selection_set(index)
        editor.on_validation_select()
        self.assertEqual(editor.selected_path, loose["id"])
        app.close_app()


if __name__ == "__main__":
    unittest.main()
