"""Goal-driven DST Crock Pot recipe evaluator and anti-waste ingredient planner.

Pure, deterministic, zero-I/O, zero-network, zero-mutation module for DST-Buddy.
Computes the highest-value valid 4-ingredient Crock Pot meal from ONLY verified
carried/accessible inventory for the buddy's active survival goal
(`hunger`, `health`, `sanity`, `warmth`, `cooling`).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import combinations_with_replacement
import math
import re
from typing import Any

# Canonical prefab and camp_work building_id regexes matching common.camp_work.
_PREFAB_RE = re.compile(r"[a-z0-9_]{1,60}")
_BUILDING_ID_RE = re.compile(r"building:[0-9]{1,30}")

SUPPORTED_GOALS: tuple[str, ...] = ("hunger", "health", "sanity", "warmth", "cooling")

# Mirrors Fern-DST/python/common/camp_work.py SAFE_MEALS.
CAMP_WORK_SAFE_MEALS: frozenset[str] = frozenset(
    {
        "meatballs",
        "ratatouille",
        "perogies",
        "baconeggs",
        "bonestew",
        "honeyham",
        "honeynuggets",
        "taffy",
        "trailmix",
        "dragonpie", "talleggs", "frogglebunwich", "vegstinger", "salsa", "mashedpotatoes", "potatotornado", "bunnystew",
    }
)

# Strict prohibitions: seeds and spoiled items must NEVER enter a Crock Pot.
FORBIDDEN_PREFABS: frozenset[str] = frozenset(
    {
        "seeds",
        "seeds_cooked",
        "spoiled_food",
        "rottenegg",
        "spoiled_fish",
        "spoiled_fish_small",
    }
)

INGREDIENT_TAGS: tuple[str, ...] = (
    "meat",
    "veggie",
    "fruit",
    "egg",
    "sweetener",
    "monster",
    "inedible",
    "ice",
    "dairy",
    "fish",
    "seed",
)

# Authentic DST ingredient tag table:
# keys are canonical prefabs; values map non-zero DST tags to float weights.
INGREDIENT_VALUES: dict[str, dict[str, float]] = {
    # --- Meats ---
    "meat": {"meat": 1.0},
    "cookedmeat": {"meat": 1.0},
    "meat_dried": {"meat": 1.0},
    "plantmeat": {"meat": 1.0},
    "smallmeat": {"meat": 0.5},
    "cookedsmallmeat": {"meat": 0.5},
    "smallmeat_dried": {"meat": 0.5},
    "morsel": {"meat": 0.5},
    "drumstick": {"meat": 0.5},
    "drumstick_cooked": {"meat": 0.5},
    "froglegs": {"meat": 0.5},
    "froglegs_cooked": {"meat": 0.5},
    "batwing": {"meat": 0.5},
    "monstermeat": {"meat": 1.0, "monster": 1.0},
    "cookedmonstermeat": {"meat": 1.0, "monster": 1.0},
    "monstermeat_dried": {"meat": 1.0, "monster": 1.0},
    "fish": {"meat": 0.5, "fish": 1.0},
    "fish_cooked": {"meat": 0.5, "fish": 1.0},
    "pondfish": {"meat": 0.5, "fish": 1.0},
    "eel": {"meat": 0.5, "fish": 1.0},
    "pondeel": {"meat": 0.5, "fish": 1.0},
    "fishmeat_small": {"meat": 0.5, "fish": 0.5},
    "fishmeat": {"meat": 1.0, "fish": 1.0},
    "barnacle": {"meat": 0.25, "fish": 0.25},
    # --- Eggs ---
    "bird_egg": {"egg": 1.0},
    "bird_egg_cooked": {"egg": 1.0},
    "tallbirdegg": {"egg": 4.0},
    "tallbirdegg_cooked": {"egg": 4.0},
    # --- Veggies ---
    "carrot": {"veggie": 1.0},
    "carrot_cooked": {"veggie": 1.0},
    "potato": {"veggie": 1.0},
    "potato_cooked": {"veggie": 1.0},
    "tomato": {"veggie": 1.0},
    "tomato_cooked": {"veggie": 1.0},
    "corn": {"veggie": 1.0},
    "corn_cooked": {"veggie": 1.0},
    "pumpkin": {"veggie": 1.0},
    "pumpkin_cooked": {"veggie": 1.0},
    "eggplant": {"veggie": 1.0},
    "eggplant_cooked": {"veggie": 1.0},
    "asparagus": {"veggie": 1.0},
    "asparagus_cooked": {"veggie": 1.0},
    "garlic": {"veggie": 1.0},
    "garlic_cooked": {"veggie": 1.0},
    "onion": {"veggie": 1.0},
    "onion_cooked": {"veggie": 1.0},
    "pepper": {"veggie": 1.0},
    "pepper_cooked": {"veggie": 1.0},
    "red_cap": {"veggie": 0.5},
    "red_cap_cooked": {"veggie": 0.5},
    "green_cap": {"veggie": 0.5},
    "green_cap_cooked": {"veggie": 0.5},
    "blue_cap": {"veggie": 0.5},
    "blue_cap_cooked": {"veggie": 0.5},
    "cactus_meat": {"veggie": 1.0},
    "cactus_meat_cooked": {"veggie": 1.0},
    "cactus_flower": {"veggie": 0.5},
    "kelp": {"veggie": 0.5},
    "kelp_cooked": {"veggie": 0.5},
    "kelp_dried": {"veggie": 0.5},
    "lichen": {"veggie": 1.0},
    "cutlichen": {"veggie": 1.0},
    "rock_avocado_fruit_ripe": {"veggie": 1.0},
    "rock_avocado_fruit_ripe_cooked": {"veggie": 1.0},
    # --- Fruits ---
    "berries": {"fruit": 0.5},
    "berries_cooked": {"fruit": 0.5},
    "berries_juicy": {"fruit": 0.5},
    "berries_juicy_cooked": {"fruit": 0.5},
    "dragonfruit": {"fruit": 1.0},
    "dragonfruit_cooked": {"fruit": 1.0},
    "watermelon": {"fruit": 1.0},
    "watermelon_cooked": {"fruit": 1.0},
    "pomegranate": {"fruit": 1.0},
    "pomegranate_cooked": {"fruit": 1.0},
    "banana": {"fruit": 1.0},
    "banana_cooked": {"fruit": 1.0},
    "cave_banana": {"fruit": 1.0},
    "cave_banana_cooked": {"fruit": 1.0},
    "fig": {"fruit": 0.5},
    "fig_cooked": {"fruit": 0.5},
    "durian": {"fruit": 1.0, "monster": 1.0},
    "durian_cooked": {"fruit": 1.0, "monster": 1.0},
    # --- Sweeteners, Dairy, Ice & Fillers ---
    "honey": {"sweetener": 1.0},
    "royal_jelly": {"sweetener": 3.0},
    "ice": {"ice": 1.0},
    "butter": {"dairy": 1.0},
    "goatmilk": {"dairy": 1.0},
    "twigs": {"inedible": 1.0},
    "acorn": {"seed": 1.0},
    "acorn_cooked": {"seed": 1.0},
}

# Opportunity-cost table used for anti-waste filler efficiency (lower = cheaper).
INGREDIENT_COSTS: dict[str, float] = {
    "twigs": 0.5,
    "ice": 1.0,
    "berries": 1.5,
    "berries_cooked": 1.6,
    "berries_juicy": 1.5,
    "berries_juicy_cooked": 1.6,
    "kelp": 1.8,
    "kelp_cooked": 1.9,
    "kelp_dried": 2.0,
    "red_cap": 2.0,
    "red_cap_cooked": 2.1,
    "acorn": 2.2,
    "acorn_cooked": 2.2,
    "monstermeat": 2.5,
    "cookedmonstermeat": 2.6,
    "monstermeat_dried": 2.8,
    "green_cap": 3.0,
    "green_cap_cooked": 3.1,
    "blue_cap": 3.0,
    "blue_cap_cooked": 3.1,
    "carrot": 3.0,
    "carrot_cooked": 3.1,
    "corn": 3.2,
    "corn_cooked": 3.3,
    "lichen": 3.2,
    "cutlichen": 3.2,
    "cactus_flower": 3.2,
    "smallmeat": 3.5,
    "cookedsmallmeat": 3.6,
    "smallmeat_dried": 3.8,
    "morsel": 3.5,
    "drumstick": 3.5,
    "drumstick_cooked": 3.6,
    "froglegs": 3.5,
    "froglegs_cooked": 3.6,
    "batwing": 3.5,
    "banana": 3.5,
    "banana_cooked": 3.6,
    "cave_banana": 3.5,
    "cave_banana_cooked": 3.6,
    "fig": 3.5,
    "fig_cooked": 3.6,
    "tomato": 3.8,
    "tomato_cooked": 3.9,
    "potato": 3.8,
    "potato_cooked": 3.9,
    "pumpkin": 3.8,
    "pumpkin_cooked": 3.9,
    "cactus_meat": 3.8,
    "cactus_meat_cooked": 3.9,
    "rock_avocado_fruit_ripe": 3.8,
    "rock_avocado_fruit_ripe_cooked": 3.9,
    "asparagus": 4.2,
    "asparagus_cooked": 4.3,
    "garlic": 4.2,
    "garlic_cooked": 4.3,
    "onion": 4.2,
    "onion_cooked": 4.3,
    "pepper": 4.2,
    "pepper_cooked": 4.3,
    "pomegranate": 4.5,
    "pomegranate_cooked": 4.6,
    "eggplant": 5.0,
    "eggplant_cooked": 5.1,
    "watermelon": 5.0,
    "watermelon_cooked": 5.1,
    "durian": 5.0,
    "durian_cooked": 5.1,
    "barnacle": 5.0,
    "fishmeat_small": 5.2,
    "pondfish": 5.5,
    "fish": 5.5,
    "fish_cooked": 5.6,
    "eel": 5.5,
    "pondeel": 5.5,
    "fishmeat": 6.0,
    "bird_egg": 6.0,
    "bird_egg_cooked": 6.1,
    "honey": 6.5,
    "meat": 7.0,
    "cookedmeat": 7.1,
    "meat_dried": 7.5,
    "plantmeat": 7.0,
    "dragonfruit": 10.0,
    "dragonfruit_cooked": 10.1,
    "tallbirdegg": 11.0,
    "tallbirdegg_cooked": 11.1,
    "goatmilk": 11.0,
    "butter": 14.0,
    "royal_jelly": 20.0,
}

# Authentic DST dish catalog.
# `food_type` is "meat" (carnivore-compatible) or "veggie" (vegetarian-compatible)
# or "goodies" (vegetarian-compatible, inedible to carnivores like Wigfrid).
RECIPES: dict[str, dict[str, Any]] = {
    "monsterlasagna": {
        "hunger": 37.5,
        "health": -20.0,
        "sanity": -20.0,
        "temp_delta": 0.0,
        "priority": 10,
        "safe": False,
        "food_type": "meat",
        "label_zh": "怪物千层饼",
    },
    "frogglebunwich": {
        "hunger": 37.5, "health": 20.0, "sanity": 5.0, "temp_delta": 0.0,
        "priority": 1, "safe": True, "food_type": "meat", "label_zh": "蛙腿三明治",
    },
    "bunnystew": {
        "hunger": 37.5, "health": 20.0, "sanity": 5.0, "temp_delta": 5.0,
        "priority": 1, "safe": True, "food_type": "meat", "label_zh": "炖兔子",
    },
    "talleggs": {
        "hunger": 150.0, "health": 60.0, "sanity": 5.0, "temp_delta": 0.0,
        "priority": 10, "safe": True, "food_type": "meat", "label_zh": "苏格兰高鸟蛋",
    },
    "potatotornado": {
        "hunger": 37.5, "health": 3.0, "sanity": 15.0, "temp_delta": 0.0,
        "priority": 10, "safe": True, "food_type": "veggie", "label_zh": "花式回旋块茎",
    },
    "mashedpotatoes": {
        "hunger": 37.5, "health": 20.0, "sanity": 33.0, "temp_delta": 0.0,
        "priority": 20, "safe": True, "food_type": "veggie", "label_zh": "土豆泥",
    },
    "salsa": {
        "hunger": 25.0, "health": 3.0, "sanity": 33.0, "temp_delta": 0.0,
        "priority": 20, "safe": True, "food_type": "veggie", "label_zh": "莎莎酱",
    },
    "vegstinger": {
        "hunger": 25.0, "health": 3.0, "sanity": 33.0, "temp_delta": 0.0,
        "priority": 15, "safe": True, "food_type": "veggie", "label_zh": "蔬菜鸡尾酒",
    },
    "fishsticks": {
        "hunger": 37.5,
        "health": 40.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 10,
        "safe": True,
        "food_type": "meat",
        "label_zh": "炸鱼条",
    },
    "trailmix": {
        "hunger": 12.5,
        "health": 30.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 10,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "什锦干果",
    },
    "taffy": {
        "hunger": 25.0,
        "health": -3.0,
        "sanity": 15.0,
        "temp_delta": 0.0,
        "priority": 10,
        "safe": True,
        "food_type": "goodies",
        "label_zh": "太妃糖",
    },
    "icecream": {
        "hunger": 25.0,
        "health": 0.0,
        "sanity": 50.0,
        "temp_delta": -40.0,
        "priority": 10,
        "safe": True,
        "food_type": "goodies",
        "label_zh": "冰淇淋",
    },
    "watermelonicle": {
        "hunger": 12.5,
        "health": 3.0,
        "sanity": 20.0,
        "temp_delta": -40.0,
        "priority": 10,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "西瓜冰",
    },
    "hotchili": {
        "hunger": 37.5,
        "health": 20.0,
        "sanity": 0.0,
        "temp_delta": 40.0,
        "priority": 10,
        "safe": True,
        "food_type": "meat",
        "label_zh": "辣椒炖肉",
    },
    "baconeggs": {
        "hunger": 75.0,
        "health": 20.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 10,
        "safe": True,
        "food_type": "meat",
        "label_zh": "培根煎蛋",
    },
    "perogies": {
        "hunger": 37.5,
        "health": 40.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 5,
        "safe": True,
        "food_type": "meat",
        "label_zh": "波兰水饺",
    },
    "honeyham": {
        "hunger": 75.0,
        "health": 30.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 2,
        "safe": True,
        "food_type": "meat",
        "label_zh": "蜜汁火腿",
    },
    "honeynuggets": {
        "hunger": 37.5,
        "health": 20.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 2,
        "safe": True,
        "food_type": "meat",
        "label_zh": "蜜汁卤肉",
    },
    "dragonpie": {
        "hunger": 75.0,
        "health": 40.0,
        "sanity": 5.0,
        "temp_delta": 40.0,
        "priority": 1,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "火龙果派",
    },
    "stuffedeggplant": {
        "hunger": 37.5,
        "health": 3.0,
        "sanity": 5.0,
        "temp_delta": 40.0,
        "priority": 1,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "酿茄子",
    },
    "bonestew": {
        "hunger": 150.0,
        "health": 12.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 0,
        "safe": True,
        "food_type": "meat",
        "label_zh": "肉汤",
    },
    "ratatouille": {
        "hunger": 25.0,
        "health": 3.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 0,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "蔬菜杂烩",
    },
    "jammypreserves": {
        "hunger": 37.5,
        "health": 3.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": 0,
        "safe": True,
        "food_type": "veggie",
        "label_zh": "果酱",
    },
    "meatballs": {
        "hunger": 62.5,
        "health": 3.0,
        "sanity": 5.0,
        "temp_delta": 0.0,
        "priority": -1,
        "safe": True,
        "food_type": "meat",
        "label_zh": "肉丸",
    },
    "wetgoop": {
        "hunger": 0.0,
        "health": 0.0,
        "sanity": 0.0,
        "temp_delta": 0.0,
        "priority": -2,
        "safe": False,
        "food_type": "none",
        "label_zh": "潮湿黏糊",
    },
}

_DRAGONFRUIT_PREFABS: frozenset[str] = frozenset({"dragonfruit", "dragonfruit_cooked"})
_WATERMELON_PREFABS: frozenset[str] = frozenset({"watermelon", "watermelon_cooked"})
_EGGPLANT_PREFABS: frozenset[str] = frozenset({"eggplant", "eggplant_cooked"})
_BERRY_PREFABS: frozenset[str] = frozenset(
    {"berries", "berries_cooked", "berries_juicy", "berries_juicy_cooked"}
)
_CARNIVORE_CHARACTERS: frozenset[str] = frozenset({"wathgrithr", "wigfrid"})
_VEGETARIAN_CHARACTERS: frozenset[str] = frozenset({"wurt"})


def is_forbidden_ingredient(prefab: Any) -> bool:
    """Return True if `prefab` is a seed, spoiled item, malformed, or not crockpot-safe."""
    if not isinstance(prefab, str) or not prefab:
        return True
    if prefab in FORBIDDEN_PREFABS or prefab.endswith("_seeds"):
        return True
    return prefab not in INGREDIENT_VALUES


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _pos_float(value: Any) -> float:
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        return float(value)
    return 0.0


def _normalize_inventory(inventory: Any) -> Counter[str]:
    """Parse carried/accessible inventory into clean positive counts without mutating input."""
    out: Counter[str] = Counter()
    if inventory is None:
        return out
    if isinstance(inventory, Mapping):
        for prefab, raw_qty in inventory.items():
            if not is_forbidden_ingredient(prefab):
                qty = _pos_int(raw_qty)
                if qty > 0:
                    out[prefab] += qty
        return out
    if isinstance(inventory, (list, tuple)):
        for entry in inventory:
            if isinstance(entry, str):
                if not is_forbidden_ingredient(entry):
                    out[entry] += 1
            elif isinstance(entry, Mapping):
                prefab = entry.get("prefab")
                if is_forbidden_ingredient(prefab):
                    continue
                qty = _pos_int(entry.get("count", 1))
                if qty > 0:
                    out[prefab] += qty
    return out


def _apply_exclusions(
    stock: Counter[str],
    exclude_prefabs: Iterable[str] | Mapping[str, Any] | None,
) -> Counter[str]:
    """Subtract reserved or fully excluded prefabs without mutating caller inputs."""
    rem = Counter(stock)
    if exclude_prefabs is None:
        return rem
    if isinstance(exclude_prefabs, Mapping):
        for prefab, raw_val in exclude_prefabs.items():
            if not isinstance(prefab, str) or prefab not in rem:
                continue
            if raw_val is True or raw_val is None:
                del rem[prefab]
            else:
                qty = _pos_int(raw_val)
                if qty > 0:
                    rem[prefab] -= qty
                    if rem[prefab] <= 0:
                        del rem[prefab]
        return rem
    if isinstance(exclude_prefabs, Iterable) and not isinstance(exclude_prefabs, (str, bytes)):
        for prefab in exclude_prefabs:
            if isinstance(prefab, str) and prefab in rem:
                del rem[prefab]
    return rem


def _normalize_prefer(
    prefer_prefabs: Iterable[str] | Mapping[str, Any] | None,
) -> dict[str, float]:
    """Normalize preferred prefabs (e.g., soon-to-spoil or harvested produce) to weights."""
    weights: dict[str, float] = {}
    if prefer_prefabs is None:
        return weights
    if isinstance(prefer_prefabs, Mapping):
        for prefab, raw_w in prefer_prefabs.items():
            if is_forbidden_ingredient(prefab):
                continue
            if raw_w is True:
                weights[prefab] = 1.0
            else:
                w = _pos_float(raw_w)
                if w > 0.0:
                    weights[prefab] = w
        return weights
    if isinstance(prefer_prefabs, Iterable) and not isinstance(prefer_prefabs, (str, bytes)):
        for prefab in prefer_prefabs:
            if not is_forbidden_ingredient(prefab):
                weights[prefab] = max(weights.get(prefab, 0.0), 1.0)
    return weights


def _normalize_goal(goal: Any) -> str:
    if isinstance(goal, str):
        clean = goal.strip().lower()
        if clean in SUPPORTED_GOALS:
            return clean
    return "hunger"


def _normalize_character(character: Any) -> str | None:
    if isinstance(character, str) and character.strip():
        return character.strip().lower()
    return None


def character_can_eat(character: str | None, dish: str) -> bool:
    if not character:
        return True
    food_type = RECIPES[dish]["food_type"]
    if character in _CARNIVORE_CHARACTERS:
        return food_type == "meat"
    if character in _VEGETARIAN_CHARACTERS:
        return food_type in ("veggie", "goodies")
    return True


def _compute_tags_and_counts(items: tuple[str, ...]) -> tuple[dict[str, float], dict[str, int]]:
    tags: dict[str, float] = {k: 0.0 for k in INGREDIENT_TAGS}
    dragonfruit_n = 0
    watermelon_n = 0
    eggplant_n = 0
    berries_n = 0
    honey_n = 0
    twigs_n = 0

    for item in items:
        for tag, val in INGREDIENT_VALUES[item].items():
            tags[tag] += val
        if item in _DRAGONFRUIT_PREFABS:
            dragonfruit_n += 1
        elif item in _WATERMELON_PREFABS:
            watermelon_n += 1
        elif item in _EGGPLANT_PREFABS:
            eggplant_n += 1
        elif item in _BERRY_PREFABS:
            berries_n += 1
        elif item == "honey":
            honey_n += 1
        elif item == "twigs":
            twigs_n += 1

    counts = {
        "dragonfruit": dragonfruit_n,
        "watermelon": watermelon_n,
        "eggplant": eggplant_n,
        "berries": berries_n,
        "honey": honey_n,
        "twigs": twigs_n,
        "froglegs": sum(i in ("froglegs", "froglegs_cooked") for i in items),
        "tallbirdegg": items.count("tallbirdegg"),
        **{crop: items.count(crop) + items.count(crop + "_cooked")
           for crop in ("potato", "garlic", "onion", "tomato")},
        "stinger_veg": sum(i in ("tomato", "tomato_cooked", "asparagus", "asparagus_cooked") for i in items),
    }
    return tags, counts


def _matching_dishes(tags: dict[str, float], counts: dict[str, int]) -> list[str]:
    meat = tags["meat"]
    veggie = tags["veggie"]
    fruit = tags["fruit"]
    egg = tags["egg"]
    sweetener = tags["sweetener"]
    monster = tags["monster"]
    inedible = tags["inedible"]
    ice = tags["ice"]
    dairy = tags["dairy"]
    fish = tags["fish"]

    matches: list[str] = []

    if counts["potato"] and counts["twigs"] and not meat and monster <= 1 and inedible <= 2:
        matches.append("potatotornado")
    if counts["potato"] >= 2 and counts["garlic"] and not (meat or inedible):
        matches.append("mashedpotatoes")
    if counts["tomato"] and counts["onion"] and not (meat or inedible or egg):
        matches.append("salsa")
    if counts["stinger_veg"] and veggie > 2 and ice and not (meat or inedible or egg):
        matches.append("vegstinger")
    if counts["tallbirdegg"] and veggie >= 1:
        matches.append("talleggs")
    if counts["froglegs"] and veggie >= .5:
        matches.append("frogglebunwich")
    # Priority 10 dishes (monsterlasagna checked first for deterministic trap prevention).
    if monster >= 2.0 and inedible == 0.0:
        matches.append("monsterlasagna")
    if fish >= 0.5 and counts["twigs"] == 1 and inedible <= 1.0:
        matches.append("fishsticks")
    if (
        tags["seed"] >= 1
        and counts["berries"] >= 1
        and fruit >= 1.0
        and meat == 0.0
        and veggie == 0.0
        and egg == 0.0
        and dairy == 0.0
    ):
        matches.append("trailmix")
    if sweetener >= 3.0 and meat == 0.0:
        matches.append("taffy")
    if (
        dairy >= 1.0
        and ice >= 1.0
        and sweetener >= 1.0
        and meat == 0.0
        and veggie == 0.0
        and inedible == 0.0
        and egg == 0.0
    ):
        matches.append("icecream")
    if (
        counts["watermelon"] >= 1
        and ice >= 1.0
        and counts["twigs"] >= 1
        and meat == 0.0
        and veggie == 0.0
        and egg == 0.0
    ):
        matches.append("watermelonicle")
    if meat >= 1.5 and veggie >= 1.5 and inedible == 0.0:
        matches.append("hotchili")
    if egg >= 2.0 and meat > 1.0 and veggie == 0.0 and inedible == 0.0:
        matches.append("baconeggs")

    # Priority 5
    if egg >= 1.0 and meat >= 0.5 and veggie >= 0.5 and inedible == 0.0:
        matches.append("perogies")

    # Priority 2
    if counts["honey"] >= 1 and meat > 1.5 and inedible == 0.0:
        matches.append("honeyham")
    if counts["honey"] >= 1 and 0.5 <= meat <= 1.5 and inedible == 0.0:
        matches.append("honeynuggets")

    # Priority 1
    if counts["dragonfruit"] >= 1 and meat == 0.0:
        matches.append("dragonpie")
    if counts["eggplant"] >= 1 and veggie > 1.0 and inedible == 0.0:
        matches.append("stuffedeggplant")
    if 0.0 < meat < 1.0 and ice >= 2.0 and inedible == 0.0 and counts["froglegs"] == 0:
        matches.append("bunnystew")

    # Priority 0
    if meat >= 3.0 and inedible == 0.0 and monster < 2.0:
        matches.append("bonestew")
    if veggie >= 0.5 and meat == 0.0 and inedible == 0.0:
        matches.append("ratatouille")
    if fruit >= 0.5 and meat == 0.0 and veggie == 0.0 and inedible == 0.0:
        matches.append("jammypreserves")

    # Priority -1
    if meat >= 0.5 and inedible == 0.0 and monster < 2.0:
        matches.append("meatballs")

    return matches


def predict_crockpot_dish(ingredients: Iterable[str]) -> dict[str, Any]:
    """Evaluate a 4-ingredient DST Crock Pot combination deterministically.

    Raises ValueError if `ingredients` does not contain exactly 4 valid,
    non-forbidden crockpot ingredient prefabs.
    Returns a dict describing the resulting dish, stats, priority, and safety.
    """
    if isinstance(ingredients, (str, bytes)) or not isinstance(ingredients, Iterable):
        raise ValueError("ingredients must be an iterable of 4 canonical prefabs")
    items = tuple(ingredients)
    if len(items) != 4:
        raise ValueError(f"Crockpot requires exactly 4 ingredients, got {len(items)}")
    for item in items:
        if is_forbidden_ingredient(item):
            raise ValueError(f"Forbidden or unknown crockpot ingredient: {item!r}")

    sorted_items = tuple(sorted(items))
    tags, counts = _compute_tags_and_counts(sorted_items)
    matches = _matching_dishes(tags, counts)

    if not matches:
        top_dishes = ["wetgoop"]
    else:
        max_prio = max(RECIPES[name]["priority"] for name in matches)
        top_dishes = [name for name in matches if RECIPES[name]["priority"] == max_prio]

    # Safety-first tie-breaking: if monsterlasagna ties at top priority, report it so
    # callers never gamble on a 50/50 DST RNG roll.
    if "monsterlasagna" in top_dishes:
        winner = "monsterlasagna"
    else:
        winner = top_dishes[0]

    meta = RECIPES[winner]
    return {
        "dish": winner,
        "product": winner,
        "label_zh": meta["label_zh"],
        "ingredients": list(sorted_items),
        "hunger": float(meta["hunger"]),
        "health": float(meta["health"]),
        "sanity": float(meta["sanity"]),
        "temp_delta": float(meta["temp_delta"]),
        "priority": int(meta["priority"]),
        "safe": bool(meta["safe"]),
        "camp_work_safe": winner in CAMP_WORK_SAFE_MEALS,
        "ambiguous": len(top_dishes) > 1,
        "tied_dishes": list(top_dishes),
        "tags": {k: v for k, v in tags.items() if v > 0.0},
    }


def _equivalence_signature(prefab: str) -> tuple[Any, ...]:
    """Return the exact DST crockpot equivalence signature for lossless pruning."""
    tags = INGREDIENT_VALUES[prefab]
    tag_sig = tuple(sorted(tags.items()))
    role = (
        prefab in _DRAGONFRUIT_PREFABS,
        prefab in _WATERMELON_PREFABS,
        prefab in _EGGPLANT_PREFABS,
        prefab in _BERRY_PREFABS,
        prefab == "acorn_cooked",
        prefab == "honey",
        prefab == "twigs",
    )
    return (tag_sig, role)


def _prune_candidate_pool(
    stock: Counter[str],
    prefer_weights: dict[str, float],
) -> Counter[str]:
    """Losslessly prune tag-and-role equivalent ingredients to at most 4 units per class."""
    groups: dict[tuple[Any, ...], list[str]] = {}
    for prefab, qty in stock.items():
        if qty > 0:
            sig = _equivalence_signature(prefab)
            groups.setdefault(sig, []).append(prefab)

    pruned: Counter[str] = Counter()
    for prefabs in groups.values():
        prefabs.sort(
            key=lambda p: (
                -prefer_weights.get(p, 0.0),
                INGREDIENT_COSTS.get(p, 5.0),
                p,
            )
        )
        remaining_slots = 4
        for prefab in prefabs:
            take = min(stock[prefab], remaining_slots)
            if take > 0:
                pruned[prefab] = take
                remaining_slots -= take
            if remaining_slots <= 0:
                break
    return pruned


def _goal_scores(dish: str, goal: str, *, allow_fallback: bool) -> tuple[float, float] | None:
    """Return `(primary_score, secondary_score)` for `dish` under `goal`, or None if unsuitable."""
    meta = RECIPES[dish]
    hunger = float(meta["hunger"])
    health = float(meta["health"])
    sanity = float(meta["sanity"])
    temp = float(meta["temp_delta"])

    if goal == "hunger":
        return (hunger, health * 0.25 + sanity * 0.1)

    if goal == "health":
        if not allow_fallback and health <= 0.0:
            return None
        return (health, hunger * 0.05 + sanity * 0.05)

    if goal == "sanity":
        if not allow_fallback and sanity <= 0.0:
            return None
        return (sanity, hunger * 0.05 + health * 0.1)

    if goal == "warmth":
        if temp < 0.0:
            return None
        return (temp, hunger * 0.5 + health * 0.5 + sanity * 0.2)

    if goal == "cooling":
        if temp > 0.0:
            return None
        return (-temp, sanity * 0.5 + hunger * 0.5 + health * 0.5)

    return (hunger, health * 0.25 + sanity * 0.1)


def _valid_building_id(building_id: Any) -> bool:
    return isinstance(building_id, str) and bool(_BUILDING_ID_RE.fullmatch(building_id))


def _build_reason(
    dish: str,
    goal: str,
    preferred_used: list[str],
    cost: float,
) -> str:
    meta = RECIPES[dish]
    parts = [f"目标={goal}", f"优先食谱={meta['label_zh']}({dish})"]
    if goal == "hunger":
        parts.append(f"饱食+{meta['hunger']:g}")
    elif goal == "health":
        parts.append(f"生命+{meta['health']:g}")
    elif goal == "sanity":
        parts.append(f"精神+{meta['sanity']:g}")
    elif goal == "warmth":
        parts.append(f"升温{meta['temp_delta']:+g}°C")
    elif goal == "cooling":
        parts.append(f"降温{meta['temp_delta']:+g}°C")
    if preferred_used:
        parts.append(f"优先消耗={','.join(preferred_used)}")
    parts.append(f"配料成本={cost:.1f}")
    return "；".join(parts)


def choose_best_meal(
    inventory: Any,
    *,
    goal: str = "hunger",
    character: str | None = None,
    exclude_prefabs: Iterable[str] | Mapping[str, Any] | None = None,
    building_id: str | None = None,
    prefer_prefabs: Iterable[str] | Mapping[str, Any] | None = None,
    target_dish: str | None = None,
    only_camp_work_safe: bool = False,
) -> dict[str, Any] | None:
    """Select the highest-value safe 4-ingredient Crock Pot meal from verified inventory.

    Guarantees:
    - Uses ONLY verified available counts in `inventory` minus `exclude_prefabs`.
    - NEVER uses seeds or spoiled items.
    - NEVER outputs `monsterlasagna` or `wetgoop` (and never uses monster >= 2).
    - Breaks ties in favor of `prefer_prefabs` (expiring/harvested items), then
      anti-waste filler efficiency (cheaper fillers before high-value ingredients).
    - Zero I/O, zero mutation of caller inputs, 100% deterministic.
    """
    norm_goal = _normalize_goal(goal)
    norm_char = _normalize_character(character)
    stock = _apply_exclusions(_normalize_inventory(inventory), exclude_prefabs)
    if sum(stock.values()) < 4:
        return None

    prefer_weights = _normalize_prefer(prefer_prefabs)
    pruned = _prune_candidate_pool(stock, prefer_weights)
    if sum(pruned.values()) < 4:
        return None

    if target_dish is not None:
        if not isinstance(target_dish, str) or target_dish not in RECIPES or not RECIPES[target_dish]["safe"]:
            return None
        if only_camp_work_safe and target_dish not in CAMP_WORK_SAFE_MEALS:
            return None
        if not character_can_eat(norm_char, target_dish):
            return None

    prefab_list = sorted(pruned.keys())
    best_rank: tuple[Any, ...] | None = None
    best_payload: dict[str, Any] | None = None

    for combo in combinations_with_replacement(prefab_list, 4):
        # Verify exact inventory counts are respected.
        need = Counter(combo)
        if any(qty > pruned[item] for item, qty in need.items()):
            continue

        tags, counts = _compute_tags_and_counts(combo)
        # Hard safety guard: never risk monster >= 2 in the pot.
        if tags["monster"] >= 2.0:
            continue

        matches = _matching_dishes(tags, counts)
        if not matches:
            continue

        max_prio = max(RECIPES[name]["priority"] for name in matches)
        top_dishes = [name for name in matches if RECIPES[name]["priority"] == max_prio]

        # Reject any combination where an unsafe dish matches at top priority.
        if any(not RECIPES[name]["safe"] for name in top_dishes):
            continue

        dish = top_dishes[0]
        if target_dish is not None and dish != target_dish:
            continue
        if only_camp_work_safe and dish not in CAMP_WORK_SAFE_MEALS:
            continue
        if not character_can_eat(norm_char, dish):
            continue

        scores = _goal_scores(dish, norm_goal, allow_fallback=(target_dish is not None))
        if scores is None:
            continue
        primary_score, secondary_score = scores

        is_unambiguous = len(top_dishes) == 1
        preferred_score = sum(prefer_weights.get(item, 0.0) for item in combo)
        total_cost = sum(INGREDIENT_COSTS.get(item, 5.0) for item in combo)
        sorted_ingredients = list(combo)  # combo is already sorted because prefab_list is sorted.

        # Deterministic lexicographic optimization key (higher is better).
        rank_key = (
            primary_score,
            secondary_score,
            1 if is_unambiguous else 0,
            preferred_score,
            -total_cost,
            # Final deterministic tie-breaker (invert string comparison via tuple order).
            tuple(-ord(c) for c in dish),
        )
        if best_rank is None or rank_key > best_rank:
            best_rank = rank_key
            preferred_used = sorted({item for item in sorted_ingredients if prefer_weights.get(item, 0.0) > 0.0})
            meta = RECIPES[dish]
            plan: dict[str, Any] = {
                "dish": dish,
                "product": dish,
                "label_zh": meta["label_zh"],
                "goal": norm_goal,
                "ingredients": sorted_ingredients,
                "hunger": float(meta["hunger"]),
                "health": float(meta["health"]),
                "sanity": float(meta["sanity"]),
                "temp_delta": float(meta["temp_delta"]),
                "priority": int(meta["priority"]),
                "safe": True,
                "camp_work_safe": dish in CAMP_WORK_SAFE_MEALS,
                "ambiguous": not is_unambiguous,
                "score": round(primary_score, 3),
                "ingredient_cost": round(total_cost, 3),
                "preferred_used": preferred_used,
                "reason": _build_reason(dish, norm_goal, preferred_used, total_cost),
            }
            if _valid_building_id(building_id) and all(_PREFAB_RE.fullmatch(i) for i in sorted_ingredients):
                plan["action"] = {
                    "type": "cook_meal",
                    "building_id": building_id,
                    "product": dish,
                    "ingredients": list(sorted_ingredients),
                }
            best_payload = plan

    return best_payload


def format_recipe_brief(plan: Mapping[str, Any] | None) -> str:
    """Format a meal plan dictionary into a concise single-line Chinese brief."""
    if not isinstance(plan, Mapping) or not plan.get("dish"):
        return "暂无可安全凑锅食谱"

    dish = str(plan["dish"])
    label = str(plan.get("label_zh") or RECIPES.get(dish, {}).get("label_zh") or dish)
    goal = str(plan.get("goal") or "hunger")
    ingredients = plan.get("ingredients") or []
    counts = Counter(str(item) for item in ingredients)
    ing_text = " + ".join(
        f"{prefab}×{qty}" if qty > 1 else prefab for prefab, qty in sorted(counts.items())
    )

    stats: list[str] = [
        f"饱食{float(plan.get('hunger', 0.0)):+g}",
        f"生命{float(plan.get('health', 0.0)):+g}",
        f"精神{float(plan.get('sanity', 0.0)):+g}",
    ]
    temp = float(plan.get("temp_delta", 0.0))
    if temp != 0.0:
        stats.append(f"体温{temp:+g}°C")

    extras: list[str] = []
    preferred = plan.get("preferred_used")
    if isinstance(preferred, Iterable) and not isinstance(preferred, (str, bytes)):
        pref_list = [str(x) for x in preferred if x]
        if pref_list:
            extras.append(f"优先消耗:{','.join(pref_list)}")
    action = plan.get("action")
    if isinstance(action, Mapping) and action.get("building_id"):
        extras.append(f"锅:{action['building_id']}")

    suffix = f" | {' '.join(extras)}" if extras else ""
    return f"目标[{goal}] {label}({dish}) <- {ing_text} | {' '.join(stats)}{suffix}"


__all__ = [
    "CAMP_WORK_SAFE_MEALS",
    "FORBIDDEN_PREFABS",
    "INGREDIENT_COSTS",
    "INGREDIENT_TAGS",
    "INGREDIENT_VALUES",
    "RECIPES",
    "SUPPORTED_GOALS",
    "choose_best_meal",
    "format_recipe_brief",
    "is_forbidden_ingredient",
    "predict_crockpot_dish",
]
