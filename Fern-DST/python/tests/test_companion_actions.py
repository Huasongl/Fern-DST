import asyncio
import copy
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_companion import state, TOKEN, FakePeer, ImmediateWorker
from executor.team_runner import CompanionAgent
from executor.companion_tasks import CompanionTasks, validate_board
from mcp_agent.companion_planner import validate_plan, request_plan, CompanionPlanner
from mcp_agent import planning_core
from mcp_server.companion_bridge import CompanionBridge
from mcp_server.companion_server import create_server
from transport.http_bridge import BridgeError


def recipe(identity="axe", *, placement=False, ready=True, count=1):
    return {"recipe_id": identity, "product": identity, "supported": True, "ready": ready, "placement": placement,
            "output_count": count, "ingredients": [], "reason": "ready" if ready else "ingredients_missing"}


def snapshot():
    observed = state()["companion"]
    observed["capabilities"] += ["recipes", "equip", "work", "craft", "place"]
    observed.update(recipes={"axe": recipe(), "researchlab": recipe("researchlab", placement=True)}, equipment=[], structures=[],
                    work_targets=[{"guid": 100, "prefab": "evergreen", "work": "CHOP", "products": ["log"], "remaining": 2, "distance": 2}])
    return observed


def board(*targets):
    return validate_board({"goal": "Follow request", "reply": "开始执行。", "tasks": [
        {"id": f"t{i}", "title": f"Task {i}", "target": target, "depends_on": [f"t{i-1}"] if i else []}
        for i, target in enumerate(targets)]}, 1)


class NativeBridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridge = CompanionBridge(TOKEN, clock=lambda: 0)
        self.state = state();self.state["companion"] = snapshot();self.seq = 0;self.exchange()
    def exchange(self, results=None):
        self.seq += 1
        return self.bridge.exchange({"token": TOKEN, "session_id": "local", "sequence": self.seq,
                                     "state": self.state, "results": results or []})
    def action(self, op, args):
        return self.bridge.action(op, self.bridge.observe()["observation_id"], args)

    def test_tomato_cook_requires_live_mod_capability(self):
        state = self.state["companion"]
        state["capabilities"].append("eat")
        args = dict(prefab="tomato", roast_nearby=True, total_count=1, task_key="tomato1")
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("eat", args)
        state["can_roast_produce"] = True
        self.exchange()
        self.action("eat", args)

    def test_bell_checks_host_and_current_animal_before_sending(self):
        s = self.state["companion"]
        cow = dict(guid=90, can_bind=True, can_release=False, can_attack=False)
        s.update(host_manager=True, owner=dict(guid=21), beefalo_hunt=dict(bell_guid=3, animals=[cow]),
                 enemies=[dict(prefab="beefalo",guid=90)])
        s["buddy"].update(prefab="wendy",guid=22)
        s["capabilities"] += ["beefalo_bell", "combat"]
        self.exchange()
        args = dict(bell_action="bind",target_guid=90)
        with self.assertRaises(BridgeError):
            self.action("beefalo_bell",args)
        s["buddy"]["guid"]=21
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("attack",dict(target_guid=90))
        with self.assertRaises(BridgeError):
            self.action("beefalo_bell",dict(args,bell_action="release"))
        with self.assertRaises(BridgeError):
            self.action("beefalo_bell",dict(args,target_guid=91))
        self.assertEqual(self.action("beefalo_bell",args)["op"],"beefalo_bell")

    def test_solo_wendy_farm_requires_verified_owner_and_live_option(self):
        s = self.state["companion"]
        s.update(buddy_id="buddy1", host_manager=True, is_self=False, owner={"guid": 21},
                 farm={"solo_storage": True, "options": [{"id": "pick_71"}]})
        s["buddy"].update(prefab="wendy", guid=22)
        s["capabilities"].append("farm_plot")
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("farm_plot", {"plot_id": "pick_71"})
        s["owner"]["guid"] = 22
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("farm_plot", {"plot_id": "pick_72"})
        self.assertTrue(self.action("farm_plot", {"plot_id": "pick_71"})["id"])

    def test_wicker_farm_plot_uses_live_offer_not_seat(self):
        s = self.state["companion"]
        s.update(buddy_id="buddy1", farm={"options": [{"id": "pick_71"}]}, is_self=False)
        s["buddy"]["prefab"] = "wickerbottom"
        s["capabilities"].append("farm_plot")
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("farm_plot", {"plot_id": "pick_72"})
        s["buddy"]["prefab"] = "wendy"
        self.exchange()
        with self.assertRaises(BridgeError):
            self.action("farm_plot", {"plot_id": "pick_71"})
        s["buddy"]["prefab"] = "wickerbottom"
        self.exchange()
        self.assertTrue(self.action("farm_plot", {"plot_id": "pick_71"})["id"])

    def test_work_and_equipment_must_be_offered_by_this_actor(self):
        with self.assertRaises(BridgeError): self.action("work", {"target_guid": 5, "work": "CHOP"})
        with self.assertRaises(BridgeError): self.action("work", {"target_guid": 100, "work": "MINE"})
        with self.assertRaises(BridgeError): self.action("equip", {"item_guid": 200})
        result = self.action("work", {"target_guid": 100, "work": "CHOP"})
        self.assertEqual(result["status"], "queued")

    def test_crafting_and_placement_are_separate_and_recheck_live_readiness(self):
        with self.assertRaises(BridgeError): self.action("craft", {"recipe_id": "researchlab"})
        with self.assertRaises(BridgeError): self.action("place", {"recipe_id": "researchlab", "x": float("nan"), "z": 0})
        self.state["companion"]["recipes"]["axe"]["ready"] = False;self.exchange()
        with self.assertRaises(BridgeError): self.action("craft", {"recipe_id": "axe"})
        self.assertEqual(self.action("place", {"recipe_id": "researchlab", "x": 0, "z": 0})["op"], "place")

    def test_query_data_survives_the_native_result_and_an_expired_query_releases_the_queue(self):
        result = self.action("recipes", {"recipe_id": "axe"})
        self.exchange([{"id": result["id"], "status": "completed", "revision": 1, "data": {"recipes": [recipe()], "total": 1}}])
        self.assertEqual(self.bridge.result(result["id"])["data"]["recipes"][0]["product"], "axe")
        another = self.action("recipes", {"query": "boards"});self.bridge.expire_query(another["id"])
        self.assertEqual(self.bridge.result(another["id"])["reason"], "recipe_query_timeout")
        self.assertIsNone(self.bridge.active)

    def test_old_servers_cannot_receive_new_actions_and_empty_lua_catalogues_normalize(self):
        self.state["companion"].update(capabilities=["collect"], recipes=[]);self.exchange()
        self.assertEqual(self.bridge.observe()["state"]["companion"]["recipes"], {})
        with self.assertRaisesRegex(BridgeError, "update"):
            self.action("craft", {"recipe_id": "axe"})


