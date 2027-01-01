import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, call

from team_capabilities.lab.duo import (TRIO, DuoController, TrioPlannerHealth, observe_trio, review_actor, trio_death_frames,
                                        trio_issues, trio_local_seeds, trio_meal_hint)


class TrioHealthTests(TestCase):
    def test_only_consecutive_unavailable_turns_for_the_same_actor_count(self):
        from threading import Event
        health = TrioPlannerHealth()
        cancel = Event()
        fail = Mock(side_effect=RuntimeError("unavailable"))
        for i in range(4):
            with self.assertRaises(RuntimeError):
                health.plan("buddy1", cancel, fail)
            self.assertEqual(health.plan("buddy4", cancel, lambda: "ok"), "ok")
        cancel.set()
        with self.assertRaises(RuntimeError):
            health.plan("buddy1", cancel, fail)
        self.assertFalse(health.stalled.is_set())
        self.assertEqual(health.count("buddy1"), 4)
        cancel.clear()
        with self.assertRaises(ValueError):
            health.plan("buddy1", cancel, Mock(side_effect=ValueError("bad action")))
        self.assertEqual(health.count("buddy1"), 0)
        for _ in range(5):
            with self.assertRaises(RuntimeError):
                health.plan("buddy1", cancel, fail)
        self.assertTrue(health.stalled.is_set())

    def test_third_planning_turn_uses_full_prompt_without_old_session(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        calls = []
        class FakeBackend:
            def __init__(self, *args, **kwargs):
                self.local = SimpleNamespace(slots=["buddy1"],full_prompt="guide+state",cli_usage={})

            def _plan_group(self, *args, **kwargs):
                return self._invoke_codex("compact","old",None)

            def _invoke_codex(self, prompt, sid, cancel, **kwargs):
                calls.append((prompt,sid))
                if sid:
                    raise RuntimeError("no answer")
                return "valid","new"

        lab = Mock(slots=TRIO,root=Path("."),token_totals={},planner_health=TrioPlannerHealth())
        lab.snapshot.return_value = {}
        with patch("team_capabilities.planning.model_backend.backend_class", return_value=FakeBackend), \
                patch("team_capabilities.execution.fern_client.with_foraging",
                      return_value=lambda *args, **kwargs: kwargs["external_backend"]):
            brain = DuoController.make_planner(lab, None)
        def plan():
            return brain._plan_group(dict(request_ids=["buddy1"]),{},None,world_id="world",slot_role="companion_buddy1")
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                plan()
        self.assertEqual(plan(), ("valid","new"))
        self.assertEqual(calls, [("compact","old")]*2+[("guide+state",None)])
        self.assertEqual(lab.planner_health.count("buddy1"),0)


class TrioSeedPickup(TestCase):
    def test_hunter_does_not_cross_map_for_next_morning_fillers(self):
        row = dict(interaction=dict(mode="autonomous"), observation=dict(
            buddy=dict(prefab="wathgrithr", hunger=40, inventory={"smallmeat": 1})))
        tasks = [dict(target=dict(type="inventory", prefab=p, count=2, allow_search=True),
                      start_at=dict(day=10, phase="day")) for p in ("berries", "smallmeat", "carrot")]
        tasks[2]["target"].update(pickup_guid=12)
        plan = dict(kind="task_board", tasks=tasks)

        def apply():
            return trio_local_seeds({"buddy4": row}, {"buddy4": plan})["buddy4"]

        changed = apply()
        self.assertFalse(changed["tasks"][0]["target"]["allow_search"])
        self.assertTrue(tasks[0]["target"]["allow_search"])
        self.assertEqual(changed["tasks"][0]["start_at"], tasks[0]["start_at"])
        self.assertEqual(changed["tasks"][1:], tasks[1:])
        self.assertIn("配菜只捡", trio_meal_hint({"buddy4":row}, "buddy4"))
        row["interaction"]["instruction"] = "collect"
        self.assertIs(apply(), plan)
        row["interaction"].clear()
        row["interaction"].update(mode="autonomous", messages=["manual"])
        self.assertIs(apply(), plan)
        row["interaction"].pop("messages")
        row["observation"]["buddy"]["hunger"] = 70
        self.assertIs(apply(), plan)

    def test_seed_errand_does_not_send_actor_searching_after_forage(self):
        tasks = [{"target": t} for t in [
            dict(type="explore", cells=48, stop_on_products=["berries", "seeds"]),
            dict(type="inventory", prefab="seeds", count=4),
            dict(type="inventory", prefab="cutgrass", count=2),
            dict(type="inventory", prefab="seeds", count=5, allow_search=True)]]
        plans = {"buddy2": dict(kind="task_board", tasks=tasks)}
        updated = trio_local_seeds({"buddy2": {"interaction": {"mode": "autonomous"}}}, plans)
        after = updated["buddy2"]["tasks"]
        for i in (1, 3):
            self.assertEqual(after[i]["target"], dict(tasks[i]["target"], allow_search=False))
        self.assertNotIn("allow_search", tasks[1]["target"])
        self.assertTrue(tasks[3]["target"]["allow_search"])
        for i in (0, 2):
            self.assertEqual(after[i], tasks[i])

    def test_leave_player_orders_and_unknown_modes_alone(self):
        plan = dict(kind="task_board", tasks=[{"target": dict(type="inventory", prefab="seeds", count=1)}])
        for row in ({}, {"interaction": {"mode": "instruction"}}):
            result = trio_local_seeds({"buddy2": row}, {"buddy2": plan})
            self.assertIs(result["buddy2"], plan)


class TrioMeals(TestCase):
    def setUp(self):
        self.members = {slot: {"observation": {"buddy": dict(prefab=role, hunger=45,
                           sanity=60, inventory={})}} for slot, role in TRIO.items()}
        self.hunter = self.members["buddy4"]["observation"]["buddy"]
        self.wendy = self.members["buddy1"]["observation"]["buddy"]

    def test_live_rabbit_is_not_a_meal(self):
        self.hunter.update(inventory={"rabbit": 1, "fishingrod": 1}, sanity=31)
        hint = trio_meal_hint(self.members, "buddy4")
        for cue in ("活兔", "连续钓鱼", "理智偏低"):
            self.assertIn(cue, hint)
        self.hunter["inventory"]["pondfish"] = 1
        self.assertNotIn("活兔", trio_meal_hint(self.members, "buddy4"))
        self.assertIn("肉丸", trio_meal_hint(self.members, "buddy4"))

    def test_offer_only_when_feasible(self):
        self.hunter.update(hunger=8, inventory={"rabbit": 1})
        self.wendy.update(inventory={"drumstick": 2})
        self.assertIn("留出一份", trio_meal_hint(self.members, "buddy1"))
        self.assertFalse(trio_meal_hint(self.members, "buddy2"))
        self.wendy.update(hunger=12)
        self.assertFalse(trio_meal_hint(self.members, "buddy1"))
        self.assertFalse(trio_meal_hint({}, "buddy4"))

    def test_wendy_keeps_fillers_then_checks_live_pot(self):
        row = self.members["buddy1"]
        row["interaction"] = dict(mode="autonomous")
        bag = self.wendy["inventory"]
        bag.update(berries=1, green_cap=2)
        pot = dict(building_id="building:12", phase="closed", items=[], contents_known=True)
        recipe = dict(product="meatballs", ingredients=["berries","green_cap","green_cap","smallmeat"])
        row["observation"].update(
            capabilities=["cook_meal"],
            camp_work=dict(available=True, fixtures=[pot], meals=[recipe]),
            places=dict(buildings=[dict(id="building:12", prefab="cookpot", status="observed")]))
        self.assertIn("差一份小肉", trio_meal_hint(self.members, "buddy1"))
        self.wendy["hunger"] = 10
        self.assertNotIn("配菜", trio_meal_hint(self.members, "buddy1"))
        self.wendy["hunger"] = 28
        bag["smallmeat"] = 1
        self.assertIn("berries、green_cap、green_cap、smallmeat", trio_meal_hint(self.members, "buddy1"))
        pot["phase"] = "cooking"
        self.assertNotIn("已核实空锅", trio_meal_hint(self.members, "buddy1"))
        pot["phase"] = "closed"
        row["interaction"]["instruction"] = "stay"
        self.assertNotIn("已核实空锅", trio_meal_hint(self.members, "buddy1"))


class TrioConsole(TestCase):
    def test_native_mound_action_is_bound_once_and_requires_real_authorization(self):
        from lupa import LuaRuntime
        from team_capabilities.lab import engine
        lua = LuaRuntime()
        lua.execute("package.loaded.json={}")
        lua.execute(Path(engine.__file__).with_suffix(".lua").read_text(encoding="utf8"))
        grid = Path(__file__).resolve().parents[2] / "Fern-DST/mods/team_capabilities/scripts/jev_farm_grid.lua"
        lua.globals().grid = lua.execute(grid.read_text(encoding="utf8"))
        lua.execute("""
            package.loaded.jev_farm_grid = grid
            local graph = {name="wilson", actionhandlers={}}
            local G = {TheWorld={ismastersim=true}, ACTIONS={DIG={}}, STRINGS={ACTIONS={}},
                EQUIPSLOTS={HANDS="hands"}, Action=function() return {} end,
                ActionHandler=function(action,state) return {action=action,state=state} end,
                BufferedAction=function(a,e,act,tool) return {doer=a,target=e,action=act,invobject=tool} end}
            local valid = function() return true end
            local uses = 2
            local tool={IsValid=valid, components={tool={CanDoAction=valid},finiteuses={
                GetUses=function() return uses end, OnUsedAsItem=function() uses=uses-1 end}}}
            local a={sg={sg=graph}, IsValid=valid, components={inventory={GetEquippedItem=function() return tool end}}}
            local soil={prefab="farm_soil",IsValid=valid,HasTag=function(_,tag) return tag=="soil" end,
                PushEvent=function(e,event) assert(event=="collapsesoil") e.prefab=nil end}
            local q={}
            assert(not grid.start(G,a,q,soil,valid,valid))
            LAB.install_level_action(G,a)
            local action=G.ACTIONS.JEV_LEVEL_MOUND
            LAB.install_level_action(G,a)
            assert(action==G.ACTIONS.JEV_LEVEL_MOUND and graph.actionhandlers[action].state=="dig_start")
            assert(grid.start(G,a,q,soil,valid,function() return false end))
            assert(not action.fn(q.level_action) and uses==2)
            assert(grid.start(G,a,q,soil,valid,valid))
            assert(action.fn(q.level_action) and uses==1 and not grid.mound(soil))
            assert(not action.fn(q.level_action) and uses==1)
        """)

    def test_native_bird_only_stays_awake_near_a_living_player(self):
        from lupa import LuaRuntime
        from team_capabilities.lab import engine
        lua = LuaRuntime()
        lua.execute('package.loaded.json={}')
        lua.execute(Path(engine.__file__).with_suffix(".lua").read_text(encoding="utf8"))
        lua.execute("""
            local players = {}
            local sp = { SpawnBird=function(self, bird, bait)
                assert(bait == true)
                return bird
            end }
            LAB.track_local_birds(sp, players)
            LAB.track_local_birds(sp, players)
            local p = { IsValid=function() return true end, HasTag=function(self) return self.ghost end }
            players[1] = p
            local function spawn(d)
                local b = {entity={}, components={}, distance=d,
                    IsValid=function() return true end, HasTag=function(_,tag) return tag=="bird" end,
                    IsInLimbo=function(self) return self.held end,
                    GetDistanceSqToInst=function(self,peer) assert(peer==p) return self.distance^2 end}
                function b.entity:SetCanSleep(value) self.sleep=value end
                function b:DoPeriodicTask(_,fn)
                    assert(not self.check)
                    self.check=fn
                    return {Cancel=function() self.cancelled=true end}
                end
                assert(sp:SpawnBird(b,true)==b)
                return b
            end
            assert(sp:SpawnBird(nil,true)==nil)
            assert(spawn(50).entity.sleep==nil)
            local b=spawn(10)
            b:check()
            assert(b.entity.sleep==false and not b.cancelled)
            b.distance=50
            b:check()
            assert(b.entity.sleep and b.cancelled)
            b=spawn(2)
            b.held=true
            b:check()
            assert(b.entity.sleep and b.cancelled)
            p.ghost=true
            assert(spawn(2).entity.sleep==nil)
        """)

    def test_short_commands_are_unchanged(self):
        from team_capabilities.lab.engine import _trio_reply_lines
        for line in ('HEADLESS.http_reply(9, "{}")', 'LAB.scale(0)', 'LAB.status()'):
            self.assertEqual(list(_trio_reply_lines(line)), [line])

    def test_large_board_arrives_once_and_only_when_complete(self):
        from lupa import LuaRuntime
        from team_capabilities.lab import engine
        script = Path(engine.__file__).with_suffix(".lua").read_text(encoding="utf8")
        lua = LuaRuntime()
        lua.execute('package.loaded.json={decode=function(v) return v end, encode=function() return "{}" end}')
        lua.execute(script + """
            delivered = 0
            pending[39] = function(raw) delivered = delivered + 1; received = raw end
        """)
        raw = json.dumps({"team": ['小妮🦋"火把"\\路线\n'] * 1000}, ensure_ascii=False)
        command = f'HEADLESS.http_reply(39, {json.dumps(raw, ensure_ascii=False)})'
        parts = list(engine._trio_reply_lines(command))
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(line.encode("utf8")) <= 3000 for line in parts))
        lua.execute(parts[0])
        lua.execute(parts[-1])
        self.assertEqual(lua.globals().delivered, 0)
        for line in parts:
            lua.execute(line)
        self.assertEqual(lua.globals().received, raw)
        for line in parts:
            lua.execute(line)
        self.assertEqual(lua.globals().delivered, 1)


