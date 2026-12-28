"""Personal lighting and emergency returns on four-buddy snapshots."""
import unittest

from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.survival.buddy_light20 import light_step
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import make_squad4


class LocalLighting(unittest.TestCase):
    def setUp(self):
        self.row = make_squad4()["buddy2"]
        self.row.update(_urgent_offers={}, intent_version="lighting")
        self.o = o = self.row["observation"]
        o["world"].update(day=4, phase="dusk", seconds_until_next_phase=44)
        o["buddy"].update(position=dict(x=46, z=0), hunger=18, hunger_max=150,
                          inventory=dict(torch=1, cutgrass=4, twigs=1))
        o["capabilities"] += ["search", "move", "equip"]
        o["equipment"] = [dict(prefab="torch", guid=7, usable=True, equipped=True, fuel_percent=.1)]
        o["recipes"]["torch"] = recipe("torch", dict(cutgrass=2, twigs=2))
        self.search = dict(type="inventory", prefab="twigs", count=2, allow_search=True)
        self.home = dict(type="return_home", home_id="home:1")

    def step(self, *restricted, **kwargs):
        return light_step(self.row, "buddy2", set(restricted), **kwargs)

    def dispatched(self):
        patch = Forager("buddy2").patch(self.row, 100)
        return patch["tasks"][0]["target"]

    def test_unlit_portal_is_not_shelter(self):
        self.o["equipment"]=[]
        self.o["buddy"].update(hunger=83, inventory=dict(twigs=3,cutgrass=1))
        self.assertEqual(self.step(),dict(self.search,prefab="cutgrass"))
        self.o["world"]["seconds_until_next_phase"]=12
        self.assertIsNone(self.step())
        self.o["places"]["buildings"]=[dict(id="pit",prefab="firepit",status="observed",x=35,z=0)]
        self.o["refueling"]=dict(targets=[dict(building_id="pit",distance=11,lit=True)])
        self.assertEqual(self.step(),dict(type="move_to",x=35,z=0,arrival_radius=2))

    def test_last_twig_search_reaches_forager(self):
        self.row["_offer"] = ("矿区连采", dict(type="inventory", prefab="rocks"))
        for phase, left in (("day", 42), ("dusk", 90), ("dusk", 45)):
            with self.subTest(phase=phase, left=left):
                self.o["world"].update(phase=phase, seconds_until_next_phase=left)
                self.assertEqual(self.step(), self.search)
                self.assertEqual(self.dispatched(), self.search)
        self.o["world"]["seconds_until_next_phase"] = 42
        self.o["places"].pop("home")
        self.assertEqual(self.step(), self.search)

    def test_search_hunger_and_time_limits(self):
        self.o["world"].update(phase="day", seconds_until_next_phase=90)
        b = self.o["buddy"]
        b["hunger"] = 12
        self.assertEqual(self.step(), self.search)
        self.assertIsNone(self.step(min_search_hunger=.22))
        b["hunger"] = 11.9
        self.assertIsNone(self.step())
        self.assertEqual(self.step(min_search_hunger=.07), self.search)
        b["hunger"] = 18
        b["inventory"]["cutgrass"] = 1
        self.assertIsNone(self.step())
        b["inventory"]["twigs"] = 2
        self.assertEqual(self.step(), dict(self.search, prefab="cutgrass"))
        self.o["world"]["seconds_until_next_phase"] = 41
        self.assertIsNone(self.step())

    def test_home_before_search_or_wandering_in_darkness(self):
        for phase, left in (("dusk", 44), ("dusk", 5), ("night", 50)):
            with self.subTest(phase=phase, left=left):
                self.o["world"].update(phase=phase, seconds_until_next_phase=left)
                self.assertEqual(self.step(), self.home)
                self.assertEqual(self.dispatched(), self.home)
        self.o["equipment"] = []
        self.assertEqual(self.step(), self.home)
        self.assertEqual(self.step("home"), dict(type="move_to", x=0, z=0, arrival_radius=3))
        self.assertIsNone(self.step("home", "move"))

    def test_failed_night_equip_does_not_block_return(self):
        self.o["world"].update(phase="night", seconds_until_next_phase=50)
        self.o["equipment"][0]["equipped"] = False
        equip = dict(type="equip", prefab="torch")
        self.assertEqual(self.step(), equip)
        self.row["current_task_board"]["tasks"] = [
            dict(id="old", target=equip, status="failed", reason="native_action_failed")
        ]
        self.assertEqual(self.dispatched(), self.home)
        self.o["recipes"].clear()
        self.assertEqual(self.step("craft"), self.home)

    def test_return_needs_known_reachable_home_and_low_reserve(self):
        self.o["world"].update(phase="night", seconds_until_next_phase=50)
        pos = self.o["buddy"]["position"]
        for x in (8, 60.1):
            pos["x"] = x
            self.assertIsNone(self.step())
        pos["x"] = 60
        self.assertEqual(self.step(), self.home)
        self.o["equipment"][0]["fuel_percent"] = .25
        self.assertIsNone(self.step())
        self.o["equipment"][0]["fuel_percent"] = .1
        self.o["world"]["seconds_until_next_phase"] = 2
        self.assertIsNone(self.step())
        self.o["world"]["seconds_until_next_phase"] = 50
        self.o["places"].pop("home")
        self.assertIsNone(self.step())

    def test_craft_before_return(self):
        self.o["buddy"]["inventory"]["twigs"] = 2
        self.o["recipes"]["torch"]["ready"] = True
        self.assertEqual(self.step(), dict(type="inventory", prefab="torch", count=2, recipe_id="torch"))

    def test_pickup_and_lit_pit_precede_return(self):
        self.o["nearby"] = [dict(guid=88, product="twigs", kind="pick", can_take=True,
                                 distance=2, x=44, z=0)]
        self.assertEqual(self.step(), dict(self.search, allow_search=False))
        self.o["nearby"] = [dict(guid=89, product="torch", prefab="torch", kind="pickup",
                                 can_take=True, distance=2, x=44, z=0)]
        self.assertEqual(self.step(), dict(type="inventory", prefab="torch", count=2, allow_search=False))
        self.o["nearby"] = []
        self.o["refueling"] = dict(targets=[dict(lit=True, prefab="campfire", distance=2)])
        self.assertIsNone(self.step())
        self.o["places"]["buildings"] = [dict(id="pit", status="observed", arrived=True)]
        self.o["refueling"] = dict(targets=[dict(building_id="pit", lit=True, prefab="firepit")])
        self.assertIsNone(self.step())
