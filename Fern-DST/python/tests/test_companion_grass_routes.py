"""Shared early grass searches on a fully surveyed plain with an open edge elsewhere."""
import unittest

from executor.companion_search import ResourceSearch
from executor.world_graph import WorldGraph
from test_companion_shared_routes import actor


class GrassRoutes(unittest.TestCase):
    def setUp(self):
        self.now = 50
        self.g = WorldGraph(clock=lambda:self.now)
        self.g.reset("island")
        self.a = ResourceSearch(graph=self.g)
        self.b = ResourceSearch(graph=self.g)
        self.o = actor("buddy2")
        self.o["world"]["day"] = 1
        self.o["buddy"]["inventory"] = {}
        self.a.observe(self.o)
        for x in range(-16,17):
            for z in range(-8,30):
                node = "south" if z < -3 else "start"
                if -5 <= x <= 5 and 20 <= z <= 25:
                    node = "north"
                if 10 <= x <= 14 and 1 <= z <= 6:
                    node = "east"
                self.g._add_cell(dict(gx=x,gz=z,land=True,node_id=node,room_type="Plain"))
        self.g.nodes["north"]["products"].add("cutgrass")

    def destination(self, search):
        return self.g.cells[search.frontier_choice[1]].get("node_id")

    def test_no_frontier_required_and_no_fake_stock(self):
        self.assertFalse(self.g.nodes["north"]["frontier"])
        leg = self.a.select("cutgrass",self.o,mode="frontier_only")
        self.assertGreater(leg["z"],0)
        self.assertEqual(self.destination(self.a),"north")
        self.assertEqual(self.o["buddy"]["inventory"],{})
        self.assertFalse(self.g._grass_routes)
        self.assertIsNone(self.a.select("cutgrass",self.o,mode="known_only"))

    def test_divide_after_acceptance_then_expire(self):
        first = self.a.select("cutgrass", self.o)
        self.a.start_leg("grass",dict(point_id=first["id"],x=first["x"],z=first["z"],products=["cutgrass"]))
        self.g.nodes["east"]["products"].add("cutgrass")
        second = self.b.select("cutgrass",actor("buddy1"))
        self.assertGreater(second["x"],0)
        self.assertEqual(self.destination(self.b),"east")
        self.now += 20
        self.assertTrue(any(n=="north" for n,_ in self.b._grass_patches().values()))

    def test_empty_scans_switch_zone_then_allow_fresh_evidence(self):
        for cell in [(0,20),(0,21)]:
            self.g._empty_search_areas["cutgrass",cell] = (0,4*cell[1],15,self.now+60)
        self.assertFalse(self.a._grass_patches())
        self.g.nodes["east"]["products"].add("cutgrass")
        self.a.select("cutgrass",self.o)
        self.assertEqual(self.destination(self.a),"east")
        self.now += 61
        self.assertTrue(any(n=="north" for n,_ in self.a._grass_patches().values()))

    def test_live_grass_beats_old_plain(self):
        self.o["nearby"]=[dict(guid=100,prefab="grass",product="cutgrass",can_take=True,
                                x=-16,z=0,kind="pick",distance=16)]
        self.assertLess(self.a.select("cutgrass",self.o)["x"],0)
        self.assertEqual(self.a.strategy,"known_source")

    def test_no_long_recheck_at_end_of_day_or_when_fleeing(self):
        self.o["world"]["seconds_until_next_phase"]=20
        self.a.select("cutgrass",self.o)
        self.assertNotEqual(self.destination(self.a),"north")
        self.o["world"]["seconds_until_next_phase"]=200
        self.o["escape"]=True
        self.a.select("cutgrass",self.o)
        self.assertNotEqual(self.destination(self.a),"north")

    def test_join_only_exit_and_never_route_over_water(self):
        self.g._grass_routes["peer"]=("north",0,16,self.now+10)
        self.o["perception"]["points"]=[dict(id="0:4",x=0,z=16)]
        self.assertEqual(self.a.select("cutgrass",self.o)["z"],16)
        self.o["perception"]["cells"]=[dict(gx=0,gz=4,land=False)]
        self.assertIsNone(self.a.select("cutgrass",self.o))
