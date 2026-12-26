"""Regression tests for the 4 live-run audit fixes (focus cap, OpenAI normalizer, night tool guard, voice throttle)."""
import unittest

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.planning.model_backend import _normalize_openai_plan
from team_capabilities.voice.fish_game_voice import Speech


class LiveRunAuditFixesTest(unittest.TestCase):
    def test_1_forager_patch_demotes_excess_focus_instead_of_raising(self):
        """Board already has 2 focused tasks -> Forager snack patch must demote 1 and validate cleanly."""
        row = {
            "ready": True,
            "version": 3,
            "intent_version": 2,
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "observation": {
                "bound": True,
                "world": {"world_id": "w1", "day": 3, "phase": "day", "seconds_until_next_phase": 180},
                "buddy": {
                    "guid": 1, "prefab": "wendy", "dead": False,
                    "health": 150, "health_max": 150,
                    "hunger": 60, "hunger_max": 150,
                    "sanity": 200, "sanity_max": 200,
                    "position": {"x": 0, "z": 0},
                    "inventory": {"berries": 3, "torch": 1},
                },
                "foods": [{"prefab": "berries", "count": 3, "hunger_delta": 12.5, "health_delta": 0, "sanity_delta": 0}],
                "equipment": [{"guid": 10, "prefab": "torch", "usable": True, "fuel_percent": 0.9}],
                "capabilities": ["eat", "collect", "move", "search", "equip", "work"],
                "nearby": [],
                "enemies": [],
                "perception": {"hazards": [], "points": [{"id": "0:1", "x": 4, "z": 0}]},
            },
            "current_task_board": {
                "board_id": "b1",
                "day": 3,
                "goal": "建家过冬",
                "tasks": [
                    {"id": "t1", "title": "采石", "priority": 2, "focus": True, "status": "ready",
                     "target": {"type": "inventory", "prefab": "rocks", "count": 12}},
                    {"id": "t2", "title": "砍木", "priority": 3, "focus": True, "status": "ready",
                     "target": {"type": "inventory", "prefab": "log", "count": 12}},
                ],
            },
        }
        actor = Forager("buddy1")
        patch = actor.patch(row, 100)
        self.assertIsNotNone(patch)
        merged = validate_plan(patch, row)
        focused = [t for t in merged["tasks"] if t.get("focus")]
        self.assertLessEqual(len(focused), 2)
        self.assertTrue(any(t["id"].startswith("0_snack_") and t["focus"] for t in merged["tasks"]))

    def test_2_openai_plan_normalizer_fixes_synonyms_and_focus_overflow(self):
        raw = {
            "assignments": {
                "buddy1": {
                    "reply": "继续",
                    "tasks": [
                        {"id": "a", "priority": 1, "focus": True, "type": "use_existing_torch"},
                        {"id": "b", "priority": 2, "focus": True, "target": {"type": "equip_pickaxe"}},
                        {"id": "c", "priority": 3, "focus": True, "type": "stay"},
                    ],
                }
            }
        }
        norm = _normalize_openai_plan(raw)
        tasks = norm["assignments"]["buddy1"]["tasks"]
        self.assertEqual((tasks[0]["type"], tasks[0]["prefab"]), ("equip", "torch"))
        self.assertNotIn("target", tasks[1])
        self.assertEqual((tasks[1]["type"], tasks[1]["prefab"]), ("equip", "pickaxe"))
        self.assertEqual(sum(1 for t in tasks if t.get("focus")), 2)
        self.assertFalse(tasks[2]["focus"])

    def test_3_night_work_does_not_unequip_only_hand_torch(self):
        obs = {
            "world": {"day": 4, "phase": "night", "seconds_until_next_phase": 40},
            "buddy": {"guid": 1, "position": {"x": 10, "z": 10}, "inventory": {"torch": 1, "pickaxe": 1, "rocks": 0}},
            "capabilities": ["equip", "work", "collect", "move"],
            "equipment": [
                {"guid": 10, "prefab": "torch", "slot": "hands", "usable": True, "equipped": True, "tools": []},
                {"guid": 11, "prefab": "pickaxe", "slot": "hands", "usable": True, "equipped": False, "tools": ["MINE"]},
            ],
            "work_targets": [
                {"guid": 99, "prefab": "rock1", "work": "MINE", "products": ["rocks"], "distance": 2, "x": 11, "z": 10}
            ],
            "nearby": [],
            "refueling": {"targets": []},
        }
        tasks = CompanionTasks()
        plan = validate_plan({
            "goal": "采石",
            "tasks": [{"id": "m1", "title": "采石", "priority": 1, "target": {"type": "inventory", "prefab": "rocks", "count": 4, "allow_search": False}}],
        }, {"observation": obs, "interaction": {"mode": "autonomous"}})
        tasks.adopt(plan, obs)

        # In pitch darkness with only a hand torch, must NOT equip pickaxe (which triggers darkness reflex -> equipped_tool_required).
        _, op, _ = tasks.next_action(obs)
        self.assertNotEqual(op, "equip")
        self.assertEqual(op, "waiting")

        # Next to a lit firepit at night -> safe to equip pickaxe!
        obs["refueling"]["targets"] = [{"prefab": "firepit", "lit": True, "distance": 2.0}]
        _, op2, args2 = tasks.next_action(obs)
        self.assertEqual((op2, args2["item_guid"]), ("equip", 11))

    def test_4_speech_error_throttle_state_initialized(self):
        sp = Speech()
        self.assertIsInstance(sp._last_err, dict)

    def test_5_duplicate_build_scopes_to_camp_and_prompts_surface_existing_lab(self):
        from team_capabilities.camp.buddy_camp_dispatch import duplicate_build
        from team_capabilities.camp.buddy_camp import base_plan
        from team_capabilities.camp.buddy_foundation import foundation_hint

        row = {
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "camp_portal": {"id": "building:106546", "prefab": "multiplayer_portal", "x": -258, "z": -38},
            "observation": {
                "bound": True,
                "world": {"world_id": "w1", "day": 3, "phase": "day", "season": "autumn"},
                "buddy": {"prefab": "wendy", "dead": False, "position": {"x": -300, "z": 40}, "inventory": {}},
                "places": {
                    "home": {"id": "home:1", "anchor_id": "building:106546", "prefab": "multiplayer_portal", "x": -258, "z": -38},
                    "buildings": [
                        {"id": "building:106546", "prefab": "multiplayer_portal", "x": -258, "z": -38, "status": "unconfirmed"},
                        {"id": "building:119618", "prefab": "firepit", "x": -256, "z": -34, "status": "unconfirmed"},
                        {"id": "building:119462", "prefab": "researchlab", "x": -254, "z": -38, "status": "unconfirmed"},
                    ],
                },
                "perception": {"hazards": []},
                "capabilities": ["place", "visit_building"],
            },
            "household": {"world_id": "w1", "members": {"buddy1": {"verified": True, "available": {}, "reserved": {}, "jobs": []}}},
        }
        # Same camp (<=14 tiles from camp_anchor): blocks stacking a 2nd researchlab next to the first
        near_lab = {"type": "structure", "prefab": "researchlab", "recipe_id": "researchlab", "x": -255, "z": -36, "radius": 6}
        self.assertTrue(duplicate_build(row, near_lab))
        # Distant site (>14 tiles away): NOT globally hard-banned (allows satellite bases)
        remote_lab = {"type": "structure", "prefab": "researchlab", "recipe_id": "researchlab", "x": -300, "z": 40, "radius": 6}
        self.assertFalse(duplicate_build(row, remote_lab))
        # Real root-cause fix: base_plan & foundation_hint clearly surface building:119462 & explain unconfirmed != missing
        bp = base_plan(row["observation"], {}, [], row["camp_portal"], household=row["household"])
        self.assertIn("building:119462", bp.get("已有科技", ""))
        fh = foundation_hint(row, "buddy1")
        self.assertEqual(fh.get("id"), "building:119462")
        self.assertEqual(fh.get("建筑"), "researchlab")

    def test_6_wendy_with_abigail_and_spear_can_hunt_lone_tallbird(self):
        from team_capabilities.combat.buddy_hunts import route
        row = {
            "ready": True,
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "household": {"world_id": "w1", "complete": True, "stock": {}, "hunt_marks": [], "members": {"buddy1": {"verified": True}}},
            "observation": {
                "bound": True,
                "host_manager": True,
                "owner": {"guid": 1},
                "world": {"world_id": "w1", "season": "autumn", "day": 3, "phase": "day", "seconds_until_next_phase": 180},
                "buddy": {
                    "guid": 1, "prefab": "wendy", "dead": False,
                    "health": 150, "health_max": 150, "hunger": 100, "hunger_max": 150, "sanity": 180, "sanity_max": 200,
                    "position": {"x": 20, "z": 0},
                    "inventory": {"spear": 1, "torch": 1},
                },
                "places": {"home": {"id": "home:1", "x": 0, "z": 0}, "buildings": []},
                "capabilities": ["combat", "attack", "equip", "move", "collect", "home"],
                "equipment": [
                    {"guid": 10, "prefab": "spear", "usable": True},
                    {"guid": 11, "prefab": "torch", "usable": True, "fuel_percent": 0.9},
                ],
                "sister_summoned": True,
                "sister_ready": True,
                "sister_active": False,
                "sister_target": None,
                "enemies": [{"guid": 777, "prefab": "tallbird", "health": 800, "hostile": True, "distance": 10, "x": 30, "z": 0}],
                "perception": {"hazards": []},
                "nearby": [],
            },
        }
        # Solo Wendy with Abigail + spear attacks lone tallbird
        act = route(row, "buddy1", restricted=set())
        self.assertEqual(act, {"type": "attack", "target_guid": 777, "min_health_ratio": 0.45})

        # Without Abigail summoned -> refuses
        row["observation"]["sister_summoned"] = False
        self.assertIsNone(route(row, "buddy1", restricted=set()))

        # Without melee weapon -> refuses
        row["observation"]["sister_summoned"] = True
        row["observation"]["equipment"] = [{"guid": 11, "prefab": "torch", "usable": True, "fuel_percent": 0.9}]
        self.assertIsNone(route(row, "buddy1", restricted=set()))

    def test_7_dusk_guides_model_without_hard_blocking_plan(self):
        from team_capabilities.survival.buddy_evening import check_plan, teamwork

        row = {
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "自主生存，建家过冬", "instruction": None, "messages": []},
            "household": {"world_id": "w1", "members": {"buddy1": {"verified": True, "reserved": {}, "jobs": []}}},
            "observation": {
                "bound": True,
                "world": {"world_id": "w1", "day": 3, "phase": "dusk", "season": "autumn", "seconds_until_next_phase": 110},
                "buddy": {
                    "prefab": "wendy", "dead": False, "freezing": False, "overheating": False, "temperature": 28,
                    "health": 150, "health_max": 150, "hunger": 125, "hunger_max": 150, "sanity": 180, "sanity_max": 200,
                    "position": {"x": -256, "z": -37}, "inventory": {"log": 4, "torch": 1},
                },
                "places": {
                    "home": {"id": "home:1", "x": -258, "z": -38},
                    "buildings": [{"id": "building:119618", "prefab": "firepit", "status": "observed", "arrived": True, "x": -256, "z": -34}],
                },
                "refueling": {"targets": [{"building_id": "building:119618", "prefab": "firepit", "lit": False, "fuel_percent": 0.0}]},
            },
        }
        stay_plan = {"tasks": [{"id": "night_home_d3", "target": {"type": "stay_home", "home_id": "home:1", "radius": 12}}]}
        refuel_plan = {"tasks": [{"id": "refuel_pit_d3", "target": {"type": "refuel", "building_id": "building:119618", "fuel_prefab": "log", "count": 1}}]}

        # Model retains full autonomy: check_plan does NOT hard-block stay_home or refuel in dusk
        check_plan(stay_plan, row)
        check_plan(refuel_plan, row)

        # Instead, teamwork() clearly explains dusk has no Charlie so the model keeps working until ~20s before night
        hints_early = teamwork({"buddy1": row})
        self.assertIn("不会刷查理", hints_early["buddy1"]["黄昏"])

        row["observation"]["world"]["seconds_until_next_phase"] = 18
        hints_late = teamwork({"buddy1": row})
        self.assertIn("即将入夜", hints_late["buddy1"]["黄昏"])

    def test_8_fire_hint_waits_until_imminent_nightfall_in_dusk(self):
        from team_capabilities.survival.buddy_fire import fire_hint

        row = {
            "camp_portal": {"prefab": "multiplayer_portal", "x": -258, "z": -38},
            "household": {"world_id": "w1", "members": {"buddy1": {"verified": True, "reserved": {}, "jobs": []}}},
            "observation": {
                "bound": True,
                "capabilities": ["refuel"],
                "world": {"world_id": "w1", "day": 3, "phase": "dusk", "season": "autumn", "seconds_until_next_phase": 40},
                "buddy": {"prefab": "wendy", "dead": False, "freezing": False, "overheating": False, "temperature": 28,
                          "position": {"x": -256, "z": -37}, "inventory": {"log": 4}},
                "places": {
                    "home": {"id": "home:1", "prefab": "multiplayer_portal", "x": -258, "z": -38},
                    "buildings": [{"id": "building:119618", "prefab": "firepit", "status": "observed", "arrived": True, "x": -256, "z": -34}],
                },
                "refueling": {"targets": [{"building_id": "building:119618", "prefab": "firepit", "lit": False, "fuel_percent": 0.0}]},
                "perception": {"hazards": []},
            },
        }
        # 40s left in dusk: should NOT refuel yet
        hint_40 = fire_hint(row, "buddy1")
        self.assertNotIn("候选动作", hint_40)

        # 15s left in dusk: NOW refuel
        row["observation"]["world"]["seconds_until_next_phase"] = 15
        hint_15 = fire_hint(row, "buddy1")
        self.assertEqual(hint_15.get("候选动作"), {"type": "refuel", "building_id": "building:119618", "fuel_prefab": "log", "count": 1})

    def test_9_openai_normalizer_flattens_nested_target_and_caps_merged_focus(self):
        from executor.board_contract import validate_team_plan

        context = {
            "request_ids": ["buddy1"],
            "members": {
                "buddy1": {
                    "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
                    "current_task_board": {
                        "kind": "task_board",
                        "schema": 2,
                        "execution_policy": "priority_goals",
                        "day": 4,
                        "goal": "建家过冬",
                        "tasks": [
                            {
                                "id": "torch_night3",
                                "title": "craft torch",
                                "priority": 1,
                                "focus": True,
                                "status": "blocked",
                                "target": {"type": "inventory", "prefab": "torch", "count": 1},
                                "depends_on": [],
                            },
                        ],
                    },
                    "observation": {
                        "bound": True,
                        "world": {"world_id": "w1", "day": 4, "phase": "day", "season": "autumn"},
                        "buddy": {"prefab": "wendy", "dead": False, "inventory": {}},
                        "capabilities": ["collect", "hunger"],
                        "recipes": {},
                        "places": {"buildings": []},
                        "containers": [],
                    },
                }
            },
        }
        raw = {
            "assignments": {
                "buddy1": {
                    "reply": "先找胡萝卜吃饱。",
                    "tasks": [
                        {
                            "id": "d4_carrots",
                            "type": "inventory",
                            "priority": 1,
                            "focus": True,
                            "target": {"prefab": "carrot", "count": 4, "allow_search": True},
                        },
                        {
                            "id": "d4_fill_belly",
                            "type": "hunger_ratio",
                            "priority": 2,
                            "focus": True,
                            "depends_on": ["d4_carrots"],
                            "target": {"at_least": 0.75},
                        },
                    ],
                }
            }
        }
        norm = _normalize_openai_plan(raw, context)
        t0, t1 = norm["assignments"]["buddy1"]["tasks"]
        self.assertNotIn("target", t0)
        self.assertEqual(t0["prefab"], "carrot")
        self.assertNotIn("target", t1)
        self.assertEqual(t1["at_least"], 0.75)
        # torch_night3 retains 1 focus slot, so only d4_carrots keeps focus=True
        self.assertTrue(t0["focus"])
        self.assertFalse(t1["focus"])
        validated = validate_team_plan(norm, context)
        self.assertEqual(len(validated["assignments"]), 1)

    def test_10_fit_focus_budget_handles_done_depended_task(self):
        from team_capabilities.execution.buddy_forage import fit_focus_budget
        from executor.board_contract import validate_plan

        row = {
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "current_task_board": {
                "kind": "task_board",
                "schema": 2,
                "execution_policy": "priority_goals",
                "day": 4,
                "goal": "建家过冬",
                "tasks": [
                    {
                        "id": "d4_carrots",
                        "title": "gather carrots",
                        "priority": 1,
                        "focus": True,
                        "status": "done",
                        "target": {"type": "inventory", "prefab": "carrot", "count": 4},
                        "depends_on": [],
                    },
                    {
                        "id": "d4_fill_belly",
                        "title": "fill belly",
                        "priority": 2,
                        "focus": True,
                        "status": "blocked",
                        "target": {"type": "hunger_ratio", "at_least": 0.75},
                        "depends_on": ["d4_carrots"],
                    },
                ],
            },
            "observation": {
                "bound": True,
                "world": {"world_id": "w1", "day": 4, "phase": "day", "season": "autumn"},
                "buddy": {"prefab": "wendy", "dead": False, "inventory": {"carrot": 1}},
                "capabilities": ["collect", "eat", "hunger"],
                "recipes": {},
                "places": {"buildings": []},
                "containers": [],
            },
        }
        patch = {
            "goal": "建家过冬",
            "tasks": [{"id": "0_snack_1", "title": "eat", "priority": 1, "focus": True, "target": {"type": "eat", "prefab": "carrot", "count": 1}}],
            "cancel_task_ids": [],
        }
        fit_focus_budget(patch, row)
        # Must demote d4_carrots (done, still retained due to depends_on) so merged board has <= 2 focused tasks
        demoted = {t["id"]: t["focus"] for t in patch["tasks"]}
        self.assertFalse(demoted.get("d4_carrots", True))
        validate_plan(patch, row)

    def test_11_wendy_clears_quarry_tallbird_while_abigail_engages_and_pack_near_full(self):
        from team_capabilities.combat.buddy_hunts import route

        # Replays exact 12:40 live quarry state: Abigail engaging tallbird, 14/15 pack, pickaxe only, hunger 40%
        row = {
            "ready": True,
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "household": {"world_id": "w1", "complete": True, "stock": {}, "hunt_marks": [], "members": {"buddy1": {"verified": True}}},
            "observation": {
                "bound": True,
                "host_manager": True,
                "owner": {"guid": 1},
                "world": {"world_id": "w1", "day": 4, "phase": "day", "season": "autumn", "seconds_until_next_phase": 180},
                "buddy": {
                    "guid": 1, "prefab": "wendy", "dead": False,
                    "health": 150, "health_max": 150, "hunger": 60, "hunger_max": 150, "sanity": 180, "sanity_max": 200,
                    "position": {"x": 20, "z": 0},
                    "inventory": {f"item_{i}": 1 for i in range(13)} | {"pickaxe": 1},
                },
                "places": {"home": {"id": "home:1", "x": 0, "z": 0}, "buildings": []},
                "capabilities": ["combat", "attack", "equip", "move", "collect", "home"],
                "equipment": [
                    {"guid": 10, "prefab": "pickaxe", "usable": True},
                    {"guid": 11, "prefab": "torch", "usable": True, "fuel_percent": 0.9},
                ],
                "sister_summoned": True,
                "sister_ready": True,
                "sister_active": True,
                "sister_target": "tallbird",
                "enemies": [{"guid": 888, "prefab": "tallbird", "health": 720, "hostile": True, "distance": 9, "x": 29, "z": 0}],
                "perception": {"hazards": []},
                "nearby": [],
            },
        }
        act = route(row, "buddy1", restricted=set())
        self.assertEqual(act, {"type": "attack", "target_guid": 888, "min_health_ratio": 0.45})

    def test_12_day3_forage_deprioritizes_carrot_search_and_picks_dropped_meat_first(self):
        from team_capabilities.execution.buddy_forage import choose

        obs = {
            "world": {"day": 4, "phase": "day", "seconds_until_next_phase": 180},
            "buddy": {"prefab": "wendy", "hunger": 65, "hunger_max": 150, "position": {"x": 0, "z": 0}, "inventory": {}},
            "capabilities": ["eat", "collect", "search"],
            "foods": [],
            "nearby": [
                {"guid": 1, "product": "carrot", "kind": "pick", "distance": 4, "x": 4, "z": 0},
                {"guid": 2, "product": "meat", "kind": "pickup", "distance": 8, "x": 8, "z": 0},
            ],
            "perception": {"points": [{"x": 10, "z": 10}], "hazards": []},
        }
        # Visible dropped meat beats closer carrot
        act_meat = choose(obs, [], search_ok=True)
        self.assertEqual(act_meat, {"type": "inventory", "prefab": "meat", "count": 1, "allow_search": False})

        # Day 4 long-range search at 43% hunger: searches berries, omits low-value carrot
        obs["nearby"] = []
        act_search = choose(obs, [], search_ok=True)
        self.assertEqual(act_search["type"], "explore")
        self.assertNotIn("carrot", act_search["stop_on_products"])
        self.assertIn("berries", act_search["stop_on_products"])

        # Starving (<=28%) emergency fallback still allows carrot
        obs["buddy"]["hunger"] = 30
        act_emerg = choose(obs, [], search_ok=True)
        self.assertIn("carrot", act_emerg["stop_on_products"])

    def test_13_clear_pack_clutter_eats_stray_petals_and_drops_wild_junk(self):
        from team_capabilities.execution.buddy_forage import clear_pack_clutter

        row = {
            "interaction": {"enabled": True, "mode": "autonomous", "goal": "建家过冬"},
            "camp_portal": {"x": 0, "z": 0},
            "household": {"world_id": "w1", "members": {"buddy1": {"verified": True, "reserved": {}}}},
            "observation": {
                "bound": True,
                "world": {"world_id": "w1", "day": 4, "phase": "day", "season": "autumn"},
                "buddy": {
                    "prefab": "wendy", "dead": False,
                    "health": 140, "health_max": 150, "hunger": 90, "hunger_max": 150,
                    "position": {"x": 40, "z": 0},
                    "inventory": {f"item_{i}": 1 for i in range(11)} | {"petals": 1, "pinecone": 2},
                },
                "places": {"home": {"id": "home:1", "x": 0, "z": 0}, "buildings": []},
                "structures": [],
                "capabilities": ["eat", "drop_item"],
                "foods": [{"prefab": "petals", "count": 1, "health_delta": 1, "hunger_delta": 0, "perish_percent": 0.8}],
                "perception": {"hazards": []},
            },
        }
        # 13/15 slots (<=3 free slots) with 1 stray petal -> eat it for +1 HP and free a slot
        res = clear_pack_clutter(row, "buddy1", restricted=set())
        self.assertEqual(res, ("吃花瓣腾格", {"type": "eat", "prefab": "petals", "count": 1}))

        # Even with plenty of slots (8 free), if petals are already stale (<=50% fresh), eat before rot
        row["observation"]["buddy"]["inventory"] = {"petals": 1, "torch": 1}
        row["observation"]["foods"][0]["perish_percent"] = 0.4
        res_stale = clear_pack_clutter(row, "buddy1", restricted=set())
        self.assertEqual(res_stale, ("吃花瓣腾格", {"type": "eat", "prefab": "petals", "count": 1}))

        # In the wild with 14/15 full pack and no petals -> drop disposable pinecone clutter
        row["observation"]["buddy"]["inventory"] = {f"item_{i}": 1 for i in range(13)} | {"pinecone": 2}
        row["observation"]["foods"] = []
        res_drop = clear_pack_clutter(row, "buddy1", restricted=set())
        self.assertEqual(res_drop, ("丢杂物腾格", {"type": "drop_item", "prefab": "pinecone", "count": 2}))

        # If carrying sisturn at camp, do NOT eat Wendy's petals
        row["observation"]["buddy"]["inventory"] = {f"item_{i}": 1 for i in range(12)} | {"petals": 2}
        row["observation"]["structures"] = [{"prefab": "sisturn", "status": "observed"}]
        self.assertIsNone(clear_pack_clutter(row, "buddy1", restricted=set()))


if __name__ == "__main__":
    unittest.main()
