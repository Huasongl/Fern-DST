"""Regression tests for Wigfrid Run 07 scheduling fixes:
1. supply_route_blocked defers return_home after 3 enemy_targeting interrupts in 30s.
2. Forager blocked_hunt_step caps move_to detours at 3 within 90s while keeping meat loot pickup.
3. WATHGRITHR_RECIPES watches papyrus and featherpencil within the 64-recipe cap.
"""
from __future__ import annotations

import asyncio
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
FERN_PY = ROOT / "Fern-DST" / "python"
if str(FERN_PY) not in sys.path:
    sys.path.insert(0, str(FERN_PY))

from executor.team_runner import supply_route_blocked
from team_capabilities.execution.buddy_forage import Forager


class ReturnHomeEnemyTargetingTests(unittest.TestCase):
    def _control(self):
        return dict(enabled=True, mode="autonomous", goal="自主生存过冬", messages=[], instruction=None)

    def _action(self):
        return dict(status="interrupted", reason="enemy_targeting", op="visit_building")

    def test_return_home_defers_on_third_enemy_targeting_interrupt(self):
        task = dict(id="retreat_home_hound_day12", target=dict(type="return_home"))
        record = {}
        obs = dict(is_self=False)
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 100.0))
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 106.0))
        self.assertTrue(supply_route_blocked(self._control(), obs, task, record, self._action(), 112.0))

    def test_return_home_resets_after_30s_window(self):
        task = dict(id="retreat_home_hound_day12", target=dict(type="return_home"))
        record = {}
        obs = dict(is_self=False)
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 100.0))
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 105.0))
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 145.0))

    def test_move_to_with_completed_local_depends_on_still_defers(self):
        task = dict(id="scout_east_quarry_day3_01", target=dict(type="move_to", x=233, z=-127),
                    depends_on=["equip_spear_day3_01"])
        record = {}
        obs = dict(is_self=False)
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 100.0))
        self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), 105.0))
        self.assertTrue(supply_route_blocked(self._control(), obs, task, record, self._action(), 110.0))

    def test_hungry_short_move_takes_one_side_leg_after_real_interruption(self):
        from executor.companion_tasks import CompanionTasks
        from .test_duo_meal_rescue import row
        obs=row("wathgrithr",-294.39,1.09)["observation"]
        obs["buddy"]["position"]["z"]=-191.23
        obs["world"].update(day=7)
        obs["capabilities"].append("search")
        obs["perception"]=dict(cell_size=4, cells=[
            dict(gx=i,gz=j,land=True) for i in range(-79,-70) for j in range(-51,-44)],
            points=[dict(id="straight",x=-302,z=-188),dict(id="side",x=-292,z=-184),
                    dict(id="pond",x=-296,z=-200,pond_risk=True)])
        tasks=CompanionTasks(clock=lambda:101)
        tasks.adopt(dict(kind="task_board",schema=2,day=7,goal="自主生存",tasks=[
            dict(id="cross",title="返营",priority=1,target=dict(type="move_to",x=-309.92,z=-185.27,arrival_radius=1))]),obs)
        t,op,args=tasks.next_action(obs)
        self.assertEqual(op,"move")
        tasks.note_action(t,op,args)
        action=dict(status="interrupted",reason="enemy_targeting")
        tasks.on_result("cross",action,obs)
        record=tasks.goals.records["cross"]
        self.assertFalse(supply_route_blocked(self._control(),obs,t,record,action,100))
        obs["perception"]["points"][1]["pond_risk"]=True
        self.assertEqual(tasks.next_action(obs)[1],"needs_replan")
        obs["perception"]["points"][1]["pond_risk"]=False
        _,op,args=tasks.next_action(obs)
        self.assertEqual((op,args["point_id"]),("search","side"))
        tasks.note_action(t,op,args)
        self.assertNotIn("contested_move_until",record)
        self.assertTrue(supply_route_blocked(self._control(),obs,t,record,dict(action,op="search"),105,routing=True))

    def test_return_home_with_team_dependency_not_deferred(self):
        task = dict(id="retreat_dep", target=dict(type="return_home"), team_depends_on=["buddy2:camp"])
        record = {}
        obs = dict(is_self=False)
        for t in (100.0, 105.0, 110.0):
            self.assertFalse(supply_route_blocked(self._control(), obs, task, record, self._action(), t))


