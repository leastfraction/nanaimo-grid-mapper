# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest

from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class EditorTests(unittest.TestCase):
    def test_import_assign_save_and_reopen(self):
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

        work = tempfile.mkdtemp(prefix="nanaimo-m2-")
        try:
            source = os.path.join(work, "ortho")
            tiles = os.path.join(work, "tiles")
            photos = os.path.join(work, "photos")
            project_dir = os.path.join(work, "world")
            os.makedirs(project_dir)
            write_synthetic_dataset(source)
            build_main([source, "--out", tiles, "--normal-priority"])
            located = write_jpeg(os.path.join(photos, "located.jpg"), lat=49.1746, lng=-123.9595, heading=55)
            plain = write_jpeg(os.path.join(photos, "plain.jpg"), lat=None, lng=None, heading=None, colour=(40, 80, 160))
            with open(located, "rb") as handle:
                before = handle.read()

            from app.mapper import MapperApp
            from app.project import load_project, unassigned_media

            root = tk.Tk()
            root.geometry("1100x740")
            app = MapperApp(root, tiles)
            root.update()
            editor = app.editor
            editor.project_path = os.path.join(project_dir, "world.project.json")
            from app.project import new_project

            editor.project = new_project()
            editor.copy_photos.set(True)
            editor.import_paths([photos])
            self.assertEqual(len(editor.project["media"]), 2)
            self.assertEqual(len(unassigned_media(editor.project)), 2)

            located_media = next(item for item in editor.project["media"] if item["gps"])
            plain_media = next(item for item in editor.project["media"] if not item["gps"])
            editor.selected_media = located_media["id"]
            editor.assign_at(located_media["capturePosition"][0], located_media["capturePosition"][1])
            editor.selected_media = plain_media["id"]
            editor.assign_at(431200.0, 5448200.0)
            self.assertEqual(unassigned_media(editor.project), [])
            self.assertEqual(len(editor.project["rooms"]), 2)
            room = editor.project["rooms"][0]
            self.assertEqual(room["views"][0]["headingDeg"], 55)
            view_id = room["views"][0]["id"]
            self.assertEqual(editor.project["startRoom"], room["id"])
            editor.selected_room = editor.project["rooms"][1]["id"]
            from unittest.mock import patch

            with patch("app.editor.messagebox.askyesno", return_value=True):
                editor.make_start_room()
            self.assertEqual(editor.project["startRoom"], editor.project["rooms"][1]["id"])
            editor.undo()
            self.assertEqual(editor.project["startRoom"], room["id"])
            editor.select_media(located_media["id"], centre=False)
            self.assertEqual(editor.selected_media, located_media["id"])
            self.assertEqual(editor.selected_room, room["id"])

            editor.save_now()
            app.close_app()

            reopened = load_project(os.path.join(project_dir, "world.project.json"))
            self.assertEqual(len(reopened["rooms"]), 2)
            self.assertEqual(reopened["rooms"][0]["views"][0]["id"], view_id)
            self.assertEqual(reopened["startRoom"], reopened["rooms"][0]["id"])
            self.assertEqual(unassigned_media(reopened), [])
            with open(located, "rb") as handle:
                self.assertEqual(handle.read(), before)
            self.assertTrue(os.path.isfile(plain))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
