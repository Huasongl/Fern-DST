"""Regression for the nursery run's fourth-day frog loss."""
import unittest
from executor.companion_search import ResourceSearch, crosses_ponds, pond_clusters
from executor.world_graph import WorldGraph

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None


class District(unittest.TestCase):
    def test_last_leg_before_death(self):
        ponds = [dict(prefab="pond", x=x, z=z) for x,z in
                 [(-325.4,182.7), (-317.7,182.1), (-314.8,182.2), (-322,186.6),
                  (-334.1,185.6), (-329,189.1), (-341.3,185)]]
        sites = pond_clusters(ponds)
        self.assertEqual(len(sites), 7)
        self.assertTrue(crosses_ponds((-324,156), (-324,172), sites))
        self.assertFalse(crosses_ponds((-324,172), (-324,156), sites))
        self.assertFalse(crosses_ponds((-324,156), (-340,156), sites))

    def test_detour_preferred_but_only_corridor_stays_open(self):
        s = ResourceSearch()
        for x in range(5):
            for z in range(3):
                s.cells[x,z] = dict(land=True)
        points = [dict(id="direct",x=16,z=0,pond_risk=True),dict(id="detour",x=0,z=8)]
        obs = dict(buddy=dict(position=dict(x=0,z=0)),perception=dict(cell_size=4,points=points))
        self.assertEqual(s.select_waypoint(16,0,obs)["id"], "detour")
        points.pop()
        self.assertEqual(s.select_waypoint(16,0,obs)["id"], "direct")

    def test_midpoint_and_single_site(self):
        p = dict(prefab="pond", x=8, z=12)
        self.assertFalse(pond_clusters([p]*3))
        p["node_id"] = "Meadow:0:Pondopolis"
        self.assertTrue(crosses_ponds((0,0),(16,0),pond_clusters([p])))
        self.assertFalse(pond_clusters([dict(p,prefab="pond_mos")]))

    def test_shared_farm_map_and_world_reset(self):
        graph = WorldGraph()
        a,b = ResourceSearch(graph=graph),ResourceSearch(graph=graph)
        world = dict(world_id="p",season="autumn",phase="day",day=4)
        obs = dict(world=world, buddy=dict(position=dict(x=0,z=0)),perception=dict(cell_size=4))
        sites = [dict(x=16,z=z,prefab="pond") for z in (-4,0,4)]
        a.observe(dict(obs,perception=dict(cell_size=4,pois=sites)))
        b.observe(obs)
        self.assertIn((4,0), b.pond_cells)
        self.assertNotIn((4,0), b.detour_cells)
        self.assertFalse(b._crosses_detour(dict(x=16,z=0)))
        self.assertGreater(b._pond_cost(dict(x=16,z=0)),0)
        self.assertEqual(b._pond_cost(dict(x=-16,z=0)),0)
        b.observe(dict(obs,world=dict(world,season="winter")))
        self.assertFalse(b.ponds)
        b.observe(dict(obs,world=dict(world,world_id="next")))
        self.assertFalse(b.ponds)

    @unittest.skipIf(LuaRuntime is None, "requires Lua 5.1")
    def test_segment_and_frog_gap(self):
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/pond_district.lua')")
