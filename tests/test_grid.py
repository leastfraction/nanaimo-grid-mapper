# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import math
import unittest

from app.grid import (
    hex_centre,
    hex_neighbours,
    point_to_hex,
    square_cell,
)


class GridTests(unittest.TestCase):
    def test_origin_is_hex_zero(self):
        self.assertEqual(point_to_hex(429000.0, 5450500.0), (0, 0))
        easting, northing = hex_centre(0, 0)
        self.assertAlmostEqual(easting, 429000.0)
        self.assertAlmostEqual(northing, 5450500.0)

    def test_axial_round_trip(self):
        for q in range(-12, 13):
            for r in range(-12, 13):
                easting, northing = hex_centre(q, r)
                self.assertEqual(point_to_hex(easting, northing), (q, r))

    def test_neighbour_distance_is_cell_size(self):
        easting, northing = hex_centre(0, 0)
        for q, r in hex_neighbours(0, 0):
            e2, n2 = hex_centre(q, r)
            dist = math.hypot(e2 - easting, n2 - northing)
            self.assertAlmostEqual(dist, 100.0, places=6)

    def test_bowen_park_example_cell(self):
        # The design example places the park entrance near hex:-8,37.
        q, r = point_to_hex(430062.0, 5447309.0)
        self.assertEqual((q, r), (-8, 37))

    def test_square_axes(self):
        self.assertEqual(square_cell(429000.0, 5450500.0), (0, 0))
        self.assertEqual(square_cell(429050.0, 5450400.0), (0, -1))
        self.assertEqual(square_cell(429150.0, 5450550.0), (1, 0))


if __name__ == "__main__":
    unittest.main()
