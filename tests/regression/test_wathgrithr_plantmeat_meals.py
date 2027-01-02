"""Check the advertised crock pot catalog and shared-pot harvest safeguards."""
import hashlib
import json
import re
import unittest

from common import camp_work
from executor.companion_tasks import actor_state
from .test_wathgrithr_tallbird_duel import SCRIPTS, run_lua


POT = "building:20"
FILLERS = (
    ["berries"] * 3,
    ["berries_juicy"] * 3,
    ["ice"] * 3,
    ["berries", "berries", "carrot"],
    ["berries", "carrot", "carrot"],
)
NEW = [{"product": "meatballs", "ingredients": items + ["plantmeat"], "cook_seconds": 15}
       for items in FILLERS]
ICE_RABBIT = {"product": "bunnystew", "ingredients": ["ice"] * 3 + ["smallmeat"], "cook_seconds": 10}
CAP_RABBIT = {"product": "meatballs", "ingredients": ["green_cap"] * 2 + ["red_cap", "smallmeat"], "cook_seconds": 15}
BERRY_CAP_RABBIT = {"product": "meatballs", "ingredients": ["berries", "green_cap", "green_cap", "smallmeat"], "cook_seconds": 15}


def read_catalog():
    source = (SCRIPTS / "jev_companion_actions.lua").read_text(encoding="utf-8")
    body = source.split("local MEAL_CATALOG={\n", 1)[1].split("\n}", 1)[0]
    lines = body.splitlines()
    rows = []
    for line in lines:
        match = re.fullmatch(r'\s*{product="(\w+)",ingredients={([^{}]+)},cook_seconds=(\d+)},', line)
        if not match:
            raise AssertionError(f"Unparsed MEAL_CATALOG entry: {line}")
        product, ingredients, seconds = match.groups()
        rows.append(dict(product=product, ingredients=json.loads(f"[{ingredients}]"), cook_seconds=int(seconds)))
    return lines, rows


def observe(meals):
    return actor_state({
        "buddy": {"prefab": "wathgrithr"},
        "places": {"buildings": [{"id": POT, "prefab": "cookpot", "status": "observed"}]},
        "camp_work": {"available": True, "meals": meals, "fixtures": [
            {"building_id": POT, "prefab": "cookpot", "phase": "closed"}]},
    })


def target(items, product="meatballs"):
    raw = dict(type="cook_meal", building_id=POT, product=product, ingredients=items)
    return dict(type="cook_meal", **camp_work.validate_target(raw))


