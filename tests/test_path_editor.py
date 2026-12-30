# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest

from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class PathEditorTests(unittest.TestCase):
    def test_draw_ferry_and_one_way_trail_then_undo(self):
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

        work = tempfile.mkdtemp(prefix="nanaimo-m3-")
        try:
            source = os.path.join(work, "ortho")
            tiles = os.path.join(work, "tiles")
            project_dir = os.path.join(work, "world")
            os.makedirs(project_dir)
            write_synthetic_dataset(source)
            build_main([source, "--out", tiles, "--normal-priority"])

            from app.mapper import MapperApp
            from app.project import load_project, new_project, place_room

            root = tk.Tk()
            root.geometry("1100x740")
            app = MapperApp(root, tiles)
            root.update()
            editor = app.editor
            editor.project_path = os.path.join(project_dir, "world.project.json")
            editor.project = new_project()
            water = place_room(editor.project, "Waterfront", [431200.0, 5448200.0], "waterfront")
            island = place_room(editor.project, "Saysutshun", [431504.0, 5449859.0], "saysutshun")
            editor.refresh()

            editor.tool.set("path")
            editor.path_type.set("ferry")
            editor.path_two_way.set(True)
            editor.path_click(water["position"][0], water["position"][1])
            editor.path_click(431350.0, 5449000.0)
            editor.path_click(island["position"][0], island["position"][1])
            editor.path_type.set("trail")
            editor.path_two_way.set(False)
            editor.path_click(water["position"][0], water["position"][1])
            editor.path_click(island["position"][0], island["position"][1])
            self.assertEqual(len(editor.project["paths"]), 2)
            ferry = next(path for path in editor.project["paths"] if path["type"] == "ferry")
            trail = next(path for path in editor.project["paths"] if path["type"] == "trail")
            self.assertTrue(ferry["bidirectional"])
            self.assertEqual(ferry["bends"], [[431350.0, 5449000.0]])
            self.assertFalse(trail["bidirectional"])
            self.assertIsNotNone(ferry["departureBearingDeg"])
            self.assertIsNotNone(ferry["arrivalBearingDeg"])
            self.assertGreater(ferry["lengthM"], 1000)

            editor.save_now()
            app.close_app()
            loaded = load_project(os.path.join(project_dir, "world.project.json"))
            self.assertEqual(len(loaded["paths"]), 2)
            self.assertEqual({path["type"] for path in loaded["paths"]}, {"ferry", "trail"})
            self.assertTrue(any(path["bidirectional"] for path in loaded["paths"]))
            self.assertTrue(any(not path["bidirectional"] for path in loaded["paths"]))

            root = tk.Tk()
            root.geometry("1100x740")
            app = MapperApp(root, tiles)
            root.update()
            editor = app.editor
            editor.load_from(os.path.join(project_dir, "world.project.json"))
            editor.selected_room = water["id"]
            editor.remove_selected()
            self.assertEqual(len(editor.project["rooms"]), 1)
            self.assertTrue(all(path.get("from") != water["id"] and path.get("to") != water["id"] for path in editor.project["paths"]))
            editor.undo()
            self.assertEqual(len(editor.project["paths"]), 2)
            self.assertEqual(len(editor.project["rooms"]), 2)

            app.metres_per_pixel = 1.0
            editor.tool.set("path")
            editor.path_click(water["position"][0], water["position"][1])
            editor.path_click(431240.0, 5448240.0)
            editor.path_click(431280.0, 5448280.0)
            self.assertEqual(len(editor.path_bends), 2)
            editor.undo()
            self.assertEqual(len(editor.path_bends), 1)
            editor.on_backspace()
            self.assertEqual(editor.path_bends, [])
            editor.path_click(431240.0, 5448240.0)
            editor.finish_open_path()
            opened = editor.project["paths"][-1]
            self.assertIsNone(opened["to"])
            self.assertIsNotNone(opened["toPoint"])
            editor.undo()
            self.assertEqual(len(editor.project["paths"]), 2)
            editor.redo()
            self.assertEqual(len(editor.project["paths"]), 3)
            app.close_app()
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
