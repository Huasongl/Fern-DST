"""Day 12. Food arrived while a pre-delivery planning turn was still pending."""
import asyncio
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from executor.team_runner import field_meal
from team_capabilities.food.buddy_kitchen import urgent_supper
from team_capabilities.planning.model_backend import normalize_task_arguments
from .test_duo_meal_rescue import row


def dinner():
    r = row("wathgrithr", 0, 2.34)
    r.update(ready=True, version=9, intent_version=2,
             household=dict(world_id="farm", members=dict(buddy4=dict(verified=True),
                            buddy1=dict(verified=True)), alerts=dict(buddy4="先解决口粮")))
    r["interaction"].update(enabled=True, goal="自主生存")
    o = r["observation"]
    o["buddy"].update(guid=100, health=139, sanity=23, sanity_max=120, hunger_max=120,
                      inventory=dict(monstermeat=1, berries_juicy=3), in_light=True)
    o["world"].update(phase="dusk", day=12, time=.72, seconds_until_next_phase=41)
    o["capabilities"] += ["cook_meal", "visit_building"]
    pot = dict(id="building:70", prefab="cookpot", x=4, z=0, arrived=False, status="observed")
    dish = dict(product="meatballs", ingredients=["monstermeat"]+["berries_juicy"]*3, cook_seconds=15)
    fixture = dict(building_id=pot["id"], prefab="cookpot", phase="closed", contents_known=True, items=[])
    o.update(buddy_id="buddy4", version=1, recipes={}, equipment=[], nearby=[], work_targets=[],
             places=dict(home=dict(id="home:1", x=3, z=1), buildings=[pot]),
             enemies=[dict(prefab="crow", hostile=False, distance=15)],
             foods=[dict(prefab="monstermeat", count=1, freshness="fresh",
                         health_delta=-20, sanity_delta=-15, hunger_delta=18.75)],
             refueling=dict(targets=[dict(prefab="firepit", lit=True, distance=.9)]),
             camp_work=dict(available=True, fixtures=[fixture], meals=[dish]))
    return r


