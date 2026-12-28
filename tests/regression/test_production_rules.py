"""Unit tests for production_rules.py (A2: prerequisite table & safe fallbacks)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]

from team_capabilities.camp import production_rules as pr


def make_obs(
    *,
    home=(0, 0),
    pos=(1, 1),
    buildings=None,
    inventory=None,
    equipment=None,
    recipes=None,
    farm=None,
    season="autumn",
    remaining_days=12,
    phase="day",
    world_id="world_a2",
    capabilities=None,
):
    obs = {
        "world": {
            "world_id": world_id,
            "day": 4,
            "phase": phase,
            "season": season,
            "remaining_days_in_season": remaining_days,
        },
        "buddy": {
            "prefab": "wickerbottom",
            "position": {"x": pos[0], "z": pos[1]},
            "health": 150,
            "health_max": 150,
            "hunger": 120,
            "hunger_max": 150,
            "sanity": 200,
            "sanity_max": 250,
            "inventory": dict(inventory or {}),
        },
        "equipment": list(equipment or []),
        "capabilities": list(capabilities or ["craft", "place", "home", "farm_plot", "storage"]),
        "places": {
            "home": {"x": home[0], "z": home[1]} if home is not None else None,
            "buildings": list(buildings or []),
        },
        "recipes": dict(recipes or {}),
        "farm": dict(farm or {}),
        "enemies": [],
        "containers": [],
    }
    return obs


def recipe(product, ingredients=None, *, ready=False, placement=False, reason=None):
    row = {
        "product": product,
        "supported": True,
        "ready": ready,
        "placement": placement,
        "ingredients": [{"prefab": k, "count": v} for k, v in (ingredients or {}).items()],
    }
    if reason:
        row["reason"] = reason
    return row


def by_id(result):
    return {n["id"]: n for n in result["nodes"]}


class ProductionRulesTests(unittest.TestCase):
    def test_visible_safe_tree_is_an_option_not_inventory(self):
        obs = make_obs(buildings=[dict(id="building:1",prefab="researchlab",status="observed",x=0,z=0)],
                       inventory=dict(charcoal=2,cutstone=3,twigs=9),
                       equipment=[dict(prefab="torch",usable=True)],
                       recipes={"cookpot":recipe("cookpot",dict(charcoal=6,cutstone=3,twigs=6),placement=True)})
        obs["capabilities"].append("ignite_tree")
        obs["camp_work"] = dict(available=True,trees=[dict(guid=102910,status="ignitable")])
        node = by_id(pr.evaluate_production(obs,make_obs()))["cookpot"]
        self.assertEqual(node["status"],"needs_materials")
        self.assertEqual(node["still_to_gather"],{"charcoal":4})

    def test_missing_charcoal_defers_cookpot_and_advances_alternatives(self):
        obs = make_obs(
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"twigs": 6, "flint": 4, "cutstone": 3, "log": 4},
            recipes={
                "researchlab": recipe("researchlab", {"goldnugget": 1, "log": 4, "rocks": 4}, placement=True),
                "shovel": recipe("shovel", {"twigs": 2, "flint": 2}, ready=True, placement=False),
                "cookpot": recipe("cookpot", {"cutstone": 3, "charcoal": 6, "twigs": 6}, ready=False, placement=True),
                "meatrack": recipe("meatrack", {"twigs": 3, "charcoal": 2, "rope": 3}, ready=False, placement=True),
            },
            farm={"has_field": False, "options": []},
        )
        peer = make_obs(inventory={"cutgrass": 10, "twigs": 6, "log": 8})
        res = pr.evaluate_production(obs, peer)
        nodes = by_id(res)

        self.assertEqual(nodes["cookpot"]["status"], "deferred")
        self.assertEqual(nodes["cookpot"]["block_reason"], "missing_rare_material:charcoal")
        self.assertIn("ignite_tree(tree_guid)", nodes["cookpot"]["resume_condition"])
        self.assertNotIn("阿吉", nodes["cookpot"]["resume_condition"])
        self.assertIn("shovel", nodes["cookpot"]["alternatives"])
        self.assertIn("farm_cycle", nodes["cookpot"]["alternatives"])

        # Manager must not stall on cookpot: shovel is immediately ready to craft.
        next_ids = [n["id"] for n in res["next_actions"]["camp_manager"]]
        self.assertIn("shovel", next_ids)
        self.assertNotIn("cookpot", next_ids)

    def test_no_seeds_blocks_empty_tilling_and_hoe_crafting(self):
        obs = make_obs(
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"twigs": 4, "flint": 4},
            recipes={
                "farm_hoe": recipe("farm_hoe", {"twigs": 2, "flint": 2}, ready=True, placement=False),
                "shovel": recipe("shovel", {"twigs": 2, "flint": 2}, ready=True, placement=False),
            },
            farm={"has_field": True, "fields": 1, "plants": 0, "empty_mounds": 0, "options": []},
        )
        res = pr.evaluate_production(obs, make_obs(inventory={}))
        nodes = by_id(res)

        self.assertFalse(res["diagnostics"]["seeding"]["allow_till"])
        self.assertFalse(res["diagnostics"]["seeding"]["need_hoe"])
        self.assertEqual(res["diagnostics"]["seeding"]["block_reason"], "no_viable_seeds")
        self.assertEqual(nodes["farm_hoe"]["status"], "blocked")
        self.assertEqual(nodes["farm_hoe"]["block_reason"], "no_viable_seeds")
        self.assertNotIn("farm_hoe", [n["id"] for n in res["next_actions"]["camp_manager"]])

        # When 4 plants are already growing and only 4 reserve seeds remain, protect seed reserve.
        obs_reserve = make_obs(
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"carrot_seeds": 4, "twigs": 4, "flint": 4},
            recipes={"farm_hoe": recipe("farm_hoe", {"twigs": 2, "flint": 2}, ready=True, placement=False)},
            farm={"has_field": True, "fields": 1, "plants": 4, "empty_mounds": 0, "options": []},
        )
        res_reserve = pr.evaluate_production(obs_reserve)
        self.assertFalse(res_reserve["diagnostics"]["seeding"]["allow_till"])
        self.assertEqual(res_reserve["diagnostics"]["seeding"]["block_reason"], "seed_reserve_protected")

        # When 5 seasonal seeds are carried (> 4 reserve) and no hoe is owned, hoe becomes actionable.
        obs_ok = make_obs(
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"carrot_seeds": 5, "twigs": 4, "flint": 4},
            recipes={"farm_hoe": recipe("farm_hoe", {"twigs": 2, "flint": 2}, ready=True, placement=False)},
            farm={"has_field": True, "fields": 1, "plants": 4, "empty_mounds": 0, "options": []},
        )
        res_ok = pr.evaluate_production(obs_ok)
        self.assertTrue(res_ok["diagnostics"]["seeding"]["need_hoe"])
        self.assertEqual(by_id(res_ok)["farm_hoe"]["status"], "ready")

    def test_missing_nutrients_reports_exact_safe_sources_and_peer_stock(self):
        obs = make_obs(
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"spoiled_food": 2},
            farm={
                "has_field": True,
                "fields": 1,
                "plants": 4,
                "tile": {"nutrients": [0, 2, 0], "demand": [4, 4, 4]},
                "options": [],
            },
        )
        peer = make_obs(inventory={"poop": 3})
        res = pr.evaluate_production(obs, peer)
        nut = res["diagnostics"]["nutrients"]

        self.assertEqual(nut["status"], "deficient")
        labels = [item["label"] for item in nut["missing"]]
        self.assertEqual(labels, ["催长", "堆肥", "粪肥"])
        self.assertEqual(nut["owned_matching"], {"spoiled_food": 2})
        self.assertEqual(nut["peer_matching"], {"poop": 3})
        # Sources match buddy_fields.SOURCES
        self.assertIn("spoiled_fish", nut["missing"][0]["sources"])
        self.assertIn("compost", nut["missing"][1]["sources"])
        self.assertIn("guano", nut["missing"][2]["sources"])
        # Forager queue includes fertilizer source guidance
        fert_entries = [x for x in res["next_actions"]["forager"] if x["kind"] == "fertilizer_sources"]
        self.assertEqual(len(fert_entries), 1)
        self.assertEqual([m["label"] for m in fert_entries[0]["missing"]], ["催长", "堆肥", "粪肥"])

    def test_watering_never_crafts_duplicate_can_and_handles_frozen_or_missing_pond(self):
        recipes = {"wateringcan": recipe("wateringcan", {"boards": 2, "rope": 1}, ready=True, placement=False)}
        bldg = [{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}]

        # Case 1: Empty can + dry crops + no farm_fill option -> blocked, never re-craft wateringcan.
        obs_empty = make_obs(
            buildings=bldg,
            inventory={"wateringcan": 1},
            recipes=recipes,
            farm={"has_field": True, "fields": 1, "dry": 3, "empty_can": True, "options": []},
        )
        res_empty = pr.evaluate_production(obs_empty)
        self.assertEqual(res_empty["diagnostics"]["watering"]["status"], "blocked")
        self.assertFalse(res_empty["diagnostics"]["watering"]["need_craft"])
        self.assertEqual(by_id(res_empty)["wateringcan"]["status"], "blocked")
        self.assertEqual(by_id(res_empty)["wateringcan"]["block_reason"], "water_source_unavailable")
        self.assertNotIn("wateringcan", [n["id"] for n in res_empty["next_actions"]["camp_manager"]])

        # Case 2: Winter frozen ponds with dry crops and no can -> blocked, do not craft wateringcan.
        obs_winter = make_obs(
            buildings=bldg,
            season="winter",
            remaining_days=10,
            recipes=recipes,
            farm={"has_field": True, "fields": 1, "dry": 2, "options": []},
        )
        res_winter = pr.evaluate_production(obs_winter)
        self.assertEqual(res_winter["diagnostics"]["watering"]["block_reason"], "water_source_frozen")
        self.assertFalse(res_winter["diagnostics"]["watering"]["need_craft"])

        # Case 3: Autumn dry crops with NO wateringcan -> recommends crafting wateringcan once.
        obs_need = make_obs(
            buildings=bldg,
            season="autumn",
            remaining_days=12,
            recipes=recipes,
            farm={"has_field": True, "fields": 1, "dry": 2, "options": []},
        )
        res_need = pr.evaluate_production(obs_need)
        self.assertTrue(res_need["diagnostics"]["watering"]["need_craft"])
        self.assertEqual(by_id(res_need)["wateringcan"]["status"], "ready")

    def test_allocatable_accounting_and_unknown_values_and_winter_priority(self):
        # Emergency reserve + committed deductions never go negative.
        alloc = pr.allocatable_inventory(
            {"cutgrass": 7, "twigs": 2, "log": 6, "rocks": 3},
            committed={"log": 2, "rocks": 5},
        )
        self.assertEqual(alloc, {"cutgrass": 2, "log": 2})

        # Unknown portal/home/season stays None; portal_site becomes ready explore action.
        obs_unknown = make_obs(home=None, season=None, remaining_days=None, phase=None)
        res_unknown = pr.evaluate_production(obs_unknown)
        self.assertIsNone(res_unknown["season"])
        self.assertIsNone(res_unknown["camp_center"])
        self.assertEqual(by_id(res_unknown)["portal_site"]["status"], "ready")
        self.assertEqual(by_id(res_unknown)["portal_site"]["candidate_action"]["type"], "explore")

        # Late autumn (<= 6 days) elevates firepit & winter gear ahead of cookpot.
        obs_late = make_obs(
            season="autumn",
            remaining_days=5,
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            recipes={
                "firepit": recipe("firepit", {"log": 2, "rocks": 12}, ready=True, placement=True),
                "earmuffshat": recipe("earmuffshat", {"twigs": 1, "rabbit": 2}, ready=False, placement=False),
                "cookpot": recipe("cookpot", {"cutstone": 3, "charcoal": 6, "twigs": 6}, ready=False, placement=True),
            },
        )
        res_late = pr.evaluate_production(obs_late)
        self.assertTrue(res_late["winter_prep"])
        node_ids = [n["id"] for n in res_late["nodes"]]
        self.assertLess(node_ids.index("firepit"), node_ids.index("cookpot"))
        self.assertEqual(res_late["next_actions"]["camp_manager"][0]["id"], "firepit")

        # Out of placement range (> 10 units from camp center) blocks remote placement.
        obs_far = make_obs(
            home=(0, 0),
            pos=(25, 25),
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            recipes={"firepit": recipe("firepit", {"log": 2, "rocks": 12}, ready=True, placement=True)},
        )
        res_far = pr.evaluate_production(obs_far)
        self.assertEqual(by_id(res_far)["firepit"]["status"], "blocked")
        self.assertEqual(by_id(res_far)["firepit"]["block_reason"], "out_of_camp_placement_range")

    def test_consumes_a1_household_contract_and_falls_back_when_absent(self):
        mgr_obs = make_obs(
            world_id=None,
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"log": 1},
            recipes={"firepit": recipe("firepit", {"log": 2, "rocks": 12}, ready=False, placement=True)},
        )
        peer_obs = make_obs(inventory={"log": 10, "rocks": 10})
        # A1 Household says buddy1 only has 1 allocatable log and 4 allocatable rocks (rest reserved).
        household = {
            "world_id": "world_from_a1",
            "stock": {"log": 11, "rocks": 10},
            "available": {"log": 2, "rocks": 4},
            "members": {
                "buddy1": {"available": {"log": 1, "rocks": 4}},
                "buddy2": {"available": {"log": 1}},
            },
            "shortages": {},
            "blocked": [],
            "goal": "build",
            "next": {},
        }
        mgr_row = {"observation": mgr_obs, "household": household, "current_task_board": {"tasks": []}}
        peer_row = {"observation": peer_obs, "household": household}
        res = pr.evaluate_from_rows(mgr_row, peer_row)
        fp = by_id(res)["firepit"]

        self.assertEqual(res["world_id"], "world_from_a1")
        self.assertEqual(res["allocatable_peer_stock"], {"log": 1, "rocks": 4})
        self.assertEqual(fp["handoff_from_peer"], {"log": 1, "rocks": 4})
        self.assertEqual(fp["still_to_gather"], {"rocks": 8})

        # Without household field, gracefully falls back to observation accounting (10 - 2 emergency log = 8).
        res_fallback = pr.evaluate_from_rows({"observation": mgr_obs}, {"observation": peer_obs})
        self.assertEqual(res_fallback["allocatable_peer_stock"], {"log": 8, "rocks": 10})

    def test_winter_readiness_and_empty_search_avoidance(self):
        mgr_obs = make_obs(
            season="autumn",
            remaining_days=4,
            buildings=[{"id": "building:1", "prefab": "researchlab", "status": "observed", "x": 0, "z": 0}],
            inventory={"cutgrass": 15, "twigs": 20, "log": 10, "meatballs": 2, "seeds": 5},
            recipes={"firepit": recipe("firepit", {"log": 2, "rocks": 12}, ready=False, placement=True)},
        )
        mgr_obs["foods"] = [
            {"prefab": "meatballs", "hunger_delta": 62.5, "health_delta": 3, "sanity_delta": 5},
            {"prefab": "seeds", "hunger_delta": 4.6, "health_delta": 0, "sanity_delta": 0},
        ]
        peer_obs = make_obs(
            inventory={"cutgrass": 15, "twigs": 20, "log": 10, "heatrock": 1, "winterhat": 1},
        )
        household = {
            "world_id": "w_winter",
            "stock": {"cutgrass": 30, "twigs": 40, "log": 20},
            "members": {
                "buddy1": {"available": {"log": 8}, "verified": True, "hunger_points": 0.0},
                "buddy2": {"available": {"log": 8}, "verified": True, "hunger_points": 125.0},
            },
            "blocked": {"buddy1": ["rocks"]},
        }
        res = pr.evaluate_from_rows({"observation": mgr_obs, "household": household}, {"observation": peer_obs, "household": household})
        # Empty-search avoidance from A1 household["blocked"]["buddy1"] surfaces on forager supply step.
        supply = next(x for x in res["next_actions"]["forager"] if x["id"] == "firepit")
        self.assertEqual(supply["switch_source_or_region"], ["rocks"])

        # Without daily burn rate, food_days_remaining stays None (never guessed).
        w = res["diagnostics"]["winter"]
        self.assertTrue(w["winter_prep_active"])
        self.assertEqual(w["total_hunger_points"], 125.0)
        self.assertIsNone(w["food_days_remaining"])
        self.assertEqual(w["fuel_shortages"], {"cutgrass": 10, "log": 20})
        self.assertIn("firepit", w["missing_gear"])
        self.assertIn("heatrock×1", w["missing_gear"])
        self.assertIn("winter_hat×1", w["missing_gear"])

        # With known daily burn (75/day per buddy = 150/day team), food runway is computed accurately.
        w_known = pr.evaluate_winter_readiness(mgr_obs, peer_obs, daily_burn_per_buddy=75.0)
        self.assertAlmostEqual(w_known["total_hunger_points"], 125.0)
        self.assertAlmostEqual(w_known["food_days_remaining"], round(125.0 / 150.0, 2))
        self.assertFalse(w_known["ready_for_winter"])


if __name__ == "__main__":
    unittest.main()