class TrioRead(TestCase):
    def test_dead_host_does_not_have_a_world_clock_or_hunger(self):
        from team_capabilities.lab.review import Day
        ghost = dict(ghost_world_id="farm", buddy=dict(prefab="wickerbottom", dead=True, health=0))
        other = dict(world=dict(phase="dusk", day=10), buddy=dict(dead=False))
        obs = dict(buddy2=ghost, buddy1=other, buddy4=other)
        frames = trio_death_frames(obs, "farm", 10)
        self.assertNotIn("world", ghost)
        self.assertEqual(frames["buddy2"]["world"], other["world"])
        tracker = Day("wickerbottom", 10)
        tracker.observe(frames["buddy2"])
        report = review_actor(tracker)
        self.assertEqual(report["failures"], ["dead"])
        self.assertIsNone(report["end"]["hunger"])
        self.assertIn("buddy2:dead", trio_issues(dict(players={"buddy2":report})))
        with self.assertRaises(ValueError):
            trio_death_frames(obs, "other", 10)

    def test_live_actor_missing_clock_is_not_backfilled(self):
        obs = {"buddy1": {"buddy": {"dead": False}}}
        self.assertNotIn("world", trio_death_frames(obs, "farm", 10)["buddy1"])

    def test_discards_partial_frame_and_reads_all_members_again(self):
        bridge = Mock()
        def frame(value):
            return {"state": {"companion": value}}
        bridge.member_call.side_effect = [
            frame("old"), RuntimeError("Companion team disconnected/stale"),
            *(frame(k) for k in TRIO)]
        result = observe_trio(bridge, RuntimeError, stop=lambda: False, sleep=Mock())
        self.assertEqual(result, {k: k for k in TRIO})
        self.assertEqual(bridge.member_call.call_args_list,
                         [call("observe", k) for k in list(TRIO)[:2] + list(TRIO)])

    def test_stop_and_retry_limit(self):
        bridge = Mock()
        bridge.member_call.side_effect = RuntimeError("Companion client disconnected/stale")
        wait = Mock()
        self.assertIsNone(observe_trio(bridge, RuntimeError, stop=lambda: True, sleep=wait))
        wait.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "stale"):
            observe_trio(bridge, RuntimeError, stop=lambda: False, sleep=wait)
        self.assertEqual(wait.call_count, 20)

    def test_unknown_actor_is_not_retried(self):
        bridge = Mock()
        bridge.member_call.side_effect = RuntimeError("Unknown/unbound companion")
        with self.assertRaisesRegex(RuntimeError, "Unknown"):
            observe_trio(bridge, RuntimeError, stop=lambda: False, sleep=Mock())
        self.assertEqual(bridge.member_call.call_count, 1)


