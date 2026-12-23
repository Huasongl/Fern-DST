"""Offline fourth-day replay and native executor checks."""
import unittest
from copy import deepcopy

from .test_squad4_handoff_and_evening import make_squad4, sync_household
from .test_production_rules import recipe
from .test_warehouse import box
from team_capabilities.camp.buddy_camp_steward import CampSteward, local_target, needs_rescue, on_duty
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks


class StewardTest(unittest.TestCase):
    def setUp(self):
        self.team = make_squad4()
        self.r = self.team["buddy2"]
        self.o = self.r["observation"]
        self.b = self.o["buddy"]
        self.a = self.team["buddy3"]["observation"]
        self.b.update(prefab="wilson",inventory=dict(torch=1,twigs=40,cutgrass=40,carrot=5,berries=3))
        self.o["farm"]["team_storage"] = True
        for o in (self.a,self.o):
            o["world"].update(day=4)
            o["capabilities"] += ["work","equip","refuel"]
        self.steward = CampSteward()
        self.clock = 0

    def lab(self):
        self.o["places"]["buildings"] = [
            dict(id="building:88",prefab="researchlab",arrived=True,status="observed",x=1,z=0)]
        t = recipe("treasurechest",dict(boards=3),placement=True,ready=False)
        t["reason"] = "ingredients_missing"
        t["ingredients"][0]["missing"] = 3
        self.o["recipes"].update(treasurechest=t,boards=recipe("boards",dict(log=4),ready=True))

    def tree(self, o):
        o["recipes"]["axe"] = recipe("axe",dict(flint=1,twigs=1),ready=True)
        o["work_targets"] = [dict(guid=5,prefab="evergreen",products=["log"],work="CHOP",
                                  distance=4,x=-3,z=2,remaining=3)]

    def orders(self, deny=None, busy=(), advance=4):
        self.clock += advance
        sync_household(self.team,self.clock)
        return self.steward.orders(self.team,self.clock,deny or {},busy=busy)

    def execute(self, slot="buddy2"):
        target = self.orders()[slot]
        row = self.team[slot]
        plan = validate_plan(dict(goal="生存",tasks=[dict(id="one",title="营地管理",
                                                        priority=1,target=target)]),row)
        c = CompanionTasks()
        c.adopt(plan,row["observation"])
        return c.next_action(row["observation"])[1:]

    def test_third_dusk_then_every_day_including_lit_nights(self):
        self.b["position"] = dict(x=-206,z=30)
        for day, phase, due in [(2,"dusk",False),(3,"day",False),(3,"dusk",True),
                                (3,"night",True),(4,"day",True),(5,"night",True)]:
            self.o["world"].update(day=day,phase=phase)
            self.assertEqual(on_duty(self.r,"buddy2"),due)
            self.assertEqual(bool(self.orders()),due)
        self.assertEqual(self.orders()["buddy2"],dict(type="return_home",home_id="home:1"))
        self.b["inventory"] = {}
        self.assertFalse(self.orders())

    def test_recall_manager_away_from_base_after_berry_task_and_no_human_control(self):
        self.b["position"] = dict(x=-206,z=30)
        self.r["current_task_board"]["tasks"] = [dict(id="0_snack_abc",status="blocked",
            target=dict(type="inventory",prefab="berries",allow_search=False,count=5))]
        self.assertEqual(self.execute()[0],"move")
        for blocked in [dict(is_self=True),dict(paused=True),dict(ready=False),dict(active_task_id="protect")]:
            with self.subTest(blocked=blocked):
                self.team["buddy2"] = dict(self.r,**blocked)
                self.assertFalse(self.orders())
        self.team["buddy2"] = self.r
        self.r["interaction"]["instruction"] = "先找树枝"
        self.assertFalse(self.orders())
        self.r["interaction"].pop("instruction")
        self.o["is_self"] = True
        self.assertFalse(self.orders())

    def test_fallback_only_to_real_portal(self):
        self.b["position"] = dict(x=60,z=0)
        del self.o["places"]["home"]
        self.assertEqual(self.orders()["buddy2"]["type"],"move_to")
        self.r["camp_portal"]["prefab"] = "pond"
        self.assertFalse(self.orders())

    def test_skip_busy_danger_death_and_rejected_requests(self):
        self.b["position"] = dict(x=60,z=0)
        self.assertFalse(self.orders(busy=("buddy2",)))
        self.assertFalse(self.orders(deny={"buddy2":{"return_home","move_to"}}))
        self.o["escape"] = True
        self.assertTrue(needs_rescue(self.r))
        self.assertFalse(self.orders())
        self.o["escape"] = False
        self.b["dead"] = True
        self.assertFalse(self.orders())
        self.b.update(dead=False,hunger=12)
        self.assertTrue(needs_rescue(self.r))
        self.assertFalse(self.orders())
        self.b["hunger"] = 120
        self.assertTrue(self.orders())
        self.assertFalse(self.orders(advance=.2))
        for row in self.team.values():
            row["observation"]["world"].update(world_id="next")
        self.assertTrue(self.orders(advance=.2))

    def test_dont_chase_or_restart_exploration(self):
        for t in [dict(type="explore"),dict(type="follow"),dict(type="return_owner"),
                  dict(type="move_to",x=20,z=0),dict(type="return_home",home_id="other"),
                  dict(type="inventory",prefab="log",count=3,allow_search=True)]:
            self.assertFalse(local_target(self.r,t))
        self.assertTrue(local_target(self.r,dict(type="move_to",x=2,z=-3)))
        self.assertFalse(on_duty(self.r,"buddy3"))

    def test_allow_camp_sleep_and_planting_without_unbounded_travel(self):
        tent = dict(prefab="tent",guid=99,x=4,z=0)
        self.o["structures"] = [tent]
        sleep = dict(type="sleep_in_tent",target_guid=99,prefab="tent")
        self.assertTrue(local_target(self.r,sleep))
        tent["x"] = 30
        self.assertFalse(local_target(self.r,sleep))
        self.assertTrue(local_target(self.r,dict(type="deploy",prefab="dug_grass")))
        self.assertFalse(local_target(self.r,dict(type="deploy",prefab="dug_grass",x=30,z=4)))
        self.o["camp_work"] = dict(barren_plants=[dict(guid=4,x=3,z=2)])
        self.assertTrue(local_target(self.r,dict(type="fertilize")))

    def test_collect_at_camp_with_anchored_radius(self):
        self.b["position"] = dict(x=8,z=0)
        item = dict(product="log",prefab="log",kind="pickup",guid=88,
                    x=16,z=0,distance=8,can_take=True)
        self.o["nearby"] = [item]
        self.assertFalse(self.orders())
        item["x"] = 1
        self.assertEqual(self.execute(),("collect",{"target_guid":88}))
        self.o["_team_claimed_guids"] = [88]
        self.assertFalse(self.orders())
        self.o["_team_claimed_guids"] = []
        self.o["perception"]["hazards"] = [dict(x=4,z=0,radius=4)]
        self.assertFalse(self.orders())

    def test_no_wood_project_until_science_station_confirmed(self):
        self.lab()
        self.o["places"]["buildings"][0]["status"] = "unconfirmed"
        self.a["buddy"]["inventory"] = dict(log=15,torch=1)
        self.assertFalse(self.orders())

    def test_aji_crafts_chops_returns_and_hands_over_only_free_logs(self):
        self.lab()
        self.tree(self.a)
        self.a["buddy"]["inventory"] = dict(twigs=4,flint=1,torch=1)
        self.assertFalse(self.orders(deny={"buddy3":{"craft"}}))
        self.assertEqual(self.execute("buddy3"),("craft",{"recipe_id":"axe"}))
        self.a["equipment"] = [dict(guid=11,prefab="axe",usable=True,tools=["CHOP"],equipped=True)]
        self.assertEqual(self.execute("buddy3"),("work",dict(target_guid=5,work="CHOP")))
        self.a["buddy"].update(inventory=dict(log=12,torch=1),position=dict(x=-90,z=20))
        self.assertEqual(self.orders()["buddy3"]["type"],"return_home")
        self.a["buddy"].update(position=dict(x=2,z=0))
        self.assertFalse(self.orders(busy={"buddy3"}))
        self.assertEqual(self.orders()["buddy3"],dict(type="give_buddy",target_buddy_id="buddy2",
                                                      prefab="log",count=10))
        self.a["buddy"]["inventory"]["log"] = 2
        self.a["work_targets"] = []
        self.assertNotIn("buddy3",self.orders(deny={"buddy3":{"explore"}}))

    def test_manager_can_chop_locally_and_prepares_three_boards_then_builds(self):
        self.lab()
        self.tree(self.o)
        self.b["inventory"].update(flint=1)
        self.assertEqual(self.execute()[0],"craft")
        self.o["equipment"] = [dict(guid=11,prefab="axe",usable=True,tools=["CHOP"],equipped=True)]
        self.assertEqual(self.execute()[0],"work")
        self.b["inventory"]["log"] = 14
        self.assertEqual(self.execute(),("craft",{"recipe_id":"boards"}))
        self.b["inventory"].update(boards=3,log=2)
        self.o["recipes"]["treasurechest"] = recipe("treasurechest",dict(boards=3),placement=True,ready=True)
        self.assertEqual(self.execute()[0],"place")
        self.o["farm"]["has_supplies_bin"] = True
        self.assertFalse(self.orders())

    def test_only_deposit_into_verified_chest(self):
        self.lab()
        self.o["containers"] = [box(11,2)]
        self.assertFalse(self.orders())
        self.o["farm"].update(has_supplies_bin=True,supplies_bin=11)
        self.assertEqual(self.orders()["buddy2"]["container_guid"],11)
        self.o["containers"][0]["busy"] = True
        self.assertFalse(self.orders())

    def test_stalled_berry_search_no_longer_prevents_chest_but_old_board_is_unchanged(self):
        self.lab()
        self.b["inventory"].update(log=14)
        self.r["current_task_board"]["tasks"] = [dict(id="0_snack_abc", status="blocked",
            target=dict(type="inventory",prefab="berries",allow_search=False,count=5))]
        previous = deepcopy(self.r["current_task_board"])
        self.assertEqual(self.orders()["buddy2"]["recipe_id"], "treasurechest")
        self.assertEqual(self.r["current_task_board"],previous)

    def test_station_unlock_needs_actual_arrival(self):
        self.lab()
        self.b["inventory"].update(log=14)
        self.o["places"]["buildings"][0].update(arrived=False,x=5)
        self.o["recipes"]["treasurechest"]["reason"]="technology_or_unlock_required"
        self.assertEqual(self.execute()[0],"visit_building")
        self.o["places"]["buildings"][0].update(arrived=True)
        self.assertFalse(self.orders())

    def test_refuel_takes_precedence(self):
        self.o["world"].update(phase="dusk",seconds_until_next_phase=30)
        self.b["inventory"].update(log=3)
        self.o["places"]["buildings"] = [dict(id="building:42",prefab="firepit",
                                                arrived=True,status="observed",x=2,z=0)]
        self.o["refueling"] = dict(targets=[dict(prefab="firepit",building_id="building:42",
                                               distance=2,lit=False,fuel_percent=0)])
        self.assertEqual(self.orders()["buddy2"]["type"],"refuel")
