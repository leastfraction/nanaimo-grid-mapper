# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import os
import shutil
import tempfile
import unittest

from tests.make_synthetic import write_synthetic_dataset
from tiler.build_tiles import main as build_main


class ViewerTests(unittest.TestCase):
    def test_viewer_starts_and_renders(self):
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

        work = tempfile.mkdtemp(prefix="nanaimo-view-")
        try:
            source = os.path.join(work, "ortho")
            tiles = os.path.join(work, "tiles")
            view = os.path.join(work, "view.png")
            write_synthetic_dataset(source)
            build_main([source, "--out", tiles])

            from app.mapper import MapperApp

            root = tk.Tk()
            root.geometry("800x600")
            app = MapperApp(root, tiles)
            root.update_idletasks()
            root.update()
            app.fit_all()
            # Zoom in on the synthetic block so the coloured tiles are visible.
            app.center_e = 429030.0
            app.center_n = 5447485.0
            app.metres_per_pixel = 0.2
            app.redraw()
            root.update()
            # Zoom around a cursor point and keep that world point fixed.
            cursor = (220, 180)
            before = app.screen_to_world(*cursor)
            app.zoom_at(cursor[0], cursor[1], 0.8)
            after = app.screen_to_world(*cursor)
            self.assertAlmostEqual(before[0], after[0], places=6)
            self.assertAlmostEqual(before[1], after[1], places=6)
            app.wait_for_tiles()
            # Focus rectangles can be selected, deleted and restored.
            app.focus_rects = [(429000.0, 5447488.0, 429020.0, 5447500.0)]
            app.focus_selected = 0
            app.save_focus_rects()
            app.delete_selected_focus()
            self.assertEqual(app.focus_rects, [])
            app.undo_focus()
            self.assertEqual(len(app.focus_rects), 1)
            focus_path = os.path.join(tiles, "focus-areas.json")
            self.assertTrue(os.path.isfile(focus_path))
            app.save_focus_rects()
            self.assertTrue(os.path.isfile(focus_path + ".bak"))
            app.export_view(view)
            app.close_app()

            self.assertTrue(os.path.isfile(view))
            from PIL import Image

            image = Image.open(view)
            self.assertGreaterEqual(image.size[0], 400)
            colours = image.getcolors(maxcolors=500000)
            self.assertIsNotNone(colours)
            # The synthetic red and green fills should appear in the view.
            rgb = [colour for _count, colour in colours]
            has_red = any(c[0] > 150 and c[1] < 110 and c[2] < 110 for c in rgb)
            has_green = any(c[1] > 110 and c[0] < 120 for c in rgb)
            self.assertTrue(has_red, "viewer did not draw the red synthetic tile")
            self.assertTrue(has_green, "viewer did not draw the green synthetic tile")
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