class Supper(TestCase):
    def test_day12_refuel_then_roast_before_leaving_for_quarry(self):
        o = dinner()["observation"]
        o["buddy"].update(hunger=26, health=166, sanity=38, inventory=dict(monstermeat=1,log=1,cutgrass=3))
        o["capabilities"].append("refuel")
        pit = o["refueling"]["targets"][0]
        pit.update(lit=False,building_id="building:108785")
        o["places"]["buildings"].append(dict(id=pit["building_id"],prefab="firepit",status="observed"))
        def step():
            return field_meal(o,[],100,None,0,has_teammates=True)
        op, args = step()
        self.assertEqual((op,args["fuel_prefab"],args["building_id"]),("refuel","log",pit["building_id"]))
        pit["lit"]=True
        op, args = step()
        self.assertEqual((op,args["prefab"],args["roast_nearby"]),("eat","monstermeat",True))
        o["buddy"]["inventory"]["berries_juicy"]=3
        self.assertIsNone(step())
        o["camp_work"]["fixtures"][0].update(phase="cooking")
        self.assertEqual(step()[1]["prefab"],"monstermeat")

    def test_day12_no_raw_bite_or_reserved_meal(self):
        for case in ("dark","reserved","low","hurt","stale","flee","cold_fire","pot","missing","transfer"):
            with self.subTest(case=case):
                o = dinner()["observation"]
                b=o["buddy"]
                b.update(sanity=38)
                tasks=[]
                if case!="pot": b["inventory"].pop("berries_juicy")
                if case=="dark": b["in_light"]=False
                if case=="low": b["sanity"]=29
                if case=="hurt": b["health"]=10
                if case=="reserved": tasks=[dict(status="ready",target=dict(type="cook_meal",ingredients=["monstermeat"]))]
                if case=="transfer": tasks=[dict(status="blocked",target=dict(type="give_buddy",prefab="monstermeat"))]
                if case=="stale": o["foods"][0]["freshness"]="stale"
                if case=="missing": o["foods"]=[]
                if case=="flee": o["escape"]=True
                if case=="cold_fire": o["refueling"]["targets"][0]["lit"]=False
                self.assertIsNone(field_meal(o,tasks,100,None,0,has_teammates=True))

    def test_day12_distant_return_does_not_block_local_fire_and_bite(self):
        o=dinner()["observation"]
        o["buddy"].update(hunger=9, sanity=38, inventory=dict(monstermeat=1,cutgrass=3,log=1))
        o["places"]["buildings"]=[]
        o["refueling"]["targets"]=[]
        o["world"]["phase"]="day"
        tasks=[dict(status="ready",target=dict(type="visit_building")),
               dict(status="blocked",target=dict(type="eat",prefab="cookedmonstermeat"))]
        def step():
            return field_meal(o,tasks,100,None,0,has_teammates=True,skip=(9,))
        self.assertIsNone(step())
        o["capabilities"].append("work")
        o["equipment"]=[dict(usable=True,equipped=True,tools=["CHOP"])]
        o["work_targets"]=[dict(guid=6,prefab="evergreen",distance=2,x=2,z=0,work="CHOP",products=["log"])]
        self.assertEqual(step()[0],"work")
        o["nearby"]=[dict(kind="pickup",guid=i,product="log",can_take=True,x=2,z=0,distance=2) for i in (9,10)]
        self.assertEqual(step(),("collect",dict(target_guid=10)))
        o["buddy"]["inventory"]["log"]=2
        o["recipes"]["campfire"]=dict(supported=True,ready=True,placement=True)
        self.assertEqual(step()[0],"place")
        o["refueling"]["targets"]=[dict(prefab="campfire",lit=True,distance=2)]
        op,args=step()
        self.assertEqual((op,args["prefab"],args["roast_nearby"]),("eat","monstermeat",True))
        o["buddy"].update(hunger=0,sanity=27.5)
        self.assertTrue(step()[1]["roast_nearby"])
        o["buddy"]["health"]=2.8
        self.assertIsNone(step())

    def test_delivery_supersedes_only_the_old_diner_turn(self):
        from .test_buddy_autonomy import SnapshotClient, fern_client, load_config
        from .test_squad4_handoff_and_evening import make_squad4, sync_household
        rows = make_squad4()
        del rows["buddy3"]
        rows["buddy4"] = dinner()
        for slot, r in rows.items():
            r.update(review_reason=None, version="v1", intent_version=1)
            o = r["observation"]
            o.update(owner=dict(guid=2), host_manager=slot=="buddy2")
            o["world"].update(world_id="farm", phase="dusk", day=12)
            o["buddy"].update(guid=int(slot[-1]))
        sync_household(rows)
        cfg = load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg["default_backend"] = dict(type="codex", session_mode="persistent")
        for entry in cfg["buddies"].values():
            entry.pop("backend", None)
        with (patch.object(fern_client, "load_config", return_value=cfg),
              patch.object(fern_client, "buddy_slots", return_value=list(rows)),
              patch.object(fern_client.work, "buddy_slots", return_value=list(rows))):
            client = fern_client.with_foraging(SnapshotClient)(rows)
            client.roles.take = AsyncMock(return_value=set())
            client.external_backend = object()
            client.individual.active = {k: SimpleNamespace(cancel=Event()) for k in rows}
            asyncio.run(client.rpc("get_planning_state"))
            self.assertTrue(client.individual_enabled)
            self.assertEqual(set(client.submitted), {"buddy4"})
            self.assertEqual([t["target"]["type"] for t in client.submitted["buddy4"]["tasks"]],
                             ["cook_meal", "eat"])
            self.assertEqual([k for k,v in client.individual.active.items() if v.cancel.is_set()], ["buddy4"])

    def test_actual_native_sequence(self):
        r = dinner()
        o = r["observation"]
        runtime = CompanionTasks()
        plan = validate_plan(urgent_supper(r, "buddy4", ()), r)
        cook, eat = plan["tasks"]
        self.assertEqual(eat["depends_on"], [cook["id"]])
        runtime.adopt(plan, o)
        self.assertEqual(runtime.next_action(o)[1], "visit_building")
        o["places"]["buildings"][0]["arrived"] = True
        fixture = o["camp_work"]["fixtures"][0]
        for i in range(4):
            o["version"] += 1
            _, op, args = runtime.next_action(o)
            self.assertEqual(op, "cook_load")
            o["buddy"]["inventory"][args["prefab"]] -= 1
            fixture["items"].append(dict(slot=i+1, prefab=args["prefab"], count=1))
        o["version"] += 1
        o["foods"] = []
        self.assertEqual(runtime.next_action(o)[1], "start_meal")
        runtime.on_result(cook["id"], dict(op="start_meal", status="completed",
                          reason="pot_started", data=dict(cook_seconds=15)), o)
        fixture["phase"] = "unavailable"
        o["version"] += 1
        self.assertNotEqual(runtime.next_action(o)[1], "eat")
        fixture.update(phase="ready", product="meatballs")
        o["version"] += 1
        self.assertEqual(runtime.next_action(o)[1], "harvest_meal")
        runtime.on_result(cook["id"], dict(op="harvest_meal", status="completed",
                          reason="meal_harvested:meatballs", data=dict(product="meatballs")), o)
        o["version"] += 1
        self.assertNotEqual(runtime.next_action(o)[1], "eat")
        o["version"] += 1
        o["foods"] = [dict(prefab="meatballs", count=1, hunger_delta=62.5, sanity_delta=5, health_delta=3)]
        o["buddy"]["inventory"]["meatballs"] = 1
        _, op, args = runtime.next_action(o)
        self.assertEqual((op, args["prefab"], args["total_count"]), ("eat", "meatballs", 1))
        o["transfer_receipts"] = [dict(task_key=args["task_key"], count=1)]
        o["version"] += 1
        self.assertEqual(runtime.view(o)["status"], "completed")

    def test_no_stealing_no_imaginary_meal(self):
        for field in ("delivery", "claimed", "missing", "reserved", "stale", "alarm",
                      "player", "dark", "blocked", "low_health", "escape", "unverified", "busy"):
            with self.subTest(field=field):
                r = dinner()
                o, h = r["observation"], r["household"]
                if field == "delivery":
                    h["transfers"] = [dict(sender="buddy1", recipient="buddy4")]
                elif field == "claimed":
                    h["members"]["buddy1"]["jobs"] = [dict(kind="cook_meal", building_id="building:70")]
                elif field == "missing":
                    o["buddy"]["inventory"]["berries_juicy"] = 2
                elif field == "reserved":
                    h["members"]["buddy4"]["reserved"] = dict(berries_juicy=1)
                elif field == "stale":
                    o["foods"][0]["freshness"] = "stale"
                elif field == "alarm":
                    o["enemies"][0]["targeting_buddy"] = True
                elif field == "player":
                    r["interaction"]["instruction"] = "wait"
                elif field == "dark":
                    o["buddy"]["in_light"] = False
                elif field == "blocked":
                    o["camp_work"]["fixtures"][0]["contents_known"] = False
                elif field == "low_health":
                    o["buddy"]["health"] = 20
                elif field == "escape":
                    o["escape"] = dict(active=True)
                elif field == "unverified":
                    o["camp_work"]["meals"] = []
                elif field == "busy":
                    r["active_task_id"] = "other"
                self.assertIsNone(urgent_supper(r, "buddy4", ()))

    def test_only_roast_with_real_flame_and_margin(self):
        r = dinner()
        o = r["observation"]
        o["buddy"].update(sanity=45, health=22)
        plan = validate_plan(urgent_supper(r, "buddy4", ()), r)
        runtime = CompanionTasks()
        runtime.adopt(plan, o)
        _, op, args = runtime.next_action(o)
        self.assertEqual((op, args["prefab"], args["roast_nearby"]), ("eat", "monstermeat", True))
        o["refueling"]["targets"][0]["lit"] = False
        self.assertIsNone(urgent_supper(r, "buddy4", ()))

    def test_preserve_scheduled_fire_and_do_not_repeat(self):
        r = dinner()
        task = dict(id="later", status="scheduled", target=dict(type="refuel"))
        r["current_task_board"] = dict(tasks=[task])
        r["household"]["members"]["buddy4"]["jobs"] = [dict(kind="refuel", status="scheduled")]
        board = urgent_supper(r, "buddy4", ())
        self.assertNotIn("later", board.get("cancel_task_ids", []))
        r["current_task_board"]["tasks"].append(dict(board["tasks"][0], status="failed"))
        self.assertIsNone(urgent_supper(r, "buddy4", ()))

    def test_only_normalize_literal_disabled_search(self):
        for value in (False, True, 0, None):
            task = dict(type="eat", prefab="meatballs", count=1, allow_search=value)
            plan = dict(assignments=dict(buddy4=dict(tasks=[task])))
            self.assertEqual(normalize_task_arguments(plan), value is False)
            self.assertEqual("allow_search" in task, value is not False)

    def test_restrictions_and_existing_food_win(self):
        r = dinner()
        for denied in ({"eat"}, {"cook_meal"}):
            self.assertIsNone(urgent_supper(r, "buddy4", denied))
        r["observation"]["buddy"]["inventory"]["meatballs"] = 1
        self.assertIsNone(urgent_supper(r, "buddy4", ()))
