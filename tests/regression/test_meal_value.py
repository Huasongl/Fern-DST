"""Catalog parity, real task-board validation and the day-four snack handoff."""
import re
import unittest
from pathlib import Path

from common.camp_work import SAFE_MEALS, validate_target
from team_capabilities.camp.buddy_camp import menu
from team_capabilities.camp.solo_kitchen import pot_reminder
from team_capabilities.execution.buddy_forage import Forager, choose
from team_capabilities.food.buddy_kitchen import meal_plan
from team_capabilities.food.buddy_recipes_planner import CAMP_WORK_SAFE_MEALS, predict_crockpot_dish
from . import test_solo_kitchen


def catalog():
    path = Path(__file__).resolve().parents[2] / "Fern-DST/mods/team_capabilities/scripts/jev_companion_actions.lua"
    return [dict(product=p, ingredients=re.findall(r'"(\w+)"', g), cook_seconds=int(t))
            for p, g, t in re.findall(r'product="(\w+)",ingredients=\{([^}]+)\},cook_seconds=(\d+)',
                                      path.read_text(encoding="utf-8"))]


class MealValue(unittest.TestCase):
    def kitchen(self, health=125, sanity=200, **materials):
        a = test_solo_kitchen.SoloKitchen()
        a.setUp()
        a.b.update(health=health, health_max=125, hunger=85, hunger_max=150, sanity=sanity, sanity_max=200)
        a.bag.update(materials)
        a.b["position"]["x"] = 0
        pot = dict(id="building:93", status="observed", prefab="cookpot", x=2, z=3, arrived=True)
        a.o["places"]["buildings"].append(pot)
        fx = dict(building_id=pot["id"], prefab="cookpot", phase="closed", items=[], contents_known=True)
        a.o["camp_work"] = dict(available=True, fixtures=[fx], meals=catalog())
        return a

    def test_day11_food_tradeoffs_follow_vitals_and_diet(self):
        from team_capabilities.planning.character_play import character_play
        a = self.kitchen(tomato=1, potato=2, sanity=45)
        a.b.update(prefab="wickerbottom", hunger=28)
        a.o.update(can_roast_produce=True, foods=[
            dict(prefab="tomato", count=1, hunger_delta=12.5, health_delta=3, sanity_delta=0),
            dict(prefab="potato", count=2, hunger_delta=12.5, health_delta=-3, sanity_delta=-5)])
        def hint():
            return character_play(dict(observation=a.o))["个人用餐参考"]
        key = "每份饱食生命理智（已扣溢出）"
        tomato, potato = hint()[key]
        self.assertEqual(tomato["生吃"], tomato["烤熟按新鲜估算"])
        self.assertEqual(potato["生吃"], [12.5, -3, -5])
        self.assertEqual(potato["烤熟按新鲜估算"], [25, 0, 0])
        self.assertIn("兼顾理智", hint())
        a.b.update(prefab="wilson", health=97, hunger=149)
        a.o["foods"][0].update(freshness="stale", health_delta=1.5)
        a.o["refueling"] = dict(targets=[dict(lit=True, prefab="firepit", distance=2.54)])
        self.assertTrue(hint()["三格内见热火"])
        self.assertEqual(hint()[key][0]["生吃"], [1, 1.5, 0])
        self.assertEqual(hint()[key][0]["烤熟按新鲜估算"], [1, 20, 0])
        a.b.update(prefab="wathgrithr")
        a.o["foods"] = []
        self.assertNotIn("个人用餐参考", character_play(dict(observation=a.o)))

    def test_cooked_tomato_reserves_only_the_missing_serving(self):
        from team_capabilities.perception.buddy_household import _claim
        a = self.kitchen(tomato=2, tomato_cooked=1)
        a.o["can_roast_produce"] = True
        job = dict(target=dict(type="eat", prefab="tomato_cooked", count=2))
        self.assertEqual(_claim(job, a.o), {"tomato": 1, "tomato_cooked": 1})

    def test_dinner_forecast_allows_one_spare_pot_before_the_queue(self):
        from team_capabilities.food.buddy_kitchen import evening_kitchen
        a = self.kitchen(cutstone=3, twigs=8, charcoal=6)
        a.o["places"]["home"] = dict(id="home", x=0, z=0)
        a.o["world"].update(phase="day", world_id="world")
        a.o["recipes"]["cookpot"].update(ready=True, supported=True, placement=True)
        a.o["capabilities"].append("place")
        free = dict(cutstone=3, twigs=6, charcoal=6)
        crew = dict(buddy1=dict(verified=True, available=free), buddy2=dict(verified=True))
        hh = dict(complete=True, members=crew, available=free, camp_counts=dict(cookpot=1), world_id="world")
        rows = dict(buddy1=dict(observation=a.o, household=hh), buddy2={})
        site = evening_kitchen(rows)["第二口锅"]["可选建造"]["buddy1"]
        self.assertGreater((site["x"]-2)**2 + (site["z"]-3)**2, site["radius"]**2)
        free["twigs"] -= 1
        self.assertEqual(evening_kitchen(rows)["第二口锅"]["可调配还差"], {"twigs": 1})
        crew["buddy1"]["jobs"] = [dict(kind="structure", prefab="cookpot")]
        self.assertIn("已安排", evening_kitchen(rows)["第二口锅"])
        hh["camp_counts"]["cookpot"] = 2
        self.assertNotIn("第二口锅", evening_kitchen(rows))

    def shared_pot(self):
        a = self.kitchen(smallmeat=1, berries_juicy=3)
        self.assertEqual(a.plan()["product"], "meatballs")
        task = a.board["tasks"][0]
        task.update(id="d10_nina_meatballs", depends_on=["buddy1:d10_cook_meatballs"])
        done = set()
        c = test_solo_kitchen.CompanionTasks(team_completed_provider=lambda: done)
        c.adopt(dict(a.board, day=a.o["world"]["day"]), a.o)
        return a, c, done

    def test_day10_cook_can_collect_after_previous_cook_changes_plans(self):
        a, c, done = self.shared_pot()
        dep = "buddy1:d10_cook_meatballs"
        self.assertEqual(c.view(a.o)["tasks"][0]["blocked_reason"], "dependencies: " + dep)
        done.add(dep)
        fx = a.o["camp_work"]["fixtures"][0]
        for _ in range(4):
            t, op, args = c.next_action(a.o)
            self.assertEqual(op, "cook_load")
            item = args["prefab"]
            fx["items"].append(dict(prefab=item, count=1))
            a.bag[item] -= 1
            c.on_result(t["id"], dict(op=op, status="completed", reason="one_item_transferred"), a.o)
        t, op, args = c.next_action(a.o)
        self.assertEqual(op, "start_meal")
        c.on_result(t["id"], dict(op=op, status="completed", reason="pot_started",
                                  data=dict(cook_seconds=15)), a.o)
        done.clear()  # The previous cook starts gathering; their old board is gone.
        fx.update(phase="unavailable", items=[])
        self.assertEqual(c.view(a.o)["tasks"][0]["status"], "maintaining")
        a.o["version"] += 16
        fx.update(phase="ready", product="meatballs")
        t, op, args = c.next_action(a.o)
        self.assertEqual((op, args["product"]), ("harvest_meal", "meatballs"))
        c.on_result(t["id"], dict(op=op, status="completed", reason="meal_harvested:meatballs"), a.o)
        self.assertEqual(c.view(a.o)["status"], "completed")
        self.assertEqual(c.plan["tasks"][0]["depends_on"], [dep])

    def test_pot_release_does_not_unlock_another_order_or_new_prerequisite(self):
        a, c, done = self.shared_pot()
        done.add("buddy1:d10_cook_meatballs")
        self.assertEqual(c.next_action(a.o)[1], "cook_load")
        done.clear()
        c.plan["tasks"][0]["depends_on"].append("buddy2:bring_food")
        self.assertEqual(c.view(a.o)["tasks"][0]["blocked_reason"], "dependencies: buddy2:bring_food")
        fresh = dict(a.board["tasks"][0], id="new_meal", depends_on=["buddy1:d10_cook_meatballs"])
        c.adopt(dict(day=a.o["world"]["day"], goal="下一锅", tasks=[fresh],
                     cancel_task_ids=["d10_nina_meatballs"]), a.o)
        self.assertEqual(c.view(a.o)["tasks"][0]["blocked_reason"], "dependencies: buddy1:d10_cook_meatballs")

    def test_previous_cook_leaving_mid_load_still_requires_actual_ingredients(self):
        a, c, done = self.shared_pot()
        done.add("buddy1:d10_cook_meatballs")
        task, op, args = c.next_action(a.o)
        self.assertEqual(op, "cook_load")
        fx = a.o["camp_work"]["fixtures"][0]
        fx["items"] = [dict(prefab=args["prefab"], count=1)]
        a.bag[args["prefab"]] -= 1
        c.on_result(task["id"], dict(op=op, status="completed", reason="one_item_transferred"), a.o)
        done.clear()
        self.assertEqual(c.next_action(a.o)[1], "cook_load")
        a.bag["berries_juicy"] = 0
        self.assertEqual(c.next_action(a.o)[2]["reason"], "meal_ingredient_missing:berries_juicy")

    def test_order_cannot_take_a_different_dish_after_previous_cook_leaves(self):
        a, c, done = self.shared_pot()
        done.add("buddy1:d10_cook_meatballs")
        fx = a.o["camp_work"]["fixtures"][0]
        fx["items"] = [dict(prefab="berries_juicy", count=3), dict(prefab="smallmeat", count=1)]
        task, op, args = c.next_action(a.o)
        self.assertEqual(op, "start_meal")
        c.on_result(task["id"], dict(op=op, status="completed", reason="pot_started"), a.o)
        done.clear()
        fx.update(phase="ready", items=[], product="frogglebunwich")
        self.assertEqual(c.next_action(a.o)[1:], ("needs_replan", dict(reason="meal_product_mismatch")))

    def test_recheck_recipe_when_a_meal_was_eaten_before_cooking(self):
        for consumed in ("froglegs", "berries"):
            with self.subTest(consumed=consumed):
                a = self.kitchen(froglegs=1, berries=3)
                self.assertEqual(a.plan()["product"], "meatballs")
                c = test_solo_kitchen.CompanionTasks()
                c.adopt(test_solo_kitchen.validate_plan(a.board, a.f.row), a.o)
                a.bag[consumed] -= 1
                action = c.next_action(a.o)
                self.assertEqual(action[1], "needs_replan")
                self.assertEqual(action[2]["reason"], "meal_ingredient_missing:" + consumed)
                self.assertEqual(a.o["camp_work"]["fixtures"][0]["items"], [])

    def test_already_loaded_ingredients_are_credited_once(self):
        a = self.kitchen(froglegs=1, berries=3)
        self.assertEqual(a.plan()["product"], "meatballs")
        c = test_solo_kitchen.CompanionTasks()
        c.adopt(test_solo_kitchen.validate_plan(a.board, a.f.row), a.o)
        a.bag["berries"] = 1
        a.o["camp_work"]["fixtures"][0]["items"] = [dict(prefab="berries", count=2)]
        self.assertEqual(c.next_action(a.o)[1], "cook_load")

    def test_native_catalog_matches_predictor_and_both_allowlists(self):
        self.assertEqual(SAFE_MEALS, CAMP_WORK_SAFE_MEALS)
        self.assertEqual({m["product"] for m in catalog()}, SAFE_MEALS)
        for meal in catalog():
            self.assertEqual(predict_crockpot_dish(meal["ingredients"])["product"], meal["product"], meal)

    def test_frog_legs_can_use_ice_with_and_without_monster_meat(self):
        options = {tuple(sorted(m["ingredients"])) for m in catalog() if m["product"] == "meatballs"}
        for fourth in ("froglegs", "monstermeat"):
            self.assertIn(tuple(sorted(["froglegs"] * 3 + [fourth])), options)
        self.assertIn(("froglegs", "ice", "ice", "monstermeat"), options)
        self.assertNotIn(("froglegs", "ice", "ice", "ice"), options)
        stews = [m["ingredients"] for m in catalog() if m["product"] == "bunnystew"]
        self.assertIn(["froglegs", "ice", "ice", "ice"], stews)
        self.assertNotIn(("froglegs", "ice", "monstermeat", "monstermeat"), options)

    def test_native_meat_recipes_cover_caps_crops_and_drumsticks(self):
        recipes = {(m["product"], tuple(sorted(m["ingredients"]))): m["cook_seconds"] for m in catalog()}
        def check(product, seconds, *items):
            self.assertEqual(recipes.get((product, tuple(sorted(items)))), seconds, (product, items))

        for item in ("berries", "berries_juicy", "carrot"):
            check("meatballs", 15, "drumstick", item, item, item)
        for item in ("berries", "carrot"):
            check("meatballs", 15, "drumstick", "berries", "carrot", item)
        for veg in ("carrot", "red_cap", "green_cap", "blue_cap", "potato", "tomato"):
            check("frogglebunwich", 40, "froglegs", veg, "twigs", "twigs")
            check("frogglebunwich", 40, "froglegs", veg, "berries", "berries")
            check("perogies", 20, "bird_egg", "froglegs", veg, "berries")
            for meat in ("meat", "smallmeat", "monstermeat", "drumstick"):
                check("perogies", 20, "bird_egg", meat, veg, "berries")
                check("meatballs", 15, meat, veg, veg, veg)
                check("meatballs", 15, meat, veg, "berries", "berries")
                if veg.endswith("_cap"):
                    check("meatballs", 15, meat, veg, "carrot", "berries")

    def test_spider_meat_and_mixed_mushroom_filler(self):
        for cap in ("red_cap", "green_cap", "blue_cap"):
            for fillers in ((cap, cap, "carrot"), (cap, cap, "berries"), (cap, "carrot", "carrot")):
                with self.subTest(fillers=fillers):
                    bag = dict(monstermeat=1, carrot=fillers.count("carrot"), berries=fillers.count("berries"))
                    bag[cap] = fillers.count(cap)
                    a = self.kitchen(**bag)
                    meal = menu(a.o, [])["可做"]
                    self.assertEqual(meal["product"], "meatballs")
                    self.assertCountEqual(meal["ingredients"], ["monstermeat", *fillers])

    def test_winter_dinner_without_filler(self):
        from team_capabilities.planning.solo_build import camp_facts
        for fourth in ("froglegs","monstermeat"):
            bag = {"froglegs":3}
            bag[fourth] = bag.get(fourth,0)+1
            a = self.kitchen(sanity=44, **bag)
            a.b["prefab"] = "wendy"
            self.assertEqual(menu(a.o,[])["可做"]["product"],"meatballs")
            facts = camp_facts(dict(observation=a.o))
            options = facts["备餐估算（扣除试算用料，任选其一）"]
            dish = next(m for m in options if m["菜品"]=="meatballs")
            self.assertEqual(dish["基础理智"],5)
            self.assertFalse(dish["还缺"])
        self.assertNotIn("可做", menu(self.kitchen(froglegs=2,monstermeat=2).o,[]))

    def test_legacy_advertisement_is_not_a_meatball(self):
        a = self.kitchen(froglegs=1, carrot=3)
        bad = dict(product="meatballs", ingredients=["carrot"]*3 + ["froglegs"])
        a.o["camp_work"]["meals"] = [bad]
        with self.assertRaises(ValueError):
            validate_target(dict(type="cook_meal", building_id="building:93", **bad))
        self.assertFalse(menu(a.o, []))
        self.assertIsNone(a.plan())

    def test_same_backpack_different_diner_needs(self):
        for health, expected in [(125,"meatballs"), (75,"frogglebunwich")]:
            a = self.kitchen(health=health, berries=3, carrot=3, froglegs=1)
            self.assertEqual(a.plan()["product"], expected)
            self.assertEqual(menu(a.o, [])["可做"]["product"], expected)
            self.assertEqual(a.action()[0], "cook_load")

    def test_tall_egg_heals_but_preserve_it_if_another_dinner_fits(self):
        for health, expected in [(125,"meatballs"), (65,"talleggs")]:
            a = self.kitchen(health=health, berries=3, monstermeat=1, carrot=1, tallbirdegg=1)
            self.assertEqual(a.plan()["product"], expected)
            self.assertEqual(a.action()[0], "cook_load")

    def test_cold_drink_only_for_real_need_and_carried_ingredients(self):
        a = self.kitchen(sanity=100, tomato=1, ice=1, carrot=2, monstermeat=1, berries=3)
        self.assertEqual(a.plan()["product"], "vegstinger")
        self.assertEqual(a.action()[0], "cook_load")
        for missing in ("ice", "tomato"):
            a = self.kitchen(sanity=100, carrot=2, ice=1, tomato=1)
            del a.bag[missing]
            a.o["camp_work"]["meals"] = [m for m in catalog() if m["product"]=="vegstinger"]
            self.assertIsNone(a.plan())
            self.assertFalse(menu(a.o, []))
            self.assertIsNone(meal_plan(a.f.row, (), {missing: 1}))
        self.assertIsNone(self.kitchen(carrot=2, ice=1, tomato=1).plan())

    def test_spiralled_potato_preserves_torch_reserve(self):
        self.assertIsNone(self.kitchen(sanity=90, potato=1, twigs=2, berries=1).plan())
        for filler in ("berries", "carrot", "ice"):
            dish = self.kitchen(sanity=90, potato=1, twigs=4, **{filler: 1}).plan()
            self.assertEqual(dish["product"], "potatotornado")
            self.assertEqual(dish["ingredients"].count("twigs"), 2)

    def test_garden_sanity_without_ice(self):
        for product, ingredients in [
                ("potatotornado", dict(potato=1, twigs=4, berries=1)),
                ("mashedpotatoes", dict(garlic=1, potato=2, pumpkin=1)),
                ("salsa", dict(tomato=1, onion=1, berries=2))]:
            a = self.kitchen(sanity=90, **ingredients)
            self.assertEqual(a.plan()["product"], product)
            self.assertEqual(a.action()[0], "cook_load")
            self.assertIsNone(self.kitchen(**ingredients).plan())
            a.bag.pop(next(iter(ingredients)))
            self.assertIsNone(a.plan())
        self.assertEqual(predict_crockpot_dish(["tomato", "onion", "ice", "carrot"])["product"], "salsa")
        self.assertNotEqual(predict_crockpot_dish(["tomato", "onion", "bird_egg", "carrot"])["product"], "salsa")
        self.assertNotEqual(predict_crockpot_dish(["potato", "potato", "garlic", "meat"])["product"], "mashedpotatoes")

    def test_pond_and_farm_substitutions(self):
        for crop in ("asparagus", "tomato"):
            for cap in ("blue_cap", "green_cap"):
                a = self.kitchen(sanity=90, carrot=1, ice=1, **{crop:1, cap:1})
                self.assertEqual(a.plan()["product"], "vegstinger")
                self.assertEqual(a.action()[0], "cook_load")
                single = self.kitchen(health=55, tallbirdegg=1, twigs=1, **{cap:2})
                self.assertEqual(menu(single.o, [])["可做"]["product"], "talleggs")
                egg = self.kitchen(health=65, tallbirdegg=1, **{cap:2})
                self.assertEqual(egg.plan()["product"], "talleggs")
                self.assertEqual(egg.action()[0], "cook_load")

    def test_guard_cannot_take_a_vegetable_drink(self):
        a = self.kitchen(sanity=100, carrot=2, ice=1, tomato=1)
        a.plan()
        a.f.row["_kitchen_diner"] = dict(a.b, prefab="wathgrithr")
        self.assertIsNone(meal_plan(a.f.row, ()))
        a.o["capabilities"].append("eat")
        a.b.update(prefab="wathgrithr")
        a.o["foods"] = [dict(prefab="vegstinger", hunger_delta=25, sanity_delta=33, health_delta=3)]
        self.assertIsNone(choose(a.o, [], False, allow_forage=False))

    def test_after_carrot_rederive_stone_gap_without_live_task(self):
        a = test_solo_kitchen.SoloKitchen()
        a.setUp()
        a.f.pick()
        a.bag.clear()
        a.bag.update(abigail_flower=1, acorn=2, axe=1, cutgrass=3, flint=4, goldnugget=1,
                     log=2, pickaxe=1, pinecone=1, rocks=2, seeds=2, shovel=1, torch=2, twigs=2)
        a.b.update(hunger=82.96875, hunger_max=150, free_slots=1, health=150, health_max=150,
                   sanity=200, sanity_max=200)
        a.o["world"]["day"] = 4
        a.o["work_targets"] = []
        a.o["capabilities"].append("eat")
        row = a.f.row
        row["current_task_board"] = {"tasks": [
            dict(id="meal", status="done", target=dict(type="eat",prefab="carrot",count=1)),
            dict(id="find", status="done", target=dict(type="inventory",prefab="carrot",allow_search=True,count=1))]}
        actor = Forager("buddy1")
        actor.key = (a.o["world"]["world_id"], a.b["guid"], row["intent_version"])
        actor.hungry = True
        self.assertEqual(a.plan()["prefab"], "rocks")
        self.assertEqual(pot_reminder(row)["扣除随身预留后缺"], dict(rocks=7, charcoal=6, twigs=6))
        self.assertIsNone(actor.patch(row,100,manager=True))
        self.assertFalse(actor.hungry)
        a.b["hunger"] = 50
        actor.patch(row,101,manager=True)
        self.assertTrue(actor.hungry)
        self.assertIsNone(pot_reminder(row))
        a.b["hunger"] = 83
        a.o["places"]["buildings"].append(dict(id="building:93",prefab="cookpot",status="observed",x=0,z=2))
        self.assertIsNone(pot_reminder(row))
