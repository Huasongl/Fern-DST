"""Replays for the opening bill, partial-load pickup and native work targets."""
import unittest

from . import test_camp_projects as camp
from . import test_quarry_trip as quarry
from . import test_science_start as science
from . import test_production_shift as production
from team_capabilities.camp.buddy_supply import opening_exchange
from team_capabilities.camp.buddy_production_shift import opening_bill
from .test_production_rules import recipe


class OpeningTests(unittest.TestCase):
    def setUp(self):
        f=self.f=quarry.MineTrip()
        f.setUp()

    def test_combined_bill_and_intermediates_used_once(self):
        f=self.f
        f.run_trip()
        self.assertEqual(opening_bill(f.rows)["合计原料"],
                         dict(log=34,rocks=37,goldnugget=5,charcoal=6,twigs=6))
        f.bag.update(boards=3,cutstone=2,transistor=1,log=6)
        f.run_trip()
        self.assertEqual(opening_bill(f.rows)["仍缺原料"],
                         dict(log=18,rocks=28,goldnugget=3,charcoal=6,twigs=6))

    def test_built_buffered_and_actual_recipe(self):
        f=self.f
        o=f.rows["buddy2"]["observation"]
        o["places"]["buildings"]=[dict(prefab="researchlab",status="observed",x=0,z=0)]
        o["recipes"]["firepit"]=dict(recipe("firepit",placement=True),buffered=True)
        o["recipes"]["boards"]=recipe("boards",dict(log=3))
        f.run_trip()
        bill=opening_bill(f.rows)
        self.assertEqual(bill["待建"],["treasurechest","cookpot","researchlab2"])
        self.assertEqual(bill["合计原料"]["log"],21)
        self.assertEqual(bill["合计原料"]["rocks"],21)
        self.assertNotIn("researchlab2",o["recipes"])

    def test_mixed_world_and_pending_transfer(self):
        f=self.f
        f.run_trip()
        self.assertTrue(opening_bill(f.rows))
        f.r["household"]["transfers"]=[dict(sender="buddy3",recipient="buddy2")]
        self.assertFalse(opening_bill(f.rows))
        f.r["household"]["transfers"]=[]
        f.o["world"]["world_id"]="new"
        self.assertFalse(opening_bill(f.rows))

    def started(self):
        f=self.f
        f.rows["buddy2"]["observation"]["buddy"]["inventory"]["rocks"]=4
        f.trip.accepted(f.r,f.run_trip())
        f.bag.update(goldnugget=1,rocks=3)
        self.assertFalse(f.run_trip()["allow_search"])
        return f

    def test_no_timer_refresh_on_intermediate_gain(self):
        f=self.started()
        f.o["sampled_at"]+=110
        f.bag.update(goldnugget=2,rocks=6)
        self.assertEqual(f.run_trip()["type"],"inventory")
        f.o["sampled_at"]+=10
        self.assertEqual(f.run_trip()["type"],"return_home")

    def test_handoff_does_not_detour_to_another_patch(self):
        f=self.started()
        f.o["work_targets"]=[]
        peer=f.rows["buddy1"]["observation"]
        peer["buddy"]["position"]["x"]=98
        peer["work_targets"]=[dict(quarry.ore(4,100),distance=2)]
        self.assertEqual(f.run_trip()["type"],"return_home")

    def test_full_first_load_or_return_risk(self):
        f=self.started()
        f.bag.update(goldnugget=8,rocks=21)
        self.assertEqual(f.run_trip()["prefab"],"goldnugget")
        f.bag.update(goldnugget=19,rocks=40)
        self.assertEqual(f.run_trip()["count"],20)
        f.bag.update(goldnugget=20,rocks=40)
        self.assertEqual(f.run_trip()["type"],"return_home")
        f.bag.update(goldnugget=1,rocks=4)
        f.o["world"].update(seconds_until_next_phase=95)
        self.assertEqual(f.run_trip()["type"],"return_home")

    def test_shared_target_not_per_person(self):
        f=self.started()
        f.rows["buddy2"]["observation"]["buddy"]["inventory"].update(goldnugget=11,log=20)
        f.bag.update(goldnugget=8,rocks=37,log=15)  # Two other buddies carry 2 each.
        self.assertEqual(f.run_trip()["count"],9)
        bill=opening_bill(f.rows)
        self.assertEqual(bill["首趟待补"]["log"],1)
        self.assertEqual(bill["首趟待补"]["goldnugget"],1)
        self.assertNotIn("rocks",bill["首趟待补"])
        f.bag["goldnugget"]=9
        self.assertEqual(f.run_trip()["type"],"return_home")

    def test_third_day_shorter_window(self):
        f=self.f
        for r in f.rows.values():
            r["observation"]["world"]["day"]=3
        self.started()
        f.o["sampled_at"]+=35
        self.assertEqual(f.run_trip()["type"],"return_home")

    def test_guard_and_first_meal(self):
        f=self.f
        f.run_trip()
        bill=opening_bill(f.rows)
        self.assertEqual(bill["米妮战具用料"],dict(goldnugget=4,flint=2,twigs=2,rocks=2))
        self.assertEqual(bill["首锅肉丸待补"],{"肉":1,"浆果":3})
        guard=f.rows["buddy4"]["observation"]
        guard["equipment"]=[dict(prefab="spear_wathgrithr",usable=True)]
        guard["buddy"]["inventory"].update(rocks=2)
        f.bag.update(froglegs=2,berries=4)
        f.run_trip()
        bill=opening_bill(f.rows)
        self.assertEqual(bill["米妮随身仍缺"],dict(goldnugget=2))
        self.assertEqual(bill["首锅肉丸待补"],{"肉":0,"浆果":0})

    def prelab(self):
        f=production.Production()
        f.setUp()
        f.forest()
        for r in f.rows.values():
            o=r["observation"]
            o["world"].update(day=2,phase="day",seconds_until_next_phase=210)
            o["places"]["buildings"]=[]
            o["structures"]=[]
        f.s.b["inventory"].update(goldnugget=1,log=7,rocks=5)
        return f

    def test_prep_charcoal_before_lab(self):
        f=self.prelab()
        self.assertEqual(f.c.plan()["buddy3"],dict(type="ignite_tree",tree_guid=555))
        self.assertEqual(f.c.native("buddy3"),("ignite_tree",dict(tree_guid=555)))
        f.a["buddy"]["inventory"]["charcoal"]=6
        self.assertNotEqual(f.c.plan().get("buddy3",{}).get("type"),"ignite_tree")

    def test_first_return_uses_native_pit_then_cooker_before_chest(self):
        p=camp.ProjectTest()
        p.setUp()
        s=p.s
        for r in s.team.values():
            r["observation"]["world"]["day"]=3
        s.o["recipes"]["cookpot"]=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),
                                          placement=True,ready=True)
        s.b["inventory"].update(log=19,rocks=12,cutstone=3,charcoal=6,twigs=20)
        self.assertEqual(p.plan()["buddy2"]["prefab"],"firepit")
        s.o["places"]["buildings"].append(dict(id="building:90",prefab="firepit",x=1,z=2,status="observed"))
        s.b["inventory"].update(log=17,rocks=0)
        self.assertEqual(p.plan()["buddy2"]["prefab"],"cookpot")
        op,payload=p.native("buddy2")
        self.assertEqual((op,payload["recipe_id"]),("place","cookpot"))

    def test_real_router_exports_shared_trip(self):
        from team_capabilities.runtime.buddy_roles import Router
        from team_capabilities.perception.buddy_household import advice
        from tempfile import TemporaryDirectory
        f=self.f
        with TemporaryDirectory() as tmp:
            Router(tmp,cfg={}).update(f.rows,140)
        for k,row in f.rows.items():
            bill=advice(row["household"],k)["前五天工程估算"]
            self.assertEqual(bill["首趟目标"],dict(log=40,rocks=40,goldnugget=20,charcoal=6,twigs=16,flint=8))

    def test_loose_charcoal_before_ignition(self):
        f=self.prelab()
        f.a["nearby"]=[dict(guid=567,prefab="charcoal",kind="pickup",product="charcoal",
                            distance=2,x=62,z=0,can_take=True)]
        self.assertEqual(f.c.plan()["buddy3"]["pickup_guid"],567)

    def forest(self):
        f=science.ScienceTests()
        f.setUp()
        for o in f.obs.values():
            o["world"].update(day=1,seconds_until_next_phase=200)
        f.pos("buddy1",50)
        o=f.obs["buddy1"]
        o["equipment"]=[dict(prefab="axe",guid=131,usable=True,tools=["CHOP"],equipped=True)]
        o["work_targets"]=[dict(guid=i,x=51+i,z=0,distance=i+1,work="CHOP",products=["log"],
                                remaining=5,prefab="evergreen") for i in (1,2)]
        return f

    def test_batch_wood_while_ore_missing(self):
        f=self.forest()
        self.assertEqual(f.order()["buddy1"],dict(type="inventory",prefab="log",count=20,allow_search=False))
        f.bags["buddy1"]["log"]=8
        self.assertEqual(f.order(6)["buddy1"]["count"],20)
        f.bags["buddy2"].update(goldnugget=1,rocks=4)
        self.assertIn(f.order(11)["buddy1"]["type"],("move_to","return_home"))

    def test_single_tree_no_extra_batch(self):
        f=self.forest()
        f.obs["buddy1"]["work_targets"].pop()
        self.assertLess(f.order()["buddy1"]["count"],20)

    def test_guard_daylight_handoff_at_camp_only(self):
        f=self.forest()
        for k in f.obs:
            f.pos(k,0)
        f.bags["buddy2"].update(goldnugget=1,rocks=4)
        f.bags["buddy3"].update(goldnugget=8)
        f.bags["buddy4"].update(twigs=2,flint=2)
        f.order()
        hh=f.rows["buddy4"]["household"]
        hh["opening_bill"]=opening_bill(f.rows)
        self.assertEqual(opening_exchange(f.rows),{"buddy3":dict(type="give_buddy",
                         target_buddy_id="buddy4",prefab="goldnugget",count=2)})
        f.pos("buddy3",5)
        self.assertFalse(opening_exchange(f.rows))
        self.assertEqual(f.bags["buddy3"]["goldnugget"],8)

    def test_split_chest_materials_only_idle_courier_returns(self):
        p=camp.ProjectTest()
        p.setUp()
        s=p.s
        s.o["places"]["buildings"].append(dict(id="building:90",prefab="firepit",x=1,z=2,status="observed"))
        s.b["inventory"].update(log=0)
        for k,n,x in (("buddy1",10,54),("buddy3",8,-62)):
            o=s.team[k]["observation"]
            o["buddy"]["inventory"].update(log=n,torch=1)
            o["buddy"]["position"]["x"]=x
            o["places"]["home"]["arrived"]=False
        s.team["buddy3"]["active_task_id"]="collect"
        self.assertEqual(p.plan(),{"buddy1":dict(type="return_home",home_id="home:1")})
        self.assertEqual(s.b["inventory"]["log"],0)
        self.assertEqual(s.team["buddy1"]["observation"]["buddy"]["inventory"]["log"],10)
