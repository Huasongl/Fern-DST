"""Day-three planner retries and early, self-sufficient Wigfrid food decisions."""
import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from .test_squad4_handoff_and_evening import make_squad4
from executor.board_contract import validate_team_plan
from team_capabilities.combat.buddy_hunts import check_hunting_trip
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.planning.buddy_routine import next_job
from team_capabilities.planning.food_handoff import trio_food_review
from team_capabilities.planning.model_backend import normalize_task_arguments


class TrioContinuity(TestCase):
    def test_session_lock_is_per_actor_and_released(self):
        from team_capabilities.planning.model_backend import session_turn
        with session_turn("test-host"), session_turn("test-hunter"):
            with self.assertRaises(TimeoutError), session_turn("test-hunter", timeout=0):
                self.fail("night review must not overlap planning")
        with session_turn("test-hunter", timeout=0):
            pass

    def test_field_drop_block_and_wild_control(self):
        from team_capabilities.execution.buddy_forage import clear_pack_clutter
        from team_capabilities.survival.buddy_evening import check_plan
        row = self.rows["buddy2"]
        o = row["observation"]
        o.update(places={"home":dict(x=-355,z=-356)}, farm=dict(grid=[dict(x=-346,z=-358)]))
        b = o["buddy"]
        b.update(position=dict(x=-345.08,z=-358.41),inventory=dict(pinecone=8), free_slots=0, pack_free_slots=0)
        self.assertIsNone(clear_pack_clutter(row, "buddy2", set()))
        for kind in ("drop_item","drop_item_stack"):
            with self.assertRaisesRegex(ValueError, "农田"):
                check_plan(dict(tasks=[dict(type=kind, prefab="pinecone", count=1)]),row)
        b["position"]["x"] = -342
        self.assertIsNone(clear_pack_clutter(row, "buddy2", set()))
        b["position"]["x"] = -321.76
        self.assertEqual(clear_pack_clutter(row, "buddy2", set())[1]["count"], 8)
        b["pack_free_slots"] = 3
        self.assertIsNone(clear_pack_clutter(row, "buddy2", set()))

    def test_discard_is_local_and_does_not_extend_on_same_receipt(self):
        from team_capabilities.runtime.buddy_roles import Router
        r = Router()
        row = self.rows["buddy2"]
        task = dict(id="clear",status="done",target=dict(type="drop_item",prefab="pinecone"))
        row["current_task_board"]["tasks"] = [task]
        for now,x,blocked in [(0,0,True),(1,30,False),(9,0,True),(21,0,False)]:
            row["observation"]["buddy"]["position"]["x"] = x
            row["unsafe_products"] = ["rocks"]
            r._guard_discards("buddy2",row,now)
            self.assertEqual("pinecone" in row["unsafe_products"], blocked)
            self.assertIn("rocks",row["unsafe_products"])

    def test_verified_surplus_before_drop_and_never_seed_bin(self):
        from team_capabilities.execution.buddy_forage import clear_pack_clutter
        from .test_squad4_handoff_and_evening import sync_household
        row = self.rows["buddy2"]
        o = row["observation"]
        o["farm"].update(has_supplies_bin=True,supplies_bin=101,grid=[dict(x=0,z=0)])
        o["containers"] = [dict(guid=101,prefab="treasurechest",free_slots=9,slot_count=9,
                                contents_known=True,items_complete=True,items=[],distance=2)]
        o["buddy"].update(inventory=dict(rocks=20,pinecone=4),free_slots=0,pack_free_slots=0)
        sync_household(self.rows)
        move = clear_pack_clutter(row,"buddy2",set())
        self.assertEqual(move[1]["type"],"deposit")
        self.assertEqual(move[1]["prefab"],"rocks")
        self.assertLess(move[1]["count"],20)
        o["farm"]["seed_bin"] = 101
        self.assertIsNone(clear_pack_clutter(row,"buddy2",set()))

    def test_weed_before_watering_only_for_verified_options(self):
        from team_capabilities.food.buddy_fields import field_plan
        o = self.rows["buddy2"]["observation"]
        water = dict(id="water_1", action="farm_water")
        for name in ("weed_forgetmelots","weed_tillweed","weed_ivy","weed_firenettle"):
            weed = dict(id="weed_2",action="farm_weed",product=name)
            o["farm"] = dict(fields=1,plants=8,options=[water,weed])
            self.assertEqual(field_plan(o,{})["下一步"],dict(type="farm_plot",plot_id="weed_2"))
        o["farm"].update(options=[water], hazardous_weed=True)
        self.assertNotEqual(field_plan(o,{}).get("下一步",{}).get("plot_id"),"weed_2")

    def setUp(self):
        self.rows = make_squad4()
        del self.rows["buddy3"]
        # Match the simulated trio even when the local config defaults to two buddies.
        roster = patch("team_capabilities.execution.buddy_forage.buddy_slots", return_value=tuple(self.rows))
        roster.start()
        self.addCleanup(roster.stop)
        self.ctx = dict(members=self.rows, request_ids=["buddy2"])
        host = self.rows["buddy2"]["observation"]
        host["capabilities"] += ["refuel", "drop_item"]
        host["places"]["buildings"] = [dict(id="building:91", prefab="campfire", x=1, z=0)]
        self.row = self.rows["buddy4"]
        self.row.update(intent_version=1, version="v1")
        self.obs = self.row["observation"]
        self.b = self.obs["buddy"]
        self.b.update(hunger=71, hunger_max=120, inventory={"torch": 1})
        self.obs.update(nearby=[], work_targets=[], enemies=[])

    def plan(self, **kwargs):
        tasks = [
            dict(id="logs", type="collect", prefab="log", count=10),
            dict(id="move", type="move_to", x=1, z=0, arrival_radius=5),
            dict(id="fire", type="refuel", building_id="building:91", count=2,
                 depends_on=["logs", "move"], **kwargs),
        ]
        return dict(assignments=dict(buddy2=dict(goal="回营添火", reply="我回营添两根木头。", tasks=tasks)))

    def test_day5_cookpot_with_explicit_site_only(self):
        obs = self.rows["buddy2"]["observation"]
        obs["capabilities"].append("place")
        obs["recipes"] = dict(cookpot=dict(product="cookpot", supported=True, placement=True))
        catalogs = {"buddy2": obs["recipes"]}
        for kind in ("place", "inventory", "structure"):
            task = dict(id="pot", type=kind, prefab="cookpot", recipe_id="cookpot",
                        x=-433.5, z=-94, focus=True)
            if kind != "place":
                task["count"] = 1
            raw = dict(assignments=dict(buddy2=dict(reply="我来架锅。", tasks=[task])))
            self.assertTrue(normalize_task_arguments(raw, catalogs))
            self.assertFalse(normalize_task_arguments(raw, catalogs))
            self.assertEqual(task["type"], "structure")
            self.assertNotIn("count", task)
            validate_team_plan(raw, self.ctx, catalogs)

    def test_do_not_invent_sites_or_change_quantities(self):
        catalogs = {"buddy2": dict(cookpot=dict(product="cookpot", supported=True, placement=True))}
        for patch_args in (dict(count=2), dict(count=True), dict(prefab="torch"),
                           dict(recipe_id="unknown"), dict(type="collect")):
            task = dict(id="pot", type="inventory", prefab="cookpot", recipe_id="cookpot", x=1, z=2)
            raw = dict(assignments=dict(buddy2=dict(tasks=[task])))
            self.assertFalse(normalize_task_arguments(raw, {"buddy1": catalogs["buddy2"]}))
            task.update(patch_args)
            self.assertFalse(normalize_task_arguments(raw, catalogs))
        task = dict(id="pot", type="inventory", prefab="cookpot", recipe_id="cookpot", count=1)
        self.assertFalse(normalize_task_arguments(dict(assignments=dict(buddy2=dict(tasks=[task]))), catalogs))

    def test_one_pass_for_mixed_board(self):
        for key in ("fuel", "prefab"):
            raw = self.plan(**{key: "log"})
            self.assertTrue(normalize_task_arguments(raw))
            self.assertFalse(normalize_task_arguments(raw))
            tasks = validate_team_plan(raw, self.ctx)["assignments"][0]["plan"]["tasks"]
            self.assertEqual(len(tasks), 3)
            self.assertEqual(tasks[1]["target"]["arrival_radius"], 4)
            self.assertEqual(tasks[2]["depends_on"], ["logs", "move"])
            self.assertEqual(tasks[2]["target"], dict(type="refuel", building_id="building:91",
                                                      count=2, fuel_prefab="log"))

    def test_ambiguous_fuel_and_bad_targets_still_fail(self):
        for args in (dict(fuel="log", prefab="twigs"), dict(fuel_prefab="log", fuel="twigs")):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                normalize_task_arguments(self.plan(**args))
        for bad in (dict(fuel="meat"), dict(count=11), dict(building_id="unknown")):
            raw = self.plan(fuel="log")
            raw["assignments"]["buddy2"]["tasks"][2].update(bad)
            normalize_task_arguments(raw)
            with self.assertRaises(ValueError):
                validate_team_plan(raw, self.ctx)
        raw = self.plan(fuel="log")
        raw["assignments"]["buddy2"]["tasks"][1]["arrival_radius"] = 50
        normalize_task_arguments(raw)
        with self.assertRaisesRegex(ValueError, "arrival_radius"):
            validate_team_plan(raw, self.ctx)

    def test_start_on_last_portion_without_a_donor(self):
        self.b["inventory"].update(meat=1, cookedmeat=1)
        self.assertFalse(trio_food_review(self.rows))
        del self.b["inventory"]["cookedmeat"]
        self.assertEqual(trio_food_review(self.rows), {"buddy4"})
        del self.b["inventory"]["meat"]
        self.assertEqual(trio_food_review(self.rows), {"buddy4"})
        self.b["hunger"] = 4.5
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = {"froglegs": 2}
        self.assertEqual(trio_food_review(self.rows), {"buddy4", "buddy1"})
        self.assertNotIn("froglegs", self.b["inventory"])

    def test_no_takeover_of_player_paused_or_dead_hunter(self):
        for obj, field in ((self.row, "paused"), (self.obs, "is_self"), (self.b, "dead"),
                           (self.row["interaction"], "instruction")):
            with patch.dict(obj, {field: True}):
                self.assertFalse(trio_food_review(self.rows))
                self.assertNotIn("_trio_hunter", self.row)

    def test_foreground_low_food_cannot_renew_idle_patrol_forever(self):
        for slot in ("buddy1", "buddy2"):
            row = self.rows[slot]
            obs = row["observation"]
            obs.update(nearby=[], work_targets=[], enemies=[])
            obs["buddy"].update(hunger=24, hunger_max=150, inventory={"torch": 2})
            self.assertEqual(next_job(row, slot, (), 0)[0], "常驻巡采")
            trio_food_review(self.rows)
            for turn in range(83):
                self.assertIsNone(next_job(row, slot, (), turn))
            obs["nearby"] = [dict(guid=101, prefab="berries", product="berries", x=1, z=2,
                                  distance=1, can_take=True)]
            self.assertEqual(next_job(row, slot, (), 83)[1]["prefab"], "berries")

    def test_lab_low_food_yields_to_planner_after_visible_pickups(self):
        for slot in ("buddy1", "buddy2"):
            row = self.rows[slot]
            obs = row["observation"]
            obs.update(nearby=[], work_targets=[], enemies=[])
            obs["buddy"].update(hunger=12, hunger_max=150, inventory={"torch": 2})
            self.assertEqual(next_job(row, slot, (), 46)[0], "常驻巡采")
            row["_lab_short_food"] = True
            self.assertIsNone(next_job(row, slot, (), 46))
            obs["nearby"] = [dict(guid=101, prefab="berries", product="berries", x=1, z=2,
                                  distance=1, can_take=True)]
            self.assertEqual(next_job(row, slot, (), 46)[1]["prefab"], "berries")
            obs.update(nearby=[])
            obs["buddy"]["hunger"] = 60
            self.assertEqual(next_job(row, slot, (), 47)[0], "常驻巡采")

    def test_stop_blind_repeat_keep_visible_food(self):
        self.b["hunger"] = 41
        self.assertEqual(next_job(self.row, "buddy4", (), 0)[1]["type"], "explore")
        trio_food_review(self.rows)
        self.assertIsNone(next_job(self.row, "buddy4", (), 0))
        self.obs["nearby"] = [dict(guid=101, prefab="meat", product="meat", x=1, z=2,
                                   distance=1, can_take=True)]
        self.assertEqual(next_job(self.row, "buddy4", (), 0)[1]["prefab"], "meat")

    def test_local_search_does_not_replace_planner(self):
        trio_food_review(self.rows)
        hunter = Forager("buddy4")
        client = SimpleNamespace(pending=False, local_routines=True, rpc=AsyncMock())
        board = dict(tasks=[dict(title="搜索", target=dict(type="explore", stop_on_products=["meat"]))])
        with patch.object(hunter, "patch", return_value=board) as proposed:
            self.assertFalse(asyncio.run(hunter.step(client, dict(members=self.rows))))
            proposed.assert_called_once()
            client.rpc.assert_not_called()

    def test_flying_prey_is_not_emergency_food(self):
        plan = dict(tasks=[dict(target=dict(type="attack", target_guid=17))])
        prey = dict(guid=17, prefab="crow")
        self.obs["enemies"] = [prey]
        for name in ("crow", "robin", "robin_winter", "canary"):
            prey.update(prefab=name)
            with self.assertRaisesRegex(ValueError, "flying birds"):
                check_hunting_trip(plan, self.row)
        for changes in (dict(targeting_buddy=True), dict(asleep=True), dict(prefab="tallbird")):
            with patch.dict(prey, changes):
                check_hunting_trip(plan, self.row)
        self.row["interaction"]["instruction"] = "玩家命令"
        check_hunting_trip(plan, self.row)
