# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from app.export import build_game_world
from app.project import (
    add_view,
    cell_id_at,
    convert_room_to_filler,
    load_project,
    new_project,
    place_room,
    save_project,
)
from app.paths import add_path
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class ReviewATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="nanaimo-review-a-")
        source = os.path.join(cls.work, "ortho")
        cls.tiles = os.path.join(cls.work, "tiles")
        write_synthetic_dataset(source)
        build_main([source, "--out", cls.tiles, "--normal-priority"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _app(self):
        import tkinter as tk
        from app.mapper import MapperApp

        root = tk.Tk()
        root.geometry("1280x800")
        app = MapperApp(root, self.tiles)
        root.update()
        return root, app

    def test_typing_in_name_does_not_delete_or_zoom(self):
        root, app = self._app()
        try:
            editor = app.editor
            editor.project = new_project()
            room = place_room(editor.project, "Room", [429020.0, 5447490.0], "bowen-park")
            editor.project["startRoom"] = room["id"]
            editor.select_room(room)
            editor.name_var.set("Cedar-Creek")
            # Keyboard commands are bound to the canvas, not the root.
            self.assertFalse(root.bind("<BackSpace>"))
            self.assertTrue(app.canvas.bind("<BackSpace>"))
            before = app.metres_per_pixel
            editor.name_var.set("Cedar-Cree")
            self.assertEqual(len(editor.project["rooms"]), 1)
            self.assertEqual(app.metres_per_pixel, before)
            self.assertFalse(app.contours_visible.get())
        finally:
            app.close_app()

    def test_second_view_heading_survives_apply_save_and_undo(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-view-")
        try:
            editor = app.editor
            photo_a = write_jpeg(os.path.join(folder, "a.jpg"), heading=55)
            photo_b = write_jpeg(os.path.join(folder, "b.jpg"), heading=225)
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            room = place_room(editor.project, "Park", [429020.0, 5447490.0], "bowen-park")
            editor.project["startRoom"] = room["id"]
            from app.project import add_media_from_file

            media_a = add_media_from_file(editor.project, photo_a)
            media_b = add_media_from_file(editor.project, photo_b)
            add_view(editor.project, room, media_a["id"], 55, "true")
            view_b = add_view(editor.project, room, media_b["id"], 225, "true")
            editor.select_room(room)
            editor.selected_view_id = view_b["id"]
            editor.fill_inspector(room)
            self.assertEqual(editor.heading_var.get(), "225.0")
            editor.heading_var.set("200")
            editor.name_var.set("Park gate")
            self.assertTrue(editor.commit_fields())
            headings = [view["headingDeg"] for view in room["views"]]
            self.assertEqual(headings, [55.0, 200.0])
            editor.save_now()
            editor.undo()
            self.assertEqual(editor.project["rooms"][0]["views"][1]["headingDeg"], 225.0)
            reopened = load_project(editor.project_path)
            self.assertEqual(reopened["rooms"][0]["name"], "Park gate")
            self.assertEqual(reopened["rooms"][0]["views"][1]["headingDeg"], 200.0)
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_delete_photo_does_not_delete_room_and_path_apply_keeps_label(self):
        root, app = self._app()
        try:
            editor = app.editor
            editor.project = new_project()
            a = place_room(editor.project, "A", [429010.0, 5447490.0], "bowen-park")
            b = place_room(editor.project, "B", [429040.0, 5447480.0], "bowen-park")
            editor.project["startRoom"] = a["id"]
            editor.selected_room = a["id"]
            app.metres_per_pixel = 0.2
            editor.tool.set("path")
            editor.path_click(*a["position"])
            editor.path_click(*b["position"])
            self.assertIsNone(editor.selected_room)
            self.assertEqual(editor.active_kind, "path")
            editor.exit_label_var.set("Cross the bridge")
            self.assertTrue(editor.commit_fields())
            self.assertEqual(editor.project["paths"][0]["exitLabel"], "Cross the bridge")
            editor.selected_media = "m0001"
            editor.selected_room = a["id"]
            editor.active_kind = "photo"
            with patch("app.editor.messagebox.askyesno", return_value=True):
                editor.remove_photo()
            self.assertEqual(len(editor.project["rooms"]), 2)
        finally:
            app.close_app()

    def test_save_commits_name_without_apply(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-save-")
        try:
            editor = app.editor
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            room = place_room(editor.project, "Old", [429020.0, 5447490.0], "bowen-park")
            editor.select_room(room)
            editor.name_var.set("New name")
            editor.save_now()
            self.assertEqual(load_project(editor.project_path)["rooms"][0]["name"], "New name")
            self.assertEqual(editor.save_label.cget("text"), "Saved")
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_new_project_does_not_overwrite(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-existing-")
        try:
            path = os.path.join(folder, "world.project.json")
            project = new_project()
            place_room(project, "Keep", [429020.0, 5447490.0], "bowen-park")
            save_project(path, project)
            editor = app.editor
            with patch("app.editor.filedialog.askdirectory", side_effect=[folder, None]), patch(
                "app.editor.messagebox.askyesnocancel", return_value=False
            ):
                editor.new_project()
            self.assertEqual(load_project(path)["rooms"][0]["name"], "Keep")
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_grid_ids_agree_and_survive_reopen(self):
        project = new_project()
        project["grid"]["type"] = "square"
        project["grid"]["cellSizeM"] = 30
        room = place_room(project, "Square", [429021.4, 5447485.8], "bowen-park")
        cell = cell_id_at(project, 429021.4, 5447485.8)
        self.assertTrue(cell.startswith("sq:"))
        folder = tempfile.mkdtemp(prefix="nanaimo-grid-")
        try:
            path = os.path.join(folder, "world.project.json")
            save_project(path, project)
            loaded = load_project(path)
            self.assertEqual(loaded["rooms"][0]["position"], [429021.4, 5447485.8])
            self.assertEqual(cell_id_at(loaded, 429021.4, 5447485.8), cell)
            world = build_game_world(loaded, [429000, 5447469, 429061, 5450500], {}, (100, 100))
            self.assertEqual(world["rooms"][0]["cell"], cell)
            self.assertEqual(world["rooms"][0]["position"], room["position"])
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_converted_room_paths_stay_out_of_export(self):
        project = new_project()
        a = place_room(project, "Start", [429010.0, 5447490.0], "bowen-park")
        bridge = place_room(project, "Footbridge", [429040.0, 5447480.0], "bowen-park")
        project["startRoom"] = a["id"]
        add_path(project, a["id"], bridge["id"])
        convert_room_to_filler(project, bridge["id"])
        self.assertEqual(len(project["paths"]), 1)
        world = build_game_world(project, [429000, 5447469, 429061, 5450500], {}, (100, 100))
        self.assertEqual(world["paths"], [])
        self.assertEqual(world["rooms"][0]["exits"], [])
        ids = {room["id"] for room in world["rooms"]}
        for path in world["paths"]:
            if path["from"]:
                self.assertIn(path["from"], ids)
            if path["to"]:
                self.assertIn(path["to"], ids)


if __name__ == "__main__":
    unittest.main()
