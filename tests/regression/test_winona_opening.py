"""Four-player Winona opening, from local dispatch to native actions."""
import unittest
from pathlib import Path

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.camp.buddy_production_shift import can_tend_charcoal, early_squad_charcoal, isolated_tree
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from team_capabilities.survival.buddy_light20 import light_step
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
        self.assertEqual(target["count"],3+8)  # 10 missing, but only 8 more this trip.
        self.assertIn("rock2",target["source_prefabs"])
        self.assertTrue(target["allow_search"])
        self.assertGreater(self.camp.board("buddy1",r)["tasks"][0]["search_budget_distance"],240)
        peer=self.rows["buddy2"]["observation"]["buddy"]["inventory"]
        peer["rocks"]=9
        self.plan(15)
        self.assertEqual(self.camp.orders["buddy1"][1]["count"],3+7)
        peer["rocks"]=8
        o["buddy"]["inventory"].update(rocks=11)
        self.plan(20)
        self.assertNotEqual(self.camp.orders.get("buddy1",(None,{}))[1].get("prefab"),"rocks")

    def test_first_pot_stone_ignores_stranded_carrier_and_unrelated_gold_job(self):
        from team_capabilities.camp.buddy_camp_projects import kitchen_stone
        from team_capabilities.camp.buddy_production_shift import kitchen_gap
        self.phase(5, "day", 220)
        row = self.rows["buddy1"]
        o = row["observation"]
        o["buddy"].update(health=150, hunger=150, inventory=dict(cutstone=1, pickaxe=1, torch=1))
        o["equipment"] = [dict(guid=820, prefab="pickaxe", usable=True, tools=["MINE"])]
        o["capabilities"] += ["move", "search", "work"]
        o["places"]["buildings"] = [dict(prefab="firepit", status="observed", x=0, z=0)]
        peer = self.rows["buddy2"]
        carrier = peer["observation"]["buddy"]
        carrier.update(hunger=59, position=dict(x=300, z=0), inventory=dict(rocks=6))
        peer["current_task_board"]["tasks"] = [
            dict(id="gold", status="in_progress", target=dict(type="inventory", prefab="goldnugget", count=1))]
        self.plan(10)
        hh = row["household"]
        job = hh["members"]["buddy2"]["jobs"][0]
        self.assertEqual(job["prefab"], "goldnugget")
        self.assertIn("buddy1", self.camp.orders)
        target = self.camp.board("buddy1", row)["tasks"][0]["target"]
        self.assertEqual((target["prefab"], target["count"]), ("rocks", 6))
        self.assertEqual(kitchen_gap(row)["锅和石火坑合计还缺原石"], 0)
        self.assertEqual(hh["stock"]["rocks"], 6)

        def mine():
            return kitchen_stone(row, set(), self.camp.projects.shift, rows=self.rows)

        for product in ("rocks", "cookpot"):
            job["prefab"] = product
            self.assertIsNone(mine())
        job["prefab"] = "goldnugget"
        carrier["hunger"] = 60
        self.assertIsNone(mine())
        carrier.update(hunger=59, position=dict(x=35, z=0))
        self.assertIsNone(mine())
        # With both projects open, only a shortfall for the pot takes precedence over gold.
        pit = o["places"]["buildings"].pop()
        sync_household(self.rows, 11)
        self.assertIn("firepit", kitchen_gap(row, rows=self.rows)["待建"])
        self.assertIsNone(mine())
        carrier["position"]["x"] = 36
        self.assertEqual(mine()["prefab"], "rocks")
        o["places"]["buildings"].append(pit)
        carrier["inventory"] = dict(cutstone=2)
        sync_household(self.rows, 12)
        self.assertEqual(mine()["count"], 6)
        carrier.update(dead=True, position=dict(x=0, z=0))
        self.assertEqual(mine()["count"], 6)
        sync_household(self.rows, 13)
        self.assertEqual(mine()["count"], 6)

    def test_fourth_dawn_kitchen_stone_before_blind_hunt(self):
        from team_capabilities.combat.buddy_hunts import field_food, route
        from team_capabilities.execution.buddy_forage import Forager
        self.phase(4,"day",235)
        row=self.rows["buddy1"]
        o=row["observation"]
        o["buddy"].update(hunger=133,inventory=dict(rocks=3,pickaxe=1,torch=1,twigs=26))
        o.update(sister_ready=True,sister_summoned=True)
        o["equipment"]=[dict(guid=820,prefab="pickaxe",usable=True,tools=["MINE"])]
        o["capabilities"]+=["work","combat"]
        o["perception"]["points"]=[dict(x=10,z=0)]
        guard=self.rows["buddy4"]["observation"]["buddy"]
        guard.update(hunger=87,hunger_max=150,inventory=dict(torch=1))
        self.plan(10)
        row["household"]["hunt_marks"]=[]
        self.assertEqual(route(row,"buddy1",set())["type"],"explore")
        # A fallback tick before the camp order must leave Wendy available.
        actor=Forager("buddy1")
        self.assertIsNone(actor.patch(row,100))
        self.assertEqual(self.camp.board("buddy1",row)["tasks"][0]["target"]["prefab"],"rocks")
        o["enemies"]=[dict(prefab="tallbird",guid=234,health=500,distance=5,x=7,z=0)]
        self.assertEqual(actor.patch(row,101)["tasks"][0]["target"]["type"],"attack")
        o["enemies"]=[]
        o["nearby"]=[dict(guid=400,product="froglegs",prefab="froglegs",can_take=True,
                          distance=1,kind="pickup",x=3,z=0)]
        pickup=field_food(row,"buddy1",set())
        patch=actor.patch(dict(row,_urgent_offers={"肉食支援":pickup}),102)
        self.assertEqual(patch["tasks"][0]["target"]["pickup_guid"],400)
        o["nearby"]=[]
        o["equipment"][0]["usable"]=False
        self.assertEqual(actor.patch(row,103)["tasks"][0]["title"],"外出找猎场")
        o["equipment"][0]["usable"]=True
        guard["hunger"]=40
        self.plan(15)
        row["household"]["hunt_marks"]=[]
        self.assertEqual(actor.patch(row,104)["tasks"][0]["title"],"外出找猎场")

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

    def test_dawn_pass_only_missing_twigs_even_after_torch_expires(self):
        self.phase(4,"day",235)
        self.o["buddy"].update(hunger=57.5,position=dict(x=0,z=0))
        self.o["equipment"]=[]
        self.o["camp_work"]["trees"]=[]
        self.bag.clear()
        self.bag.update(flint=4,log=11,rocks=2)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        donor=self.rows["buddy1"]["observation"]["buddy"]
        donor.update(position=dict(x=2.84,z=0),inventory=dict(twigs=26))
        for have in (0,1,2):
            self.bag["twigs"]=have
            self.plan(10+5*have)
            self.assertEqual(self.camp.orders["buddy1"][1],dict(
                type="give_buddy",prefab="twigs",count=3-have,target_buddy_id="buddy3"))
        self.bag["torch"]=1
        self.o["equipment"]=[dict(prefab="torch",guid=50,usable=True,fuel_percent=.34)]
        self.plan(25)
        self.assertEqual(self.camp.orders["buddy1"][1]["count"],1)
        self.o["equipment"][0]["fuel_percent"]=.35
        self.plan(30)
        self.assertNotIn("buddy3",self.camp.receivers)

    def test_day_four_replaces_spent_torch_after_distant_survey(self):
        self.phase(4,"day",90)
        self.o["buddy"].update(hunger=57.5,position=dict(x=75,z=0))
        self.o["camp_work"]["trees"]=[]
        self.o["capabilities"]+=["search","move"]
        self.o["recipes"]["torch"]=recipe("torch",dict(cutgrass=2,twigs=2))
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.bag.clear()
        self.bag.update(flint=4,log=11)
        self.o["equipment"]=[]
        self.assertEqual(self.plan(10),dict(type="inventory",prefab="twigs",count=3,allow_search=True))
        self.camp.projects.shift.surveys[(4,"day")]=1
        self.bag["torch"]=1
        self.o["equipment"]=[dict(prefab="torch",guid=50,usable=True,fuel_percent=.34)]
        self.assertEqual(self.plan(15),dict(type="inventory",prefab="twigs",count=3,allow_search=True))
        self.bag.update(twigs=3,cutgrass=2)
        self.o["recipes"]["torch"]["ready"]=True
        self.assertEqual(self.plan(20).get("recipe_id"),"torch")
        self.bag.update(twigs=1,cutgrass=0)
        self.o["equipment"][0]["fuel_percent"]=1
        self.o["recipes"]["axe"]["ready"]=True
        self.assertEqual(self.plan(25).get("recipe_id"),"axe")

    def test_spent_torch_and_axe_twig_search_at_daylight_hunger_floor(self):
        self.phase(4,"day",90)
        self.bag.clear()
        self.bag.update(cutgrass=2,flint=4,log=11)
        self.o["equipment"]=[]
        self.o["camp_work"]["trees"]=[]
        self.o["capabilities"]+=["search","move"]
        self.o["recipes"]["torch"]=recipe("torch",dict(cutgrass=2,twigs=2))
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.o["buddy"].update(hunger=51,hunger_max=150)
        twigs=dict(type="inventory",prefab="twigs",count=3,allow_search=True)
        self.assertEqual(self.plan(10),twigs)
        self.o["buddy"]["hunger"]=33
        self.assertEqual(self.plan(11),twigs)
        self.assertEqual(light_step(self.row,"buddy3",set()),dict(twigs,count=2))
        self.o["buddy"]["hunger"]=32.9
        self.assertIsNone(light_step(self.row,"buddy3",set(),min_search_hunger=.22))
        self.assertNotEqual(self.plan(12).get("prefab"),"twigs")
        self.bag["twigs"]=3
        self.o["recipes"]["torch"]["ready"]=True
        self.assertNotEqual(self.plan(13).get("recipe_id"),"torch")
        self.o["buddy"]["hunger"]=33
        self.assertEqual(self.plan(14).get("recipe_id"),"torch")

    def test_squad_burner_prefers_close_cluster_until_one_charcoal_short(self):
        self.phase(5, "day", 180)
        self.row.update(_local_charcoal=True, _independent_cook=True)
        lone = dict(self.tree, guid=151, x=73, distance=2)
        far = dict(self.tree, guid=152, x=85.5, distance=10.5)
        self.o["camp_work"]["trees"] = [lone, far, self.tree]
        self.bag["charcoal"] = 4
        sync_household(self.rows)
        self.assertEqual(isolated_tree(self.row)["tree_guid"], 150)
        self.assertEqual(isolated_tree(self.row, exclude={150})["tree_guid"], 152)
        self.bag["charcoal"] = 5
        sync_household(self.rows)
        self.assertEqual(isolated_tree(self.row)["tree_guid"], 151)

    def test_day_four_last_tree_probes_far_from_camp(self):
        self.phase(4, "day", 210)
        self.bag.clear()
        self.bag.update(charcoal=4, axe=1, torch=1)
        self.o["buddy"].update(hunger=42, hunger_max=150, position=dict(x=90, z=0))
        self.o["camp_work"]["trees"] = []
        self.o["capabilities"] += ["move", "search"]
        self.o["perception"]["points"] = [dict(x=124, z=0)]
        self.assertEqual(self.plan(5).get("type"), "explore")
        self.camp.accepted("buddy3", self.row, self.board["tasks"][0], 5)
        self.assertEqual(self.camp.projects.shift.surveys[(4, "day")], 1)
        self.o["buddy"].update(hunger=45, position=dict(x=120, z=0))
        self.assertEqual(self.plan(10), dict(type="explore", cells=4, stop_on_products=["log"]))
        self.camp.accepted("buddy3", self.row, self.board["tasks"][0], 10)
        self.assertEqual(self.plan(12).get("type"), "explore")
        self.tree.update(x=126)
        self.o["camp_work"]["trees"] = [self.tree]
        self.assertEqual(self.plan(14), dict(type="ignite_tree", tree_guid=150))

    def test_day_five_allows_five_probes_with_two_charcoal_and_half_torch(self):
        self.phase(5, "day", 210)
        self.bag.update(charcoal=2)
        self.o["buddy"].update(hunger=48, hunger_max=150)
        self.o["equipment"][0]["fuel_percent"] = .50
        self.o["camp_work"]["trees"] = []
        self.o["capabilities"] += ["move", "search"]
        self.o["perception"]["points"] = [dict(x=84, z=0)]
        for i in range(5):
            now = 10 + 32 * i
            self.phase(5, "day", 210 - 32 * i)
            self.assertEqual(self.plan(now).get("type"), "explore")
            self.camp.accepted("buddy3", self.row, self.board["tasks"][0], now)
        self.assertEqual(self.camp.projects.shift.surveys[(5, "day")], 5)
        self.phase(5, "day", 50)
        self.assertNotEqual(self.plan(170).get("type"), "explore")

    def test_repeat_probe_fuel_floor_stays_higher_at_dusk(self):
        self.o["camp_work"]["trees"] = []
        self.o["capabilities"] += ["move", "search"]
        self.o["perception"]["points"] = [dict(x=84, z=0)]
        for now, (phase, fuel, allowed) in enumerate((
                ("day", .35, True), ("dusk", .79, False), ("dusk", .80, True)), 1):
            with self.subTest(phase=phase, fuel=fuel):
                self.phase(4, phase, 90)
                self.camp.projects.shift.surveys[(4, phase)] = 1
                self.o["equipment"][0]["fuel_percent"] = fuel
                self.assertEqual(self.plan(now).get("type") == "explore", allowed)

    def test_last_tree_probe_keeps_food_daylight_and_range_limits(self):
        self.o["camp_work"]["trees"] = []
        self.o["capabilities"] += ["move", "search"]
        self.o["perception"]["points"] = [dict(x=80, z=0)]
        for now, (day, left, distance, charcoal, hunger) in enumerate((
                (3, 210, 75, 4, 100), (4, 210, 181, 4, 100), (4, 49, 75, 4, 45),
                (5, 60, 158, 4, 45), (5, 210, 75, 2, 41.9),
                (4, 210, 75, 3, 45), (4, 210, 75, 4, 41), (4, 210, 75, 6, 100)), 10):
            with self.subTest(day=day, left=left, distance=distance, charcoal=charcoal, hunger=hunger):
                self.phase(day, "day", left)
                self.o["buddy"].update(hunger=hunger, position=dict(x=distance, z=0))
                self.bag["charcoal"] = charcoal
                self.assertNotEqual(self.plan(now).get("type"), "explore")
        self.phase(5, "day", 210)
        self.bag["charcoal"] = 4
        self.o["buddy"].update(hunger=45, position=dict(x=180, z=0))
        self.assertEqual(self.plan(20), dict(type="explore", cells=4, stop_on_products=["log"]))

    def test_prepared_day_four_burner_finishes_in_place_without_a_new_search(self):
        self.phase(4,"day",125)
        self.o["buddy"].update(hunger=41.1,hunger_max=150)
        self.o["capabilities"]+=["move","search"]
        self.o["perception"]["points"]=[dict(x=84,z=0)]
        self.o["equipment"][0]["equipped"]=False
        axe=self.o["equipment"].pop()
        self.bag.clear()
        self.bag.update(torch=1,flint=4,log=11)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.assertFalse(self.plan(10).get("allow_search"))
        self.bag["twigs"]=1
        self.o["recipes"]["axe"]["ready"]=True
        self.assertEqual(self.plan(11).get("recipe_id"),"axe")
        self.assertEqual(self.native(),("craft",dict(recipe_id="axe")))
        self.bag.update(axe=1,twigs=0,flint=3)
        self.o["equipment"].append(axe)
        self.o["camp_work"]["trees"]=[]
        self.assertNotEqual(self.plan(12).get("type"),"explore")
        self.o["buddy"]["hunger"]=52.5
        self.assertEqual(self.plan(12.5).get("type"),"explore")
        self.o["buddy"]["hunger"]=41.1
        self.o["camp_work"]["trees"]=[self.tree]
        self.assertEqual(self.plan(13),dict(type="ignite_tree",tree_guid=150))
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],13)
        self.tree.update(status="burning")
        self.plan(15)
        self.o["camp_work"]["trees"]=[]
        self.o["buddy"]["position"]["x"]=47
        self.phase(4,"day",90)
        self.assertEqual(self.plan(73).get("x"),75)
        self.o["buddy"]["position"]["x"]=75
        self.burnt()
        self.assertEqual(self.plan(75).get("source_prefabs"),["evergreen"])
        self.o["work_targets"]=[]
        self.o["nearby"]=[dict(guid=231,prefab="charcoal",kind="pickup",product="charcoal",
                                distance=6,x=81,z=0,can_take=True)]
        self.assertEqual(self.plan(77).get("pickup_guid"),231)

    def test_distant_burner_crafts_axe_in_place_late_day_and_dusk(self):
        self.o["buddy"].update(position=dict(x=100,z=0),hunger=60,hunger_max=150)
        self.o["camp_work"]["trees"]=[]
        self.o["equipment"].pop()
        self.o["equipment"][0]["fuel_percent"]=.5
        self.bag.clear()
        self.bag.update(flint=4,twigs=1,torch=1)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1),ready=True)
        for now,phase,seconds in ((10,"day",35),(11,"dusk",60)):
            with self.subTest(phase=phase):
                self.phase(4,phase,seconds)
                self.assertEqual(self.plan(now).get("recipe_id"),"axe")
                self.assertEqual(self.native(),("craft",dict(recipe_id="axe")))
        self.phase(4,"dusk",29)
        self.assertNotEqual(self.plan(12).get("recipe_id"),"axe")

    def start_day_fire(self, hunger=37):
        self.phase(4,"day",160)
        self.o["buddy"].update(hunger=hunger,hunger_max=150)
        self.bag.pop("meatballs")
        self.assertEqual(self.plan(10),dict(type="ignite_tree",tree_guid=150))
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],10)
        self.tree["status"]="burning"
        self.o["perception"]["hazards"]=[dict(guid=150,prefab="evergreen",kind="fire",x=81,z=0,radius=4)]

    def swap_to_axe(self):
        self.assertEqual(self.plan(10.5),dict(type="equip",prefab="axe"))
        self.assertNotIn("buddy3",self.camp.receivers)  # Receivers skip order submission.
        self.assertEqual(self.native(),("equip",dict(item_guid=51)))
        self.o["equipment"][0]["equipped"]=False
        self.o["equipment"][1]["equipped"]=True

    def test_burning_swaps_even_with_full_bag_then_holds_position(self):
        self.start_day_fire()
        self.o["buddy"]["free_slots"]=0
        self.swap_to_axe()
        self.assertFalse(self.plan(11))
        self.assertIn("buddy3",self.camp.receivers)

    def test_burning_dusk_stows_without_axe_but_night_keeps_torch(self):
        self.o["equipment"][0]["can_unequip"]=True
        self.o["capabilities"].append("unequip")
        self.o["buddy"]["free_slots"]=1
        self.start_day_fire()
        self.phase(4,"dusk",60)
        self.assertEqual(self.plan(11),dict(type="equip",prefab="axe"))
        axe=self.o["equipment"].pop()
        self.bag.pop("axe")
        self.assertEqual(self.plan(12),dict(type="unequip",prefab="torch"))
        self.assertEqual(self.native(),("unequip",dict(item_guid=50)))
        self.o["equipment"].append(axe)
        self.bag["axe"]=1
        self.phase(4,"night",50)
        self.assertFalse(self.plan(13))
        self.assertIn("buddy3",self.camp.receivers)

    def test_burning_respects_live_and_failed_gear_tasks(self):
        self.start_day_fire()
        self.o["equipment"][0]["can_unequip"]=True
        self.o["capabilities"].append("unequip")
        self.o["buddy"]["free_slots"]=1
        tasks=self.row["current_task_board"]["tasks"]
        tasks.append(dict(id="0_snack_pick",status="pending",target=dict(type="inventory",prefab="berries",count=1)))
        self.assertFalse(self.plan(11))
        self.assertIn("buddy3",self.camp.receivers)
        tasks[:]=[dict(id="0_camp_axe",status="failed",target=dict(type="equip",prefab="axe"))]
        stow=dict(type="unequip",prefab="torch")
        self.assertEqual(self.plan(12),stow)
        tasks.append(dict(id="0_camp_torch",status="expired",target=stow))
        self.assertFalse(self.plan(13))
        self.assertIn("buddy3",self.camp.receivers)

    def test_idle_torch_only_stowed_in_surface_daylight_with_room(self):
        self.o["equipment"][0]["can_unequip"]=True
        self.o["capabilities"].append("unequip")
        self.o["buddy"]["free_slots"]=1
        target=dict(type="unequip",prefab="torch")
        self.assertEqual(light_step(self.row,"buddy3",set()),target)
        self.assertIsNone(light_step(self.row,"buddy3",{"unequip"}))
        for key,value in (("phase","night"),("phase","dusk"),("is_cave",True),("cave",True)):
            self.o["world"][key]=value
            self.assertIsNone(light_step(self.row,"buddy3",set()),(key,value))
            self.o["world"][key]="day" if key=="phase" else False
        for slots in (0,-1,None,True,"1"):
            self.o["buddy"]["free_slots"]=slots
            self.assertIsNone(light_step(self.row,"buddy3",set()),slots)
        self.o["buddy"]["free_slots"]=1
        self.o["equipment"][0]["can_unequip"]=False
        self.assertIsNone(light_step(self.row,"buddy3",set()))
        self.o["equipment"][0]["can_unequip"]=True
        for status in ("failed","expired"):
            self.row["current_task_board"]["tasks"]=[dict(status=status,target=target)]
            self.assertIsNone(light_step(self.row,"buddy3",set()))

    def test_day_fire_waits_past_forty_seconds_but_expires_at_sixty(self):
        self.start_day_fire(hunger=65)
        self.swap_to_axe()
        for now in (11,51,69):
            self.assertFalse(self.plan(now))
            self.assertIn("buddy3",self.camp.receivers)
        self.plan(70)
        self.assertNotIn("buddy3",self.camp.receivers)

    def test_dusk_fire_holds_past_forty_seconds_then_chops_before_night(self):
        self.phase(4, "dusk", 74)
        self.assertEqual(self.plan(10), dict(type="ignite_tree", tree_guid=150))
        self.camp.accepted("buddy3", self.row, self.board["tasks"][0], 10)
        self.assertEqual(self.camp.projects.shift.fire_until, 70)
        self.tree["status"] = "burning"
        self.swap_to_axe()
        self.phase(4, "dusk", 28)
        self.assertFalse(self.plan(56))
        self.assertIn("buddy3", self.camp.receivers)
        self.phase(4, "dusk", 25)
        self.burnt()
        self.o["perception"]["hazards"] = [dict(kind="fire", x=83, z=0, radius=4)]
        self.assertEqual(self.plan(59).get("source_prefabs"), ["evergreen"])
        self.assertEqual(self.native(), ("work", dict(target_guid=150, work="CHOP")))

    def test_late_dusk_and_night_local_charcoal_limits(self):
        self.row.update(_local_charcoal=True, _independent_cook=True)
        self.phase(4, "dusk", 29)
        sync_household(self.rows)

        def charcoal():
            return early_squad_charcoal(self.row, self.camp.projects.shift, (), 100)

        self.assertIsNone(charcoal())  # No new fire.
        self.o["camp_work"]["trees"] = []
        self.o["perception"]["points"] = [dict(x=79, z=0)]
        self.assertIsNone(charcoal())  # No survey.
        self.burnt()
        self.o["nearby"] = [dict(guid=230, prefab="charcoal", kind="pickup", product="charcoal",
                                 distance=1, x=76, z=0, can_take=True)]
        self.phase(4, "dusk", 10)
        self.assertEqual(charcoal()["pickup_guid"], 230)
        self.bag.pop("torch")
        self.o["equipment"][0]["usable"] = False
        self.assertIsNone(charcoal())
        self.o["equipment"][0]["usable"] = True
        self.phase(4, "dusk", 9)
        self.assertIsNone(charcoal())
        self.phase(4, "night", 45)
        self.assertEqual(charcoal()["pickup_guid"], 230)
        self.o["buddy"].pop("in_light")
        self.assertTrue(can_tend_charcoal(self.row))
        self.assertEqual(charcoal()["pickup_guid"], 230)
        self.o["equipment"][0]["equipped"] = False
        self.assertFalse(can_tend_charcoal(self.row))
        self.o["equipment"][0]["equipped"] = True
        self.row["active_task_id"] = "return_home"
        self.assertIsNone(charcoal())
        self.row["active_task_id"] = None
        self.o["buddy"]["in_light"] = False
        self.assertFalse(can_tend_charcoal(self.row))
        self.assertIsNone(charcoal())
        self.o["buddy"]["in_light"] = True
        self.o["nearby"] = []
        self.assertIsNone(charcoal())  # Never swap the torch for an axe at night.

    def test_harvest_spreading_fire_before_relighting(self):
        self.start_day_fire(hunger=65)
        shift=self.camp.projects.shift
        neighbor=dict(self.tree,guid=151,x=82,distance=7)
        self.o["camp_work"]["trees"].append(neighbor)
        hazards=self.o["perception"]["hazards"]
        hazards.append(dict(hazards[0],guid=151,x=82))
        self.swap_to_axe()
        self.plan(11)
        self.assertIn("buddy3",self.camp.receivers)
        for index,tree in enumerate((self.tree,neighbor)):
            now=52+index*4
            tree["status"]="burnt"
            hazards.pop(0)
            self.o["work_targets"]=[dict(tree,work="CHOP",products=["charcoal"],remaining=1)]
            self.assertEqual(self.plan(now).get("source_prefabs"),["evergreen"])
            self.assertEqual(self.native(),("work",dict(target_guid=tree["guid"],work="CHOP")))
            self.o["camp_work"]["trees"].remove(tree)
            self.o["work_targets"]=[]
            self.o["nearby"]=[dict(guid=231+index,prefab="charcoal",kind="pickup",product="charcoal",
                                   distance=1,x=76,z=0,can_take=True)]
            self.assertEqual(self.native(),("collect",dict(target_guid=231+index)))
            self.bag["charcoal"]=index+1
            self.o["nearby"]=[]
            if index==0:
                self.assertFalse(self.plan(now+2))
                self.assertIn("buddy3",self.camp.receivers)
                self.assertNotIn(150,shift.overnight)
                self.assertEqual(shift.tree,(23,151))
                self.assertEqual(shift.fire_until,70)
        self.o["camp_work"]["trees"]=[dict(self.tree,guid=152,status="ignitable")]
        self.assertEqual(self.plan(58),dict(type="ignite_tree",tree_guid=152))
        self.assertIsNone(shift.tree)
        self.assertEqual(shift.fire_until,58)

    def test_burnt_neighbor_precedes_burning_target(self):
        self.start_day_fire()
        neighbor=dict(self.tree,guid=151,x=82,distance=7,status="burnt")
        self.o["camp_work"]["trees"].append(neighbor)
        self.o["work_targets"]=[dict(neighbor,work="CHOP",products=["charcoal"],remaining=1)]
        self.o["escape"]=True
        self.assertNotEqual(self.plan(11).get("prefab"),"charcoal")
        self.o["escape"]=False
        self.o["action"]=dict(status="running")
        self.assertNotEqual(self.plan(12).get("prefab"),"charcoal")
        self.o["action"]={}
        self.assertEqual(self.plan(13).get("source_prefabs"),["evergreen"])
        self.assertEqual(self.o["perception"]["hazards"][0]["guid"],150)

    def test_burnt_tree_within_full_work_scan_is_chopped(self):
        self.start_day_fire()
        self.tree.update(status="burnt", x=88.5, distance=13.5)
        self.o["work_targets"] = [dict(self.tree, work="CHOP", products=["charcoal"], remaining=1)]
        self.o["perception"]["hazards"] = []
        chop = self.plan(11)
        self.assertEqual(chop.get("source_prefabs"), ["evergreen"])
        self.assertEqual(chop["prefab"], "charcoal")
        self.assertFalse(chop["allow_search"])

    def test_unchoppable_burnt_neighbor_keeps_fire_hold_until_pickup(self):
        self.start_day_fire()
        self.swap_to_axe()
        self.o["camp_work"]["trees"].append(dict(self.tree, guid=151, status="burnt", x=82, distance=7))
        self.o["work_targets"] = []
        self.assertEqual(self.camp.projects.shift.charcoal_stage(self.row, 11), "burnt")
        self.assertFalse(self.plan(11))
        self.assertIn("buddy3", self.camp.receivers)
        self.o["nearby"] = [dict(guid=231, prefab="charcoal", kind="pickup", product="charcoal",
                                 distance=1, x=76, z=0, can_take=True)]
        self.assertEqual(self.plan(12).get("pickup_guid"), 231)
        self.assertNotIn("buddy3", self.camp.receivers)

    def test_wait_chop_pick_and_relight_before_fire_timeout(self):
        self.start_day_fire()
        self.swap_to_axe()
        shift=self.camp.projects.shift
        for now,hunger in ((11,37),(25,31.5)):
            self.o["buddy"]["hunger"]=hunger
            self.assertFalse(self.plan(now))
            self.assertIn("buddy3",self.camp.receivers)
        self.burnt()
        self.o["buddy"]["hunger"]=28.5
        chop=self.plan(30)
        self.assertEqual(chop.get("source_prefabs"),["evergreen"])
        self.assertFalse(chop["allow_search"])
        self.o["camp_work"]["trees"]=[]
        self.o["work_targets"]=[]
        self.o["nearby"]=[dict(guid=231,prefab="charcoal",kind="pickup",product="charcoal",
                               distance=1,x=76,z=0,can_take=True)]
        self.assertEqual(self.plan(32).get("pickup_guid"),231)
        self.assertEqual(shift.tree,(23,150))
        self.bag["charcoal"]=1
        self.o["nearby"]=[]
        self.o["camp_work"]["trees"]=[dict(self.tree,guid=151,status="ignitable")]
        self.assertNotEqual(self.plan(33).get("type"),"ignite_tree")
        self.assertIsNone(shift.tree)
        self.assertEqual(shift.fire_until,33)
        self.o["buddy"]["hunger"]=37
        self.assertEqual(self.plan(34),dict(type="ignite_tree",tree_guid=151))

    def test_burning_wait_yields_to_survival(self):
        self.start_day_fire()
        self.swap_to_axe()
        b=self.o["buddy"]
        b.update(hunger=22.5,health=50,health_max=100,sanity=40,sanity_max=100)
        self.plan(11)
        self.assertIn("buddy3",self.camp.receivers)
        for obj,key,value in ((b,"hunger",22.4),(b,"health",49),(b,"sanity",39),
                              (b,"freezing",True),(b,"overheating",True),(self.o,"escape",True),
                              (self.o["perception"],"hazards",[dict(prefab="hound")]),
                              (self.o["perception"],"hazards",self.o["perception"]["hazards"]+
                               [dict(prefab="hound",kind="hostile")])):
            with self.subTest(key=key):
                old=obj.get(key)
                obj[key]=value
                self.plan(12)
                self.assertNotIn("buddy3",self.camp.receivers)
                obj[key]=old
        self.phase(4,"night",60)
        b["in_light"]=False
        self.plan(13)
        self.assertNotIn("buddy3",self.camp.receivers)
        self.phase(4,"day",135)
        b["in_light"]=True
        self.burnt()
        b["hunger"]=22.4
        self.assertNotEqual(self.plan(30).get("prefab"),"charcoal")
        b["hunger"]=30
        self.o["equipment"][0]["fuel_percent"]=.34
        self.assertNotEqual(self.plan(31).get("prefab"),"charcoal")

    def test_local_ignition_floor_requires_daylight_and_usable_torch(self):
        self.phase(4,"day",45)
        self.o["buddy"].update(hunger=32.9,hunger_max=150)
        self.assertNotEqual(self.plan(10).get("type"),"ignite_tree")
        self.o["buddy"]["hunger"]=33
        self.assertEqual(self.plan(11).get("type"),"ignite_tree")
        self.o["equipment"][0]["fuel_percent"]=.34
        self.assertNotEqual(self.plan(12).get("type"),"ignite_tree")
        self.o["equipment"][0]["fuel_percent"]=1
        self.phase(4,"day",44)
        self.assertNotEqual(self.plan(13).get("type"),"ignite_tree")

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

    def test_second_morning_prepared_builder_continues_nearby_charcoal_search(self):
        self.phase(2,"day",215)
        self.o["buddy"].update(hunger=102,hunger_max=150,position=dict(x=0,z=0))
        self.bag.update(goldnugget=3,rocks=7,twigs=4,log=14)
        self.o["camp_work"]["trees"]=[]
        self.o["perception"]["points"]=[dict(x=4,z=0)]
        self.o["capabilities"]+=["search","move"]
        self.camp.projects.shift.surveys[(2,"day")]=1
        self.assertEqual(self.plan(100).get("type"),"explore")
        self.o["buddy"]["position"]["x"]=36
        self.o["camp_work"]["trees"]=[dict(self.tree,x=42)]
        self.assertEqual(self.plan(110).get("tree_guid"),150)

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
        self.assertNotEqual(self.plan(146).get("x"),75)
        self.assertEqual(self.plan(160).get("x"),75)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],160)
        self.assertNotEqual(self.plan(164).get("x"),75)
        self.phase(3,"day",240)
        self.plan(165)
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
        self.assertNotEqual(self.plan(145).get("x"),75)
        self.phase(3,"dusk",60)
        self.assertEqual(self.plan(160).get("x"),75)
        self.camp.accepted("buddy3",self.row,self.board["tasks"][0],160)
        self.assertNotEqual(self.plan(165).get("x"),75)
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
        self.o["capabilities"].append("fertilize")
        self.bag["poop"]=1
        self.o["farm"]["nursery"].update(plants={"grass":4},barren={"grass":1},
            target=dict(guid=907,prefab="grass",x=8,z=2))
        self.assertEqual(self.plan(107),dict(type="fertilize",count=1,plant_guid=907))
        self.assertEqual(self.native(),("fertilize",dict(target_guid=907,fertilizer_prefab="poop",nursery=True)))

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
        self.o["perception"]["hazards"] = []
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
