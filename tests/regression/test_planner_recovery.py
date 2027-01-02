"""Replay the day 13 mismatched actor and failed spear board without calling a model."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

from executor.board_contract import AssignmentIdentityError, validate_plan
from mcp_agent import external_backends as api
from team_capabilities.execution.planner_recovery import PlanningRecovery, survival_board
from team_capabilities.planning.model_backend import backend_class
from .test_buddy_autonomy import SnapshotClient, fern_client, load_config
from .test_trio_supper import dinner


def stranded(slot="buddy4", prefab="wathgrithr"):
    row = dinner()
    row.update(review_reason="search_or_prerequisite_blocked",
               current_task_board=dict(tasks=[dict(id="equip_spear_ready", title="战矛",
                   blocked_reason="action_failed:native_action_failed", status="blocked",
                   target=dict(type="equip", prefab="spear_wathgrithr"))]))
    o = row["observation"]
    o.update(buddy_id=slot, token="life", foods=[], refueling={}, enemies=[])
    o["buddy"].update(prefab=prefab, inventory={}, hunger=0, sanity=16.3, health=64,
                      position=dict(x=-396,z=-180))
    o["world"].update(phase="day", day=13, seconds_until_next_phase=55)
    o["places"]=dict(home=dict(id="home:1", x=-426, z=-94), buildings=[
        dict(id="building:108785", prefab="firepit", status="known", x=-430.33, z=-91.5)])
    return row


class RoleIsolation(TestCase):
    def test_simultaneous_launch_with_identical_windows_ticks(self):
        with TemporaryDirectory() as folder, patch("time.monotonic",return_value=1013668.5):
            def write(slot):
                cli=api.ExternalAgentBackend("agy", role=slot, memory_root=Path(folder))
                return cli._write_temp_file("agy_schema", ".json", json.dumps(api.team_plan_json_schema([slot])))
            slots=["buddy1","buddy2","buddy3","buddy4"]*3
            with ThreadPoolExecutor(4) as pool:
                files=list(pool.map(write,slots))
            self.assertEqual(len(set(files)),len(files))
            for slot, path in zip(slots,files):
                self.assertEqual(json.loads(path.read_bytes())["properties"]["assignments"]["required"], [slot])

    def test_only_bad_worker_restarted_no_relabel_or_extra_retries(self):
        backend = backend_class(api)("agy")
        backend.local.cfg = {}
        spec = dict(type="agy",model="test",effort="medium")
        ctx = dict(members={"buddy4":stranded()},request_ids=["buddy4"])
        affected=backend._get_delegate(spec,"companion_buddy4")
        peer=backend._get_delegate(spec,"companion_buddy1")
        affected._agy_worker = first = Mock()
        peer._agy_worker = other = Mock()
        def wrong(*args,**kwargs):
            return {"assignments":{"buddy1":{"reply":"错位","outcome":"blocked"}}}, "{}"
        def retry(*args,**kwargs):
            self.assertIsNone(affected._agy_worker)
            self.assertTrue(args[0].startswith("plan\n"))
            self.assertEqual(kwargs["schema"]["properties"]["assignments"]["required"],["buddy4"])
            return {"assignments":{"buddy4":{"reply":"我回营。","outcome":"reply"}}},"{}"
        def run():
            return backend._plan_group(ctx,spec,Event(),world_id="mock",slot_role="companion_buddy4")
        with (patch.object(backend,"_build_companion_prompt",return_value="plan"),
              patch.object(affected,"invoke") as call,
              patch("team_capabilities.observability.model_metrics.record")):
            call.side_effect=lambda *args, **kw: (wrong if call.call_count==1 else retry)(*args,**kw)
            self.assertEqual(run()["assignments"][0]["buddy_id"],"buddy4")
            first.close.assert_called_once()
            self.assertEqual(call.call_count,2)
            call.side_effect=wrong
            with self.assertRaises(AssignmentIdentityError):
                run()
            self.assertEqual(call.call_count,4)
            other.close.assert_not_called()
        peer.close()


class EmergencyFallback(TestCase):
    def test_all_characters_can_replace_stale_gear_after_failed_plans(self):
        for slot, character in zip(("buddy1","buddy2","buddy3","buddy4"),
                                   ("wendy","wickerbottom","wilson","wathgrithr")):
            r=stranded(slot,character)
            plan=survival_board(r,slot,())
            self.assertEqual(plan["cancel_task_ids"],["equip_spear_ready"])
            self.assertEqual(validate_plan(plan,r)["tasks"][0]["target"]["type"],"visit_building")
            o=r["observation"]
            o["nearby"]=[dict(kind="pickup",product="smallmeat",prefab="smallmeat",
                              guid=33,x=-396,z=-179,distance=1,can_take=True)]
            pickup=validate_plan(survival_board(r,slot,()),r)["tasks"][0]["target"]
            self.assertEqual(pickup["prefab"],"smallmeat")
            self.assertFalse(pickup["allow_search"])
            o["buddy"]["inventory"]=dict(meatballs=1)
            o["foods"]=[dict(prefab="meatballs",hunger_delta=62.5,health_delta=3,sanity_delta=5)]
            self.assertEqual(validate_plan(survival_board(r,slot,()),r)["tasks"][0]["target"]["type"],"eat")

    def test_failures_do_not_override_danger_orders_or_other_work(self):
        for key,change in [("interaction",dict(instruction="等我")),("interaction",dict(messages=["等我"])),
                           ("observation",dict(escape=dict(status="escaping"))),
                           ("observation",dict(action=dict(status="running"))),
                           ("buddy",dict(dead=True)),("buddy",dict(hunger=90)),
                           ("current_task_board",dict(residence_constraint=True)),
                           ("task",dict(at="night")),("task",dict(status="ready")),
                           ("task",dict(target=dict(type="give_buddy")))]:
            r=stranded()
            part={**r,"task":r["current_task_board"]["tasks"][0],"buddy":r["observation"]["buddy"]}[key]
            part.update(change)
            self.assertIsNone(survival_board(r,"buddy4",()), (key,change))
        self.assertIsNone(survival_board(stranded(),"buddy4",{"visit_building","return_home"}))

    def test_one_short_search_per_outage_even_when_board_changes(self):
        r = stranded()
        o = r["observation"]
        o.update(places={}, perception=dict(points=[dict(x=-397, z=-181)]))
        o["world"]["seconds_until_next_phase"] = 100
        o["capabilities"] = ["eat", "search", "collect"]
        rec = PlanningRecovery()
        plan = rec.board_for("buddy4", r, ())
        task = validate_plan(plan, r)["tasks"][0]
        self.assertEqual(task["target"]["type"], "explore")
        self.assertEqual(task["search_budget_seconds"], 10)
        rec.accepted("buddy4", r, plan)
        r.update(version="v2", current_task_board=dict(tasks=[]))
        rows = {"buddy4": r}
        rec.refresh(rows)
        self.assertIsNone(rec.board_for("buddy4", r, ()))
        rec.record(dict(members=rows), ["buddy4"], Event(), failed=False)
        rec.refresh(rows)
        self.assertIsNotNone(rec.board_for("buddy4", r, ()))

    def test_cancelled_stale_success_and_new_world(self):
        rec=PlanningRecovery()
        rows={"buddy4":stranded()}
        def offer(cancel,failed=True):
            rec.record(dict(members=rows),["buddy4"],cancel,failed)
            return rec.refresh(rows)
        cancel=Event()
        cancel.set()
        self.assertFalse(offer(cancel))
        self.assertFalse(offer(Event()))
        self.assertEqual(offer(Event()),{"buddy4"})
        self.assertFalse(offer(Event(),False))
        self.assertFalse(offer(Event()))
        rows["buddy4"]["observation"]["world"]["world_id"]="other"
        self.assertFalse(offer(Event()))

    def test_real_dispatch_cancels_only_stranded_actor(self):
        class FailedClient(SnapshotClient):
            def plan(self,*args):
                raise RuntimeError("planner offline")
        rows={"buddy4":stranded(),"buddy1":stranded("buddy1","wendy")}
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg["default_backend"]=dict(type="agy",session_mode="persistent")
        for entry in cfg["buddies"].values():
            entry.pop("backend",None)
        rows["buddy2"]=stranded("buddy2","wickerbottom")
        for slot,r in rows.items():
            r["observation"].update(owner=dict(guid=2),host_manager=slot=="buddy2")
            r["observation"]["buddy"]["guid"]=int(slot[-1])
        with (patch.object(fern_client,"load_config",return_value=cfg),
              patch.object(fern_client,"buddy_slots",return_value=list(rows)),
              patch.object(fern_client.work,"buddy_slots",return_value=list(rows))):
            client=fern_client.with_foraging(FailedClient)(rows)
            client.roles.take=AsyncMock(return_value=set())
            client.external_backend=object()
            client.individual.active={k:SimpleNamespace(cancel=Event()) for k in rows}
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    client.plan(dict(members=rows),["buddy4"],Event())
            asyncio.run(client.rpc("get_planning_state"))
            self.assertEqual(list(client.submitted),["buddy4"])
            self.assertEqual(client.submitted["buddy4"]["tasks"][0]["target"]["type"],"visit_building")
            self.assertEqual([k for k,v in client.individual.active.items() if v.cancel.is_set()],["buddy4"])
