"""Recheck each post-science step on the native adapter, without a running world."""
import unittest
from collections import Counter

from . import test_camp_projects as fixtures
from team_capabilities.camp.buddy_camp_dispatch import DEFAULTS, _low
from team_capabilities.camp.buddy_camp_projects import _shortage, project_stock
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import sync_household
from .test_warehouse import box


class Continuity(unittest.TestCase):
    def setUp(self):
        self.case = c = fixtures.ProjectTest()
        c.setUp()
        s = self.s = c.s
        self.bag = s.b["inventory"]
        self.r = s.o["recipes"]
        s.o["farm"]["has_supplies_bin"]=True
        self.r.update(
            cutstone=recipe("cutstone",dict(rocks=3),ready=True),
            transistor=recipe("transistor",dict(cutstone=1,goldnugget=2),reason="ingredients_missing"),
            cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),placement=True,reason="ingredients_missing"),
            researchlab2=recipe("researchlab2",dict(boards=4,cutstone=2,transistor=2),placement=True,
                                reason="ingredients_missing"))
        for row in s.team.values():
            row["observation"]["world"]["day"]=2

    def test_first_two_days_no_timer_and_no_repeat_pit(self):
        self.bag.update(rocks=12,log=4)
        self.assertEqual(self.case.plan()["buddy2"]["prefab"],"firepit")
        self.assertEqual(self.case.native("buddy2")[0],"place")
        self.s.o["places"]["buildings"].append(dict(prefab="firepit",status="unconfirmed",x=3,z=1))
        self.assertNotIn("buddy2",self.case.plan())

    def test_combined_bill_with_circuit_cutstone(self):
        projects=[(p,self.r[p]) for p in ("firepit","cookpot","researchlab2")]
        need=_shortage(projects,self.r,{})
        self.assertEqual((need["rocks"],need["goldnugget"],need["log"],need["cutstone"]),(33,4,18,7))
        reduced=_shortage(projects,self.r,dict(transistor=1,cutstone=1,boards=1,rocks=12))
        self.assertEqual((reduced["rocks"],reduced["goldnugget"],reduced["cutstone"]),(15,2,5))

    def test_missing_charcoal_does_not_block_second_lab(self):
        self.bag.update(rocks=12,boards=4,goldnugget=4)
        for expected in ("cutstone","transistor","cutstone","transistor","cutstone","cutstone"):
            self.r["transistor"]["ready"]=bool(self.bag.get("cutstone") and self.bag["goldnugget"]>=2)
            self.r["cutstone"]["ready"]=self.bag["rocks"]>=3
            action=self.case.plan()["buddy2"]
            self.assertEqual(action["recipe_id"],expected)
            self.assertEqual(self.case.native("buddy2"),("craft",dict(recipe_id=expected)))
            for ingredient in self.r[expected]["ingredients"]:
                self.bag[ingredient["prefab"]]-=ingredient["count"]
            self.bag[expected]=self.bag.get(expected,0)+1
        self.r["researchlab2"]["ready"]=True
        self.assertEqual(self.case.plan()["buddy2"]["prefab"],"researchlab2")
        self.assertEqual(self.case.native("buddy2")[0],"place")

    def test_approach_real_station_to_unlock_then_recheck(self):
        lab=self.s.o["places"]["buildings"][0]
        lab.update(arrived=False,x=5)
        self.r["researchlab2"]["reason"]="technology_or_unlock_required"
        self.bag.update(boards=4,cutstone=2,transistor=2)
        self.assertEqual(self.case.plan()["buddy2"],dict(type="visit_building",building_id=lab["id"]))
        lab.update(arrived=True)
        self.assertNotIn("buddy2",self.case.plan())
        self.r["researchlab2"].update(ready=True,reason="ready")
        self.assertEqual(self.case.plan()["buddy2"]["prefab"],"researchlab2")

    def test_miners_prefer_visible_rock_then_fund_transistors(self):
        self.s.a["work_targets"]=[dict(guid=411,prefab="rock1",work="MINE",products=["rocks"],remaining=3,
                                        x=-2,z=3,distance=3)]
        self.s.a["equipment"][0]["equipped"]=True
        t=self.case.plan()["buddy3"]
        self.assertEqual((t["prefab"],t["count"]),("rocks",self.s.a["buddy"]["inventory"].get("rocks",0)+1))
        self.assertEqual(self.case.native("buddy3"),("work",dict(work="MINE",target_guid=411)))
        self.s.a["work_targets"]=[]
        self.bag.update(rocks=33)
        t=self.case.plan()["buddy3"]
        self.assertEqual((t["prefab"],t["source_prefabs"],t["allow_search"]),("goldnugget",["rock2"],True))
        self.s.a["buddy"]["inventory"].update(goldnugget=4)
        self.assertEqual(self.case.plan()["buddy3"],dict(type="give_buddy",target_buddy_id="buddy2",prefab="goldnugget",count=4))

    def test_only_verified_bin_can_fund_second_lab(self):
        self.bag.pop("carrot")
        self.bag.pop("berries")
        self.bag.update(cutstone=4,boards=4)
        self.s.o["farm"].update(supplies_bin=170)
        self.s.o["containers"]=[box(170,goldnugget=4)]
        t=self.case.plan()["buddy2"]
        self.assertEqual(t,dict(type="withdraw",prefab="goldnugget",count=4,container_guid=170))
        self.assertEqual(self.case.native("buddy2")[0],"withdraw")
        self.s.o["farm"]["supplies_bin"]=175
        self.assertNotIn("buddy2",self.case.plan())

    def test_few_rocks_to_finish_pit_return_before_full_stack(self):
        self.bag.update(rocks=10,log=4)
        self.s.a["buddy"].update(position=dict(x=45,z=0),inventory=dict(rocks=2,torch=1))
        self.assertEqual(self.case.plan()["buddy3"]["type"],"return_home")
        self.s.a["buddy"]["position"]=dict(x=1,z=0)
        t=self.case.plan()["buddy3"]
        self.assertEqual((t["type"],t["count"],t["prefab"]),("give_buddy",2,"rocks"))

    def test_shared_mark_approach_then_require_fresh_mine_target(self):
        self.assertEqual(self.case.plan()["buddy3"]["prefab"],"rocks")
        for row in self.s.team.values():
            row["household"]["gold_sites"]=[dict(x=50,z=0)]
        self.case.d.plan(self.s.team,15,DEFAULTS)
        self.assertEqual(self.case.d.orders["buddy3"][1],dict(type="move_to",x=44,z=0,arrival_radius=2))
        self.s.a["buddy"]["position"]=dict(x=44,z=0)
        self.s.a["work_targets"]=[dict(guid=115,prefab="rock2",work="MINE",products=["rocks","goldnugget"],
                                      remaining=3,x=50,z=0,distance=6)]
        t=self.case.plan()["buddy3"]
        self.assertEqual((t["prefab"],t["allow_search"]),("goldnugget",False))

    def test_only_chop_already_burnt_trees(self):
        a=self.s.a
        a["equipment"]=[dict(prefab="axe",guid=1,usable=True,equipped=True,tools=["CHOP"])]
        a["work_targets"]=[dict(guid=2,prefab="evergreen",work="CHOP",products=["charcoal"],distance=3,x=-2,z=3)]
        self.assertEqual(self.case.plan()["buddy3"]["prefab"],"charcoal")
        self.assertEqual(self.case.native("buddy3"),("work",dict(work="CHOP",target_guid=2)))
        a["work_targets"][0]["products"]=["log"]
        self.assertNotEqual(self.case.plan().get("buddy3",{}).get("prefab"),"charcoal")

    def test_guard_and_rod_reservations_and_no_snapshot_mutation(self):
        s=self.s
        guard=s.team["buddy4"]
        stock=Counter(goldnugget=4,rocks=2,flint=2,twigs=2)
        self.assertFalse(project_stock(guard,stock))
        self.assertEqual(stock["goldnugget"],4)
        self.assertEqual(project_stock({"observation":s.a,"_reserve_rod_silk":{"silk":1}},
                                       Counter(silk=2,twigs=4)),Counter(silk=1,twigs=4))
        guard["observation"]["buddy"]["inventory"].update(stock)
        self.assertNotIn("buddy4",self.case.plan())
        self.r["tent"]=recipe("tent",dict(silk=6,twigs=4,rope=3),ready=True,placement=True)
        self.bag.update(silk=6,rope=3,twigs=10)
        s.r["_reserve_rod_silk"]=True
        self.assertNotIn("buddy2",self.case.plan())
        self.assertEqual(self.bag["silk"],6)
        self.bag["silk"]=8
        self.assertEqual(self.case.plan()["buddy2"]["prefab"],"tent")

    def test_urgent_fishing_reserved_after_science(self):
        s=self.s
        sync_household(s.team,10)
        observed=[]
        def reserve(occupied):
            observed.append(occupied)
            return {"buddy3"}
        self.assertNotIn("buddy3",self.case.d.plan(s.team,10,DEFAULTS,after_science=reserve))
        self.assertEqual(len(observed),1)
        self.assertIn("buddy3",self.case.d.plan(s.team,15,DEFAULTS))
        for title in ("护卫备战","核实猎场","外出找猎场","拾取猎获"):
            self.assertFalse(_low(dict(id="0_snack_test",title=title,target={"type":"explore"})))
