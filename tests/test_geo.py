# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT

import unittest

from app.geo import latlon_to_utm, parse_focus_rect, utm_to_latlon


class GeoTests(unittest.TestCase):
    def test_northwest_sheet_corner(self):
        lat, lon = utm_to_latlon(429000.0, 5447500.0)
        self.assertAlmostEqual(lat, 49.1762, places=4)
        self.assertAlmostEqual(lon, -123.9742, places=4)

    def test_bowen_park(self):
        easting, northing = latlon_to_utm(49.1746, -123.9595)
        self.assertAlmostEqual(easting, 430066.0, delta=2.0)
        self.assertAlmostEqual(northing, 5447309.0, delta=2.0)
        lat, lon = utm_to_latlon(easting, northing)
        self.assertAlmostEqual(lat, 49.1746, places=5)
        self.assertAlmostEqual(lon, -123.9595, places=5)

    def test_round_trip(self):
        points = [
            (429000.0, 5447500.0),
            (430066.0, 5447309.0),
            (431504.0, 5449859.0),
            (433000.0, 5444500.0),
        ]
        for easting, northing in points:
            lat, lon = utm_to_latlon(easting, northing)
            e2, n2 = latlon_to_utm(lat, lon)
            self.assertAlmostEqual(e2, easting, places=3)
            self.assertAlmostEqual(n2, northing, places=3)

    def test_focus_rect_utm_and_latlon(self):
        utm = parse_focus_rect("429000,5447000,430000,5448000")
        self.assertEqual(utm, (429000.0, 5447000.0, 430000.0, 5448000.0))
        ll = parse_focus_rect("49.1746,-123.9595,49.1762,-123.9742")
        self.assertLess(ll[0], ll[2])
        self.assertLess(ll[1], ll[3])
        self.assertTrue(428900 < ll[0] < 430200)


if __name__ == "__main__":
    unittest.main()