class PlantmeatMeals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines, cls.rows = read_catalog()
        cls.state = observe(cls.rows)

    def test_ordered_catalog(self):
        self.assertEqual(len(self.rows), 204 + len(NEW) + 16 + 2)
        # Original 204 entries with the verified frog leg and three ice correction.
        self.assertEqual(hashlib.sha256("\n".join(self.lines[:204]).encode()).hexdigest(),
                         "1a24aac2d96cdb4eea610a1f5d8e48fb1cad95a73a07cb8c5eebd141bb41b8a0")
        self.assertEqual(self.rows[204:209], NEW)
        self.assertEqual(self.rows[-2:], [CAP_RABBIT, BERRY_CAP_RABBIT])
        self.assertIn(ICE_RABBIT, self.rows[209:])
        combinations = [tuple(sorted(r["ingredients"])) for r in self.rows[209:]]
        self.assertEqual(len(set(combinations)), len(combinations))
        for row in self.rows:
            self.assertEqual(len(row["ingredients"]), 4, row)

    def test_observation_and_queries(self):
        work = self.state["camp_work"]
        self.assertEqual(camp_work.query_meals(work)["meals"], self.rows)
        filtered = camp_work.query_meals(work, "meatballs")["meals"]
        self.assertEqual(filtered, [r for r in self.rows if r["product"] == "meatballs"])
        self.assertEqual(filtered[-2:], [CAP_RABBIT, BERRY_CAP_RABBIT])
        self.assertIn(ICE_RABBIT, camp_work.query_meals(work, "bunnystew")["meals"])

    def test_lua_observation_matches_parsed_rows(self):
        expected = "\n".join(",".join([r["product"], *r["ingredients"], str(r["cook_seconds"])])
                             for r in self.rows)
        run_lua(r"""
local A = require("jev_companion_actions").new({}, {})
local work = A.camp_work({prefab="wathgrithr"}, {})
assert(work.available and #work.meals == %d)
local rows = {}
for i, meal in ipairs(work.meals) do
    rows[i] = meal.product .. "," .. table.concat(meal.ingredients, ",") .. "," .. meal.cook_seconds
end
assert(table.concat(rows, "\n") == [=[%s]=])
""" % (len(self.rows), expected))

    def test_two_green_caps_one_red_cap_and_rabbit(self):
        meal = target(["smallmeat", "green_cap", "red_cap", "green_cap"])
        self.assertIn("not verified", camp_work.target_error(meal, observe(self.rows[:210])))
        self.assertEqual(camp_work.recipe_option(self.state, meal), CAP_RABBIT)
        self.assertEqual(camp_work.target_error(meal, self.state), "")

    def test_rabbit_meat_with_ice_requires_advertised_recipe(self):
        items = ["smallmeat", "ice", "ice", "ice"]
        self.assertIsNone(camp_work.recipe_option(self.state, target(items)))
        meal = target(items, "bunnystew")
        self.assertIn("not verified", camp_work.target_error(meal, observe(self.rows[:209])))
        self.assertEqual(camp_work.recipe_option(self.state, meal), ICE_RABBIT)
        self.assertEqual(camp_work.target_error(meal, self.state), "")

    def test_exact_counts_and_old_client(self):
        old = observe(self.rows[:204])
        for row in NEW:
            items = row["ingredients"]
            with self.subTest(items=items):
                for order in (items, items[::-1]):
                    meal = target(order)
                    self.assertEqual(meal["ingredients"], items)
                    self.assertEqual(camp_work.recipe_option(self.state, meal), row)
                    self.assertEqual(camp_work.target_error(meal, self.state), "")
                    self.assertIsNone(camp_work.recipe_option(old, meal))
                    self.assertIn("not verified", camp_work.target_error(meal, old))
                with self.assertRaisesRegex(ValueError, "exactly four"):
                    target(items[1:])
        ordinary = target(["meat"] + ["berries"] * 3)
        for state in (old, self.state):
            self.assertEqual(camp_work.recipe_option(state, ordinary)["product"], "meatballs")
            self.assertEqual(camp_work.target_error(ordinary, state), "")

    def test_meatysalad_is_not_meatballs(self):
        meal = target(["plantmeat", "carrot", "carrot", "carrot"])
        self.assertIsNone(camp_work.recipe_option(self.state, meal))
        self.assertIn("not verified", camp_work.target_error(meal, self.state))

    def test_shared_pot_requires_ready_matching_product(self):
        pot = {"building_id": POT, "prefab": "cookpot", "product": "meatballs"}
        for phase in ("cooking", "unavailable"):
            pot["phase"] = phase
            self.assertEqual(camp_work.harvest_error(pot, "meatballs"), "meal_not_ready")
        pot["phase"] = "ready"
        for product, other in (("meatballs", "perogies"), ("perogies", "meatballs")):
            pot["product"] = product
            self.assertEqual(camp_work.harvest_error(pot, other), "meal_product_mismatch")
            self.assertEqual(camp_work.harvest_error(pot, product), "")

    def test_shared_pot_capacity_and_recipient(self):
        run_lua("""
local function yes() return true end
local function no() return false end
local stewer = {product="meatballs", done=false}
function stewer:IsDone() return self.done end
function stewer:IsCooking() return not self.done end
function stewer:Harvest(actor)
    assert(self.done and not self.recipient)
    self.done, self.recipient = false, actor
    actor[self.product] = actor[self.product] + 1
    return true
end
local pot = {GUID=20, prefab="cookpot", IsValid=yes, HasTag=no, components={stewer=stewer}}
local A = require("jev_companion_actions").new({}, {
    distance=function() return 1 end,
    place_target=function(_, id) assert(id=="building:20"); return pot end,
    count=function(actor, product) return actor[product] end,
})
local xiaoke = {prefab="wathgrithr", meatballs=0, components={inventory={IsFull=yes}}}
local wendy = {prefab="wendy", meatballs=0, components={inventory={IsFull=no}}}
local function take(actor, product, expected)
    local q = {op="harvest_meal", args={building_id="building:20", product=product}}
    local ok, reason = A.start(actor, q, {})
    if expected then
        assert(not ok and reason==expected and not q.harvested_product, tostring(reason))
    else
        assert(ok and q.harvested_product==product, tostring(reason))
    end
end
assert(A.camp_work(wendy, {pot}).fixtures[1].phase=="unavailable")
take(wendy, "meatballs", "meal_not_ready")
stewer.done = true
assert(A.camp_work(xiaoke, {pot}).fixtures[1].phase=="ready")
take(wendy, "perogies", "meal_product_mismatch")
take(xiaoke, "meatballs", "inventory_full")
assert(stewer.done and not stewer.recipient)
take(wendy, "meatballs")
assert(stewer.recipient==wendy and wendy.meatballs==1 and xiaoke.meatballs==0)
take(xiaoke, "meatballs", "meal_not_ready")
""")