class NativeTaskTests(unittest.TestCase):
    def test_exact_recipe_lookup_is_not_a_build(self):
        o = snapshot()
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="query_recipe", recipe_id="icebox")), o)
        self.assertEqual(runtime.next_action(o)[1:], ("recipes", {"recipe_id":"icebox","limit":1}))
        data = {"total":1, "recipes":[recipe("axe")]}
        result = dict(op="recipes",status="completed",data=data)
        self.assertFalse(runtime.on_result("t0",result,o))
        data["recipes"] = [recipe("icebox",placement=True)]
        self.assertTrue(runtime.on_result("t0",result,o))
        self.assertEqual(runtime.next_action(o)[1],"completed")
        with self.assertRaises(ValueError):
            board(dict(type="query_recipe",recipe_id="../fake"))

    def test_prepare_only_verified_carried_rabbit(self):
        for ready, guid in ((False, 19), (True, 20), (True, 19)):
            o = snapshot()
            o["capabilities"].append("prepare_rabbit")
            o["buddy"]["inventory"] = {"rabbit": 1}
            o["camp_work"] = dict(rabbit_meal=dict(guid=guid, ready=ready))
            runtime = CompanionTasks()
            runtime.adopt(board(dict(type="prepare_rabbit", target_guid=19)), o)
            _, op, args = runtime.next_action(o)
            if not ready or guid != 19:
                self.assertEqual(op, "needs_replan")
                continue
            self.assertEqual((op,args), ("prepare_rabbit",dict(target_guid=19)))
            result = dict(status="completed", reason="rabbit_prepared", data=dict(target_guid=19, prefab="monstermeat"))
            self.assertFalse(runtime.on_result("t0", result, o))
            result["data"]["prefab"] = "smallmeat"
            self.assertTrue(runtime.on_result("t0", result, o))
            self.assertEqual(runtime.next_action(o)[1], "completed")

    def test_only_check_observed_ready_trap_in_daylight(self):
        for phase, ready, expected in (("night",True,False),("day",False,False),("dusk",True,True)):
            o = snapshot()
            o["world"] = dict(phase=phase)
            o["capabilities"].append("check_rabbit_trap")
            o["camp_work"] = dict(rabbit_traps=[dict(guid=19,ready=ready)])
            runtime = CompanionTasks()
            runtime.adopt(board(dict(type="check_rabbit_trap", target_guid=19)), o)
            _,op,args = runtime.next_action(o)
            if not expected:
                self.assertEqual(op,"needs_replan")
                continue
            self.assertEqual((op,args),("check_rabbit_trap",dict(target_guid=19)))
            self.assertTrue(runtime.on_result("t0",dict(status="completed",reason="rabbit_trap_checked"),o))
            self.assertEqual(runtime.next_action(o)[1],"completed")

    @staticmethod
    def meal_receipt(key="bite", status="completed"):
        return dict(status=status,reason="food_eaten",data=dict(task_key=key,count=1))

    def test_side_meal_coalesces_only_confirmed_berries_for_direct_meal(self):
        o = snapshot()
        o["capabilities"].append("eat")
        o["buddy"]["inventory"] = {"berries": 2}
        o["foods"] = [dict(prefab="berries",count=2)]
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="inventory",prefab="berries",count=3),
                            dict(type="eat",prefab="berries",count=3)), o)
        for key, result in (("other",self.meal_receipt()),("bite",self.meal_receipt(status="failed"))):
            runtime.credit_side_meal("berries",key,result)
        self.assertEqual(runtime.view(o)["ready_task_ids"], ["t0"])
        for _ in range(2):
            runtime.credit_side_meal("berries","bite",self.meal_receipt())
        self.assertEqual(runtime.view(o)["ready_task_ids"], ["t1"])
        _, op, args = runtime.next_action(o)
        self.assertEqual((op,args["total_count"]), ("eat",2))
        self.assertEqual(o["buddy"]["inventory"], {"berries":2})
        runtime.on_result("t1",dict(status="completed",reason="food_eaten",
                            data=dict(task_key=args["task_key"],count=2)),o)
        self.assertEqual(runtime.view(o)["status"],"completed")

    def test_side_meal_does_not_supply_an_unrelated_inventory_order(self):
        o = snapshot()
        o["buddy"]["inventory"] = {"berries": 2}
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="inventory",prefab="berries",count=3)), o)
        runtime.credit_side_meal("berries","bite",self.meal_receipt())
        self.assertEqual(runtime.view(o)["ready_task_ids"], ["t0"])

    def test_pending_field_fish_survives_matching_board_and_counts_once(self):
        from mcp_server.task_service import TaskService
        o = snapshot()
        o["capabilities"].append("eat")
        o["buddy"]["inventory"] = {"pondfish":1}
        o["foods"] = [dict(prefab="pondfish",count=1)]
        runtime = CompanionTasks()
        plan = runtime.adopt(board(dict(type="eat",prefab="pondfish",count=2)),o)
        actor = SimpleNamespace(plan=None,active=("a","field_meal","loose_pickup"),
                                side_meal=("a","pondfish","bite"),buddy_id="buddy1")
        TaskService.stop_changed_action(None,actor,{},plan)
        self.assertEqual(actor.active[0],"a")
        runtime.credit_side_meal("pondfish","bite",self.meal_receipt())
        _, op, args = runtime.next_action(o)
        self.assertEqual((op,args["total_count"]),("eat",1))
        self.assertTrue(args["roast_nearby"])
        receipt = self.meal_receipt(args["task_key"])
        runtime.on_result("t0",receipt,o)
        o["transfer_receipts"] = [receipt["data"]]
        self.assertEqual(runtime.view(o)["status"], "completed")


    def test_day11_two_potatoes_use_separate_idempotent_servings(self):
        o = snapshot()
        o["capabilities"].append("eat")
        o["buddy"].update(prefab="wickerbottom", inventory={"potato": 2}, hunger=28, sanity=72)
        o["foods"] = [dict(prefab="potato", count=2)]
        o["refueling"] = dict(targets=[dict(prefab="firepit", lit=True, distance=2.54)])
        rt = CompanionTasks()
        rt.adopt(board(dict(type="eat", prefab="potato", count=2)), o)
        _, op, first = rt.next_action(o)
        self.assertEqual((op, first["total_count"]), ("eat", 1))
        self.assertNotIn("roast_nearby", first)
        self.assertEqual(rt.next_action(o)[2]["task_key"], first["task_key"])
        receipt = self.meal_receipt(first["task_key"])
        rt.on_result("t0", receipt, o)
        o["transfer_receipts"] = [receipt["data"]]
        o["buddy"]["inventory"]["potato"] = o["foods"][0]["count"] = 1
        _, op, second = rt.next_action(o)
        self.assertEqual((op, second["total_count"]), ("eat", 1))
        self.assertNotEqual(second["task_key"], first["task_key"])
        rt.on_result("t0", self.meal_receipt(second["task_key"]), o)
        self.assertEqual(rt.view(o)["status"], "completed")

    def test_cooked_crop_is_an_explicit_choice(self):
        for crop in ("tomato", "potato"):
            o = snapshot()
            o["capabilities"].append("eat")
            o["buddy"]["inventory"] = {crop: 1}
            o["foods"] = [dict(prefab=crop, count=1)]
            for capable, cooked in ((True, False), (False, True), (True, True)):
                o["can_roast_produce"] = capable
                rt = CompanionTasks()
                rt.adopt(board(dict(type="eat", prefab=crop + ("_cooked" if cooked else ""), count=1)), o)
                _, op, args = rt.next_action(o)
                if cooked and not capable:
                    self.assertEqual(op, "needs_replan")
                else:
                    self.assertEqual((op, args["prefab"], bool(args.get("roast_nearby"))), ("eat", crop, cooked))

    def test_wicker_sanity_roasts_require_live_stock(self):
        for cap in ("green_cap", "blue_cap"):
            for role, fresh, health, allowed in (("wendy",1,100,False),("wickerbottom",0,100,False),
                                                  ("wickerbottom",1,30,False),("wickerbottom",1,31,True)):
                o = snapshot()
                o["capabilities"].append("eat")
                o.update(is_self=False, foods=[], library={"fresh_caps": {cap:fresh}})
                o["buddy"].update(prefab=role, health=health, inventory={cap:1})
                runtime = CompanionTasks()
                if cap == "green_cap":
                    with self.assertRaises(ValueError):
                        board(dict(type="eat",prefab=cap,count=1))
                else:
                    rescue = CompanionTasks()
                    rescue.adopt(board(dict(type="eat",prefab=cap,count=1)),o)
                    self.assertEqual(rescue.next_action(o)[1], "needs_replan")
                runtime.adopt(board(dict(type="eat",prefab=cap+"_cooked",count=1)),o)
                _, op, args = runtime.next_action(o)
                self.assertEqual(op, "eat" if allowed else "needs_replan")
                if allowed:
                    self.assertEqual(args["prefab"], cap)
                    self.assertTrue(args["roast_nearby"])
                    self.assertEqual(args["total_count"], 1)


    def test_pickaxe_resumes_after_torch_spent_twigs_without_skipping_followup(self):
        o = snapshot()
        o["recipes"]["pickaxe"] = recipe("pickaxe",ready=False)
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="inventory",prefab="pickaxe",recipe_id="pickaxe",count=1),
                            dict(type="inventory",prefab="flint",count=2)),o)
        self.assertEqual(runtime.next_action(o)[2]["reason"], "ingredients_missing")
        runtime.defer_task("t0","ingredients_missing")
        o["buddy"]["inventory"].update(flint=3,twigs=4)
        self.assertEqual(runtime.next_action(o)[1],"idle")
        o["recipes"]["pickaxe"] = recipe("pickaxe")
        self.assertEqual(runtime.next_action(o)[1:], ("craft",{"recipe_id":"pickaxe"}))
        o["buddy"]["inventory"].update(pickaxe=1,twigs=2,flint=1)
        self.assertEqual(runtime.view(o)["ready_task_ids"],["t1"])
        o["buddy"]["inventory"]["flint"]=2
        self.assertEqual(runtime.view(o)["status"],"completed")

    def test_recipe_readiness_does_not_override_action_failure(self):
        o = snapshot()
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="inventory",prefab="axe",recipe_id="axe",count=1)),o)
        runtime.defer_task("t0","action_failed:busy")
        self.assertEqual(runtime.next_action(o)[1],"idle")

    def test_field_roast_uses_original_eat_receipt_and_unlocks_next_job(self):
        from executor.team_runner import _field_meal_task
        observed = snapshot()
        observed["capabilities"] += ["eat"]
        observed["buddy"]["inventory"]["froglegs"] = 1
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="eat",prefab="froglegs",count=1),
                            dict(type="inventory",prefab="log",count=9)), observed)
        record = runtime.goals.records["t0"]
        record["transfer_key"] = "original"
        runtime.defer_task("t0","action_failed:need_lit_fire")
        args = dict(roast_nearby=True, total_count=1, task_key="new", prefab="meat")
        self.assertIsNone(_field_meal_task(runtime,args))
        args["prefab"] = "froglegs"
        self.assertEqual(_field_meal_task(runtime,args),"t0")
        self.assertEqual(args["task_key"],"original")
        runtime.clear_task_deferrals("t0")
        runtime.on_result("t0",dict(status="completed",reason="food_eaten",
                          data=dict(task_key=args["task_key"],count=1)),observed)
        self.assertEqual(runtime.next_action(observed)[0]["id"],"t1")
        self.assertIsNone(_field_meal_task(runtime,args))

    def test_log_goal_equips_then_chops_then_collects_before_completion(self):
        observed = snapshot();observed["equipment"] = [{"guid": 80, "prefab": "axe", "tools": ["CHOP"], "usable": True, "equipped": False}]
        runtime = CompanionTasks();runtime.adopt(board({"type": "inventory", "prefab": "log", "count": 2}), observed)
        self.assertEqual(runtime.next_action(observed)[1:], ("equip", {"item_guid": 80}))
        observed["equipment"][0]["equipped"] = True
        self.assertEqual(runtime.next_action(observed)[1:], ("work", {"target_guid": 100, "work": "CHOP"}))
        observed["nearby"].append({"guid": 101, "product": "log", "distance": 1})
        self.assertEqual(runtime.next_action(observed)[1], "collect")
        observed["buddy"]["inventory"]["log"] = 2
        self.assertEqual(runtime.next_action(observed)[1], "completed")

    def test_lost_log_reselects_fresh_unclaimed_stack_before_chopping(self):
        o = snapshot()
        o["buddy"]["hunger"] = 0
        o["buddy"]["position"] = dict(x=0,z=0)
        row = dict(kind="pickup",guid=101,product="log",prefab="log",distance=1,can_take=True,x=1,z=0)
        o["nearby"] = [row]
        runtime = CompanionTasks()
        runtime.adopt(board(dict(type="inventory",prefab="log",count=2)), o)
        failed = dict(status="failed", reason="target_unavailable")
        task, op, args = runtime.next_action(o)
        self.assertEqual((op,args), ("collect",dict(target_guid=101)))
        runtime.note_action(task, op, args)
        self.assertTrue(runtime.on_result("t0",failed,o))
        o["nearby"].extend([dict(row,guid=102),dict(row,guid=103,distance=2)])
        o["_team_claimed_guids"] = [102]
        task, op, args = runtime.next_action(o)
        self.assertEqual((op,args), ("collect",dict(target_guid=103)))
        runtime.note_action(task, op, args)
        self.assertTrue(runtime.on_result("t0",failed,o))
        self.assertEqual(runtime.next_action(o)[1], "needs_replan")

    def _surplus_board(self):
        observed = snapshot()
        observed["world"] = dict(day=1, phase="day", progress=.35)
        observed["buddy"]["inventory"].update(torch=1, flint=2, twigs=3)
        observed["recipes"]["axe"]["ingredients"] = [
            dict(prefab="twigs", count=1), dict(prefab="flint", count=1)]
        plan = board(dict(type="inventory", prefab="twigs", count=4, allow_search=False),
                     dict(type="inventory", prefab="axe", recipe_id="axe", count=1),
                     dict(type="inventory", prefab="log", count=6))
        return observed, plan

    def test_craft_before_unavailable_surplus_preserves_stock_and_work(self):
        observed, plan = self._surplus_board()
        for deferred in (False, True):
            runtime = CompanionTasks()
            runtime.adopt(copy.deepcopy(plan), observed)
            if deferred:
                runtime.defer_task("t0", "no_nearby_source_for_twigs")
            selected = runtime.next_action(observed)
            self.assertEqual(selected[1:], ("craft", {"recipe_id": "axe"}))
            runtime.note_action(*selected)
            tasks = {t["id"]: t for t in runtime.view(observed)["tasks"]}
            self.assertEqual(tasks["t0"]["progress"], {"current": 3, "required": 4})
            self.assertEqual(tasks["t2"]["status"], "blocked")
            self.assertEqual(runtime.plan["tasks"][1]["depends_on"], ["t0"])
            after = copy.deepcopy(observed)
            after["buddy"]["inventory"].update(axe=1, twigs=2, flint=1)
            after["recipes"]["axe"]["ready"] = False
            runtime.on_result("t1", dict(status="completed", reason="inventory_increased"), after)
            self.assertIn("t2", runtime.view(after)["execution_task_ids"])
            self.assertFalse(runtime.goals.records["t0"]["done"])

    def test_surplus_craft_needs_inventory_proof(self):
        o, plan = self._surplus_board()
        runtime = CompanionTasks()
        runtime.adopt(plan, o)
        runtime.note_action(*runtime.next_action(o))
        runtime.on_result("t1", dict(status="completed", reason="inventory_increased"), o)
        self.assertNotIn("t2", runtime.view(o)["execution_task_ids"])
        o["buddy"]["inventory"]["twigs"] = 0
        self.assertNotIn("t1", runtime.view(o)["execution_task_ids"])

    def test_surplus_never_waives_other_requirements(self):
        for case in ("missing", "unready", "dark", "light_reserve", "scheduled", "focus",
                     "shared", "noningredient", "source", "failure", "escape", "other_dependency"):
            with self.subTest(case=case):
                o, plan = self._surplus_board()
                source, craft, work = plan["tasks"]
                if case == "missing": o["buddy"]["inventory"]["flint"] = 0
                if case == "unready": o["recipes"]["axe"]["ready"] = False
                if case == "dark": o["world"]["phase"] = "night"
                if case == "light_reserve": o["buddy"]["inventory"].update(torch=0, twigs=2, cutgrass=2)
                if case == "scheduled": source["start_at"] = dict(day=2, progress=.5)
                if case == "focus": source["focus"] = True
                if case == "shared": work["depends_on"].append("t0")
                if case == "noningredient": source["target"]["prefab"] = "log"
                if case == "source": o["nearby"][0].update(prefab="sapling", product="twigs")
                if case == "escape": o["escape"] = True
                if case == "other_dependency":
                    work["depends_on"] = []
                    craft["depends_on"].append("t2")
                runtime = CompanionTasks()
                runtime.adopt(plan, o)
                if case == "failure": runtime.defer_task("t0", "action_failed:busy")
                self.assertNotIn("t1", runtime.view(o)["execution_task_ids"])

    def test_replace_broken_axe_resumes_local_log_goal(self):
        observed = snapshot()
        runtime = CompanionTasks()
        observed["buddy"]["inventory"]["log"] = 2
        runtime.adopt(board({"type": "inventory", "prefab": "log", "count": 4, "allow_search": False}), observed)
        task, op, args = runtime.next_action(observed)
        self.assertEqual((op, args["reason"]), ("needs_replan", "tool_required:CHOP"))
        runtime.defer_task(task["id"], args["reason"])
        tool = {"guid": 83, "prefab": "axe", "tools": ["CHOP"], "usable": False, "equipped": False}
        observed["equipment"] = [tool]
        runtime.next_action(observed)
        self.assertEqual(runtime.goals.records[task["id"]]["blocked"], "tool_required:CHOP")
        tool["usable"] = True
        self.assertEqual(runtime.next_action(observed)[1:], ("equip", {"item_guid": 83}))
        tool["equipped"] = True
        self.assertEqual(runtime.next_action(observed)[1:], ("work", {"target_guid": 100, "work": "CHOP"}))
        runtime.defer_task(task["id"], "path_blocked")
        runtime.next_action(observed)
        self.assertEqual(runtime.goals.records[task["id"]]["blocked"], "path_blocked")

    def test_missing_tools_and_materials_request_prerequisite_planning(self):
        observed = snapshot();runtime = CompanionTasks()
        runtime.adopt(board({"type": "inventory", "prefab": "log", "count": 1}), observed)
        self.assertEqual(runtime.next_action(observed)[1:], ("needs_replan", {"reason": "tool_required:CHOP"}))
        runtime = CompanionTasks();observed["recipes"]["axe"]["ready"] = False
        runtime.adopt(board({"type": "inventory", "prefab": "axe", "count": 1, "recipe_id": "axe"}), observed)
        self.assertEqual(runtime.next_action(observed)[1], "needs_replan")

    def test_crafting_uses_the_actual_output_count_and_requires_inventory_evidence(self):
        observed = snapshot();observed["recipes"]["rope"] = recipe("rope", count=3)
        runtime = CompanionTasks();runtime.adopt(board({"type": "inventory", "prefab": "rope", "recipe_id": "rope", "count": 3}), observed)
        self.assertEqual(runtime.next_action(observed)[1:], ("craft", {"recipe_id": "rope"}))
        observed["buddy"]["inventory"]["rope"] = 3
        self.assertEqual(runtime.next_action(observed)[1], "completed")

    def test_structure_completion_is_scoped_to_the_requested_area(self):
        observed = snapshot();runtime = CompanionTasks()
        target = {"type": "structure", "prefab": "researchlab", "recipe_id": "researchlab", "x": 0, "z": 0, "radius": 6}
        observed["structures"] = [{"guid": 2, "prefab": "researchlab", "x": 15, "z": 0}]
        runtime.adopt(board(target), observed)
        self.assertEqual(runtime.next_action(observed)[1], "place")
        observed["structures"].append({"guid": 3, "prefab": "researchlab", "x": 2, "z": 0})
        self.assertEqual(runtime.next_action(observed)[1], "completed")

    def test_planner_rejects_invented_recipe_products_even_if_the_recipe_exists(self):
        context = {"interaction": {"mode": "instruction"}, "observation": snapshot()}
        invalid = board({"type": "inventory", "prefab": "goldnugget", "recipe_id": "axe", "count": 1})
        with self.assertRaisesRegex(ValueError, "matching queried"):
            validate_plan(invalid, context)

    def test_model_recipe_tool_can_expand_beyond_the_initial_observation(self):
        context = {"interaction": {"mode": "instruction"}, "observation": snapshot()}
        result_board = board({"type": "inventory", "prefab": "boards", "recipe_id": "boards", "count": 1})
        messages = [{"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
            {"id": "q", "type": "function", "function": {"name": "query_recipes", "arguments": '{"recipe_id":"boards"}'}}]}}]},
            {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result_board)}}]}]
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self): return json.dumps(messages.pop(0)).encode()
        with patch.object(planning_core.urllib.request, "urlopen", side_effect=lambda *_a, **_k: Response()):
            result = request_plan("https://offline.invalid", "fake", "fake", context, [], threading.Event(),
                                  recipe_query=lambda *_: {"recipes": [recipe("boards")], "total": 1})
        self.assertEqual(result["tasks"][0]["target"]["recipe_id"], "boards")


