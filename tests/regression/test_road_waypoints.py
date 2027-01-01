"""Straight roads may shorten travel time without forcing single-tile moves."""
import unittest

from executor.companion_search import ResourceSearch


class RoadWaypoints(unittest.TestCase):
    def setUp(self):
        self.search = ResourceSearch()
        for z in range(91, 100):
            self.search.cells[-89, z] = dict(land=True, road=True, road_kind="trail")
        self.points = [dict(id=str(z), x=-356, z=z) for z in range(364, 397, 4)]
        self.obs = dict(buddy=dict(position=dict(x=-356, z=396.5)),
                        perception=dict(cell_size=4, points=self.points))

    def leg(self, limit=20):
        return self.search.select_waypoint(-356, 364, self.obs, max_distance=limit, connected_only=True)

    def test_longest_equivalent_road_leg(self):
        self.assertEqual(self.leg()["z"], 380)
        self.obs["buddy"]["position"]["z"] = 380.48
        self.assertEqual(self.leg()["z"], 364)

    def test_short_limit_and_unavailable_offer(self):
        self.assertEqual(self.leg(10)["z"], 388)
        self.search.paused["380"] = self.search.clock() + 30
        self.assertEqual(self.leg()["z"], 384)
        self.points[:] = [p for p in self.points if p["z"] == 392]
        self.assertEqual(self.leg()["z"], 392)

    def test_unsafe_crossings_rejected(self):
        self.search.cells[-89, 97] = dict(land=False)
        self.assertIsNone(self.leg())
        self.search.cells[-89, 97] = dict(land=True, road=True)
        self.search.detours.append((self.search.clock() + 10, (-356, 388), 2))
        self.search.detour_cells.add((-89, 97))
        self.assertIsNone(self.leg())

    def test_hazard_keeps_short_approach(self):
        self.obs["perception"]["hazards"] = [dict(prefab="tallbird", x=-353, z=386)]
        self.assertEqual(self.leg()["z"], 392)

    def test_corner_and_unknown_ground_get_no_extra_credit(self):
        self.assertEqual(self.search._first_leg_credit((-90, 99), (-89, 95)), .6)
        del self.search.cells[-89, 97]
        self.assertEqual(self.search._first_leg_credit((-89, 99), (-89, 95)), .6)
