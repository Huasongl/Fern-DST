"""Solo Wendy after science. Drive the real scheduler and native task executor."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.execution.buddy_forage import Forager, plan_camp_and_pond
from team_capabilities.expedition.buddy_gather import GatherQueue
from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster, restricted_actions_for
from . import test_solo_quarry
from .test_production_rules import recipe


class SoloKitchen(unittest.TestCase):
    def setUp(self):
        f = self.f = test_solo_quarry.SoloQuarry()
        f.setUp()
        self.cfg = for_roster(DEFAULT_CONFIG, f.rows)
        self.o, self.b, self.bag = o, b, bag = f.o, f.b, f.bag
        self.client = f.client
        self.client.camp = self.camp = CampDispatch()
        self.client.ponds = SimpleNamespace(water=SimpleNamespace(active=False), orders=Mock(return_value={}))
        o.update(buddy_id="buddy1", structures=[])
        o["world"]["day"] = 6
        o["equipment"][0]["guid"] = 7
        o["capabilities"] += ["ignite_tree","visit_building","cook_meal"]
        o["places"]["buildings"] = [
            dict(id="building:10",prefab="researchlab",status="observed",x=0,z=1,arrived=True),
            dict(id="building:11",prefab="firepit",status="observed",x=1,z=2)]
        o.setdefault("recipes",{}).update(
            cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),
                           placement=True,reason="ingredients_missing"),
            cutstone=recipe("cutstone",dict(rocks=3),ready=True),
            axe=recipe("axe",dict(flint=1,twigs=1),ready=True),
            pickaxe=recipe("pickaxe",dict(flint=2,twigs=2),ready=True))
        bag.update(twigs=20,flint=6,cutgrass=33,log=15)

    def plan(self,blocked=(),busy=(),now=100):
        limits = set(blocked) | restricted_actions_for("buddy1",self.cfg)
        self.client.offers = self.f.orders(limits,busy)
        plan_camp_and_pond(self.client,self.f.rows,now,{"buddy1":limits},set(busy),cfg=self.cfg)
        if "buddy1" in self.camp.orders:
            self.board = self.camp.board("buddy1",self.f.row)
            return self.board["tasks"][0]["target"]

    def action(self):
        c = CompanionTasks()
        c.adopt(validate_plan(self.board,self.f.row),self.o)
        return c.next_action(self.o)[1:]

    def tree(self):
        self.bag.update(rocks=9,axe=1)
        self.o["equipment"].append(dict(prefab="axe",guid=5,usable=True,tools=["CHOP"]))
        self.o["camp_work"] = dict(available=True,charcoal_scan_radius=8,trees=[
            dict(x=81,z=0,distance=6,status="ignitable",prefab="evergreen",guid=150)])

    def test_tool_break_with_twelve_stacks_then_stone_while_model_pending(self):
        self.bag.update(axe=1,nitre=4,monstermeat=1,trap=1,goldnugget=1,abigail_flower=1,shovel=1)
        self.assertEqual(len(self.bag),12)
        self.assertEqual(self.plan()["recipe_id"],"pickaxe")
        self.assertEqual(self.action(),("craft",{"recipe_id":"pickaxe"}))
        self.f.pick()
        self.f.row["_strategy"] = dict(job="mine",needs={"goldnugget":20})
        step = self.plan()
        self.assertEqual(step["prefab"],"rocks")
        self.assertFalse(step["allow_search"])
        self.assertEqual(self.action()[0],"equip")
        self.assertTrue(asyncio.run(Forager("buddy1").step(
            self.client,{"members":self.f.rows},manager=True)))
        self.assertIsNotNone(self.f.trip.anchor)
        self.assertNotIn("buddy1",self.client.versions)

    def test_known_rock_before_frontier_and_no_stack_detour(self):
        self.f.pick()
        self.assertIsNone(self.plan(busy=["buddy1"]))
        self.o["work_targets"] = []
        self.b["position"]["x"] = 0
        self.assertEqual(self.plan()["type"],"move_to")
        self.o["nearby"] = [dict(guid=8,kind="pick",prefab="grass",product="cutgrass",distance=1,x=1,z=0)]
        self.assertIsNone(GatherQueue().offer(self.f.row,"buddy1",set(),100))

    def test_fire_receipt_serves_one_at_a_time_even_if_the_scan_misses_it(self):
        from executor.team_runner import field_meal
        self.o["capabilities"].append("eat")
        self.b.update(free_slots=1,items=[{}]*12)
        self.bag["froglegs"]=4
        self.o["foods"]=[dict(prefab="froglegs",count=4,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        tasks=[dict(status="done",target=dict(type="structure",prefab="campfire")),
               dict(status="blocked",target=dict(type="eat",prefab="froglegs"))]
        def meal(now=109):
            return field_meal(self.o,tasks,now,100,0)
        for hunger in (63.5,70.8,83):
            self.b["hunger"]=hunger
            op,args=meal()
            self.assertEqual((op,args["prefab"],args["total_count"],args["roast_nearby"]),
                             ("eat","froglegs",1,True))
        self.b["hunger"]=90
        self.assertIsNone(meal())
        self.b["hunger"]=70
        self.assertIsNone(meal(116))
        self.o["refueling"]=dict(targets=[dict(prefab="firepit",lit=True,distance=2)])
        self.assertEqual(meal(116)[0],"eat")
        self.b["free_slots"]=0
        self.assertIsNone(meal())
        self.b["free_slots"]=1
        self.o["escape"]=True
        self.assertIsNone(meal())
        self.o["escape"]=False
        tasks.append(dict(status="ready",target=dict(type="cook_load",prefab="froglegs")))
        self.assertIsNone(meal())

    def test_after_snack_take_short_known_route_before_search(self):
        self.f.pick()
        self.b["position"]["x"]=35
        for rock in self.o["work_targets"]:
            rock["x"]-=40
        self.assertEqual(self.plan()["prefab"],"rocks")
        self.o["work_targets"]=[]
        self.b["position"]["x"]=0
        self.b.update(hunger=71)
        self.assertIsNone(self.plan())
        self.b.update(hunger=82)
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"]=-40
        self.assertNotEqual((self.plan() or {}).get("type"),"move_to")

    def test_foraging_does_not_interrupt_mining_after_recovery(self):
        self.f.pick()
        self.plan()
        self.board["tasks"][0]["status"]="ready"
        self.f.row["current_task_board"]=self.board
        self.o["nearby"]=[dict(prefab="carrot_planted",kind="pick",product="carrot",
                               guid=930,x=76,z=0,distance=1,can_take=True)]
        actor=Forager("buddy1")
        self.b.update(hunger=65)
        self.assertEqual(actor.patch(self.f.row,200,manager=True)["tasks"][0]["target"]["prefab"],"carrot")
        self.b.update(hunger=82)
        self.assertIsNone(actor.patch(self.f.row,220,manager=True))
        self.assertFalse(actor.hungry)
        self.b.update(hunger=60)
        self.assertTrue(actor.patch(self.f.row,240,manager=True))

    def test_tool_then_isolated_tree_and_revalidate_before_lighting(self):
        self.bag["rocks"] = 9
        self.assertEqual(self.plan()["recipe_id"],"axe")
        self.tree()
        self.assertEqual(self.plan()["tree_guid"],150)
        self.assertEqual(self.action(),("ignite_tree",{"tree_guid":150}))
        self.o["world"]["israining"] = True
        self.assertIsNone(self.camp.board("buddy1",self.f.row))
        self.assertIsNone(self.plan())
        self.o["world"]["israining"] = False
        self.assertIsNone(self.plan(["equip"]))
        self.assertIsNone(self.plan(["ignite_tree"]))
        self.cfg["controlled_charcoal"] = False
        self.assertIsNone(self.plan())

    def test_cooldown_and_recover_burnt_wood(self):
        self.tree()
        self.assertEqual(self.plan()["type"],"ignite_tree")
        self.camp.accepted("buddy1",self.f.row,self.board["tasks"][0],100)
        self.assertIsNone(self.plan(now=104))
        self.o["camp_work"]["trees"][0]["status"] = "burning"
        self.assertFalse(self.plan(now=105)["allow_search"])
        self.o["camp_work"]["trees"][0]["status"] = "burnt"
        self.o["work_targets"] = [dict(guid=150,work="CHOP",prefab="evergreen",products=["charcoal"],distance=6)]
        self.assertEqual(self.plan(now=110)["source_prefabs"],["evergreen"])

    def test_no_fire_near_home_and_bounded_search(self):
        self.tree()
        self.b["position"]["x"] = 0
        self.o["camp_work"]["trees"][0]["x"] = 6
        self.assertEqual(self.plan()["type"],"explore")
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)
        self.o["camp_work"]["trees"] = []
        self.assertTrue(self.plan()["allow_search"])
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)

    def test_no_remote_place_then_cut_place_and_cook_only_verified_meal(self):
        self.bag.update(rocks=9,charcoal=6)
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"] = 0
        for i in range(3):
            self.assertEqual(self.plan()["count"],i+1)
            self.assertEqual(self.action(),("craft",{"recipe_id":"cutstone"}))
            self.bag.update(cutstone=i+1,rocks=6-i*3)
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.assertIsNone(self.plan(["place"]))
        self.assertEqual(self.plan()["prefab"],"cookpot")
        self.assertEqual(self.action()[0],"place")
        pot = dict(id="building:93",status="observed",prefab="cookpot",x=2,z=3,arrived=True)
        self.o["places"]["buildings"].append(pot)
        self.assertIsNone(self.plan())
        self.bag.update(berries=5,monstermeat=1)
        fixture = dict(building_id=pot["id"],prefab="cookpot",phase="closed",items=[],contents_known=True)
        self.o["camp_work"] = dict(available=True,fixtures=[fixture],
            meals=[dict(product="meatballs",ingredients=["berries"]*3+["monstermeat"])])
        self.assertEqual(self.plan()["product"],"meatballs")
        self.assertEqual(self.action()[0],"cook_load")
        self.f.pick()
        self.assertEqual(self.plan()["product"],"meatballs")
        self.assertFalse(self.client.offers)
        fixture["items"] = [dict(prefab="berries",count=1)]
        self.assertIsNone(self.plan())
        self.assertIn("buddy1",self.client.offers)

    def test_guardrails(self):
        self.assertIsNone(self.plan(busy=["buddy1"]))
        self.b.update(free_slots=0)
        self.assertIsNone(self.plan())
        self.b.update(free_slots=4,hunger=40)
        self.assertIsNone(self.plan())
        self.b.update(hunger=140)
        self.f.row["active_task_id"] = "owner"
        self.assertIsNone(self.plan())
        self.f.row.pop("active_task_id")
        self.o["host_manager"] = False
        self.assertIsNone(self.plan())
        self.o["host_manager"] = True
        self.cfg["solo_wendy"] = False
        self.assertIsNone(self.plan())

    def test_loaded_builder_can_still_return_and_consume_materials(self):
        self.bag.update(axe=1,nitre=4,monstermeat=1,trap=1,goldnugget=1,abigail_flower=1,shovel=1,
                        pickaxe=1,cutstone=3,charcoal=6)
        self.b["free_slots"] = 0
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"] = 0
        self.assertEqual(self.plan()["prefab"],"cookpot")

    def test_no_ore_or_sticks_still_yields_a_bounded_task(self):
        self.f.pick()
        self.o["work_targets"] = []
        target = self.plan()
        self.assertEqual(target["prefab"],"rocks")
        self.assertTrue(target["allow_search"])
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)
        self.bag.update(rocks=9,twigs=2)
        self.assertEqual(self.plan()["prefab"],"twigs")
