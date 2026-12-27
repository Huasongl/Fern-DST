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

    def test_first_pot_and_firepit_share_rocks_once(self):
        from team_capabilities.camp.buddy_production_shift import kitchen_gap
        self.phase(4, "dusk", 70)
        self.bag.update(charcoal=2, cutstone=1, rocks=8, goldnugget=2)
        sync_household(self.rows, 12)
        hh = self.row["household"]
        hh.update(buildings=["campfire"], mapped_buildings=[])
        self.o["structures"] = []
        self.o["places"]["buildings"] = []
        gap = kitchen_gap(self.row)
        self.assertEqual(gap["首锅缺炭"], 4)
        self.assertEqual(gap["首锅待制石砖"], 2)
        self.assertEqual(gap["锅和石火坑合计还缺原石"], 10)
        hh["buildings"].append("firepit")
        self.assertEqual(kitchen_gap(self.row)["锅和石火坑合计还缺原石"], 0)
        self.o["recipes"]["cookpot"] = dict(buffered=True)
        self.assertFalse(kitchen_gap(self.row))
        self.o["recipes"].pop("cookpot")
        hh["complete"] = False
        self.assertFalse(kitchen_gap(self.row))

    def test_day_four_mine_while_winona_lights_first_pot(self):
        self.phase(4,"day",235)
        r=self.rows["buddy1"]
        o=r["observation"]
        o["buddy"].update(hunger=133,hunger_max=150,inventory=dict(rocks=3,pickaxe=1,torch=1,twigs=26))
        o["equipment"]=[dict(guid=820,prefab="pickaxe",usable=True,tools=["MINE"])]
        o["capabilities"]+=["move","search","work","collect","equip"]
        self.bag.update(rocks=2)
        self.o["buddy"].update(hunger=58,hunger_max=150)
        self.rows["buddy2"]["observation"]["buddy"]["inventory"].update(rocks=6)
        for view in self.rows.values():
            view["observation"]["places"]["buildings"]=[]
            view["observation"]["structures"]=[]
        self.assertEqual(self.plan(10).get("type"),"ignite_tree")
        self.assertIn("buddy1",self.camp.orders)
        target=self.camp.board("buddy1",r)["tasks"][0]["target"]
        self.assertEqual(target["prefab"],"rocks")
        self.assertIn("rock2",target["source_prefabs"])
        self.assertTrue(target["allow_search"])
        self.assertGreater(self.camp.board("buddy1",r)["tasks"][0]["search_budget_distance"],240)
        o["buddy"]["inventory"].update(rocks=13)
        self.plan(20)
        self.assertNotEqual(self.camp.orders.get("buddy1",(None,{}))[1].get("prefab"),"rocks")

    def test_fourth_dawn_pass_spare_twigs_before_remote_search(self):
        self.phase(4,"day",235)
        self.o["camp_work"]["trees"]=[]
        self.o["equipment"].pop()
        self.o["buddy"].update(hunger=57,hunger_max=150,position=dict(x=3.2,z=.12))
        self.bag.clear()
        self.bag.update(flint=4,log=11,rocks=2,torch=1)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.o["perception"]["points"]=[dict(x=10,z=0)]
        src=self.rows["buddy1"]
        b=src["observation"]["buddy"]
        b.update(position=dict(x=1.39,z=2.31),hunger=132,hunger_max=150,
                 inventory=dict(rocks=3,torch=1,twigs=26,pickaxe=1))
        for r in self.rows.values():
            r["observation"]["structures"]=[]
            r["observation"]["places"]["buildings"]=[]
        self.plan(10)
        gift=dict(type="give_buddy",prefab="twigs",target_buddy_id="buddy3",count=3)
        self.assertEqual(self.camp.orders.get("buddy1",(None,None))[1],gift,self.camp.orders)
        self.assertEqual(self.camp.board("buddy1",src)["tasks"][0]["target"],gift)
        self.assertNotIn("buddy3",self.camp.orders)
        b["position"]["x"]=-5
        self.plan(15)
        self.assertNotEqual(self.camp.orders.get("buddy1",(None,None))[1],gift)
        self.bag["twigs"]=3
        self.o["recipes"]["axe"]["ready"]=True
        self.assertEqual(self.plan(20).get("recipe_id"),"axe",self.camp.orders)

    def test_replacement_torch_and_axe_share_one_twig_search(self):
        self.phase(4,"day",210)
        self.bag.clear()
        self.bag.update(torch=1,flint=4,cutgrass=2,log=11)
        self.o["buddy"].update(hunger=57,hunger_max=150,position=dict(x=4,z=0))
        self.o["equipment"].pop()
        self.o["equipment"][0]["fuel_percent"]=.1
        self.o["foods"]=[]
        self.o["camp_work"]["trees"]=[]
        self.o["perception"]["points"]=[dict(x=8,z=0)]
        self.o["capabilities"]+=["search","move","craft","collect"]
        self.o["recipes"]["torch"]=recipe("torch",dict(cutgrass=2,twigs=2))
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        target=self.plan(10)
        self.assertEqual((target.get("prefab"),target.get("count")),("twigs",3),target)
        self.bag["twigs"]=2
        self.o["recipes"]["torch"]["ready"]=True
        self.assertEqual(self.plan(20).get("recipe_id"),"torch")

    def test_dawn_weak_torch_prepares_for_survey(self):
        self.phase(3,"day",235)
        self.bag.clear()
        self.bag.update(torch=1,axe=1,twigs=4,log=5)
        self.o["foods"]=[]
        self.o["equipment"][0]["fuel_percent"]=.15
        self.o["buddy"].update(hunger=66,hunger_max=150,position=dict(x=0,z=0))
        self.o["camp_work"]["trees"]=[]
        self.o["perception"]["points"]=[dict(x=4,z=0)]
        self.o["capabilities"]+=["search","move","craft","collect"]
        self.o["recipes"]["torch"]=recipe("torch",dict(cutgrass=2,twigs=2))
        self.assertEqual(self.plan(100).get("prefab"),"cutgrass")
        self.bag.update(cutgrass=2)
        self.o["recipes"]["torch"]["ready"]=True
        self.assertEqual(self.plan(110).get("recipe_id"),"torch")

    def test_dawn_short_scout_then_close_woods_before_food_expedition(self):
        self.phase(3, "day", 235)
        self.bag.clear()
        self.bag.update(torch=1, axe=1, log=5)
        self.o["foods"] = []
        self.o["equipment"][0]["fuel_percent"] = .65
        self.o["buddy"].update(hunger=65, hunger_max=150, position=dict(x=0,z=0))
        self.o["camp_work"]["trees"] = []
        self.o["perception"]["points"] = [dict(x=4,z=0)]
        self.o["capabilities"] += ["search","move"]
        self.assertEqual(self.plan(100).get("type"), "explore")
        self.camp.accepted("buddy3", self.row, self.board["tasks"][0], 100)
        self.assertNotEqual(self.plan(103).get("type"), "explore")
        self.o["buddy"]["position"]["x"] = 36
        self.tree.update(x=38, distance=2)
        self.o["camp_work"]["trees"] = [self.tree]
        self.assertEqual(self.plan(110).get("tree_guid"),150)
        self.assertEqual(self.native()[0], "ignite_tree")
        self.tree.update(x=50,distance=14)
        self.assertEqual(self.plan(112).get("tree_guid"),150)
        self.tree["unsafe_reason"] = "near_player"
        self.assertNotEqual(self.plan(114).get("type"), "ignite_tree")

    def test_blocked_planting_allows_charcoal_without_cancelling_chain(self):
        self.phase(3,"dusk",118)
        self.bag.update(twigs=3,flint=4,cutgrass=2,log=13)
        self.bag.pop("axe")
        self.o["equipment"].pop()
        self.o["recipes"]["axe"] = dict(recipe("axe",dict(twigs=1,flint=1)),ready=True)
        self.o["camp_work"]["trees"]=[]
        self.o["perception"]["points"]=[dict(x=84,z=0)]
        twig=dict(id="twig",status="blocked",target=dict(type="inventory",prefab="twigs",count=10))
        plant=dict(id="trees",status="blocked",depends_on=["twig"],target=dict(type="deploy",prefab="pinecone",count=3,x=0,z=0,radius=4))
        self.row["current_task_board"]=dict(tasks=[twig,plant,
            dict(id="lab",status="blocked",target=dict(type="visit_building",building_id="building:112511")),
            dict(id="shovel",status="blocked",target=dict(type="inventory",prefab="shovel",count=1)),
            dict(id="plot",status="blocked",target=dict(type="move_to",x=4,z=0)),
            dict(id="acorns",status="blocked",target=dict(type="deploy",prefab="acorn",count=2,x=4,z=0,radius=5))])
        self.assertEqual(self.plan(100).get("recipe_id"),"axe")
        self.assertEqual(self.board["cancel_task_ids"],[])
        twig["status"]="ready"
        self.assertIsNone(self.camp.board("buddy3",self.row))
        self.assertNotEqual(self.plan(110).get("recipe_id"),"axe")
        twig["status"]="blocked"
        self.row["interaction"]["instruction"]="等一下"
        self.assertFalse(self.plan(120))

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

    def test_confirmed_day_fire_gets_one_short_return_and_clears_on_rewind(self):
        self.phase(3,"day",186)
        self.assertEqual(self.plan(100)["tree_guid"],150)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],100)
        self.tree.update(status="burning")
        self.plan(104)
        self.o["camp_work"]["trees"]=[]
        self.o["buddy"].update(position=dict(x=47,z=0),hunger=80)
        self.phase(3,"day",160)
        self.assertNotEqual(self.plan(126).get("x"),75)
        self.phase(3,"day",140)
        self.assertEqual(self.plan(146).get("x"),75)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],146)
        self.assertNotEqual(self.plan(150).get("x"),75)
        self.phase(3,"day",240)
        self.plan(160)
        self.assertNotIn(150,self.camp.projects.shift.overnight)

    def test_one_short_dusk_return_after_ignition_keeps_dawn_retry(self):
        self.phase(3,"dusk",120)
        self.assertEqual(self.plan(100)["tree_guid"],150)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],100)
        self.tree["status"]="burning"
        self.plan(104)
        self.o["camp_work"]["trees"]=[]
        self.o["buddy"]["position"]["x"]=56
        self.o["buddy"]["hunger"]=63
        self.phase(3,"dusk",70)
        self.assertNotEqual(self.plan(120).get("x"),75)
        self.assertEqual(self.plan(145).get("x"),75)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],145)
        self.assertNotEqual(self.plan(150).get("x"),75)
        self.phase(4,"day",200)
        self.o["buddy"]["hunger"]=110
        self.assertEqual(self.plan(230).get("x"),75)

    def test_rejected_ignition_switches_tree_without_skipping_fire_checks(self):
        self.phase(2, "dusk", 110)
        self.assertEqual(self.plan(100)["tree_guid"], 150)
        task = self.board["tasks"][0]
        self.camp.accepted("buddy3", self.row, task, 100)
        self.row["current_task_board"] = {"tasks": [dict(task, status="blocked",
            blocked_reason="action_failed:tree_not_isolated")]}
        other = dict(self.tree, guid=260, x=69)
        self.o["camp_work"]["trees"].append(other)
        self.o["world"]["israining"] = True
        self.assertNotEqual(self.plan(103).get("type"), "ignite_tree")
        self.o["world"]["israining"] = False
        self.assertEqual(self.plan(104).get("tree_guid"), 260)
        self.assertEqual(self.native()[0], "ignite_tree")

    def test_missing_axe_supplies_then_second_survey_without_daylight_loop(self):
        self.phase(1, "dusk", 105)
        self.o["camp_work"]["trees"] = []
        self.o["equipment"].pop()
        self.bag.pop("axe")
        self.bag.update(flint=6, cutgrass=2)
        self.o["recipes"]["axe"] = recipe("axe", dict(twigs=1, flint=1))
        self.o["perception"]["points"] = [dict(x=84,z=0)]
        supply = self.plan(100)
        self.assertEqual(supply.get("prefab"), "twigs", supply)
        self.bag["twigs"] = supply["count"]
        self.o["recipes"]["axe"]["ready"] = True
        self.assertEqual(self.plan(105)["recipe_id"], "axe")
        self.bag["axe"] = 1
        self.o["equipment"].append(dict(prefab="axe", guid=51, usable=True, tools=["CHOP"]))
        for t in (110, 125):
            self.assertEqual(self.plan(t)["stop_on_products"], ["log"])
            self.camp.accepted("buddy3", self.row, self.board["tasks"][0], t)
        self.assertNotEqual(self.plan(140).get("type"), "explore")
        self.o["camp_work"]["trees"] = [self.tree]
        self.assertEqual(self.plan(141)["type"], "ignite_tree")

    def test_dusk_short_probe_continues_outside_firebreak(self):
        self.phase(2,"dusk",43)
        self.o["buddy"]["position"]=dict(x=-20,z=4)
        self.o["camp_work"]["trees"]=[]
        self.o["perception"].update(cell_size=4,
            cells=[dict(gx=i,gz=1,land=True,tile=301) for i in range(-12,1)],
            points=[dict(id=str(i)+":1",x=i*4,z=4) for i in range(-10,-5)])
        self.plan(90)
        self.camp.projects.shift.surveys[(2,"dusk")]=1
        self.row["current_task_board"]["tasks"]=[dict(id="0_camp_trees",status="blocked",
            target=dict(type="explore",cells=10))]
        probe=self.plan(100)
        self.assertEqual(probe.get("direction"),"west",probe)
        self.assertEqual(self.native()[0],"search")
        self.camp.accepted("buddy3", self.row,self.board["tasks"][0],100)
        self.assertNotEqual(self.plan(101).get("type"),"explore")
        self.o["buddy"]["position"]=dict(x=-36,z=4)
        self.tree.update(x=-42,z=4)
        self.o["camp_work"]["trees"]=[self.tree]
        self.phase(2,"dusk",38)
        self.assertEqual(self.plan(105)["type"],"ignite_tree")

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

    def test_recover_charcoal_before_sixty_percent_when_trip_fits(self):
        self.night_fire()
        self.o["buddy"].update(hunger=57,hunger_max=150)
        self.assertEqual(self.plan(220),dict(type="move_to",x=75,z=0,arrival_radius=3))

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
