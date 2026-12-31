# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from app.project import add_media_from_file, add_view, new_project, place_room, unassigned_media
from app.validate import validate_project
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class ReviewBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="nanaimo-review-b-")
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

    def test_photo_first_assigns_many_and_selects_next_without_moving(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-photos-")
        try:
            editor = app.editor
            editor.project = new_project()
            room = place_room(editor.project, "Footbridge", [429020.0, 5447490.0], "bowen-park")
            editor.project["startRoom"] = room["id"]
            photos = [
                add_media_from_file(editor.project, write_jpeg(os.path.join(folder, "a.jpg"), heading=10)),
                add_media_from_file(editor.project, write_jpeg(os.path.join(folder, "b.jpg"), heading=40)),
                add_media_from_file(editor.project, write_jpeg(os.path.join(folder, "c.jpg"), lat=None, lng=None, heading=None)),
            ]
            editor.refresh()
            editor.pending_media = [photos[0]["id"], photos[1]["id"]]
            centre = (app.center_e, app.center_n)
            editor.assign_pending_to_room(room)
            self.assertEqual(len(room["views"]), 2)
            self.assertEqual(editor.selected_media, photos[2]["id"])
            self.assertEqual((app.center_e, app.center_n), centre)
            app.metres_per_pixel = 0.2
            editor.selected_media = photos[2]["id"]
            editor.pending_media = [photos[2]["id"]]
            editor.create_room_here()
            self.assertIn("no GPS", editor.field_error.cget("text"))
            editor.assign_at(429040.0, 5447480.0)
            self.assertEqual(len(editor.project["rooms"]), 2)
            self.assertEqual(unassigned_media(editor.project), [])
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_create_room_here_uses_gps(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-gps-")
        try:
            editor = app.editor
            editor.project = new_project()
            media = add_media_from_file(
                editor.project, write_jpeg(os.path.join(folder, "gps.jpg"), lat=49.1746, lng=-123.9595, heading=55)
            )
            editor.pending_media = [media["id"]]
            editor.selected_media = media["id"]
            editor.create_room_here()
            self.assertEqual(len(editor.project["rooms"]), 1)
            self.assertEqual(editor.project["rooms"][0]["views"][0]["media"], media["id"])
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_drop_on_room_is_one_undo_step(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-drop-")
        try:
            editor = app.editor
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            editor.copy_photos.set(False)
            room = place_room(editor.project, "Gate", [429020.0, 5447490.0], "bowen-park")
            editor.selected_room = room["id"]
            shots = [
                write_jpeg(os.path.join(folder, "one.jpg"), heading=12),
                write_jpeg(os.path.join(folder, "two.jpg"), heading=80),
            ]
            editor.drop_photos(shots, room)
            self.assertEqual(len(editor.project["rooms"][0]["views"]), 2)
            editor.undo()
            self.assertEqual(editor.project["rooms"][0]["views"], [])
            self.assertEqual(editor.project["media"], [])
            editor.drop_photos(shots, None)
            self.assertEqual(len(unassigned_media(editor.project)), 2)
            self.assertEqual(editor.project["rooms"][0]["views"], [])
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_heading_edit_keeps_exif_and_view_id(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-heading-")
        try:
            editor = app.editor
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            room = place_room(editor.project, "Park", [429020.0, 5447490.0], "bowen-park")
            media = add_media_from_file(
                editor.project, write_jpeg(os.path.join(folder, "view.jpg"), heading=55)
            )
            view = add_view(editor.project, room, media["id"])
            view_id = view["id"]
            editor.select_room(room)
            editor.selected_view_id = view_id
            editor.selected_media = media["id"]
            editor.heading_var.set("120")
            self.assertTrue(editor.commit_fields())
            self.assertEqual(view["id"], view_id)
            self.assertEqual(view["headingDeg"], 120.0)
            self.assertEqual(media["headingDeg"], 55.0)
            self.assertIn("120", editor.compass_label.cget("text"))
            editor.refresh_views(room)
            self.assertEqual(room["views"][0]["id"], view_id)
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)

    def test_lists_show_counts_and_frame_on_request(self):
        root, app = self._app()
        try:
            editor = app.editor
            editor.project = new_project()
            room = place_room(editor.project, "Footbridge", [429020.0, 5447490.0], "bowen-park")
            editor.refresh()
            values = editor.room_list.tree.item("0", "values")
            self.assertTrue(str(values[0]).startswith("Footbridge"))
            self.assertEqual(values[1], "0")
            self.assertEqual(editor.room_list.item_id(0), room["id"])
            editor.select_room(room)
            self.assertEqual(editor.details_label.cget("text"), f"Room {room['id']}")
            before = (app.center_e, app.center_n)
            editor.frame_list_item("room")
            self.assertEqual(app.center_e, room["position"][0])
            self.assertEqual(app.center_n, room["position"][1])
            self.assertNotEqual((app.center_e, app.center_n), before)
        finally:
            app.close_app()

    def test_missing_heading_opens_view_and_blocked_export_shows_results(self):
        root, app = self._app()
        folder = tempfile.mkdtemp(prefix="nanaimo-issue-")
        try:
            editor = app.editor
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            room = place_room(editor.project, "Park", [429020.0, 5447490.0], "bowen-park")
            first = add_media_from_file(editor.project, write_jpeg(os.path.join(folder, "a.jpg"), heading=10))
            second = add_media_from_file(
                editor.project, write_jpeg(os.path.join(folder, "b.jpg"), lat=None, lng=None, heading=None)
            )
            add_view(editor.project, room, first["id"], 10, "true")
            missing = add_view(editor.project, room, second["id"])
            missing["headingDeg"] = None
            issues = validate_project(editor.project, editor.project_path)
            heading_issue = next(issue for issue in issues if issue.get("view") == missing["id"])
            editor._validation_issues = [heading_issue]
            editor.validation_list.delete(0, "end")
            editor.validation_list.insert("end", heading_issue["message"])
            editor.validation_list.selection_set(0)
            editor.on_validation_select()
            self.assertEqual(editor.selected_view_id, missing["id"])
            editor.project["startRoom"] = None
            with patch("app.editor.messagebox.showinfo") as dialog:
                editor.export_dialog()
                dialog.assert_not_called()
            self.assertTrue(editor._validation_issues)
            self.assertEqual(editor.validation_list.curselection(), (0,))
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
