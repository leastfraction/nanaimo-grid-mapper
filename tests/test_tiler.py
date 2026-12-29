# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import json
import os
import shutil
import tempfile
import unittest

from PIL import Image

from tests.make_synthetic import SUB_H, SUB_W, write_synthetic_dataset
from tiler.build_tiles import focus_tile_indices, main as build_main
from tiler.tiff_jpeg import TiledJpegSource, find_tiff_tfw_pairs


class TilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="nanaimo-m1-")
        cls.source = os.path.join(cls.work, "ortho")
        cls.tiles = os.path.join(cls.work, "tiles")
        cls.info = write_synthetic_dataset(cls.source)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_finder_ignores_non_imagery(self):
        pairs = find_tiff_tfw_pairs(self.source)
        names = sorted(os.path.basename(tif) for tif, _tfw in pairs)
        self.assertEqual(names, ["552B1A.tif", "552B1B.tif", "552B1C.tif", "553A1A.tif"])

    def test_world_file_outer_corner(self):
        tif = os.path.join(self.source, "552B.tif", "552B1A.tif")
        with TiledJpegSource(tif) as source:
            self.assertAlmostEqual(source.west, 429000.0, places=5)
            self.assertAlmostEqual(source.north, 5447500.0, places=5)
            self.assertEqual(source.width, SUB_W)
            self.assertEqual(source.height, SUB_H)
            self.assertTrue(source.tiled_jpeg)
            window = source.read_window(0, 0, 8, 8)
            self.assertEqual(window.getpixel((1, 1)), (255, 255, 255))

    def test_build_default_pyramid_and_placement(self):
        build_main([self.source, "--out", self.tiles])
        meta_path = os.path.join(self.tiles, "tiles.json")
        self.assertTrue(os.path.isfile(meta_path))
        with open(meta_path, "r", encoding="utf-8") as handle:
            meta = json.load(handle)
        self.assertEqual(meta["crs"], "EPSG:3157")
        self.assertEqual(meta["originE"], 429000.0)
        self.assertEqual(meta["originN"], 5450500.0)
        self.assertEqual(meta["tileSize"], 256)
        self.assertEqual(meta["finestLevel"], 2)
        self.assertIn("2", meta["levels"])
        self.assertAlmostEqual(meta["levels"]["2"]["metresPerPixel"], 0.16)
        self.assertGreaterEqual(len(meta["levels"]), 2)

        # Level 2, column 0, row 73 covers the north edge of 552B1A.
        tile_path = os.path.join(self.tiles, "2", "0", "73.png")
        self.assertTrue(os.path.isfile(tile_path), tile_path)
        tile = Image.open(tile_path).convert("RGBA")
        # Imagery starts 9.92 m below the tile top: 9.92 / 0.16 = 62 px.
        self.assertEqual(tile.getpixel((2, 62))[3], 255)
        self.assertGreater(tile.getpixel((2, 62))[0], 240)
        # 552B1A fill is red; 552B1B fill is green, starting 20.48 m east = 128 px.
        red = tile.getpixel((40, 100))
        green = tile.getpixel((160, 100))
        self.assertGreater(red[0], 150)
        self.assertLess(red[1], 100)
        self.assertGreater(green[1], 120)
        self.assertLess(green[0], 100)
        # North of the imagery is transparent.
        self.assertEqual(tile.getpixel((10, 10))[3], 0)

        east_tile = Image.open(os.path.join(self.tiles, "2", "1", "73.png")).convert("RGBA")
        gold = east_tile.getpixel((20, 80))
        self.assertGreater(gold[0], 150)
        self.assertGreater(gold[1], 120)
        self.assertLess(gold[2], 80)

    def test_resume_skips_existing_tiles(self):
        if not os.path.isfile(os.path.join(self.tiles, "tiles.json")):
            build_main([self.source, "--out", self.tiles])
        build_main([self.source, "--out", self.tiles])
        marker = os.path.join(self.tiles, "2", "0", "73.png")
        before = os.path.getmtime(marker)
        build_main([self.source, "--out", self.tiles])
        after = os.path.getmtime(marker)
        self.assertEqual(before, after)

    def test_focus_rectangle_adds_finer_level(self):
        focus = os.path.join(self.work, "focus.json")
        with open(focus, "w", encoding="utf-8") as handle:
            json.dump(
                {"rectangles": [{"minE": 429000, "minN": 5447480, "maxE": 429020, "maxN": 5447500}]},
                handle,
            )
        if not os.path.isfile(os.path.join(self.tiles, "tiles.json")):
            build_main([self.source, "--out", self.tiles])
        build_main([self.source, "--out", self.tiles, "--focus-json", focus])
        with open(os.path.join(self.tiles, "tiles.json"), "r", encoding="utf-8") as handle:
            meta = json.load(handle)
        self.assertEqual(meta["focusLevel"], 1)
        self.assertIn("1", meta["levels"])
        level1 = os.path.join(self.tiles, "1")
        self.assertTrue(os.path.isdir(level1))
        found = False
        for dirpath, _dirs, files in os.walk(level1):
            if any(name.endswith((".jpg", ".png")) for name in files):
                found = True
        self.assertTrue(found)

    def _count_level_tiles(self, folder, level):
        count = 0
        root = os.path.join(folder, str(level))
        if not os.path.isdir(root):
            return 0
        for dirpath, _dirs, files in os.walk(root):
            count += sum(1 for name in files if name.endswith((".jpg", ".png")))
        return count

    def test_overlapping_focus_rectangles_do_not_duplicate_tiles(self):
        if not os.path.isfile(os.path.join(self.tiles, "tiles.json")):
            build_main([self.source, "--out", self.tiles])
        overlap = os.path.join(self.work, "focus-overlap.json")
        single = os.path.join(self.work, "focus-single.json")
        rects = [
            {"minE": 429000, "minN": 5447484, "maxE": 429016, "maxN": 5447500},
            {"minE": 429008, "minN": 5447488, "maxE": 429024, "maxN": 5447498},
            {"minE": 429002, "minN": 5447490, "maxE": 429010, "maxN": 5447496},
        ]
        with open(overlap, "w", encoding="utf-8") as handle:
            json.dump({"rectangles": rects}, handle)
        with open(single, "w", encoding="utf-8") as handle:
            json.dump(
                {"rectangles": [{"minE": 429000, "minN": 5447484, "maxE": 429024, "maxN": 5447500}]},
                handle,
            )
        overlap_tiles = os.path.join(self.work, "tiles-overlap")
        build_main([self.source, "--out", overlap_tiles, "--focus-json", overlap])
        overlap_count = self._count_level_tiles(overlap_tiles, 1)
        self.assertGreater(overlap_count, 0)
        build_main([self.source, "--out", overlap_tiles, "--focus-json", overlap])
        self.assertEqual(self._count_level_tiles(overlap_tiles, 1), overlap_count)

        indices = focus_tile_indices(
            [
                (429000, 5447484, 429016, 5447500),
                (429008, 5447488, 429024, 5447498),
                (429002, 5447490, 429010, 5447496),
            ],
            1,
            429000.0,
            5450500.0,
            (429000.0, 5447469.28, 429061.44, 5447500.0),
        )
        self.assertEqual(len(indices), overlap_count)

    def test_dry_run_writes_nothing(self):
        focus = os.path.join(self.work, "focus-dry.json")
        with open(focus, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "rectangles": [
                        {"minE": 429000, "minN": 5447480, "maxE": 429020, "maxN": 5447500},
                        {"minE": 429010, "minN": 5447485, "maxE": 429030, "maxN": 5447495},
                    ]
                },
                handle,
            )
        out = os.path.join(self.work, "tiles-dry")
        build_main([self.source, "--out", out, "--focus-json", focus, "--dry-run"])
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
