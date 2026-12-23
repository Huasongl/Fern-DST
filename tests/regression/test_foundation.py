"""Use synthetic telemetry, native validator and scheduler. Do not contact the running game."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from .test_camp_roles import fixture
from .test_buddy_forage import food,found
from .test_production_rules import recipe
from team_capabilities.camp.buddy_camp import notes
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.perception.buddy_household import Household
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks


class Foundation(unittest.TestCase):
    def setUp(self):
        self.s=fixture()
        self.rows=self.s["members"]
        self.a=self.rows["buddy1"]
        self.r=self.rows["buddy2"]
        for row in self.rows.values():
            row["interaction"].update(enabled=True,mode="autonomous",goal="出生门建家，生存过冬")
            row["current_task_board"]={"tasks":[]}
            row["observation"]["buddy"].update(hunger=125,sanity=118,health=115,position=dict(x=1,z=2))
            row["camp_portal"]=dict(prefab="multiplayer_portal",x=0,z=0)
        self.o=self.r["observation"]
        self.b=self.o["buddy"]
        self.b["prefab"]="wickerbottom"
        self.b["inventory"]=dict(log=6,rocks=4,goldnugget=1,cutgrass=5,twigs=2)
        self.o["structures"]=[]
        self.o["places"]=dict(buildings=[])
        self.o["capabilities"].extend(["home","place","visit_building"])
        self.o["recipes"]={"researchlab":recipe("researchlab",dict(log=4,rocks=4,goldnugget=1),
                                                  ready=True,placement=True)}
        self.building=dict(id="building:88",status="observed",prefab="researchlab",x=3,z=2,arrived=True)
        self.live=self.r["current_task_board"]["tasks"]

    def starter(self):
        self.b["inventory"]=dict(torch=1,twigs=3,flint=1)
        self.o["capabilities"].extend(["craft","work","equip","move"])
        self.o.update(equipment=[],nearby=[],work_targets=[dict(guid=81,prefab="evergreen",distance=4,
                       work="CHOP",products=["log","pinecone"],x=3,z=4)])
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1),ready=True)
        self.o["recipes"]["firepit"]=recipe("firepit",dict(log=2,rocks=12),placement=True)

    def test_manager_starter_tools_work_and_real_firepit(self):
        self.starter()
        self.assertEqual(self.run_next(),"craft")
        self.b["inventory"]=dict(torch=1,axe=1,twigs=2)
        self.o["equipment"]=[dict(prefab="axe",usable=True,equipped=True,tools=["CHOP"],guid=3)]
        self.assertEqual(self.run_next(),"work")
        self.b["inventory"].update(log=4,rocks=12)
        self.o["recipes"]["firepit"]["ready"]=True
        self.assertEqual(self.run_next(),"place")
        self.b["health"]=self.b["health_cap"]=31.25
        self.assertEqual(self.run_next(),"place")
        self.b["health"]=12
        self.assertIsNone(self.run_next())

    def test_manager_starter_preserves_commitments_and_light(self):
        self.starter()
        self.b["inventory"]["twigs"]=2
        self.o["nearby"]=[dict(product="twigs",prefab="sapling",distance=3,guid=88,kind="pick",x=2,z=1)]
        self.assertEqual(self.run_next(),"collect")
        self.r["interaction"]["goal"]="不要建家"
        self.assertIsNone(self.run_next())
        self.r["interaction"].update(goal="合作生存建家",messages=[dict(text="等下")])
        self.assertIsNone(self.run_next())

    def test_starter_may_run_during_autonomous_planning_only(self):
        self.starter()
        self.refresh()
        client=SimpleNamespace(pending=True,versions={"buddy2":"a"},rpc=AsyncMock(return_value={"accepted":True}))
        actor=Forager("buddy2")
        self.a["interaction"]["messages"]=[dict(text="回来")]
        self.assertFalse(asyncio.run(actor.step(client,self.s,manager=True)))
        self.a["interaction"]["messages"]=[]
        self.assertTrue(asyncio.run(actor.step(client,self.s,manager=True)))
        self.assertEqual(client.rpc.call_args.kwargs["board"]["assignments"]["buddy2"]["tasks"][0]["target"]["recipe_id"],"axe")

    def test_warm_before_freezing_and_reuse_the_pit(self):
        self.starter()
        self.o["capabilities"]+=["thermal","refuel"]
        self.o["world"].update(season="winter")
        self.b.update(temperature=8)
        self.o["places"]["buildings"]=[dict(self.building,prefab="firepit",distance=2)]
        self.o["refueling"]=dict(targets=[dict(building_id="building:88",lit=False,fuel_percent=0)])
        self.b["inventory"]["log"]=1
        self.assertEqual(self.run_next(),"refuel")
        self.b.update(temperature=-1,freezing=True)
        self.assertEqual(self.run_next(),"refuel")
        self.o["enemies"]=[dict(prefab="hound",hostile=True,distance=2)]
        self.assertIsNone(self.run_next())
        self.o["enemies"]=[]
        self.assertIsNone(self.run_next(restricted={"refuel"}))
        self.b["inventory"]={}
        self.assertIsNone(self.run_next())

    def test_ready_emergency_fire_while_cold(self):
        self.starter()
        self.o["capabilities"]+=["thermal","refuel"]
        self.b.update(temperature=0,freezing=True,inventory=dict(log=2,cutgrass=3))
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True,ready=True)
        self.assertEqual(self.run_next(),"place")
        self.r["interaction"].update(messages=[dict(text="站好别动")])
        self.assertIsNone(self.run_next())

    def test_carrying_pickaxe_mine_now_then_sweep_actual_drops(self):
        self.starter()
        self.b["inventory"]=dict(torch=1,pickaxe=1)
        self.o["equipment"]=[dict(prefab="pickaxe",usable=True,equipped=True,tools=["MINE"],guid=12)]
        self.o["work_targets"]+=[dict(guid=22,prefab="rock2",distance=5,
                                  work="MINE",products=["goldnugget","rocks","flint"])]
        self.o["farm"]={"near_home":False}
        self.assertEqual(self.run_next(),"work")
        self.o["nearby"]=[dict(guid=k,product="rocks",kind="pickup",distance=4,x=4,z=2) for k in (30,31,31,32)]
        self.refresh()
        from team_capabilities.camp.buddy_foundation import starter_material
        self.assertEqual(starter_material(self.r,"buddy2"),
                         dict(type="inventory",prefab="rocks",count=3,allow_search=False))
        self.r["unsafe_products"]=["rocks"]
        self.assertNotEqual((starter_material(self.r,"buddy2") or {}).get("prefab"),"rocks")

    def refresh(self):
        hh=Household().update(self.rows,10)
        for v in self.rows.values():v["household"]=hh

    def run_next(self,**opts):
        self.refresh()
        raw=Forager("buddy2").patch(self.r,20,**opts)
        if not raw:return None
        worker=CompanionTasks()
        worker.adopt(validate_plan(raw,self.r),self.o)
        return worker.next_action(self.o)[1]

    def test_revival_cap_allows_only_safe_local_foundation(self):
        self.b.update(health=32,health_max=125)
        self.assertIsNone(self.run_next())
        self.b["health_cap"]=32
        self.o["enemies"]=[dict(prefab="grassgekko",hostile=False,distance=4)]
        self.assertEqual(self.run_next(),"place")
        self.o["enemies"][0]["targeting_buddy"]=True
        self.assertIsNone(self.run_next())
        self.o["enemies"]=[]
        self.b["health"]=31
        self.assertIsNone(self.run_next())
        self.b.update(health=32,hunger=50)
        self.assertNotEqual(self.run_next(),"place")

    def test_start_build_anchor_then_stop(self):
        self.assertEqual(self.run_next(),"place")
        self.o["places"]["buildings"].append(self.building)
        self.assertEqual(self.run_next(),"set_home")
        self.o["places"]["home"]=dict(x=3,z=2,id="home:1",anchor_id="building:88")
        self.assertIsNone(self.run_next())

    def test_no_build_near_unknown_unconfirmed_or_far_site(self):
        self.r["camp_portal"]=None
        self.assertIsNone(self.run_next())
        self.r["camp_portal"]=dict(prefab="multiplayer_portal",x=0,z=0)
        self.b["position"]["x"]=50
        self.assertIsNone(self.run_next())
        self.b["position"]["x"]=1
        self.o["places"]["buildings"].append(dict(self.building,status="unconfirmed"))
        self.assertIsNone(self.run_next())
        self.assertNotIn("先设家",notes(self.s)["buddy2"]["建家"])

    def test_not_while_manual_restricted_busy_unsafe_or_spending_fire_reserve(self):
        self.assertIsNone(self.run_next(manager=False))
        self.assertIsNone(self.run_next(restricted={"structure"}))
        for ctrl in (dict(mode="instruction"),dict(messages=["新的指令"]),dict(goal="只跟随，不要建家"),
                     dict(enabled=False),dict(goal="跟随")):
            c=self.r["interaction"].copy()
            self.r["interaction"].update(ctrl)
            self.assertIsNone(self.run_next(),ctrl)
            self.r["interaction"]=c
        self.b["inventory"]["log"]=4
        self.assertIsNone(self.run_next())
        self.b["inventory"]["log"]=6
        self.o["enemies"]=[dict(hostile=True,distance=4)]
        self.assertIsNone(self.run_next())
        self.o["enemies"]=[]
        self.o["world"]["seconds_until_next_phase"]=44
        self.assertIsNone(self.run_next())
        self.o["world"]["seconds_until_next_phase"]=140
        self.live.append(dict(id="fixed",target={"type":"stay_home"},status="ready"))
        self.assertIsNone(self.run_next())

    def test_request_from_manager_reaches_fish(self):
        self.b["inventory"].pop("goldnugget")
        self.o["recipes"]["researchlab"]["ready"]=False
        self.a["observation"]["nearby"]=[dict(guid=72,kind="pickup",distance=2,product="goldnugget")]
        self.refresh()
        before=deepcopy(self.s)
        info=notes(self.s)
        self.assertEqual(self.s,before)
        self.assertEqual(info["buddy2"]["常驻营地"]["本人缺料"],dict(goldnugget=1))
        self.assertEqual(info["buddy1"]["科学机器备料"]["候选动作"]["prefab"],"goldnugget")

    def test_taking_food_does_not_cancel_owner_wait_or_trigger_roaming(self):
        self.live.append(dict(id="wait",status="ready",target=dict(type="receive_item",prefab="berries",
                                                                   count=1,timeout_seconds=30)))
        self.b.update(hunger=40,inventory={"carrot":1})
        self.o["foods"]=[food()]
        self.refresh()
        raw=Forager("buddy2").patch(self.r,20)
        self.assertFalse(raw["cancel_task_ids"])
        self.assertEqual(self.run_next(),"eat")
        self.o["foods"]=[]
        self.b["inventory"]={}
        self.assertIsNone(self.run_next())
        found(self.o)
        self.assertEqual(self.run_next(),"collect")
        self.r["interaction"]["goal"]="等我拿浆果"
        self.assertIsNone(self.run_next())

    def test_first_meal_requires_our_own_new_empty_pot(self):
        self.o["places"].update(home=dict(id="home:2",x=1,z=2),buildings=[self.building])
        self.o["capabilities"].append("cook_meal")
        self.o["recipes"]["cookpot"]=recipe("cookpot",dict(cutstone=3,twigs=6,charcoal=6),ready=True,placement=True)
        self.b["inventory"].update(cutstone=3,twigs=8,charcoal=6,berries=5,meat=1)
        self.refresh()
        actor=Forager("buddy2")
        client=SimpleNamespace(pending=None,rpc=AsyncMock(return_value={"accepted":True}),handled={},finished={})
        self.assertTrue(asyncio.run(actor.step(client,self.s)))
        task=client.rpc.call_args.kwargs["board"]["assignments"]["buddy2"]["tasks"][0]
        self.assertEqual(task["target"]["prefab"],"cookpot")
        self.live.append(dict(task,status="done"))
        pot=dict(id="building:93",status="observed",prefab="cookpot",x=2,z=3,arrived=True)
        self.o["places"]["buildings"].append(pot)
        fixture=dict(building_id=pot["id"],prefab="cookpot",phase="closed",items=[],contents_known=True)
        self.o["camp_work"]=dict(available=True,fixtures=[fixture],
                                 meals=[dict(product="meatballs",ingredients=["berries"]*3+["meat"])])
        self.refresh()
        self.assertIsNone(self.run_next())  # Fresh controller cannot infer who placed the pot.
        now=actor.build_after+1
        self.assertIsNone(actor.patch(self.r,now,restricted={"cook_meal"}))
        meal=actor.patch(self.r,now)
        self.assertEqual(meal["tasks"][0]["target"]["product"],"meatballs")
        fixture["items"]=[dict(prefab="berries",count=1)]
        self.assertIsNone(actor.patch(self.r,now))
        fixture["items"]=[]
        self.r["intent_version"]="manual"
        self.assertIsNone(actor.patch(self.r,now+2))

    def test_no_repeated_submission_or_cross_slot(self):
        self.refresh()
        client=SimpleNamespace(pending=None,rpc=AsyncMock(return_value={"accepted":True}),handled={},finished={})
        builder=Forager("buddy2")
        self.assertTrue(asyncio.run(builder.step(client,self.s)))
        self.assertFalse(asyncio.run(builder.step(client,self.s)))
        self.assertEqual(client.rpc.call_count,1)
        self.assertEqual(list(client.rpc.call_args.kwargs["board"]["assignments"]),["buddy2"])
        self.assertIsNone(Forager("buddy1").patch(self.a,123))

if __name__=="__main__":unittest.main()
