"""Replay a hungry day-six manager with a real native board and separate workers."""
import unittest

from . import test_camp_steward as fixtures
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch, DEFAULTS
from team_capabilities.camp.buddy_camp_projects import _shortage
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import sync_household


class ProjectTest(unittest.TestCase):
    def setUp(self):
        s = self.s = fixtures.StewardTest()
        s.setUp()
        s.lab()
        self.d = CampDispatch()
        self.now = 0
        s.o["world"].update(day=6)
        s.o["recipes"]["firepit"] = recipe("firepit",dict(rocks=12,log=2),placement=True,ready=True)
        s.a["buddy"]["inventory"].update(torch=1)
        s.a["equipment"] = [dict(guid=811,prefab="pickaxe",tools=["MINE"],usable=True)]

    def plan(self, busy=(), denied=None):
        self.now += 5
        sync_household(self.s.team,self.now)
        orders = self.d.plan(self.s.team,self.now,DEFAULTS if denied is None else denied,busy=busy)
        for k in orders:
            self.d.board(k,self.s.team[k])
        return {k:t for k,(title,t) in orders.items() if title=="营地建设"}

    def native(self,k):
        row = self.s.team[k]
        runner = CompanionTasks()
        runner.adopt(validate_plan(self.d.board(k,row),row),row["observation"])
        return runner.next_action(row["observation"])[1:]

    def test_day_six_dusk_and_portal_home(self):
        s = self.s
        s.o["world"].update(phase="dusk",seconds_until_next_phase=80)
        s.b.update(hunger=63.125,hunger_max=150,health=150,health_max=150,sanity=101,sanity_max=200,
                   inventory=dict(torch=1,log=13,cutgrass=13,twigs=4,flint=3,rocks=2,petals=1,pickaxe=1))
        self.assertNotIn("buddy2",self.plan())
        s.o["places"].pop("home")
        self.assertEqual(self.plan()["buddy2"],dict(type="set_home",anchor_id="building:88"))
        self.assertEqual(self.native("buddy2")[0],"set_home")
        s.b["hunger"]=29
        self.assertNotIn("buddy2",self.plan())
        s.b["hunger"]=63
        s.b["sanity"]=18
        self.assertNotIn("buddy2",self.plan())

    def test_mining_independent_and_danger_local(self):
        self.s.b["hunger"]=12
        t=self.plan(busy={"buddy2"})["buddy3"]
        self.assertEqual(t["prefab"],"rocks")
        self.assertIn("rock2",t["source_prefabs"])
        self.assertNotIn("buddy3",self.plan(denied={"buddy3":{"work","inventory"}}))
        self.s.a["escape"]=True
        self.assertNotIn("buddy3",self.plan())
        self.s.a["escape"]=False
        self.s.a["buddy"]["hunger"]=35
        self.assertNotIn("buddy3",self.plan())

    def test_log_work_while_manager_busy(self):
        s=self.s
        s.tree(s.a)
        s.a["equipment"]=[dict(guid=11,prefab="axe",usable=True,tools=["CHOP"],equipped=True)]
        s.a["buddy"]["inventory"].update(axe=1)
        self.assertEqual(self.plan(busy={"buddy2"})["buddy3"]["prefab"],"log")
        self.assertEqual(self.native("buddy3"),("work",dict(target_guid=5,work="CHOP")))

    def test_native_handoff_only_after_meeting(self):
        s=self.s
        s.a["buddy"].update(position=dict(x=50,z=0),inventory=dict(torch=1,rocks=12))
        self.assertIn(self.plan()["buddy3"]["type"],("return_home","move_to"))
        s.a["buddy"]["position"]["x"]=6
        self.assertEqual(self.plan()["buddy3"]["type"],"move_to")
        s.a["buddy"]["position"]["x"]=2
        self.assertNotIn("buddy3",self.plan(busy={"buddy2"}))
        self.assertEqual(self.plan()["buddy3"],dict(type="give_buddy",prefab="rocks",count=10,target_buddy_id="buddy2"))
        self.assertIn("buddy2",self.d.receivers)

    def test_pit_then_supplies_bin(self):
        s=self.s
        s.b["inventory"].update(log=19,rocks=12)
        self.assertEqual(self.plan()["buddy2"]["prefab"],"firepit")
        self.assertEqual(self.native("buddy2")[0],"place")
        s.o["places"]["buildings"].append(dict(id="building:90",prefab="firepit",x=1,z=2,status="observed"))
        s.b["inventory"].update(log=17,rocks=0)
        self.assertEqual(self.plan()["buddy2"]["prefab"],"treasurechest")
        self.assertEqual(self.native("buddy2")[0],"craft")

    def test_hold_pot_stone_until_enough_for_both(self):
        from team_capabilities.camp.buddy_camp_projects import _builder
        from team_capabilities.perception.buddy_household import _counts
        s=self.s
        o=s.o
        o["world"].update(day=4,season="autumn",phase="day")
        o["recipes"]["cookpot"]=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),placement=True)
        o["recipes"]["cutstone"]=recipe("cutstone",dict(rocks=3),ready=True)
        s.b.update(hunger=135)
        def build(n):
            s.b["inventory"].update(log=12,rocks=n,twigs=12)
            sync_household(s.team,100)
            row=s.team["buddy2"]
            row["_independent_cook"]=True
            projects=[(k,o["recipes"][k]) for k in ("cookpot","firepit")]
            return _builder(row,o["places"]["home"],{},projects,_counts(s.b["inventory"]),set())
        self.assertIsNone(build(12))
        self.assertEqual(build(21)["prefab"],"firepit")

    def test_pot_then_tent(self):
        s=self.s
        s.o["farm"]["has_supplies_bin"]=True
        s.o["recipes"].update(cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),placement=True,ready=True),
                              tent=recipe("tent",dict(rope=3,silk=6,twigs=4),placement=True,ready=True))
        s.b["inventory"].update(cutstone=3,charcoal=6,twigs=20,rope=3,silk=6)
        for name in ("cookpot","tent"):
            self.assertEqual(self.plan()["buddy2"]["prefab"],name)
            self.assertEqual(self.native("buddy2")[0],"place")
            s.o["places"]["buildings"].append(dict(prefab=name,x=0,z=2,status="unconfirmed"))

    def test_first_tent_before_pot_for_struggling_peer(self):
        s=self.s
        s.o["farm"]["has_supplies_bin"]=True
        s.a["buddy"].update(sanity=65,sanity_max=200)
        s.o["recipes"].update(cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),placement=True,ready=True),
                              tent=recipe("tent",dict(rope=3,silk=6,twigs=4),placement=True,ready=True))
        s.b["inventory"].update(cutstone=3,charcoal=6,twigs=20,rope=3,silk=6)
        self.assertEqual(self.plan()["buddy2"]["prefab"],"tent")
        self.assertEqual(self.native("buddy2")[0],"place")
        s.o["places"]["buildings"].append(dict(prefab="tent",x=0,z=2,status="unconfirmed"))
        self.assertEqual(self.plan()["buddy2"]["prefab"],"cookpot")

    def test_shelter_tech_then_affordable_fallback(self):
        s=self.s
        s.a["buddy"].update(health=48,health_max=150)
        s.o["recipes"].update(cookpot=recipe("cookpot",dict(charcoal=6),placement=True,ready=True),
                              researchlab2=recipe("researchlab2",dict(boards=4),placement=True,ready=True),
                              tent=recipe("tent",dict(silk=6),placement=True,ready=False))
        s.o["recipes"]["tent"]["reason"]="technology_or_unlock_required"
        s.b["inventory"].update(charcoal=6,boards=4)
        self.assertEqual(self.plan()["buddy2"]["prefab"],"researchlab2")
        s.o["places"]["buildings"].append(dict(prefab="researchlab2",x=0,z=2,status="unconfirmed"))
        self.assertEqual(self.plan()["buddy2"]["prefab"],"cookpot")

    def test_silk_nearby_only(self):
        s=self.s
        s.o["recipes"]["tent"]=recipe("tent",dict(silk=6),placement=True,ready=False)
        s.a["nearby"]=[dict(guid=411,prefab="silk",product="silk",kind="pickup",can_take=True,distance=2,x=-1,z=1)]
        self.assertEqual(self.plan()["buddy3"]["pickup_guid"],411)
        self.assertEqual(self.native("buddy3"),("collect",dict(target_guid=411)))
        s.a["_team_claimed_guids"]=[411]
        self.assertNotEqual(self.plan().get("buddy3",{}).get("pickup_guid"),411)

    def test_no_remote_build_or_replayed_world(self):
        s=self.s
        s.b["inventory"].update(log=4,rocks=12)
        s.o["places"]["buildings"][0]["status"]="unconfirmed"
        self.assertNotIn("buddy2",self.plan())
        s.o["places"]["buildings"][0]["status"]="missing"
        self.assertFalse(self.plan())
        s.o["places"]["buildings"][0]["status"]="observed"
        s.a["world"]["world_id"]="other"
        self.assertFalse(self.plan())

    def test_stock_cannot_fund_two_projects(self):
        projects=[("firepit",recipe("firepit",dict(rocks=12))),("cookpot",recipe("cookpot",dict(cutstone=3)))]
        recipes=dict(cutstone=recipe("cutstone",dict(rocks=3)))
        self.assertEqual(_shortage(projects,recipes,dict(rocks=12))["rocks"],9)
        self.assertEqual(_shortage(projects,recipes,dict(rocks=12,cutstone=3))["rocks"],0)

    def test_ghost_no_stale_manager_inventory_and_no_ghost_delivery(self):
        s=self.s
        s.b.update(dead=True,inventory=dict(rocks=99))
        s.o.pop("world")
        s.r["ready"]=False
        s.a["recipes"]["firepit"]=s.o["recipes"]["firepit"]
        self.assertFalse(self.plan())
        s.a["places"]["buildings"]=[dict(id="building:88",status="unconfirmed",prefab="researchlab",x=1,z=0)]
        self.assertEqual(self.plan()["buddy3"]["prefab"],"rocks")
        s.a["buddy"]["inventory"]["rocks"]=12
        self.assertNotIn("buddy3",self.plan())
        s.a["buddy"]["inventory"].pop("rocks")
        s.r["paused"]=True
        self.assertFalse(self.plan())

    def test_player_order_and_active_job_untouched(self):
        self.s.team["buddy3"]["interaction"]["instruction"]="原地等"
        self.assertNotIn("buddy3",self.plan())
        self.s.team["buddy3"]["interaction"].pop("instruction")
        self.s.team["buddy3"]["active_task_id"]="life"
        self.assertNotIn("buddy3",self.plan())
        self.s.r["interaction"]["enabled"]=False
        self.assertFalse(self.plan())

    def test_low_hunger_site_work_protects_light_and_food(self):
        s=self.s
        s.b.update(hunger=63.125,inventory=dict(rocks=12,log=3,torch=1))
        self.assertNotIn("buddy2",self.plan())
        s.b["inventory"]["log"]=4
        self.assertEqual(self.plan()["buddy2"]["prefab"],"firepit")
        s.b["inventory"]["carrot"]=1
        s.o["foods"]=[dict(prefab="carrot",hunger_delta=12.5,health_delta=1,sanity_delta=0)]
        self.assertNotIn("buddy2",self.plan())

    def test_seen_pit_on_other_actor_avoids_second_pit(self):
        s=self.s
        s.a["places"]["buildings"]=[dict(prefab="firepit",status="unconfirmed",x=5,z=0)]
        s.b["inventory"].update(rocks=12,log=4)
        self.assertNotIn("buddy2",self.plan())

    def test_dusk_halt_night_no_new_trip(self):
        s=self.s
        for phase in ("night","dusk"):
            s.a["world"].update(phase=phase,seconds_until_next_phase=10)
            self.assertNotIn("buddy3",self.plan())

    def test_replaying_receipt_does_not_place_another(self):
        s=self.s
        s.b["inventory"].update(log=4,rocks=12)
        first=self.plan()["buddy2"]
        s.r["current_task_board"]["tasks"]=[dict(id="0_camp_pit",status="done",target=first)]
        self.assertNotIn("buddy2",self.plan())
