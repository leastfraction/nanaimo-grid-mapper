# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import json
import os
import tempfile
import unittest

from app.focus import hit_rect, load_focus_file, save_focus_file, union_area_m2


class FocusTests(unittest.TestCase):
    def test_union_area_does_not_double_count_overlap(self):
        a = (0.0, 0.0, 100.0, 100.0)
        b = (50.0, 50.0, 150.0, 150.0)
        nested = (10.0, 10.0, 20.0, 20.0)
        self.assertAlmostEqual(union_area_m2([a]), 10000.0)
        self.assertAlmostEqual(union_area_m2([a, b]), 17500.0)
        self.assertAlmostEqual(union_area_m2([a, nested]), 10000.0)

    def test_hit_prefers_smaller_nested_rectangle(self):
        rects = [(0.0, 0.0, 100.0, 100.0), (10.0, 10.0, 20.0, 20.0)]
        self.assertEqual(hit_rect(15.0, 15.0, rects), 1)
        self.assertEqual(hit_rect(80.0, 80.0, rects), 0)
        self.assertIsNone(hit_rect(200.0, 200.0, rects))

    def test_save_keeps_backup_and_replaces_atomically(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-focus-")
        path = os.path.join(folder, "focus-areas.json")
        save_focus_file(path, [(1.0, 2.0, 3.0, 4.0)])
        save_focus_file(path, [(1.0, 2.0, 3.0, 4.0), (5.0, 6.0, 7.0, 8.0)])
        self.assertTrue(os.path.isfile(path + ".bak"))
        self.assertFalse(os.path.isfile(path + ".tmp"))
        with open(path + ".bak", "r", encoding="utf-8") as handle:
            previous = json.load(handle)
        self.assertEqual(len(previous["rectangles"]), 1)
        loaded = load_focus_file(path)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[1], (5.0, 6.0, 7.0, 8.0))


if __name__ == "__main__":
    unittest.main()
