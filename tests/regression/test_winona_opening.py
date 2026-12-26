"""Four-player Winona opening, from local dispatch to native actions."""
import unittest
from pathlib import Path

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class WinonaOpening(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        for slot, row in self.rows.items():
            o = row["observation"]
            o.update(host_manager=slot == "buddy2", owner=dict(guid=22))
            o["buddy"].update(guid=20 + int(slot[-1]), inventory=dict(meatballs=2))
            o["foods"] = [dict(prefab="meatballs", hunger_delta=62, health_delta=3, sanity_delta=5)]
            o["capabilities"].append("equip")
        self.phase(1, "day", 240)
        self.row = self.rows["buddy3"]
        self.o = o = self.row["observation"]
        o["buddy"].update(position=dict(x=75, z=0), in_light=True)
        self.bag = o["buddy"]["inventory"]
        self.bag.update(torch=1, axe=1)
        o["equipment"] = [
            dict(prefab="torch", guid=50, usable=True, equipped=True, fuel_percent=1),
            dict(prefab="axe", guid=51, usable=True, tools=["CHOP"]),
        ]
        o["capabilities"] += ["ignite_tree", "work"]
        self.tree = dict(x=81, z=0, distance=6, status="ignitable", prefab="evergreen", guid=150)
        o["camp_work"] = dict(available=True, charcoal_scan_radius=8, trees=[self.tree])
        config = load_config(Path(__file__).resolve().parents[2] / "team_config.example.json")
        self.cfg = for_roster(config, self.rows)
        self.limits = {s: restricted_actions_for(s, self.cfg) for s in self.rows}
        self.camp = CampDispatch()

    def phase(self, day, phase, seconds):
        for row in self.rows.values():
            row["observation"]["world"].update(day=day, phase=phase, seconds_until_next_phase=seconds)

    def plan(self, now):
        sync_household(self.rows, now)
        self.camp.plan(self.rows, now, self.limits, cfg=self.cfg)
        if "buddy3" not in self.camp.orders:
            return {}
        self.board = self.camp.board("buddy3", self.row)
        return self.board["tasks"][0]["target"]

    def native(self):
        runner = CompanionTasks()
        runner.adopt(validate_plan(self.board, self.row), self.o)
        return runner.next_action(self.o)[1:]

    def test_first_dusk_scout_then_light_tree_and_return_at_dawn(self):
        self.phase(1,"dusk",85)
        self.o["buddy"]["position"]["x"]=0
        self.o["camp_work"]["trees"]=[]
        self.o["perception"].update(cell_size=4,tile_ids={"FOREST":307},
            cells=[dict(gx=i,gz=0,land=True,tile=307 if i>8 else 301) for i in range(14)],
            points=[dict(id=str(i)+":0",x=4*i,z=0) for i in range(1,6)])
        self.assertEqual(self.plan(100)["direction"],"east")
        self.assertEqual(self.native()[0],"search")
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],100)
        self.o["buddy"]["position"]["x"]=40
        self.tree.update(x=46)
        self.o["camp_work"]["trees"]=[self.tree]
        self.assertEqual(self.plan(115)["type"],"ignite_tree")
        self.assertEqual(self.native()[0],"ignite_tree")
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],115)
        self.tree["status"]="burning"
        self.plan(116)
        self.phase(2,"day",245)
        self.o["camp_work"]["trees"]=[]
        self.o["buddy"]["position"]["x"]=0
        self.assertEqual(self.plan(210)["x"],40)

    def test_garden_dig_and_shared_batch(self):
        self.o["capabilities"].append("deploy")
        self.o["camp_work"]["trees"]=[]
        self.o["buddy"].update(temperature=28,free_slots=7)
        self.o["equipment"].append(dict(prefab="shovel",guid=98,tools=["DIG"],usable=True,equipped=True))
        self.bag["shovel"]=1
        self.o["places"]["buildings"]=[dict(id="building:88",prefab="researchlab",status="observed",x=0,z=0)]
        self.o["places"]["home"]["prefab"]="researchlab"
        for p in ("sapling","grass","berrybush"):
            self.o["work_targets"]=[dict(prefab=p,products=["dug_"+p],wild_ready=True,
                x=76,z=0,distance=1,work="DIG",guid=51)]
            self.assertEqual(self.plan(100)["dig_guid"],51)
            self.assertEqual(self.native(),("work",dict(target_guid=51,work="DIG",nursery=True)))
        self.o["buddy"]["position"].update(x=0,z=0)
        self.o["farm"]=dict(team_storage=True,near_home=True,
            nursery=dict(full=True,site=dict(prefab="dug_grass",remaining=4,x=8,z=2)))
        self.bag["dug_grass"]=3
        self.assertNotEqual(self.plan(101).get("type"),"deploy")
        self.bag["dug_grass"]=4
        self.assertEqual(self.plan(102)["count"],4)
        self.assertEqual(self.native()[0],"deploy")

    def night_fire(self):
        self.phase(1, "night", 45)
        self.assertEqual(self.plan(100), dict(type="ignite_tree", tree_guid=150))
        self.camp.accepted("buddy3", self.row, self.board["tasks"][0], 100)
        self.tree["status"] = "burning"
        self.plan(101)
        self.phase(2, "day", 245)
        self.o["camp_work"]["trees"] = []
        self.o["buddy"]["position"]["x"] = 125

    def burnt(self):
        self.tree["status"] = "burnt"
        self.o["camp_work"]["trees"] = [self.tree]
        self.o["work_targets"] = [dict(self.tree, work="CHOP", products=["charcoal"], remaining=1)]

    def test_day_collect_before_starting_another_fire(self):
        self.assertEqual(self.plan(100), dict(type="ignite_tree", tree_guid=150))
        self.assertEqual(self.native(), ("ignite_tree", dict(tree_guid=150)))
        self.o["nearby"] = [dict(guid=230, prefab="charcoal", kind="pickup", product="charcoal",
                                 distance=1, x=76, z=0, can_take=True)]
        self.assertEqual(self.plan(105)["pickup_guid"], 230)
        self.assertEqual(self.native(), ("collect", dict(target_guid=230)))

    def test_night_fire_dawn_return_chop_and_collect(self):
        self.night_fire()
        self.o["camp_work"]["trees"] = [dict(self.tree, status="ignitable", guid=260, x=131)]
        self.assertEqual(self.plan(220), dict(type="move_to", x=75, z=0, arrival_radius=3))
        self.o["buddy"]["position"]["x"] = 75
        self.burnt()
        self.assertEqual(self.plan(225)["source_prefabs"], ["evergreen"])
        self.assertEqual(self.native(), ("equip", dict(item_guid=51)))
        self.o["equipment"][0]["equipped"] = False
        self.o["equipment"][1]["equipped"] = True
        self.assertEqual(self.native(), ("work", dict(target_guid=150, work="CHOP")))
        self.o["camp_work"]["trees"] = []
        self.o["work_targets"] = []
        self.o["nearby"] = [dict(guid=231, prefab="charcoal", kind="pickup", product="charcoal",
                                 distance=6, x=81, z=0, can_take=True)]
        self.assertEqual(self.plan(230)["count"], 1)
        self.assertEqual(self.native(), ("collect", dict(target_guid=231)))
        self.assertFalse(self.row["household"]["stock"].get("charcoal"))
        self.bag["charcoal"] = 1
        self.o["nearby"] = []
        self.plan(235)
        self.assertEqual(self.row["household"]["stock"]["charcoal"], 1)

    def test_dawn_makes_missing_axe_before_return(self):
        self.o["equipment"].pop()
        self.bag.pop("axe")
        self.bag.update(twigs=8, flint=4)
        self.o["recipes"]["axe"] = recipe("axe", dict(twigs=1, flint=1), ready=True)
        self.night_fire()
        self.assertEqual(self.plan(220)["recipe_id"], "axe")
        self.assertEqual(self.native(), ("craft", dict(recipe_id="axe")))

    def check_vein_before_fire(self, gold, product):
        self.rows["buddy2"]["observation"]["buddy"]["inventory"].update(log=8, goldnugget=gold)
        self.o["work_targets"] = [dict(guid=115, prefab="rock2", work="MINE",
                                       products=["rocks", "goldnugget"], distance=3, x=78, z=0)]
        self.bag.update(cutgrass=10, twigs=12, flint=4)
        self.o["recipes"]["pickaxe"] = recipe("pickaxe", dict(flint=2, twigs=2), ready=True)
        self.assertEqual(self.plan(100)["recipe_id"], "pickaxe")
        self.assertEqual(self.native(), ("craft", dict(recipe_id="pickaxe")))
        self.bag.update(pickaxe=1, twigs=10, flint=2)
        self.o["equipment"][0]["equipped"] = False
        self.o["equipment"].append(dict(prefab="pickaxe", guid=52, usable=True, equipped=True, tools=["MINE"]))
        self.assertEqual(self.plan(105)["prefab"], product)
        self.assertEqual(self.native(), ("work", dict(target_guid=115, work="MINE")))

    def test_first_lab_rocks_before_daytime_fire(self):
        self.check_vein_before_fire(1, "rocks")

    def test_first_gold_before_daytime_fire(self):
        self.check_vein_before_fire(0, "goldnugget")

    def test_loose_gold_before_daytime_fire_or_log_search(self):
        self.o["nearby"] = [dict(guid=232, prefab="goldnugget", kind="pickup", product="goldnugget",
                                 distance=1, x=76, z=0, can_take=True)]
        self.assertEqual(self.plan(100)["prefab"], "goldnugget")
        self.assertEqual(self.native(), ("collect", dict(target_guid=232)))
