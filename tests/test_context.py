# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest

from app.paths import add_path
from app.project import add_media_from_file, add_view, new_project, place_room
from tests.make_photos import write_jpeg
from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class ContextFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="nanaimo-context-")
        source = os.path.join(cls.work, "ortho")
        cls.tiles = os.path.join(cls.work, "tiles")
        write_synthetic_dataset(source)
        build_main([source, "--out", cls.tiles, "--normal-priority"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _mapped(self, editor, kind):
        return bool(editor.context_frames[kind].winfo_ismapped())

    def test_context_frames_follow_the_selection(self):
        import tkinter as tk
        from app.mapper import MapperApp

        root = tk.Tk()
        root.geometry("1280x800")
        app = MapperApp(root, self.tiles)
        root.update()
        folder = tempfile.mkdtemp(prefix="nanaimo-context-photos-")
        try:
            editor = app.editor
            editor.project_path = os.path.join(folder, "world.project.json")
            editor.project = new_project()
            first = place_room(editor.project, "Footbridge", [429015.0, 5447490.0], "bowen-park")
            second = place_room(editor.project, "Gate", [429040.0, 5447480.0], "bowen-park")
            editor.project["startRoom"] = first["id"]
            photo = add_media_from_file(editor.project, write_jpeg(os.path.join(folder, "view.jpg"), heading=55))
            loose = add_media_from_file(
                editor.project, write_jpeg(os.path.join(folder, "loose.jpg"), lat=None, lng=None, heading=None)
            )
            view = add_view(editor.project, first, photo["id"])
            path = add_path(editor.project, first["id"], second["id"])
            editor.refresh()
            root.update()

            editor.show_context("empty")
            root.update()
            self.assertTrue(self._mapped(editor, "empty"))
            self.assertFalse(self._mapped(editor, "room"))
            self.assertIn("Select a room", editor.hint_label.cget("text"))

            editor.select_room(first)
            root.update()
            self.assertTrue(self._mapped(editor, "room"))
            self.assertFalse(self._mapped(editor, "path"))
            self.assertFalse(self._mapped(editor, "view"))
            self.assertEqual(editor.name_var.get(), "Footbridge")
            self.assertIn("starting room", editor.start_label.cget("text"))

            editor.name_var.set("Bridge")
            editor.context_frames["room"].winfo_children()[1].event_generate("<FocusOut>")
            root.update()
            self.assertEqual(first["name"], "Bridge")

            editor.select_path(path["id"])
            root.update()
            self.assertTrue(self._mapped(editor, "path"))
            self.assertFalse(self._mapped(editor, "room"))
            self.assertIn("Bridge", editor.path_ends_label.cget("text"))
            self.assertIn("Gate", editor.path_ends_label.cget("text"))
            editor.exit_label_var.set("Cross")
            self.assertTrue(editor.commit_fields())
            self.assertEqual(path["exitLabel"], "Cross")

            editor.select_media(photo["id"], centre=False)
            root.update()
            self.assertTrue(self._mapped(editor, "view"))
            self.assertFalse(self._mapped(editor, "room"))
            self.assertIn(view["id"], editor.view_label.cget("text"))
            editor.heading_var.set("90")
            self.assertTrue(editor.commit_fields())
            self.assertEqual(view["headingDeg"], 90.0)
            self.assertEqual(photo["headingDeg"], 55.0)

            editor.select_media(loose["id"], centre=False)
            root.update()
            self.assertTrue(self._mapped(editor, "photo"))
            self.assertFalse(self._mapped(editor, "view"))
            self.assertIn("No GPS", editor.photo_label.cget("text"))
            self.assertTrue(editor.create_here_button.winfo_ismapped())

            editor.tool.set("info")
            editor.show_cell_info(first["position"][0], first["position"][1])
            root.update()
            self.assertTrue(self._mapped(editor, "info"))
            self.assertFalse(self._mapped(editor, "photo"))
            self.assertIn("Bridge", editor.info_text.get("1.0", tk.END))
            self.assertEqual(editor.save_label.cget("text") in {"Editing", "Saved", "Saving…"}, True)
        finally:
            app.close_app()
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