class TrioLab(TestCase):
    def setUp(self):
        self.review = dict(
            players={k:dict(end=dict(health=125, sanity=90, hunger=55, in_light=True,
                                     phase="night", inventory={}, dead=False)) for k in TRIO},
            self_reviews={k:dict.fromkeys(("choice","result","mistake","next"),"已核对") for k in TRIO})

    def test_three_reports_and_light(self):
        self.assertEqual(trio_issues(self.review),[])
        self.review["self_reviews"]["buddy4"]={"unavailable":"timeout"}
        self.review["players"]["buddy2"]["end"]["in_light"]=False
        self.assertCountEqual(trio_issues(self.review),["buddy4:reflection","buddy2:light"])

    def test_no_phantom_meat_in_others_bags(self):
        self.review["players"]["buddy1"]["end"]["inventory"]={"froglegs":1}
        hunter=self.review["players"]["buddy4"]["end"]
        hunter["hunger"]=19
        self.assertEqual(trio_issues(self.review),["buddy4:food"])
        hunter["inventory"]={"meat":1}
        self.assertFalse(trio_issues(self.review))
        hunter["hunger"]=0
        self.assertEqual(trio_issues(self.review),["buddy4:food"])

    def test_missing_or_dead_partner_blocks_pass(self):
        del self.review["players"]["buddy1"]
        self.review["players"]["buddy4"]["end"]["dead"]=True
        self.assertCountEqual(trio_issues(self.review),["buddy1:dead","buddy4:dead"])

    def test_death_before_night_does_not_mislabel_lit_survivors(self):
        self.review["players"]["buddy1"]["end"]["dead"]=True
        self.review["players"]["buddy2"]["end"]["phase"]="dusk"
        self.assertCountEqual(trio_issues(self.review),["buddy1:dead","buddy2:not_night"])
