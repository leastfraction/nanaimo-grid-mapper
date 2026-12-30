# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import copy
import os
import tempfile
import unittest

from app.paths import add_path, path_length_m, refresh_path_metrics, reverse_path, true_bearing_deg
from app.project import load_project, new_project, place_room, remove_room, save_project


class PathTests(unittest.TestCase):
    def test_length_and_bearing_follow_bends(self):
        points = [[0.0, 0.0], [0.0, 100.0], [100.0, 100.0]]
        self.assertAlmostEqual(path_length_m(points), 200.0, places=6)
        north = true_bearing_deg(points[0], points[1])
        east = true_bearing_deg(points[1], points[2])
        self.assertAlmostEqual(north, 0.0, delta=1.0)
        self.assertAlmostEqual(east, 90.0, delta=1.0)

    def test_one_way_and_two_way_metrics(self):
        project = new_project()
        water = place_room(project, "Waterfront", [431200.0, 5448200.0], "waterfront")
        island = place_room(project, "Saysutshun", [431504.0, 5449859.0], "saysutshun")
        ferry = add_path(project, water["id"], island["id"], path_type="ferry", bidirectional=True)
        trail = add_path(
            project,
            island["id"],
            water["id"],
            bends=[[431400.0, 5449000.0]],
            path_type="trail",
            bidirectional=False,
        )
        self.assertTrue(ferry["bidirectional"])
        self.assertIsNotNone(ferry["returnDepartureBearingDeg"])
        self.assertFalse(trail["bidirectional"])
        self.assertIsNone(trail["returnDepartureBearingDeg"])
        self.assertGreater(ferry["lengthM"], 1000)
        self.assertNotEqual(trail["departureBearingDeg"], trail["arrivalBearingDeg"])

    def test_fast_travel_only_cannot_start_a_path(self):
        project = new_project()
        shop = place_room(project, "Shop", [432200.0, 5447800.0], "downtown", "fast_travel_only")
        park = place_room(project, "Park", [430066.0, 5447309.0], "bowen-park")
        with self.assertRaises(ValueError):
            add_path(project, shop["id"], park["id"])

    def test_save_load_and_room_delete(self):
        folder = tempfile.mkdtemp(prefix="nanaimo-paths-")
        path = os.path.join(folder, "world.project.json")
        project = new_project()
        water = place_room(project, "Waterfront", [431200.0, 5448200.0], "waterfront")
        island = place_room(project, "Saysutshun", [431504.0, 5449859.0], "saysutshun")
        ferry = add_path(project, water["id"], island["id"], path_type="ferry", bidirectional=True)
        trail = add_path(project, water["id"], island["id"], path_type="trail", bidirectional=False)
        save_project(path, project)
        loaded = load_project(path)
        self.assertEqual(len(loaded["paths"]), 2)
        by_id = {item["id"]: item for item in loaded["paths"]}
        self.assertEqual(by_id[ferry["id"]]["type"], "ferry")
        self.assertTrue(by_id[ferry["id"]]["bidirectional"])
        self.assertEqual(by_id[trail["id"]]["type"], "trail")
        self.assertFalse(by_id[trail["id"]]["bidirectional"])
        self.assertEqual(by_id[ferry["id"]]["lengthM"], ferry["lengthM"])
        remove_room(loaded, water["id"])
        self.assertEqual(loaded["paths"], [])

    def test_refresh_uses_current_room_positions(self):
        project = new_project()
        a = place_room(project, "A", [430000.0, 5447000.0], "bowen-park")
        b = place_room(project, "B", [430000.0, 5447100.0], "bowen-park")
        path = add_path(project, a["id"], b["id"])
        b["position"] = [430100.0, 5447000.0]
        refresh_path_metrics(project, path)
        self.assertAlmostEqual(path["lengthM"], 100.0, places=2)
        self.assertAlmostEqual(path["departureBearingDeg"], 90.0, delta=1.0)

    def test_undo_restores_deleted_room_paths(self):
        project = new_project()
        water = place_room(project, "Waterfront", [431200.0, 5448200.0], "waterfront")
        island = place_room(project, "Saysutshun", [431504.0, 5449859.0], "saysutshun")
        add_path(project, water["id"], island["id"], path_type="ferry", bidirectional=True)
        add_path(project, water["id"], island["id"], path_type="trail", bidirectional=False)
        snapshot = copy.deepcopy(project)
        remove_room(project, water["id"])
        self.assertEqual(project["paths"], [])
        project = snapshot
        self.assertEqual(len(project["paths"]), 2)
        self.assertEqual({path["type"] for path in project["paths"]}, {"ferry", "trail"})

    def test_reverse_swaps_ends_and_bends(self):
        project = new_project()
        a = place_room(project, "A", [430000.0, 5447000.0], "bowen-park")
        b = place_room(project, "B", [430200.0, 5447000.0], "bowen-park")
        path = add_path(project, a["id"], b["id"], bends=[[430050.0, 5447050.0]], bidirectional=False)
        reverse_path(project, path["id"])
        self.assertEqual(path["from"], b["id"])
        self.assertEqual(path["to"], a["id"])
        self.assertEqual(path["bends"], [[430050.0, 5447050.0]])


if __name__ == "__main__":
    unittest.main()