class BlockedHuntDetourCapTests(unittest.TestCase):
    def _stranded_rows(self):
        try:
            from tests.regression.test_squad4_handoff_and_evening import make_squad4
        except ModuleNotFoundError:
            try:
                from regression.test_squad4_handoff_and_evening import make_squad4
            except ModuleNotFoundError:
                from test_squad4_handoff_and_evening import make_squad4
        rows = make_squad4()
        r = rows["buddy4"]
        r["_independent_cook"] = True
        b = r["observation"]["buddy"]
        b.update(
            position={"x": -332.01, "z": -216.01},
            hunger=18,
            hunger_max=120,
            health=200,
            health_max=200,
            inventory={"torch": 1, "pickaxe": 1, "log": 2},
        )
        o = r["observation"]
        o["capabilities"] = list(set(o["capabilities"]) | {"move", "search"})
        o["perception"].update(
            cell_size=4,
            points=[],
            walkable_points=0,
            cells=[
                {"gx": -83, "gz": -54, "land": True},
                {"gx": -82, "gz": -54, "land": True},
                {"gx": -83, "gz": -53, "land": False},
                {"gx": -84, "gz": -54, "land": False},
            ],
        )
        r["review_reason"] = "search_or_prerequisite_blocked"
        r["current_task_board"] = {
            "goal": "自主生存",
            "tasks": [
                {
                    "id": "bank",
                    "title": "核实池塘",
                    "status": "blocked",
                    "target": {"type": "move_to", "x": -383.89, "z": -64.11},
                }
            ],
        }
        return rows, r

    def test_caps_move_to_detour_at_three_within_90s_but_allows_meat_loot(self):
        actor = Forager("buddy4")
        _, row = self._stranded_rows()
        # First detour is allowed
        p1 = actor.patch(row, 100.0)
        self.assertIsNotNone(p1)
        self.assertEqual(p1["tasks"][0]["target"]["type"], "move_to")

        # After 3 detours within 90s, move_to detour is suppressed
        actor.hunt_detours = [100.0, 110.0, 120.0]
        self.assertIsNone(actor.patch(row, 130.0))

        # Loose meat pickup is STILL allowed even when detour cap is reached
        row["observation"]["nearby"] = [
            {"guid": 9001, "product": "froglegs", "prefab": "froglegs",
             "can_take": True, "distance": 2.0, "kind": "pickup", "x": -331, "z": -216}
        ]
        p_loot = actor.patch(row, 130.0)
        self.assertIsNotNone(p_loot)
        self.assertEqual(p_loot["tasks"][0]["target"]["type"], "inventory")
        self.assertEqual(p_loot["tasks"][0]["target"]["pickup_guid"], 9001)

        # Once 90s window expires, move_to detour works again
        row["observation"]["nearby"] = []
        p_later = actor.patch(row, 215.0)
        self.assertIsNotNone(p_later)
        self.assertEqual(p_later["tasks"][0]["target"]["type"], "move_to")

    def test_step_sets_90s_retry_cooldown_on_third_detour(self):
        actor = Forager("buddy1")
        _, row = self._stranded_rows()
        o = row["observation"]
        o["bound"] = True
        row["ready"] = True
        row.pop("_ai_turn", None)
        row["_independent_cook"] = False
        actor.key = (o["world"].get("world_id"), o["buddy"].get("guid"), row["intent_version"])
        actor.hunt_detours = [100.0, 110.0]
        client = SimpleNamespace(pending=False, rpc=AsyncMock(return_value={"accepted": True}))
        job = {"id": "0_snack_detour3", "title": "核实猎场", "target": {"type": "move_to", "x": -328, "z": -216}}
        with patch.object(actor, "patch", return_value={"tasks": [job], "cancel_task_ids": []}), \
             patch("team_capabilities.execution.buddy_forage.time.monotonic", return_value=120.0):
            self.assertTrue(asyncio.run(actor.step(client, {"members": {"buddy1": row}})))
        self.assertEqual(len(actor.hunt_detours), 3)
        self.assertEqual(actor.hunt_retry_at, 210.0)
        self.assertEqual([u for u, _ in actor.hunt_steps], [210.0, 210.0])


class WigfridBattleSongPrereqWatchTests(unittest.TestCase):
    def test_papyrus_and_featherpencil_watched_within_64_cap(self):
        actions = (ROOT / "Fern-DST/mods/team_capabilities/scripts/jev_companion_actions.lua").read_text(encoding="utf-8")
        default_part = actions.split("local DEFAULT_RECIPES={")[1].split("}")[0]
        wig_part = actions.split("local WATHGRITHR_RECIPES={")[1].split("}")[0]
        defaults = set(re.findall(r'"(\w+)"', default_part))
        wig = set(re.findall(r'"(\w+)"', wig_part))
        self.assertIn("papyrus", wig)
        self.assertIn("featherpencil", wig)
        self.assertLessEqual(len(defaults | wig | {"trap"}), 64)

    def test_lua51_compile_and_watch_under_pressure(self):
        try:
            from tests.regression.test_wathgrithr_tallbird_duel import run_lua
        except ModuleNotFoundError:
            try:
                from regression.test_wathgrithr_tallbird_duel import run_lua
            except ModuleNotFoundError:
                from test_wathgrithr_tallbird_duel import run_lua
        actions_path = ROOT / "Fern-DST/mods/team_capabilities/scripts/jev_companion_actions.lua"
        src = actions_path.read_text(encoding="utf-8")
        # Full file syntax compile check
        run_lua(f'local fn, err = loadfile([==[{actions_path.as_posix()}]==]); assert(fn, err)')
        # Runtime watch-under-pressure check
        defaults = "local DEFAULT_RECIPES=" + src.split("local DEFAULT_RECIPES=")[1].split("local NON_COMBAT_ALLY=")[0]
        watch = src[src.index("local WATHGRITHR_RECIPES="):src.index("local function prototype(")]
        run_lua(defaults + "\n" + watch + """
            local wig, other = {prefab="wathgrithr"}, {prefab="wilson"}
            for i = 1, 80 do
                watch(wig, "temp_"..i)
                watch(other, "temp_"..i)
            end
            assert(#wig._jev_companion_recipes == 64, "wig count="..tostring(#wig._jev_companion_recipes))
            assert(#other._jev_companion_recipes == 48, "other count="..tostring(#other._jev_companion_recipes))
            local seen = {}
            for _, v in ipairs(wig._jev_companion_recipes) do seen[v] = true end
            assert(seen.papyrus and seen.featherpencil and seen.wathgrithr_improvedhat and seen.battlesong_durability)
        """)


if __name__ == "__main__":
    unittest.main()
