# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest

from app.project import add_media_from_file, add_view, load_project, new_project, place_room
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class AcceptanceTests(unittest.TestCase):
    def test_two_rooms_three_photos_heading_path_undo_reopen(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("tkinter is not available")
        work = tempfile.mkdtemp(prefix="nanaimo-accept-")
        try:
            source = os.path.join(work, "ortho")
            tiles = os.path.join(work, "tiles")
            photos = os.path.join(work, "photos")
            project_dir = os.path.join(work, "world")
            os.makedirs(photos)
            os.makedirs(project_dir)
            write_synthetic_dataset(source)
            build_main([source, "--out", tiles, "--normal-priority"])
            shots = [
                write_jpeg(os.path.join(photos, f"p{index}.jpg"), heading=heading)
                for index, heading in enumerate((10, 55, 200), start=1)
            ]
            from app.mapper import MapperApp

            root = tk.Tk()
            root.geometry("1280x800")
            app = MapperApp(root, tiles)
            root.update()
            self.assertGreater(app.canvas.winfo_width(), 700)
            editor = app.editor
            editor.project_path = os.path.join(project_dir, "world.project.json")
            editor.project = new_project()
            first = place_room(editor.project, "Footbridge", [429015.0, 5447490.0], "bowen-park")
            second = place_room(editor.project, "Gate", [429040.0, 5447480.0], "bowen-park")
            editor.project["startRoom"] = first["id"]
            media = [add_media_from_file(editor.project, path) for path in shots]
            for item in media:
                add_view(editor.project, first, item["id"])
            editor.select_room(first)
            second_view = first["views"][1]
            editor.selected_view_id = second_view["id"]
            editor.fill_inspector(first)
            editor.heading_var.set("80")
            self.assertTrue(editor.commit_fields())
            self.assertEqual(first["views"][0]["headingDeg"], 10.0)
            self.assertEqual(first["views"][1]["headingDeg"], 80.0)
            self.assertEqual(first["views"][2]["headingDeg"], 200.0)
            app.metres_per_pixel = 0.2
            editor.tool.set("path")
            editor.path_click(*first["position"])
            editor.path_click(*second["position"])
            self.assertEqual(len(editor.project["paths"]), 1)
            editor.undo()
            self.assertEqual(len(editor.project["paths"]), 0)
            editor.save_now()
            app.close_app()
            reopened = load_project(editor.project_path)
            self.assertEqual(len(reopened["rooms"]), 2)
            self.assertEqual(reopened["rooms"][0]["views"][1]["headingDeg"], 80.0)
            self.assertEqual(reopened["paths"], [])
        finally:
            shutil.rmtree(work, ignore_errors=True)
