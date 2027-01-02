import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from executor.team_runner import idle_leg
from team_capabilities.combat.buddy_hunts import guard_loot
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.planning.food_handoff import trio_food_review
from team_capabilities.survival.trio_meals import first_meal, limit_search
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class FirstMeal(TestCase):
    def setUp(self):
        self.rows = make_squad4()
        del self.rows["buddy3"]
        # Match the simulated trio even when the local config defaults to two buddies.
        roster = patch("team_capabilities.execution.buddy_forage.buddy_slots", return_value=tuple(self.rows))
        roster.start()
        self.addCleanup(roster.stop)
        self.restricted = {k:set() for k in self.rows}
        for r in self.rows.values():
            r.update(version="v1",intent_version=1)
            o = r["observation"]
            o["buddy"].update(inventory={"torch":1},free_slots=2,in_light=True)
            o.update(foods=[],work_targets=[],equipment=[])
        self.hunter = self.rows["buddy4"]
        self.o = self.hunter["observation"]
        self.g = self.o["buddy"]
        self.g.update(hunger=33.2,hunger_max=120,health=200,health_max=200,free_slots=5)
        self.w = self.rows["buddy1"]["observation"]["buddy"]
        self.k = self.rows["buddy2"]["observation"]["buddy"]
        self.g["inventory"].update({f"spare{i}":1 for i in range(12)})
        self.legs = dict(guid=987,prefab="froglegs",product="froglegs",kind="pickup",
                         x=1,z=2,can_take=True,distance=1)
        sync_household(self.rows)
        trio_food_review(self.rows)

    def action(self,busy=()):
        return first_meal(self.rows,self.restricted,busy)

    def submit(self):
        key,target = self.action()
        self.rows[key]["_trio_meal"] = target
        client = SimpleNamespace(pending=False,local_routines=True,
                                 urgent_offers={key:{"肉食支援":target}},rpc=AsyncMock(return_value=dict(accepted=True)))
        asyncio.run(Forager(key).step(client,dict(members=self.rows)))
        client.rpc.assert_awaited_once()
        sent = client.rpc.await_args.kwargs["board"]["assignments"][key]
        self.assertEqual(sent["tasks"][0]["target"],target)
        return target

    def test_physical_capacity_and_claims(self):
        self.o["nearby"]=[self.legs]
        self.assertEqual(guard_loot(self.hunter,())["pickup_guid"],987)
        self.assertEqual(self.submit()["pickup_guid"],987)
        self.g["free_slots"]=0
        self.assertIsNone(guard_loot(self.hunter,()))
        self.assertIsNone(self.action())
        self.g["free_slots"]=5
        self.o["_team_claimed_guids"]=[987]
        self.assertIsNone(self.action())

    def test_idle_search_leaves_visible_food_enabled(self):
        self.o["capabilities"].append("search")
        self.o["perception"]["points"]=[dict(id="p1",x=0,z=-12)]
        self.assertIsNone(idle_leg(self.o,"buddy4",[],managed_hunter=True))
        self.o["nearby"]=[self.legs]
        self.assertEqual(idle_leg(self.o,"buddy4",[],managed_hunter=True)[0],"collect")

    def test_idle_pickup_checks_empty_slots_including_pack(self):
        self.o["nearby"]=[self.legs]
        self.g.update(items=[{}]*16,free_slots=0,pack_free_slots=2)
        self.assertEqual(idle_leg(self.o,"buddy4",[],managed_hunter=True)[0],"collect")
        self.g["pack_free_slots"]=0
        self.assertIsNone(idle_leg(self.o,"buddy4",[],managed_hunter=True))

    def test_lab_gardener_can_offer_verified_surplus_on_site(self):
        r=self.rows["buddy2"]
        self.k.update(hunger=95)
        self.k["inventory"]["meatballs"]=2
        r["observation"]["foods"]=[dict(prefab="meatballs",count=2,hunger_delta=62,
                                         health_delta=3,sanity_delta=5,freshness="fresh")]
        hh=sync_household(self.rows)
        self.assertIsNone(self.action())
        r["_lab_short_food"]=True
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy4",prefab="meatballs",count=1))
        self.assertIsNone(self.action({"buddy4"}))
        self.k["position"]["x"]=10
        self.assertIsNone(self.action())
        self.k["position"]["x"]=0
        hh["members"]["buddy2"]["available"]={}
        self.assertIsNone(self.action())

    def test_return_to_camp_with_verified_ration(self):
        self.w.update(position=dict(x=44,z=0),hunger=90)
        self.w["inventory"]["froglegs"]=1
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="return_home",home_id="home:1"))
        self.rows["buddy1"]["observation"]["world"]["phase"]="night"
        self.assertIsNone(self.action())

    def test_first_snapshot_meal_beats_unsent_planner_request(self):
        from pathlib import Path
        from unittest.mock import patch
        from .test_buddy_autonomy import SnapshotClient, fern_client, load_config
        self.w.update(position=dict(x=44,z=0),hunger=90)
        self.w["inventory"]["froglegs"]=1
        for slot,row in self.rows.items():
            row.update(review_reason=None)
            obs=row["observation"]
            obs.update(owner=dict(guid=2),host_manager=slot=="buddy2")
            obs["buddy"].update(guid=int(slot[-1]))
        sync_household(self.rows)
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg["default_backend"]={"type":"codex","session_mode":"persistent"}
        for entry in cfg["buddies"].values():
            entry.pop("backend",None)
        with (patch.object(fern_client,"load_config",return_value=cfg),
              patch.object(fern_client,"buddy_slots",return_value=list(self.rows)),
              patch.object(fern_client.work,"buddy_slots",return_value=list(self.rows))):
            client=fern_client.with_foraging(SnapshotClient)(self.rows)
            client.roles.take=AsyncMock(return_value=set())
            client.external_backend=object()
            asyncio.run(client.rpc("get_planning_state"))
            self.assertTrue(client.individual_enabled)
            self.assertEqual(client.submitted["buddy1"]["tasks"][0]["target"]["type"],"return_home")

    def test_verified_lone_prey_only(self):
        self.o["capabilities"]+=["combat","equip","search","move"]
        self.o["equipment"]=[dict(prefab=p,usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        self.hunter["household"]["hunt_marks"]=[]
        self.o["enemies"]=[dict(prefab="frog",guid=42,x=3,z=2,distance=3,health=100,hostile=False)]
        self.assertEqual(self.submit()["target_guid"],42)
        self.o["enemies"].append(dict(self.o["enemies"][0],guid=43))
        self.assertIsNone(self.action())

    def test_no_first_meal_on_player_message_or_cross_world(self):
        self.o["nearby"]=[self.legs]
        self.hunter["interaction"]["instruction"]="原地等"
        self.assertIsNone(self.action())
        self.hunter["interaction"]["instruction"]=None
        self.o["world"]["world_id"]="other"
        self.assertIsNone(self.action())

    def test_meat_once_only_within_reach(self):
        self.w["inventory"]["froglegs"]=1
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy4",prefab="froglegs",count=1))
        self.assertIsNone(self.action({"buddy4"}))
        self.g["inventory"]["froglegs"]=1
        self.assertIsNone(self.action())

    def test_carrot_for_nearby_gardener(self):
        self.k.update(hunger=20)
        self.g.update(hunger=14.375)
        self.g["inventory"]["carrot"]=1
        for row in self.rows.values():
            o=row["observation"]
            o["world"]["phase"]="night"
            o["refueling"]=dict(targets=[dict(lit=True,prefab="campfire",distance=2)])
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy2",prefab="carrot",count=1))
        self.k["in_light"]=False
        self.assertIsNone(self.action())
        self.k["in_light"]=True
        self.k["position"]["x"]=5
        self.assertIsNone(self.action())

    def test_recent_drop_recheck_expires(self):
        self.o["capabilities"].append("move")
        source=dict(product="froglegs",prefab="froglegs",x=16,z=2,age_seconds=6,available_when_seen=True)
        self.hunter["current_task_board"]["search_memory"]={"sources":[source]}
        self.assertEqual(self.action()[1]["type"],"move_to")
        source["age_seconds"]=25
        self.assertIsNone(self.action())

    def test_no_takeover_and_no_reserved_portion(self):
        self.w["inventory"]["froglegs"]=1
        hh=sync_household(self.rows)
        for key in ("buddy1","buddy4"):
            row=self.rows[key]
            row["interaction"]["messages"]=["player"]
            self.assertIsNone(self.action())
            row["interaction"]["messages"]=[]
            row["paused"]=True
            self.assertIsNone(self.action())
            row["paused"]=False
        hh["members"]["buddy1"]["reserved"]={"froglegs":1}
        self.assertIsNone(self.action())

    def test_bound_blind_hunt_and_berry_search_only(self):
        scout=dict(target=dict(type="explore",cells=16,stop_on_products=["meat","froglegs"]))
        walk=dict(target=dict(type="move_to",x=2,z=4))
        berry=dict(target=dict(type="inventory",prefab="berries_juicy",count=3),search_budget_seconds=12)
        plan=dict(tasks=[scout,walk,berry])
        limit_search(plan,self.hunter)
        self.assertEqual((scout["target"]["cells"],scout["search_budget_seconds"]),(4,18))
        self.assertNotIn("search_budget_distance",walk)
        self.assertNotIn("search_budget_distance",berry)
        self.k["hunger"]=40
        limit_search(plan,self.rows["buddy2"])
        self.assertEqual((berry["search_budget_distance"],berry["search_budget_seconds"],berry["target"]["count"]),(48,12,3))
        self.hunter["interaction"]["instruction"]="player"
        scout["target"]["cells"]=16
        limit_search(plan,self.hunter)
        self.assertEqual(scout["target"]["cells"],16)
