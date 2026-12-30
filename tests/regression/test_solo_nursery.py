"""Exercise the solo dispatcher, board contract and native job selection together."""
import time
import unittest

from executor.team_runner import nearby_loot
from . import test_solo_storage as fixtures


class SoloNursery(unittest.TestCase):
    def setUp(self):
        t=self.t=fixtures.SoloStorage()
        t.setUp()
        self.f,self.bag,self.o=t.f,t.bag,t.o
        t.o["places"]["buildings"].append(dict(id="building:12",prefab="cookpot",status="observed",x=2,z=1))
        t.o["capabilities"]+=["deploy","fertilize"]
        self.n=dict(full=True,plants={},barren={})
        t.o["farm"].update(solo_bin_count=0,nursery=self.n)
        t.b.update(free_slots=7,temperature=30)

    def patch(self,prefab):
        self.t.b["position"]["x"]=75
        self.o["farm"]["near_home"]=False
        self.n["full"]=False
        self.bag["shovel"]=1
        self.o["equipment"].append(dict(prefab="shovel",guid=98,tools=["DIG"],usable=True,equipped=True))
        self.o["work_targets"]=[dict(prefab=prefab,products=["dug_"+prefab],wild_ready=True,
             x=76+i,z=0,distance=i+1,work="DIG",guid=i+51) for i in range(3)]

    def test_staged_batches_stop_until_fertilized(self):
        self.patch("berrybush")
        for stock,barren,carried in [(0,0,4),(5,0,4),(10,0,9)]:
            self.n.update(plants={"berrybush":stock},barren={"berrybush":barren})
            self.bag["dug_berrybush"]=carried
            self.assertEqual(self.f.plan()["count"],carried+1)
            self.assertEqual(self.f.action(),("work",dict(target_guid=51,work="DIG",nursery=True)))
            self.bag["dug_berrybush"]+=1
            self.assertEqual(self.f.plan()["type"],"move_to")
        self.bag.pop("dug_berrybush")
        for stock,barren in [(5,1),(10,1),(20,0)]:
            self.n.update(plants={"berrybush":stock},barren={"berrybush":barren})
            self.assertNotIn("dig_guid",self.f.plan() or {})

    def test_only_mature_patches_and_dusk_return(self):
        self.patch("grass")
        patch=self.o["work_targets"]
        patch[0]["wild_ready"]=False
        self.assertEqual(self.f.plan()["dig_guid"],52)
        patch[1]["wild_ready"]=False
        self.assertNotIn("dig_guid",self.f.plan() or {})
        self.bag["dug_grass"]=2
        self.o["world"]["phase"]="dusk"
        self.assertEqual(self.f.plan(),dict(type="move_to",x=0,z=0,arrival_radius=3))

    def test_half_fed_host_can_dig_close_patches_but_not_detour(self):
        self.patch("grass")
        self.t.b["hunger"]=85
        self.assertEqual(self.f.plan()["dig_guid"],51)
        self.t.b["position"]["x"]=68
        self.assertNotIn("dig_guid",self.f.plan() or {})
        self.bag["dug_grass"]=2
        self.o["world"]["phase"]="dusk"
        self.assertEqual(self.f.plan()["type"],"move_to")

    def test_rock_for_first_pot_before_digging(self):
        from .test_quarry_trip import ore
        self.patch("grass")
        self.f.f.pick()
        self.o["places"]["buildings"].pop()
        self.o["farm"]["has_supplies_bin"]=True
        self.o["work_targets"].append(ore(1))
        self.assertEqual(self.f.plan()["prefab"],"rocks")

    def test_loot_returns_root_then_harvest(self):
        self.patch("sapling")
        self.assertEqual(self.f.plan()["prefab"],"dug_sapling")
        self.o["nearby"]=[dict(product=p,prefab=p,kind="pickup",guid=i+1,
            can_take=True,distance=i+1,x=76+i,z=0) for i,p in enumerate(("twigs","dug_sapling","goldnugget"))]
        sweep=dict(work="DIG",products=("dug_sapling","twigs"),x=76,z=0,
                   until=time.monotonic()+10,left=3,seen=set())
        self.assertEqual(nearby_loot(self.o,sweep),2)
        sweep["seen"].add(2)
        self.assertEqual(nearby_loot(self.o,sweep),1)
        self.o["escape"]={"status":"active"}
        self.assertIsNone(nearby_loot(self.o,sweep))

    def test_charcoal_workers_can_replace_a_measured_low_torch_before_dusk(self):
        from team_capabilities.survival.buddy_sanitation import should_craft_item
        for name in ("wendy", "wickerbottom", "winona"):
            torch = dict(prefab="torch", guid=11, usable=True, fuel_percent=.059)
            obs = dict(buddy=dict(prefab=name, inventory=dict(torch=1)),
                       equipment=[torch], capabilities=["ignite_tree"],
                       world=dict(phase="day", season="autumn"))
            with self.subTest(name=name):
                self.assertTrue(should_craft_item(obs, "torch")["allow"])
                torch["fuel_percent"] = .82
                self.assertFalse(should_craft_item(obs, "torch")["allow"])
                del torch["fuel_percent"]
                self.assertFalse(should_craft_item(obs, "torch")["allow"])

    def test_duo_wicker_uses_actual_character_and_owner(self):
        from copy import deepcopy
        from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster
        peer = deepcopy(self.f.f.row)
        obs = peer["observation"]
        obs.update(buddy_id="buddy2", host_manager=False)
        obs["buddy"].update(prefab="wickerbottom", guid=999)
        rows = {**self.f.f.rows, "buddy2":peer}
        cfg = for_roster(DEFAULT_CONFIG, rows)
        self.assertTrue(cfg["duo_wendy"])
        self.assertEqual(cfg["buddies"]["buddy2"]["character"], "wickerbottom")
        obs["owner"] = {"guid": 9999}
        self.assertFalse(for_roster(DEFAULT_CONFIG, rows).get("duo_wendy"))

    def test_duo_wicker_host_routes_skills_by_prefab_and_checks_ownership(self):
        from copy import deepcopy
        from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster
        from team_capabilities.planning.model_backend import duo_guide, BASE
        rows = {key:deepcopy(self.f.f.row) for key in ("buddy1", "buddy2")}
        for i, (key, prefab) in enumerate(zip(rows, ("wendy", "wickerbottom")), 1):
            obs = rows[key]["observation"]
            obs.update(buddy_id=key, host_manager=i==2, owner={"guid":2})
            obs["buddy"].update(prefab=prefab, guid=i, name="same")
        cfg = for_roster(DEFAULT_CONFIG, rows)
        self.assertEqual(cfg["duo_host"], "buddy2")
        self.assertEqual(cfg["buddies"]["buddy1"]["character"], "wendy")
        self.assertEqual(cfg["buddies"]["buddy2"]["character"], "wickerbottom")
        ctx = dict(members=rows, request_ids=["buddy2"])
        self.assertIn("薇克巴顿", duo_guide(ctx, BASE))
        self.assertNotIn("# 温蒂与阿比盖尔", duo_guide(ctx, BASE))
        ctx["request_ids"] = ["buddy1"]
        self.assertIn("阿比盖尔", duo_guide(ctx, BASE))
        obs = rows["buddy1"]["observation"]
        obs["owner"]["guid"] = 100
        self.assertFalse(for_roster(DEFAULT_CONFIG, rows).get("duo_wendy"))
        obs["owner"]["guid"] = 2
        obs["host_manager"] = True
        self.assertFalse(for_roster(DEFAULT_CONFIG, rows).get("duo_wendy"))
        obs["buddy"]["prefab"] = "wilson"
        self.assertEqual(duo_guide(ctx, BASE), "")

    def test_duo_host_plants_after_pot_and_yields_to_peer(self):
        from copy import deepcopy
        from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster
        peer = deepcopy(self.f.f.row)
        obs = peer["observation"]
        obs.update(buddy_id="buddy2", host_manager=False)
        obs["buddy"].update(prefab="wilson", guid=999, inventory={"torch":1})
        self.f.f.rows["buddy2"] = peer
        self.f.cfg = for_roster(DEFAULT_CONFIG, self.f.f.rows)
        self.assertTrue(self.f.cfg["duo_wendy"])
        self.assertFalse(self.f.cfg["shared_codex_planner"])
        self.bag["dug_berrybush"]=4
        self.n["site"]=dict(prefab="dug_berrybush",x=9,z=2.25)
        self.assertEqual(self.f.plan()["type"], "deploy")
        peer["current_task_board"]=dict(tasks=[dict(id="peer",status="ready",target=dict(type="deploy"))])
        self.assertNotEqual((self.f.plan(now=112) or {}).get("type"), "deploy")

    def test_night_plant_store_then_day_retrieve(self):
        self.o["world"]["phase"]="night"
        fire=dict(prefab="firepit",distance=2,lit=True,fuel_percent=.8)
        self.o["refueling"]={"targets":[fire]}
        self.bag["dug_berrybush"]=4
        self.n["site"]=dict(prefab="dug_berrybush",x=7,z=0)
        self.assertEqual(self.f.plan()["type"],"deploy")
        self.assertTrue(self.f.action()[1]["nursery"])
        fire["fuel_percent"]=.1
        self.assertNotEqual((self.f.plan() or {}).get("type"),"deploy")
        fire["fuel_percent"]=.8
        self.t.store()
        self.o["farm"].update(supplies_bins=[11],solo_bin_count=1)
        del self.n["site"]
        self.assertNotEqual((self.f.plan() or {}).get("type"),"deposit")
        self.n["lit_bins"]=[11]
        self.assertEqual(self.f.plan()["count"],4)
        self.assertEqual(self.f.action()[0],"deposit")
        self.t.store(dug_berrybush=self.bag.pop("dug_berrybush"))
        self.o["world"]["phase"]="day"
        self.assertEqual(self.f.plan()["prefab"],"dug_berrybush")
        self.assertEqual(self.f.action()[0],"withdraw")

    def test_rot_first_then_collect_manure_when_needed(self):
        self.n.update(target=dict(guid=99,prefab="berrybush",x=8,z=1),
                      plants={"berrybush":2},barren={"berrybush":2})
        self.bag.update(spoiled_food=1,poop=1)
        self.assertEqual(self.f.plan()["plant_guid"],99)
        self.assertEqual(self.f.action(),("fertilize",dict(target_guid=99,fertilizer_prefab="spoiled_food",nursery=True)))
        del self.bag["spoiled_food"],self.bag["poop"]
        self.o["nearby"]=[dict(product="poop",prefab="poop",kind="pickup",distance=4,x=4,z=0,can_take=True,guid=91)]
        self.assertEqual(self.f.plan()["pickup_guid"],91)
        self.assertEqual(self.f.action(),("collect",dict(target_guid=91)))
        self.o["world"]["season"]="spring"
        self.o["perception"]=dict(pois=[dict(prefab="beefalo",x=5,z=0)])
        self.assertNotIn("pickup_guid",self.f.plan() or {})

    def test_known_herd_approach_does_not_leak_on_rollback(self):
        self.n.update(plants={"grass":3},barren={"grass":3})
        self.o["perception"]=dict(pois=[dict(prefab="beefalo",x=27,z=0)])
        self.t.b["position"]["x"]=16
        self.f.camp.nursery.observe(self.o)
        self.t.b["position"]["x"]=0
        self.o["perception"]={}
        self.assertEqual(self.f.plan()["x"],16)
        self.assertEqual(self.f.action()[0],"move")
        self.o["world"]["day"]-=1
        self.assertFalse((self.f.plan() or {}).get("x")==16)
        self.assertFalse(self.f.camp.nursery.places)

    def test_unavailable_census_winter_and_low_hunger(self):
        self.patch("grass")
        self.n.pop("plants")
        self.assertNotIn("dig_guid",self.f.plan() or {})
        self.n["plants"]={}
        self.o["world"]["season"]="winter"
        self.assertNotIn("dig_guid",self.f.plan() or {})
        self.o["world"]["season"]="autumn"
        self.t.b["hunger"]=15
        self.assertNotIn("dig_guid",self.f.plan() or {})