class NativePeer(FakePeer):
    def __init__(self):
        super().__init__();self.state["companion"] = snapshot();self.exchange()
    async def call_tool(self, name, args):
        if name != "buddy_action" or args["op"] not in {"craft", "equip", "work", "collect", "place"}:
            return await super().call_tool(name, args)
        self.calls.append((name, args))
        record = self.bridge.action(**args);observed = self.state["companion"];inv = observed["buddy"]["inventory"]
        op, action = args["op"], args.get("args") or {}
        if op == "craft":
            inv["axe"] = inv.get("axe", 0)+1
            observed["equipment"] = [{"guid": 80, "prefab": "axe", "tools": ["CHOP"], "usable": True, "equipped": False}]
        elif op == "equip": observed["equipment"][0]["equipped"] = True
        elif op == "work":
            observed["work_targets"][0]["remaining"] -= 1
            if observed["work_targets"][0]["remaining"] == 0:
                observed["work_targets"] = []
                observed["nearby"].extend({"guid": 101+i, "product": "log", "kind": "pickup", "distance": 1} for i in range(2))
        elif op == "collect":
            row = next(r for r in observed["nearby"] if r["guid"] == action["target_guid"])
            inv[row["product"]] = inv.get(row["product"], 0)+1
            if row.get("kind") == "pickup": observed["nearby"].remove(row)
        elif op == "place": observed["structures"].append({"guid": 103, "prefab": action["recipe_id"], "x": action["x"]+2, "z": action["z"]})
        self.exchange([{"id": record["id"], "revision": 1, "status": "completed"}])
        return SimpleNamespace(is_error=False, structured_content=record)


class NativeAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_planning_worker_queries_the_real_mcp_without_blocking_observation(self):
        from mcp import Client
        from executor.team_runner import ActorClient
        from test_companion_team import single_member_state
        from mcp_server.companion_bridge import CompanionTeamBridge

        bridge = CompanionTeamBridge(TOKEN, clock=lambda: 0)
        data = state();data["companion"] = snapshot();seq = [0]
        def exchange(results=None):
            seq[0] += 1
            return bridge.exchange({"token": TOKEN, "session_id": "local", "sequence": seq[0], "state": single_member_state(data),
                                    "results": [{**row, "buddy_id": "buddy1"} for row in results or []]})
        exchange()
        final_board = board({"type": "inventory", "prefab": "boards", "recipe_id": "boards", "count": 1})
        messages = [{"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
            {"id": "q", "type": "function", "function": {"name": "query_recipes", "arguments": '{"recipe_id":"boards"}'}}]}}]},
            {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(final_board)}}]}]
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self): return json.dumps(messages.pop(0)).encode()
        async def pump():
            for _ in range(400):
                response = exchange();command = next(iter(response["commands"]), None)
                if command:
                    self.assertEqual(command["op"], "recipes")
                    row = recipe("boards")
                    data["companion"]["recipes"]["boards"] = row
                    exchange([{"id": command["id"], "revision": 1, "status": "completed", "data": {"recipes": [row], "total": 1}}])
                    return
                await asyncio.sleep(.01)
            self.fail("Worker did not issue the recipe query")
        async with Client(create_server(bridge), read_timeout_seconds=5) as client:
            with patch.object(planning_core.urllib.request, "urlopen", side_effect=lambda *_a, **_k: Response()):
                actor_client = ActorClient(SimpleNamespace(client=client, claims={}), "buddy1")
                agent = CompanionAgent(actor_client, CompanionPlanner("https://offline.invalid", "fake", "fake"), execute=True)
                try:
                    await agent.cycle()
                    game = asyncio.create_task(pump())
                    for _ in range(400):
                        if agent.future.done(): break
                        await agent.rpc("buddy_observe")
                        await asyncio.sleep(.01)
                    await game
                    result = agent.future.result(timeout=0)
                    self.assertEqual(result["tasks"][0]["target"]["recipe_id"], "boards")
                    self.assertEqual(data["companion"]["buddy"]["inventory"], {})
                finally: await agent.close()

    async def test_craft_equip_chop_pickup_place_return_and_verify_use_the_shared_board(self):
        peer = NativePeer();calls = []
        def planner(context, *_):
            calls.append(context)
            if len(calls) == 1:
                return board({"type": "inventory", "prefab": "axe", "recipe_id": "axe", "count": 1},
                             {"type": "inventory", "prefab": "log", "count": 2},
                             {"type": "structure", "recipe_id": "researchlab", "prefab": "researchlab", "x": 0, "z": 0},
                             {"type": "return_owner"})
            return {"kind": "agent_reply", "outcome": "completed", "reply": "完成。", "evidence": "背包有木头，科学机器在附近，已归队。"}
        with patch("executor.team_runner.ThreadPoolExecutor", ImmediateWorker):
            agent = CompanionAgent(peer, planner, execute=True)
        try:
            for _ in range(24): await agent.cycle()
            ops = [a["op"] for name, a in peer.calls if name == "buddy_action"]
            self.assertEqual(ops, ["craft", "equip", "work", "work", "collect", "collect", "place", "follow"])
            self.assertEqual(len(calls), 2)
            self.assertTrue(any(row["finish"] for row in peer.bridge.feedback.values()))
        finally: await agent.close()

    async def test_live_recipe_mcp_roundtrip_is_read_only_and_rejects_old_intents(self):
        from mcp import Client
        from test_companion_team import single_member_state
        from mcp_server.companion_bridge import CompanionTeamBridge

        bridge = CompanionTeamBridge(TOKEN, clock=lambda: 0)
        data = state();data["companion"] = snapshot();seq = [0]
        def exchange(results=None):
            seq[0] += 1
            return bridge.exchange({"token": TOKEN, "session_id": "local", "sequence": seq[0], "state": single_member_state(data),
                                    "results": [{**row, "buddy_id": "buddy1"} for row in results or []]})
        exchange()
        async def pump():
            while True:
                response = exchange();command = next(iter(response["commands"]), None)
                if command:
                    self.assertEqual(command["op"], "recipes")
                    exchange([{"id": command["id"], "revision": 1, "status": "completed", "data": {"recipes": [recipe()], "total": 1}}])
                    return
                await asyncio.sleep(.01)
        async with Client(create_server(bridge), read_timeout_seconds=3) as client:
            task = asyncio.create_task(pump())
            result = await client.call_tool("buddy_recipes", {"revision": 1, "binding_token": "buddy:1", "recipe_id": "axe"})
            await task
            self.assertEqual(result.structured_content["recipes"][0]["product"], "axe")
            rejected = await client.call_tool("buddy_recipes", {"revision": 0, "binding_token": "buddy:1"})
            self.assertTrue(rejected.is_error)
            self.assertEqual(data["companion"]["buddy"]["inventory"], {})
