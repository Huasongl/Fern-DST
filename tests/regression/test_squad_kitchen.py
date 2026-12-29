"""Exercise real household reservations and camp dispatch with the shipped menu."""
import re
import unittest

from common.game_rules import COLLECT_PRODUCTS, SAFE_FOOD_PREFABS
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks, RESOURCE_NAMES, validate_target
from team_capabilities.camp.buddy_camp import base_plan
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch, KITCHEN
from team_capabilities.camp.buddy_camp_pantry import INGREDIENTS, PLANTS, _diet
from team_capabilities.camp.buddy_supply import CARNIVORE_PLANTS
from team_capabilities.execution.buddy_forage import CARRIED_SAFE_FOODS, CARNIVORE_INEDIBLE_PLANTS
from team_capabilities.food.buddy_kitchen import idle_meal
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from .test_camp_pantry import food
from .test_meal_value import catalog
from .test_squad4_handoff_and_evening import ROOT, make_squad4, sync_household


class SquadKitchen(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.cfg = for_roster(load_config(ROOT / "team_config.example.json"), self.rows)
        self.limits = {s: restricted_actions_for(s, self.cfg) for s in self.rows}
        self.dispatch = CampDispatch()
        self.obs = {s: r["observation"] for s, r in self.rows.items()}
        for i, o in enumerate(self.obs.values(), 1):
            o["buddy"].update(guid=20+i, free_slots=8)
            o["capabilities"] += ["cook_meal", "eat"]
            o.update(foods=[], camp_work=dict(available=True, meals=catalog(), fixtures=[]))
        self.pot("building:93")

    def pot(self, bid):
        for o in self.obs.values():
            o["places"]["buildings"].append(dict(id=bid, prefab="cookpot", status="observed",
                                                 x=1, z=1, arrived=True))
            o["camp_work"]["fixtures"].append(dict(building_id=bid, prefab="cookpot",
                                                   phase="closed", items=[], contents_known=True))

    def plan(self):
        sync_household(self.rows)
        return self.dispatch.plan(self.rows, 10, self.limits, cfg=self.cfg)

    def assert_dish(self, slot, product):
        self.assertEqual(self.dispatch.orders[slot][0], KITCHEN)
        target = self.dispatch.board(slot, self.rows[slot])["tasks"][0]["target"]
        self.assertEqual((target["type"], target["product"]), ("cook_meal", product))
        return target["building_id"]

    def test_hungry_cooks_claim_distinct_pots_before_eating_fillers(self):
        self.pot("building:94")
        for slot in ("buddy1", "buddy2", "buddy3"):
            o = self.obs[slot]
            o["buddy"].update(hunger=52.5, inventory=dict(drumstick=1, berries=2, red_cap=1))
            o["foods"] = [food("berries", 2)]
        orders = self.plan()
        self.assertEqual(self.rows["buddy2"]["household"]["alerts"]["buddy2"], "先解决口粮")
        ids = [self.assert_dish(s, "meatballs") for s in ("buddy2", "buddy1")]
        self.assertEqual(set(ids), {"building:93", "building:94"})
        self.assertNotEqual(orders.get("buddy3", (None,))[0], KITCHEN)

    def test_guard_makes_sandwich_even_beside_a_lit_fire(self):
        o = self.obs["buddy4"]
        o["refueling"] = dict(targets=[dict(prefab="firepit", lit=True, distance=1)])
        o["foods"] = [food("froglegs")]
        for veg in ("carrot", "red_cap"):
            with self.subTest(veg=veg):
                o["buddy"].update(hunger=52.5, inventory={"froglegs":1, veg:1, "twigs":2})
                self.plan()
                self.assert_dish("buddy4", "frogglebunwich")

    def test_raw_caps_cannot_be_used_by_hunger_or_health_fallbacks(self):
        o = self.obs["buddy1"]
        o["capabilities"] += ["hunger", "heal"]
        o["buddy"].update(hunger=25, health=50, inventory=dict(red_cap=1, green_cap=1, blue_cap=1))
        o["foods"] = [dict(food("red_cap"), health_delta=-20), dict(food("green_cap"), sanity_delta=-50),
                      dict(food("blue_cap"), health_delta=20, sanity_delta=-15)]
        for metric in ("hunger_ratio", "health_ratio"):
            task = dict(id="meal", priority=1, title="恢复", target=dict(type=metric, at_least=.75))
            actor = CompanionTasks()
            actor.adopt(validate_plan(dict(goal="自主生存",tasks=[task]), self.rows["buddy1"]), o)
            self.assertEqual(actor.next_action(o)[1], "needs_replan")

    def test_cooking_floor_time_reservations_and_alerts(self):
        row = self.rows["buddy2"]
        b = self.obs["buddy2"]["buddy"]
        b.update(hunger=37.5, inventory=dict(meat=1, berries=3))
        self.plan()
        self.assert_dish("buddy2", "meatballs")
        hh = row["household"]
        def meal():
            return idle_meal(row, "buddy2", ())
        b["hunger"] = 37.4
        self.assertIsNone(meal())
        b.update(hunger=9, hunger_max=30)
        self.assertIsNone(meal())
        b.update(hunger=52.5, hunger_max=150)
        hh["alerts"]["buddy2"] = "先保命回血"
        self.assertIsNone(meal())
        hh["alerts"].clear()
        hh["members"]["buddy2"]["reserved"] = {"berries":1}
        self.assertIsNone(meal())
        hh["members"]["buddy2"].update(reserved={}, available=b["inventory"])
        row["_independent_cook"] = False
        self.assertIsNone(meal())
        b["hunger"] = 90
        self.assertIsNotNone(meal())

    def test_one_missing_ingredient_without_keeper_then_cook_on_receipt(self):
        self.obs["buddy2"]["buddy"]["position"]["x"] = 20
        for dst, src in (("buddy1","buddy3"), ("buddy3","buddy1")):
            with self.subTest(dst=dst):
                cook, donor = self.obs[dst], self.obs[src]
                cook["buddy"].update(hunger=52.5, position=dict(x=0,z=0), inventory=dict(meat=1, berries=2))
                cook["foods"] = [food("berries", 2)]
                donor["buddy"].update(hunger=140, position=dict(x=3,z=0), inventory=dict(green_cap=1))
                donor["foods"] = []
                orders = self.plan()
                self.assertEqual(orders[src][1], dict(type="give_buddy", target_buddy_id=dst,
                                                     prefab="green_cap", count=1))
                self.assertNotIn(dst, orders)
                cook["buddy"]["inventory"]["green_cap"] = 1
                donor["buddy"]["inventory"].clear()
                self.plan()
                self.assert_dish(dst, "meatballs")

    def test_pickable_caps_single_blue_rescue_and_guard_skips_plants(self):
        lua = ROOT / "Fern-DST/mods/team_capabilities/scripts/jev_companion_world.lua"
        picks = re.search(r"local SAFE_PICK=\{([^}]+)\}", lua.read_text(encoding="utf-8"))[1]
        for color in ("red","green","blue"):
            plant, cap = color+"_mushroom", color+"_cap"
            self.assertIn(plant+"=true", picks)
            self.assertEqual(RESOURCE_NAMES[plant], cap)
            self.assertEqual(COLLECT_PRODUCTS[plant], cap)
            self.assertIn(cap, INGREDIENTS)
            self.assertNotIn(cap, set(PLANTS) | set(SAFE_FOOD_PREFABS) | CARRIED_SAFE_FOODS)
            with self.assertRaises(ValueError):
                validate_target(dict(type="eat", prefab=cap, count=2 if color == "blue" else 1))
        crops = {p+s for p in ("potato","tomato","corn","pumpkin") for s in ("","_cooked")}
        self.assertTrue(crops <= set(PLANTS))
        self.assertFalse(crops.intersection(_diet(self.rows["buddy4"])))
        self.assertTrue(crops <= CARNIVORE_PLANTS & CARNIVORE_INEDIBLE_PLANTS)

    def test_blue_rescue_requires_live_food_entry(self):
        o = self.obs["buddy2"]
        o["buddy"].update(hunger=4, inventory={"blue_cap":1})
        task = dict(id="rescue", priority=1, title="急救", target=dict(type="eat", prefab="blue_cap", count=1))
        for visible in (True, False):
            o["foods"] = [dict(food("blue_cap"), health_delta=20, sanity_delta=-15)] if visible else []
            actor = CompanionTasks()
            actor.adopt(validate_plan(dict(goal="补餐",tasks=[task]), self.rows["buddy2"]), o)
            _, action, args = actor.next_action(o)
            self.assertEqual(action, "eat" if visible else "needs_replan")
            self.assertFalse(args.get("roast_nearby"))

    def test_steward_can_pick_nearby_mushroom(self):
        o = self.obs["buddy2"]
        o["nearby"] = [dict(prefab="red_mushroom", product="red_cap", kind="pick",
                            x=2, z=0, distance=2, can_take=True, guid=210)]
        self.assertEqual(self.plan()["buddy2"][1],
                         dict(type="inventory", prefab="red_cap", count=1, allow_search=False))

    def test_birdcage_requires_day_six_and_second_lab(self):
        o = self.obs["buddy2"]
        o["recipes"]["birdcage"] = dict(product="birdcage", supported=True, placement=True, ready=True)
        peers = {s:r for s,r in self.rows.items() if s!="buddy2"}
        def plans(day):
            o["world"]["day"] = day
            return [p["项目"] for p in base_plan(o, {}, [], all_peers=peers)["按序推进"]]
        self.assertNotIn("birdcage", plans(6))
        o["places"]["buildings"].append(dict(id="building:99", prefab="researchlab2",
                                              status="observed", x=1, z=2))
        self.assertNotIn("birdcage", plans(5))
        self.assertIn("birdcage", plans(6))
