"""Single host storage through the real dispatcher, contract and task executor."""
import asyncio
import unittest

from . import test_solo_kitchen
from .test_production_rules import recipe
from .test_warehouse import box


class SoloStorage(unittest.TestCase):
    def setUp(self):
        f = self.f = test_solo_kitchen.SoloKitchen()
        f.setUp()
        self.o, self.b, self.bag = f.o, f.b, f.bag
        self.b["position"]["x"] = 0
        self.o["capabilities"].append("storage")
        self.o.update(containers=[],farm=dict(near_home=True,team_storage=True,
            shared_supplies=True,solo_storage=True,has_seed_bin=False,has_supplies_bin=False))
        self.o["recipes"].update(boards=recipe("boards",dict(log=4),ready=True),
            treasurechest=recipe("treasurechest",dict(boards=3),placement=True,reason="ingredients_missing"))

    def store(self,**contents):
        self.o["farm"].update(has_supplies_bin=True,supplies_bin=11)
        self.o["containers"]=[box(11,**contents)]
        return self.o["containers"][0]

    def test_duo_separate_bin_registration(self):
        from team_capabilities.camp.buddy_warehouse import check_storage
        self.store()
        self.o["farm"].update(has_supplies_bin=False, supplies_bin=None)
        self.o["places"] = {"home":{"x":0,"z":0}}
        self.o["owner"] = {"guid":17}
        self.b.update(position={"x":0,"z":0}, inventory={"nitre":2})
        self.o["containers"][0].update(x=2,z=0,distance=2)
        peer = dict(owner={"guid":17},farm=dict(has_supplies_bin=True,supplies_bin=11))
        row = dict(interaction=dict(mode="autonomous"),observation=self.o,_duo_storage_peer=peer)
        move = dict(id="test",type="deposit",prefab="nitre",count=2,container_guid=11)
        check_storage(dict(tasks=[move]),row)
        for patch in (dict(count=3),dict(container_guid=22),dict(type="withdraw")):
            with self.assertRaises(ValueError):
                check_storage(dict(tasks=[dict(move, **patch)]),row)
        for change in (None, dict(peer,owner={"guid":18}),dict(peer,farm={})):
            with self.assertRaises(ValueError):
                check_storage(dict(tasks=[move]),dict(row,_duo_storage_peer=change))
        self.o["containers"][0]["busy"] = True
        with self.assertRaises(ValueError):
            check_storage(dict(tasks=[move]),row)

    def test_lua_duo_storage(self):
        try:
            from lupa.lua51 import LuaRuntime
        except ImportError:
            self.skipTest("requires Lua 5.1")
        LuaRuntime().execute("dofile('tests/regression/solo_storage.lua')")

    def test_home_trip_craft_then_native_place(self):
        self.b["position"]["x"]=75
        self.o["farm"]["near_home"]=False
        self.assertEqual(self.f.plan(),dict(type="move_to",x=0,z=0,arrival_radius=3))
        self.b["position"]["x"]=0
        self.o["farm"]["near_home"]=True
        for n in range(3):
            self.assertEqual(self.f.plan()["count"],n+1)
            self.assertEqual(self.f.action(),("craft",dict(recipe_id="boards")))
            self.bag.update(log=self.bag["log"]-4,boards=n+1)
        self.o["recipes"]["treasurechest"].update(ready=True,reason=None)
        self.assertEqual(self.f.plan()["prefab"],"treasurechest")
        self.assertEqual(self.f.action(),("place",dict(recipe_id="treasurechest",x=3,z=0,radius=4)))
        self.assertGreaterEqual(self.bag["log"],2)

    def test_supply_shortage_and_reserve(self):
        self.bag.update(log=13,axe=1)
        self.o["equipment"].append(dict(prefab="axe",guid=5,usable=True,tools=["CHOP"]))
        self.assertEqual(self.f.plan(),dict(type="inventory",prefab="log",count=14,allow_search=True))
        self.bag["log"]=2
        self.assertEqual(self.f.plan()["count"],8)
        self.assertNotEqual((self.f.plan(["work"]) or {}).get("prefab"),"log")

    def test_certified_deposit_then_resume_kitchen(self):
        self.store()
        self.bag.update(silk=5,nitre=3,froglegs=28,charcoal=2,monstermeat=8,abigail_flower=1)
        self.assertEqual(self.f.plan(),dict(type="deposit",prefab="nitre",count=3,container_guid=11))
        op,args=self.f.action()
        self.assertEqual((op,args["container_guid"],args["total_count"]),("deposit",11,3))
        del self.bag["nitre"]
        self.store(nitre=3)
        self.assertEqual(self.f.plan()["prefab"],"silk")
        del self.bag["silk"]
        self.store(nitre=3,silk=5)
        self.assertEqual(self.f.plan()["prefab"],"pickaxe")

    def test_loaded_host_submits_storage_board(self):
        self.store()
        self.b["free_slots"]=0
        self.bag.update(spidergland=2)
        self.assertEqual(self.f.plan()["type"],"deposit")
        actor=test_solo_kitchen.Forager("buddy1")
        self.assertTrue(asyncio.run(actor.step(self.f.client,{"members":self.f.f.rows},manager=True)))
        self.assertEqual(self.f.client.rpc.call_count,1)

    def test_no_new_board_stack_if_no_space(self):
        self.b["free_slots"]=0
        self.assertIsNone(self.f.plan())
        self.bag.update(boards=1)
        self.assertEqual(self.f.plan()["prefab"],"boards")

    def test_home_return_only_under_pack_pressure(self):
        self.store()
        self.b["position"]["x"]=75
        self.o["farm"].update(near_home=False,supplies_bin=None)
        self.bag.update(nitre=1)
        self.assertNotEqual((self.f.plan() or {}).get("type"),"move_to")
        self.b["free_slots"]=2
        self.assertEqual(self.f.plan()["type"],"move_to")

    def test_no_foreign_box_no_duplicate_no_busy_or_full(self):
        self.bag.update(nitre=2)
        self.o["containers"]=[box(12)]
        self.assertEqual(self.f.plan()["prefab"],"pickaxe")
        chest=self.store()
        for props in [dict(guid=12),dict(guid=11,busy=True),dict(busy=False,slot_count=1,
                      free_slots=0,items=[dict(prefab="silk",count=3,slot=1)])]:
            chest.update(props)
            self.assertEqual(self.f.plan()["prefab"],"pickaxe")
        self.o["containers"]=[]
        self.assertEqual(self.f.plan()["prefab"],"pickaxe")

    def test_no_override_and_no_permission_expansion(self):
        self.assertIsNone(self.f.plan(busy=["buddy1"]))
        for denied in ("craft","storage","place","structure"):
            self.assertNotEqual((self.f.plan([denied]) or {}).get("prefab"),"boards")
        self.store()
        self.bag.update(silk=3)
        self.assertNotEqual((self.f.plan(["deposit"]) or {}).get("type"),"deposit")
        self.o["farm"].pop("solo_storage")
        self.assertEqual(self.f.plan()["prefab"],"pickaxe")
        self.o["farm"]["solo_storage"]=True
        self.b["hunger"]=1
        self.assertIsNone(self.f.plan())

    def test_storage_after_pot_when_no_meal(self):
        self.o["places"]["buildings"].append(dict(id="building:12",prefab="cookpot",status="observed",x=2,z=1))
        self.store()
        self.bag.update(nitre=1)
        self.assertEqual(self.f.plan()["type"],"deposit")

    def test_multi_bin_and_loadout(self):
        first=self.store(silk=2)
        self.o["farm"].update(supplies_bins=[11,12],solo_bin_count=2)
        self.o["containers"].append(box(12,x=-2))
        first.update(slot_count=1,free_slots=0)
        first["items"][0]["room"]=2
        self.bag.update(silk=5,spear=1,abigail_flower=1)
        self.assertEqual(self.f.plan(),dict(type="deposit",prefab="silk",count=2,container_guid=11))
        first["items"][0]["room"]=0
        self.assertEqual(self.f.plan()["container_guid"],12)
        del self.bag["silk"]
        for p,keep in (("log",4),("cutgrass",8),("twigs",8),("flint",3)):
            self.bag[p]=keep+2
            self.assertEqual(self.f.plan(),dict(type="deposit",prefab=p,count=2,container_guid=12))
            self.bag[p]=keep
        self.o["containers"][1]=box(12,rocks=4)
        self.assertEqual(self.f.plan(),dict(type="withdraw",prefab="rocks",count=4,container_guid=12))
        self.assertEqual(self.f.action()[0],"withdraw")

    def test_expand_only_verified_full_bins(self):
        first=self.store(silk=2)
        first.update(slot_count=1,free_slots=0)
        self.bag.update(nitre=2)
        self.o["farm"].update(supplies_bins=[11],solo_bin_count=2)
        self.assertNotEqual(self.f.plan().get("prefab"),"boards")
        self.o["farm"]["solo_bin_count"]=1
        self.assertEqual(self.f.plan()["prefab"],"boards")
        self.bag["boards"]=3
        self.o["recipes"]["treasurechest"].update(ready=True,reason=None)
        job=self.f.plan()
        self.assertEqual(job["prefab"],"treasurechest")
        self.assertGreater((job["x"]-2)**2+job["z"]**2,job["radius"]**2)
        self.assertEqual(self.f.action()[0],"place")
