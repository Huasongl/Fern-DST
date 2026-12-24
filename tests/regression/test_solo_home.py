"""Home, food and travel are distinct permissions for a solo managed host."""
import unittest

from . import test_solo_storage
from .test_production_rules import recipe
from team_capabilities.execution.buddy_forage import survival_step


class SoloHome(unittest.TestCase):
    def setUp(self):
        self.s = test_solo_storage.SoloStorage()
        self.s.setUp()
        self.f, self.o, self.b, self.bag = self.s.f, self.s.o, self.s.b, self.s.bag
        self.b.update(sanity_max=200,sanity=68,hunger=102)

    def legs(self):
        self.bag.update(froglegs=12)
        self.o["foods"]=[dict(prefab="froglegs",count=12,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        self.o["refueling"]=dict(targets=[dict(prefab="firepit",lit=True,distance=2,building_id="building:11")])

    def test_moderate_sanity_all_seasons_only_at_home(self):
        self.o["equipment"]=[]
        del self.bag["torch"]
        for season in ("autumn","winter","spring","summer"):
            self.o["world"]["season"]=season
            self.assertEqual(self.f.plan()["prefab"],"boards")
            self.assertEqual(self.f.action()[0],"craft")
            self.assertFalse(self.f.f.row["household"]["members"]["buddy1"]["available"])
        self.b["position"]["x"]=75
        self.assertIsNone(self.f.plan())
        self.b["position"]["x"]=0
        self.bag.update(log=2)
        self.assertIsNone(self.f.plan())

    def test_winter_chest_then_unload_at_dusk(self):
        self.o["world"].update(season="winter",phase="dusk")
        self.bag.update(boards=3,silk=4)
        self.o["recipes"]["treasurechest"].update(ready=True,reason=None)
        self.assertEqual(self.f.plan()["prefab"],"treasurechest")
        self.assertEqual(self.f.action()[0],"place")
        self.s.store()
        self.b.update(hunger=74)
        self.assertEqual(self.f.plan()["type"],"deposit")
        self.assertEqual(self.f.action()[0],"deposit")

    def test_low_risk_permission_never_leaves_camp_or_ignites(self):
        self.f.tree()
        self.b["position"]["x"]=75
        self.assertIsNone(self.f.plan())
        self.b["position"]["x"]=0
        self.bag.update(log=2)
        self.assertIsNone(self.f.plan())
        self.bag.update(rocks=9,charcoal=6)
        self.assertEqual(self.f.plan()["prefab"],"cutstone")

    def test_safety_and_active_orders_win(self):
        for field,value in (("freezing",True),("overheating",True),("temperature",6),
                            ("sanity",34),("health",20),("hunger",20)):
            before=dict(self.b)
            self.b[field]=value
            self.assertIsNone(self.f.plan(),field)
            self.b.clear()
            self.b.update(before)
        self.o["enemies"]=[dict(prefab="hound",hostile=True,distance=4)]
        self.assertIsNone(self.f.plan())
        self.o["enemies"]=[]
        self.o["world"]["phase"]="night"
        self.assertIsNone(self.f.plan())
        self.o["world"]["phase"]="day"
        self.f.f.row["active_task_id"]="manual"
        self.assertIsNone(self.f.plan())

    def test_roast_at_half_then_top_up_and_resume(self):
        self.legs()
        for hunger in (75,100,120):
            self.b["hunger"]=hunger
            self.assertEqual(self.f.plan(),dict(type="eat",prefab="froglegs",count=1))
            op,args=self.f.action()
            self.assertEqual(op,"eat")
            self.assertTrue(args["roast_nearby"])
        self.b["hunger"]=130
        self.assertEqual(self.f.plan()["prefab"],"boards")

    def test_food_before_science_no_forged_or_stale_meals(self):
        self.o["places"]["buildings"]=[]
        self.legs()
        self.b["hunger"]=75
        self.assertEqual(self.f.plan()["type"],"eat")
        self.assertIsNone(self.f.plan(["eat"]))
        self.o["foods"][0]["stale"]=True
        self.assertIsNone(self.f.plan())
        self.o["foods"][0].update(stale=False,container_guid=12)
        self.assertIsNone(self.f.plan())
        self.o["foods"][0].pop("container_guid")
        self.o["refueling"]={}
        self.assertIsNone(self.f.plan())

    def test_half_hunger_field_fire_obeys_timer_and_reserves(self):
        self.legs()
        self.o["places"]["buildings"]=[]
        self.o["refueling"]={}
        self.b["hunger"]=75
        self.o["recipes"]["campfire"]=recipe("campfire",dict(cutgrass=3,log=2),ready=True,placement=True)
        self.f.plan()
        row=self.f.f.row
        self.assertEqual(survival_step(row,"buddy1",set())[1]["prefab"],"campfire")
        self.assertNotEqual((survival_step(dict(row,_no_field_fire=True),"buddy1",set()) or ("",{}))[1].get("prefab"),"campfire")
        self.o["equipment"]=[]
        del self.bag["torch"]
        self.bag.update(cutgrass=3,twigs=2)
        self.assertNotEqual((survival_step(row,"buddy1",set()) or ("",{}))[1].get("prefab"),"campfire")
