"""Pure DST cave expedition readiness gate, Bunnyman meat-ban guard, and light turnaround planner.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation survival helper for DST-Buddy:
- Evaluates cave entry readiness across three authentic Don't Starve Together targets:
  * ``"lightbulb"``: quick entry for lantern/minerhat fuel (lowest barrier; armor recommended).
  * ``"bunnymen"``: farming ``manrabbit_tail`` around Bunnyman villages — enforces strict
    ``BUNNYMAN_HOSTILE_ITEMS`` meat/egg/hambat ban and requires safe non-meat food + >= 1 armor.
  * ``"ruins"``: high-risk ``gears`` / ``thulecite`` dive — requires cave-grade light
    (``lantern``/``minerhat``), >= 2 usable armors, strong weapon, healing food, and sanity food.
- Enforces universal cave gates:
  * Portable light budget >= 150s (carried/equipped lights + craftable torches from grass/twigs),
    computing ``turnaround_light_s`` (must exit cave BEFORE remaining light drops below 40%).
  * Safe food >= 2 meals (>= 1 non-meat meal for ``"bunnymen"``).
  * Vitals: health >= 70%, hunger >= 60%, sanity >= 60% (caves drain -5 sanity/min passively;
    Wendy takes 0.75x = -3.75/min).
- Provides season-aware cave guidance: summer cooling refuge vs winter cold / spring rain warnings.
- Recommends best diver slot (preferring ready diver first, then Wendy over Wickerbottom due to
  -25% cave sanity drain and Abigail swarm control).
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Cave Constants & Knowledge Tables
# ---------------------------------------------------------------------------

VALID_TARGETS: tuple[str, ...] = ("lightbulb", "bunnymen", "ruins")

TARGET_ALIASES: dict[str, str] = {
    "lightbulb": "lightbulb",
    "lightbulbs": "lightbulb",
    "lantern_fuel": "lightbulb",
    "bunnymen": "bunnymen",
    "bunnyman": "bunnymen",
    "bunny": "bunnymen",
    "manrabbit_tail": "bunnymen",
    "ruins": "ruins",
    "ruin": "ruins",
    "gears": "ruins",
    "thulecite": "ruins",
}

TARGET_LABELS_ZH: dict[str, str] = {
    "lightbulb": "荧光果速采",
    "bunnymen": "兔人房/兔毛采集",
    "ruins": "远古遗迹(齿轮/铥矿)",
}

# Light duration & turnaround constants (aligned with buddy_night_safety.py)
TORCH_FULL_SECONDS: float = 75.0
LANTERN_FULL_SECONDS: float = 468.0
MINERHAT_FULL_SECONDS: float = 468.0
MOLEHAT_FULL_SECONDS: float = 720.0
TORCH_RECIPE: dict[str, int] = {"cutgrass": 2, "twigs": 2}

LIGHT_DURATIONS: dict[str, float] = {
    "torch": TORCH_FULL_SECONDS,
    "lantern": LANTERN_FULL_SECONDS,
    "minerhat": MINERHAT_FULL_SECONDS,
    "molehat": MOLEHAT_FULL_SECONDS,
}

CAVE_GRADE_LIGHTS: frozenset[str] = frozenset({"lantern", "minerhat"})
MIN_CAVE_LIGHT_SECONDS: float = 150.0
TURNAROUND_LIGHT_RATIO: float = 0.40

# Universal vitals & passive drain constants
MIN_HEALTH_RATIO: float = 0.70
MIN_HUNGER_RATIO: float = 0.60
MIN_SANITY_RATIO: float = 0.60
MIN_SAFE_FOOD_MEALS: int = 2
CAVE_PASSIVE_SANITY_DRAIN_PER_MIN: float = 5.0

CHARACTER_DEFAULTS: dict[str, dict[str, float]] = {
    "wendy": {
        "health_max": 150.0,
        "hunger_max": 150.0,
        "sanity_max": 200.0,
        "cave_sanity_mult": 0.75,
    },
    "wickerbottom": {
        "health_max": 150.0,
        "hunger_max": 150.0,
        "sanity_max": 250.0,
        "cave_sanity_mult": 1.0,
    },
    "wilson": {
        "health_max": 150.0,
        "hunger_max": 150.0,
        "sanity_max": 200.0,
        "cave_sanity_mult": 1.0,
    },
    "default": {
        "health_max": 150.0,
        "hunger_max": 150.0,
        "sanity_max": 200.0,
        "cave_sanity_mult": 1.0,
    },
}

# Strict Bunnyman Meat Ban: ANY meat, egg, meat-based dish, or Ham Bat triggers
# immediate Bunnyman hostility in Don't Starve Together (even inside backpacks or equipped).
BUNNYMAN_HOSTILE_ITEMS: frozenset[str] = frozenset(
    {
        # Core prompt-specified meat, eggs, dishes, and Ham Bat
        "meat",
        "smallmeat",
        "monstermeat",
        "cookedmeat",
        "cookedmonstermeat",
        "drumstick",
        "froglegs",
        "fish",
        "pondfish",
        "bird_egg",
        "meatballs",
        "perogies",
        "honeyham",
        "bonestew",
        "baconeggs",
        "jerky",
        "smallmeat_dried",
        "hambat",
        # Additional authentic DST meat/egg/fish/crockpot equivalents
        "pierogi",
        "cookedsmallmeat",
        "drumstick_cooked",
        "froglegs_cooked",
        "fish_cooked",
        "pondfish_cooked",
        "bird_egg_cooked",
        "tallbirdegg",
        "tallbirdegg_cooked",
        "meat_dried",
        "monstermeat_dried",
        "batwing",
        "batwing_cooked",
        "eel",
        "eel_cooked",
        "fishsticks",
        "fishtacos",
        "surfnturf",
        "kabobs",
        "turkeydinner",
        "unagi",
        "monsterlasagna",
        "frogglebunwich",
        "honeynuggets",
        "plantmeat",
        "plantmeat_cooked",
        "leafymeat",
        "leafymeat_cooked",
        "barnacle",
        "barnacle_cooked",
        "trunk_summer",
        "trunk_winter",
        "trunk_cooked",
        "spoiled_fish",
        "spoiled_fish_small",
        "wobster_sheller_land",
        "wobster_moonglass_land",
    }
)

# Safe cave foods around Bunnymen (strictly disjoint from BUNNYMAN_HOSTILE_ITEMS).
SAFE_NON_MEAT_FOODS: frozenset[str] = frozenset(
    {
        # Core prompt-specified safe vegetarian/goodie foods
        "dragonpie",
        "ratatouille",
        "trailmix",
        "taffy",
        "berries",
        "carrot",
        "cooked_cactus",
        "butterflywings",
        "honey",
        # Additional authentic DST non-meat safe foods
        "berries_cooked",
        "berries_juicy",
        "berries_juicy_cooked",
        "carrot_cooked",
        "cactus_meat_cooked",
        "cactus_flower",
        "fistfullofjam",
        "jammypreserves",
        "fruitmedley",
        "pumpkincookie",
        "watermelonicle",
        "icecream",
        "bananapop",
        "stuffedeggplant",
        "flowersalad",
        "butterflymuffin",
        "guacamole",
        "mashedpotatoes",
        "potatotornado",
        "vegstinger",
        "salsa",
        "soothingtea",
        "corn",
        "corn_cooked",
        "pumpkin",
        "pumpkin_cooked",
        "eggplant",
        "eggplant_cooked",
        "dragonfruit",
        "dragonfruit_cooked",
        "pomegranate",
        "pomegranate_cooked",
        "watermelon",
        "watermelon_cooked",
        "potato",
        "potato_cooked",
        "tomato",
        "tomato_cooked",
        "asparagus",
        "asparagus_cooked",
        "garlic",
        "garlic_cooked",
        "onion",
        "onion_cooked",
        "pepper",
        "pepper_cooked",
        "acorn_cooked",
        "cave_banana",
        "cave_banana_cooked",
        "lichen",
        "blue_cap_cooked",
        "green_cap_cooked",
        "cooked_green_cap",
        "kelp_cooked",
        "kelp_dried",
        "fig",
        "fig_cooked",
    }
)

# Safe meat-based foods allowed for non-Bunnyman runs ("lightbulb" / "ruins").
# Excludes raw/toxic monstermeat and spoiled fish.
SAFE_MEAT_FOODS: frozenset[str] = frozenset(
    {
        "meatballs",
        "perogies",
        "pierogi",
        "honeyham",
        "bonestew",
        "baconeggs",
        "jerky",
        "meat_dried",
        "smallmeat_dried",
        "cookedmeat",
        "cookedsmallmeat",
        "drumstick_cooked",
        "froglegs_cooked",
        "fish_cooked",
        "pondfish_cooked",
        "bird_egg_cooked",
        "tallbirdegg_cooked",
        "fishsticks",
        "fishtacos",
        "surfnturf",
        "kabobs",
        "turkeydinner",
        "unagi",
        "frogglebunwich",
        "honeynuggets",
        "trunk_cooked",
        "eel_cooked",
        "batwing_cooked",
        "plantmeat_cooked",
        "leafymeat_cooked",
        "barnacle_cooked",
    }
)

# Ruins-grade healing foods (meaningful HP restoration >= 20 HP, or jellybean).
RUINS_HEALING_FOODS: frozenset[str] = frozenset(
    {
        "perogies",
        "pierogi",
        "dragonpie",
        "trailmix",
        "honeyham",
        "surfnturf",
        "fishsticks",
        "flowersalad",
        "jerky",
        "meat_dried",
        "baconeggs",
        "turkeydinner",
        "unagi",
        "frogglebunwich",
        "butterflymuffin",
        "mashedpotatoes",
        "potatotornado",
        "jellybean",
    }
)

# Ruins-grade sanity restoration foods (>= 10 sanity without health hazard).
RUINS_SANITY_FOODS: frozenset[str] = frozenset(
    {
        "cooked_cactus",
        "cactus_meat_cooked",
        "green_cap_cooked",
        "cooked_green_cap",
        "blue_cap_cooked",
        "taffy",
        "jerky",
        "meat_dried",
        "smallmeat_dried",
        "surfnturf",
        "icecream",
        "watermelonicle",
        "bananapop",
        "pumpkincookie",
        "soothingtea",
        "vegstinger",
        "salsa",
        "mashedpotatoes",
        "potatotornado",
        "jellysalad",
    }
)

# Usable cave-grade armor prefabs (excludes weak armorgrass).
CAVE_ARMOR_PREFABS: frozenset[str] = frozenset(
    {
        "footballhat",
        "armorwood",
        "armormarble",
        "wathgrithrhat",
        "ruinshat",
        "armorruins",
        "armordragonfly",
        "armor_sanity",
        "beehat",
        "slurtlehat",
        "armorsnurtleshell",
        "woodcarvedhat",
    }
)

# Ruins-grade strong weapons (excludes basic 34-dmg spear & tools).
STRONG_WEAPON_PREFABS: frozenset[str] = frozenset(
    {
        "hambat",
        "darksword",
        "nightsword",
        "tentaclespike",
        "ruins_bat",
        "glasscutter",
        "batbat",
        "spear_wathgrithr",
        "morningstar",
        "trident",
    }
)

WINTER_THERMAL_PREFABS: frozenset[str] = frozenset(
    {
        "thermalstone",
        "heatrock",
        "beefalohat",
        "winterhat",
        "walrushat",
        "earmuffshat",
        "trunkvest_winter",
        "beargervest",
        "hibearnation_vest",
        "sweatervest",
    }
)

SPRING_RAIN_PREFABS: frozenset[str] = frozenset(
    {
        "eyebrella",
        "eyebrellahat",
        "umbrella",
        "rainhat",
        "raincoat",
        "footballhat",
        "strawhat",
    }
)

_VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})
_KNOWN_CHARACTERS: frozenset[str] = frozenset(
    {"wendy", "wickerbottom", "wilson", "wolfgang", "wx78", "woodie", "wigfrid", "wathgrithr", "willow", "webber"}
)


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _clean_lower(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().lower()
    return ""


def _clean_str(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _normalize_target(target: Any) -> tuple[str, bool]:
    raw = _clean_lower(target)
    if not raw:
        return "", False
    canonical = TARGET_ALIASES.get(raw)
    if canonical in VALID_TARGETS:
        return canonical, True
    return raw, False


def _normalize_season(season: Any, obs: Any, peer_obs: Any) -> str | None:
    if isinstance(season, str):
        cleaned = season.strip().lower()
        if cleaned in _VALID_SEASONS:
            return cleaned
    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        world = _as_dict(src_map.get("world"))
        for candidate in (world.get("season"), src_map.get("season")):
            cleaned = _clean_lower(candidate)
            if cleaned in _VALID_SEASONS:
                return cleaned
    return None


def _normalize_ratio(raw: Any) -> float | None:
    """Normalize a 0..1 or 0..100 numeric ratio into [0.0, 1.0], or None."""
    if not _valid_num(raw):
        return None
    val = float(raw)
    if val <= 0.0:
        return 0.0
    if val <= 1.0:
        return round(val, 4)
    if val <= 100.0:
        return round(val / 100.0, 4)
    return 1.0


def _extract_entry_durability(entry: dict[str, Any]) -> tuple[float | None, bool]:
    """Return ``(durability_ratio_or_None, usable_flag)`` for an equipment/item record."""
    usable = False if entry.get("usable") is False else True
    dur: float | None = None
    for key in ("durability", "fuel_percent", "percent", "durability_percent", "condition", "finiteuses"):
        if key in entry and _valid_num(entry.get(key)):
            dur = _normalize_ratio(entry.get(key))
            break
    if dur is None and "uses" in entry and _valid_num(entry.get("uses")):
        uses = float(entry["uses"])
        max_uses = entry.get("max_uses")
        if _valid_num(max_uses) and float(max_uses) > 0.0:
            dur = round(max(0.0, min(1.0, uses / float(max_uses))), 4)
        elif uses <= 0.0:
            dur = 0.0
        else:
            dur = _normalize_ratio(uses)
    if dur is not None and dur <= 0.0:
        usable = False
    return dur, usable


def _extract_vital_ratio(
    buddy: dict[str, Any],
    obs_map: dict[str, Any],
    key: str,
    default_max: float,
) -> float | None:
    """Extract normalized 0..1 vital ratio from common DST-Buddy observation shapes."""
    max_keys = (f"{key}_max", f"max_{key}")
    pct_keys = (f"{key}_percent", f"{key}_ratio", f"{key}_pct")

    for src in (buddy, obs_map):
        if not src:
            continue
        for pk in pct_keys:
            if pk in src and _valid_num(src.get(pk)):
                return _normalize_ratio(src.get(pk))

        raw = src.get(key)
        if isinstance(raw, dict):
            cur = raw.get("current", raw.get("value"))
            mx = raw.get("max")
            if _valid_num(cur) and _valid_num(mx) and float(mx) > 0.0:
                return round(max(0.0, min(1.0, float(cur) / float(mx))), 4)
            for sub_pk in ("percent", "ratio", "pct"):
                if sub_pk in raw and _valid_num(raw.get(sub_pk)):
                    return _normalize_ratio(raw.get(sub_pk))
            if _valid_num(cur):
                val = float(cur)
                if val <= 0.0:
                    return 0.0
                if val <= 1.0:
                    return round(val, 4)
                return round(max(0.0, min(1.0, val / default_max)), 4)
        elif _valid_num(raw):
            val = float(raw)
            if val <= 0.0:
                return 0.0
            explicit_max: float | None = None
            for mk in max_keys:
                if mk in src and _valid_num(src.get(mk)) and float(src[mk]) > 0.0:
                    explicit_max = float(src[mk])
                    break
            if explicit_max is not None:
                return round(max(0.0, min(1.0, val / explicit_max)), 4)
            if val <= 1.0:
                return round(val, 4)
            return round(max(0.0, min(1.0, val / default_max)), 4)
    return None


def _collect_inventory_and_equipment(
    obs_map: dict[str, Any],
) -> tuple[dict[str, int], dict[str, list[tuple[float | None, bool]]], set[str]]:
    """Collect normalized item counts, detailed equipment records, and all present prefabs.

    Returns:
        ``(counts_by_prefab, eq_records_by_prefab, all_present_prefabs)``
    where ``all_present_prefabs`` includes every carried, backpacked, food-listed,
    or equipped prefab (for strict Bunnyman meat-ban detection).
    """
    buddy = _as_dict(obs_map.get("buddy"))
    inv_counts: dict[str, int] = {}
    all_present: set[str] = set()
    eq_records: dict[str, list[tuple[float | None, bool]]] = {}

    def _ingest_container(raw: Any, *, additive: bool = True) -> None:
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _clean_lower(k)
                if not prefab:
                    continue
                if isinstance(v, dict):
                    qty = _pos_int(v.get("count", v.get("qty", v.get("amount", 1))))
                    if qty > 0:
                        all_present.add(prefab)
                        inv_counts[prefab] = (inv_counts.get(prefab, 0) + qty) if additive else max(inv_counts.get(prefab, 0), qty)
                else:
                    qty = _pos_int(v)
                    if qty > 0:
                        all_present.add(prefab)
                        inv_counts[prefab] = (inv_counts.get(prefab, 0) + qty) if additive else max(inv_counts.get(prefab, 0), qty)
        elif isinstance(raw, list):
            local_counts: dict[str, int] = {}
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    if prefab:
                        local_counts[prefab] = local_counts.get(prefab, 0) + 1
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    qty = _pos_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
                    if qty > 0:
                        local_counts[prefab] = local_counts.get(prefab, 0) + qty
            for prefab, qty in local_counts.items():
                all_present.add(prefab)
                inv_counts[prefab] = (inv_counts.get(prefab, 0) + qty) if additive else max(inv_counts.get(prefab, 0), qty)

    # Primary inventory (prefer buddy.inventory; fall back to top-level inventory)
    if buddy.get("inventory") is not None:
        _ingest_container(buddy.get("inventory"), additive=True)
    elif obs_map.get("inventory") is not None:
        _ingest_container(obs_map.get("inventory"), additive=True)

    # Backpack inventory (additive since backpack is separate storage from pockets)
    for bp_raw in (
        buddy.get("backpack_inventory"),
        buddy.get("backpack"),
        obs_map.get("backpack_inventory"),
        obs_map.get("backpack"),
    ):
        if isinstance(bp_raw, (dict, list)):
            _ingest_container(bp_raw, additive=True)

    # Foods view (subset/view of inventory; use max to avoid double-counting)
    for foods_raw in (obs_map.get("foods"), buddy.get("foods")):
        if isinstance(foods_raw, (dict, list)):
            _ingest_container(foods_raw, additive=False)

    # Equipment & equipped slots
    def _ingest_equipment(raw_eq: Any) -> None:
        if isinstance(raw_eq, list):
            for entry in raw_eq:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    if prefab:
                        all_present.add(prefab)
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    all_present.add(prefab)
                    dur, usable = _extract_entry_durability(entry)
                    qty = _pos_int(entry.get("count", 1)) or 1
                    for _ in range(min(qty, 20)):
                        eq_records.setdefault(prefab, []).append((dur, usable))
        elif isinstance(raw_eq, dict):
            for _slot, val in raw_eq.items():
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab:
                        all_present.add(prefab)
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name"))
                    if not prefab:
                        continue
                    all_present.add(prefab)
                    dur, usable = _extract_entry_durability(val)
                    eq_records.setdefault(prefab, []).append((dur, usable))

    # Avoid duplicating records if both obs.equipment and buddy.equipment hold the same view
    if obs_map.get("equipment") is not None:
        _ingest_equipment(obs_map.get("equipment"))
    elif buddy.get("equipment") is not None:
        _ingest_equipment(buddy.get("equipment"))

    # Equipped dict/list (hands/head/body); add only if not already represented in eq_records
    for eq_src in (buddy.get("equipped"), obs_map.get("equipped")):
        if isinstance(eq_src, dict):
            for _slot, val in eq_src.items():
                prefab = _clean_lower(val.get("prefab") or val.get("name")) if isinstance(val, dict) else _clean_lower(val)
                if not prefab:
                    continue
                all_present.add(prefab)
                if prefab not in eq_records:
                    dur, usable = _extract_entry_durability(val) if isinstance(val, dict) else (None, True)
                    eq_records.setdefault(prefab, []).append((dur, usable))
        elif isinstance(eq_src, list):
            for val in eq_src:
                prefab = _clean_lower(val.get("prefab") or val.get("name")) if isinstance(val, dict) else _clean_lower(val)
                if not prefab:
                    continue
                all_present.add(prefab)
                if prefab not in eq_records:
                    dur, usable = _extract_entry_durability(val) if isinstance(val, dict) else (None, True)
                    eq_records.setdefault(prefab, []).append((dur, usable))

    return inv_counts, eq_records, all_present


def _count_usable_instances(
    prefab: str,
    inv_counts: dict[str, int],
    eq_records: dict[str, list[tuple[float | None, bool]]],
) -> list[float]:
    """Return durability ratios (0..1) for each usable instance of ``prefab``.

    Deduplicates between ``inv_counts`` and ``eq_records`` so an item appearing in both
    is counted once using its explicit equipment durability.
    """
    records = eq_records.get(prefab, [])
    inv_qty = inv_counts.get(prefab, 0)
    usable_ratios: list[float] = []

    for dur, usable in records:
        if not usable:
            continue
        usable_ratios.append(1.0 if dur is None else max(0.0, min(1.0, dur)))

    extra_inv = max(0, inv_qty - len(records))
    for _ in range(extra_inv):
        usable_ratios.append(1.0)

    return usable_ratios


def _compute_light_budget(
    inv_counts: dict[str, int],
    eq_records: dict[str, list[tuple[float | None, bool]]],
) -> tuple[float, bool, bool]:
    """Return ``(light_budget_s, has_cave_grade_light, has_only_torches)``."""
    total_s = 0.0
    has_cave_grade = False
    has_non_torch_light = False

    for prefab, full_sec in LIGHT_DURATIONS.items():
        ratios = _count_usable_instances(prefab, inv_counts, eq_records)
        if not ratios:
            continue
        prefab_sec = sum(r * full_sec for r in ratios)
        total_s += prefab_sec
        if prefab in CAVE_GRADE_LIGHTS and prefab_sec > 0.0:
            has_cave_grade = True
        if prefab != "torch" and prefab_sec > 0.0:
            has_non_torch_light = True

    # Craftable torches from carried cutgrass + twigs
    grass = inv_counts.get("cutgrass", 0)
    twigs = inv_counts.get("twigs", 0)
    craftable_torches = min(grass // TORCH_RECIPE["cutgrass"], twigs // TORCH_RECIPE["twigs"])
    if craftable_torches > 0:
        total_s += craftable_torches * TORCH_FULL_SECONDS

    has_only_torches = total_s > 0.0 and not has_non_torch_light
    return round(total_s, 1), has_cave_grade, has_only_torches


def _build_seasonal_notes(
    season: str | None,
    all_present: set[str],
) -> list[str]:
    notes: list[str] = []
    if season == "summer":
        notes.append(
            "夏季洞穴天然凉爽且无地表自燃，是绝佳避暑避难所（下洞避暑仍需带够照明与理智补给）。"
        )
    elif season == "winter":
        has_thermal = any(p in all_present for p in WINTER_THERMAL_PREFABS)
        if has_thermal:
            notes.append(
                "冬季洞穴依然寒冷存在冻伤风险；已检测到保暖装备，请留意暖石温度并备好生火材料。"
            )
        else:
            notes.append(
                "冬季洞穴依然寒冷存在冻伤风险，当前缺少保暖石/冬帽/保暖衣等防寒装备，请先补齐防寒准备再下洞。"
            )
    elif season == "spring":
        has_rain = any(p in all_present for p in SPRING_RAIN_PREFABS)
        if has_rain:
            notes.append(
                "春季洞穴仍会滴雨潮湿并加速理智流失；已备防雨装备，请保持佩戴防湿。"
            )
        else:
            notes.append(
                "春季洞穴仍会滴雨潮湿并加速理智流失，当前缺少眼球伞/雨伞/雨帽/雨衣等防雨准备，建议补齐后下洞。"
            )
    elif season == "autumn":
        notes.append(
            "秋季洞穴温湿度平稳、无极端冷热压力，适合常规荧光果/兔人房/遗迹探险。"
        )
    else:
        notes.append(
            "季节未知：洞穴恒定被动消耗理智(-5/分钟)，夏可避暑、冬春需防寒防雨。"
        )
    return notes


# ---------------------------------------------------------------------------
# Candidate Evaluation
# ---------------------------------------------------------------------------


def _evaluate_single_candidate(
    obs: Any,
    *,
    default_slot: str,
    target: str,
    season: str | None,
) -> dict[str, Any] | None:
    if not isinstance(obs, dict) or not obs:
        return None
    raw_buddy = obs.get("buddy")
    if raw_buddy is not None and not isinstance(raw_buddy, dict):
        return None
    buddy = _as_dict(raw_buddy)
    if not buddy and not any(
        k in obs
        for k in (
            "prefab",
            "character",
            "slot",
            "role",
            "inventory",
            "equipment",
            "equipped",
            "health",
            "health_percent",
            "hunger",
            "hunger_percent",
            "sanity",
            "sanity_percent",
        )
    ):
        return None

    if (
        obs.get("disconnected") is True
        or buddy.get("disconnected") is True
        or obs.get("dead") is True
        or buddy.get("dead") is True
        or obs.get("alive") is False
        or buddy.get("alive") is False
        or obs.get("is_ghost") is True
        or buddy.get("is_ghost") is True
    ):
        return None

    character = (
        _clean_lower(buddy.get("character"))
        or _clean_lower(buddy.get("prefab"))
        or _clean_lower(obs.get("character"))
        or _clean_lower(obs.get("prefab"))
        or None
    )
    role = _clean_lower(buddy.get("role")) or _clean_lower(obs.get("role")) or None
    explicit_slot = _clean_str(obs.get("slot")) or _clean_str(buddy.get("slot")) or ""

    if character is None:
        slot_low = _clean_lower(explicit_slot)
        if slot_low in _KNOWN_CHARACTERS:
            character = slot_low

    if role is None:
        if character == "wendy" or _clean_lower(explicit_slot) in ("wendy", "forager"):
            role = "forager"
        elif character == "wickerbottom" or _clean_lower(explicit_slot) in ("wickerbottom", "manager"):
            role = "manager"

    slot_label = explicit_slot or character or role or default_slot
    char_cfg = CHARACTER_DEFAULTS.get(character or "default", CHARACTER_DEFAULTS["default"])
    sanity_drain_per_min = round(CAVE_PASSIVE_SANITY_DRAIN_PER_MIN * char_cfg["cave_sanity_mult"], 2)

    # Inventory & equipment
    inv_counts, eq_records, all_present = _collect_inventory_and_equipment(obs)

    # 1. Portable light budget & turnaround threshold
    light_budget_s, has_cave_grade_light, has_only_torches = _compute_light_budget(
        inv_counts, eq_records
    )
    turnaround_light_s = round(light_budget_s * TURNAROUND_LIGHT_RATIO, 1)
    outbound_light_budget_s = round(max(0.0, light_budget_s - turnaround_light_s), 1)

    # 2. Food & Bunnyman meat-ban check
    safe_non_meat_foods = sorted(
        p for p in all_present if p in SAFE_NON_MEAT_FOODS
    )
    non_meat_meal_count = sum(
        max(inv_counts.get(p, 0), 1) for p in safe_non_meat_foods
    )
    safe_meat_present = sorted(
        p for p in all_present if p in SAFE_MEAT_FOODS
    )
    meat_meal_count = sum(
        max(inv_counts.get(p, 0), 1) for p in safe_meat_present
    )

    carried_hostile_meat = sorted(
        p for p in all_present if p in BUNNYMAN_HOSTILE_ITEMS
    )
    meat_ban_violations = carried_hostile_meat if target == "bunnymen" else []

    if target == "bunnymen":
        safe_food_meals = non_meat_meal_count
    else:
        safe_food_meals = non_meat_meal_count + meat_meal_count

    has_healing_food = any(p in all_present for p in RUINS_HEALING_FOODS)
    has_sanity_food = any(p in all_present for p in RUINS_SANITY_FOODS)

    # 3. Armor & strong weapon check
    armor_count = sum(
        len(_count_usable_instances(p, inv_counts, eq_records))
        for p in CAVE_ARMOR_PREFABS
    )
    has_strong_weapon = any(
        len(_count_usable_instances(p, inv_counts, eq_records)) > 0
        for p in STRONG_WEAPON_PREFABS
    )

    # 4. Vitals check
    hp_ratio = _extract_vital_ratio(buddy, obs, "health", char_cfg["health_max"])
    hunger_ratio = _extract_vital_ratio(buddy, obs, "hunger", char_cfg["hunger_max"])
    sanity_ratio = _extract_vital_ratio(buddy, obs, "sanity", char_cfg["sanity_max"])

    missing_prerequisites: list[str] = []
    recommendations: list[str] = []

    # --- Universal Gates ---
    if light_budget_s < MIN_CAVE_LIGHT_SECONDS:
        missing_prerequisites.append(
            f"portable_light_budget<{int(MIN_CAVE_LIGHT_SECONDS)}s (current={light_budget_s:.1f}s)"
        )

    if target == "ruins" and not has_cave_grade_light:
        missing_prerequisites.append("ruins_requires_lantern_or_minerhat")
    elif has_only_torches and light_budget_s >= MIN_CAVE_LIGHT_SECONDS:
        recommendations.append("当前仅靠火把照明，洞穴探险更推荐携带提灯(lantern)或矿工帽(minerhat)。")

    if target == "bunnymen":
        if meat_ban_violations:
            missing_prerequisites.append(
                f"bunnyman_meat_ban_violation:{','.join(meat_ban_violations)}"
            )
        if non_meat_meal_count < 1:
            missing_prerequisites.append("bunnymen_requires_non_meat_food>=1")
        elif safe_food_meals < MIN_SAFE_FOOD_MEALS:
            missing_prerequisites.append(
                f"safe_non_meat_food<{MIN_SAFE_FOOD_MEALS}_meals (current={safe_food_meals})"
            )
    else:
        if safe_food_meals < MIN_SAFE_FOOD_MEALS:
            missing_prerequisites.append(
                f"safe_food<{MIN_SAFE_FOOD_MEALS}_meals (current={safe_food_meals})"
            )
        if carried_hostile_meat:
            recommendations.append(
                f"背包/手持含肉类或火腿棒({','.join(carried_hostile_meat)})，下洞请绕开兔人房以免触发兔人仇恨。"
            )

    if hp_ratio is None:
        missing_prerequisites.append("health_unknown")
    elif hp_ratio < MIN_HEALTH_RATIO:
        missing_prerequisites.append(
            f"health<{int(MIN_HEALTH_RATIO * 100)}% (current={int(round(hp_ratio * 100))}%)"
        )

    if hunger_ratio is None:
        missing_prerequisites.append("hunger_unknown")
    elif hunger_ratio < MIN_HUNGER_RATIO:
        missing_prerequisites.append(
            f"hunger<{int(MIN_HUNGER_RATIO * 100)}% (current={int(round(hunger_ratio * 100))}%)"
        )

    if sanity_ratio is None:
        missing_prerequisites.append("sanity_unknown")
    elif sanity_ratio < MIN_SANITY_RATIO:
        missing_prerequisites.append(
            f"sanity<{int(MIN_SANITY_RATIO * 100)}% (current={int(round(sanity_ratio * 100))}%, cave_drain=-{sanity_drain_per_min}/min)"
        )

    # --- Target-Specific Combat & Gear Gates ---
    if target == "lightbulb":
        if armor_count < 1:
            recommendations.append("荧光果速采建议至少携带1件护甲(猪皮帽/木甲)以防洞穴蝙蝠或蜘蛛偷袭。")
    elif target == "bunnymen":
        if armor_count < 1:
            missing_prerequisites.append("armor<1 (need footballhat/armorwood/armormarble)")
        if character == "wendy":
            recommendations.append("温蒂靠近中立兔人时请保持阿比盖尔为安抚(soothe)姿态，避免误伤引仇。")
    elif target == "ruins":
        if armor_count < 2:
            missing_prerequisites.append(f"ruins_armor<2 (current={armor_count})")
        if not has_strong_weapon:
            missing_prerequisites.append("ruins_requires_strong_weapon")
        if not has_healing_food:
            missing_prerequisites.append("ruins_requires_healing_food")
        if not has_sanity_food:
            missing_prerequisites.append("ruins_requires_sanity_food")

    ready_to_enter = len(missing_prerequisites) == 0 and len(meat_ban_violations) == 0

    # --- Deterministic Slot Scoring (Readiness > Wendy Cave Affinity > Gear/Vitals) ---
    score = 0.0
    if ready_to_enter:
        score += 100.0
    else:
        score -= 25.0 * len(missing_prerequisites)
        score -= 40.0 * len(meat_ban_violations)

    if character == "wendy":
        score += 20.0
    elif character == "wx78" and target == "ruins":
        score += 10.0
    elif role == "forager":
        score += 8.0
    elif character == "wickerbottom":
        score -= 5.0
    elif role == "manager":
        score -= 2.0

    if has_cave_grade_light:
        score += 6.0
    score += min(5.0, light_budget_s / 150.0)
    if armor_count >= 1:
        score += 4.0

    known_vitals = [v for v in (hp_ratio, hunger_ratio, sanity_ratio) if v is not None]
    if known_vitals:
        score += (sum(known_vitals) / len(known_vitals)) * 3.0

    if default_slot == "self":
        score += 0.1

    seasonal_notes = _build_seasonal_notes(season, all_present)

    return {
        "slot": slot_label,
        "character": character,
        "role": role,
        "ready_to_enter": ready_to_enter,
        "missing_prerequisites": missing_prerequisites,
        "meat_ban_violations": meat_ban_violations,
        "safe_non_meat_foods": safe_non_meat_foods,
        "safe_food_meals": safe_food_meals,
        "light_budget_s": light_budget_s,
        "turnaround_light_s": turnaround_light_s,
        "outbound_light_budget_s": outbound_light_budget_s,
        "has_cave_grade_light": has_cave_grade_light,
        "armor_count": armor_count,
        "has_strong_weapon": has_strong_weapon,
        "has_healing_food": has_healing_food,
        "has_sanity_food": has_sanity_food,
        "vitals": {
            "health_ratio": hp_ratio,
            "hunger_ratio": hunger_ratio,
            "sanity_ratio": sanity_ratio,
            "cave_sanity_drain_per_min": sanity_drain_per_min,
        },
        "seasonal_notes": seasonal_notes,
        "recommendations": recommendations,
        "score": round(score, 3),
    }


def _build_slot_reason(chosen: dict[str, Any], multi_candidate: bool) -> str:
    slot = chosen["slot"]
    char = chosen["character"]
    if char == "wendy":
        if chosen["ready_to_enter"]:
            return f"优先选派 {slot}(Wendy)：洞穴理智流失减免25%(-3.75/分)且阿比盖尔擅长应对洞穴群怪。"
        return f"暂定 {slot}(Wendy) 为下洞首选（洞穴抗理智衰减优势），但需先补齐缺失条件。"
    if char == "wickerbottom":
        if chosen["ready_to_enter"] and multi_candidate:
            return f"选派 {slot}(Wickerbottom)：当前装备/状态满足下洞准入（队友尚未达标），注意洞穴-5/分理智消耗。"
        if chosen["ready_to_enter"]:
            return f"由 {slot}(Wickerbottom) 执行下洞，注意失眠特性与洞穴-5/分理智衰减。"
        return f"暂定 {slot}(Wickerbottom)，仍缺少下洞必需前提，建议补齐或交由温蒂执行。"
    if chosen["ready_to_enter"]:
        return f"由 {slot} 执行下洞探险，准入检查全部通过。"
    return f"暂定 {slot}，但尚未满足下洞准入前提。"


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    target = plan.get("target") or "unknown"
    target_label = TARGET_LABELS_ZH.get(target, str(target))
    ready = bool(plan.get("ready_to_enter"))
    status = "可下洞" if ready else "暂缓下洞"
    slot = plan.get("recommended_slot") or "未指定"
    light_s = plan.get("light_budget_s", 0.0)
    turn_s = plan.get("turnaround_light_s", 0.0)

    lines: list[str] = [
        f"【洞穴探险·{status}】目标:{target_label} | 推荐:{slot} | 照明:{light_s:.0f}s(低于{turn_s:.0f}s/40%必须返程)"
    ]

    violations = plan.get("meat_ban_violations") or []
    missing = plan.get("missing_prerequisites") or []
    if violations:
        lines.append(
            f"【兔人禁肉拦截】禁止携带肉类/蛋/火腿棒: {', '.join(violations)}，请先存箱并改带素食。"
        )
    elif missing:
        shown = ", ".join(str(x) for x in missing[:4])
        extra = f" 等{len(missing)}项" if len(missing) > 4 else ""
        lines.append(f"【缺失前提】{shown}{extra}")
    else:
        reason = plan.get("recommended_reason") or ""
        if reason:
            lines.append(reason)

    seasonal_notes = plan.get("seasonal_notes") or []
    if seasonal_notes and len(lines) < 3:
        lines.append(str(seasonal_notes[0]))

    return lines[:3]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def evaluate_cave_readiness(
    obs: Any,
    peer_obs: Any = None,
    *,
    target: str = "lightbulb",
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate DST cave expedition readiness, Bunnyman meat ban, and slot recommendation.

    Pure, deterministic, zero-I/O, and never mutates any input structure.
    """
    canonical_target, target_valid = _normalize_target(target)
    resolved_season = _normalize_season(season, obs, peer_obs)

    if not target_valid:
        invalid_msg = f"invalid_target:{canonical_target or 'empty'}"
        seasonal_notes = _build_seasonal_notes(resolved_season, set())
        plan: dict[str, Any] = {
            "ready_to_enter": False,
            "target": canonical_target or "invalid",
            "target_label": "未知目标",
            "missing_prerequisites": [invalid_msg],
            "meat_ban_violations": [],
            "safe_non_meat_foods": [],
            "safe_food_meals": 0,
            "light_budget_s": 0.0,
            "turnaround_light_s": 0.0,
            "outbound_light_budget_s": 0.0,
            "turnaround_light_ratio": TURNAROUND_LIGHT_RATIO,
            "has_cave_grade_light": False,
            "armor_count": 0,
            "has_strong_weapon": False,
            "has_healing_food": False,
            "has_sanity_food": False,
            "vitals": {
                "health_ratio": None,
                "hunger_ratio": None,
                "sanity_ratio": None,
                "cave_sanity_drain_per_min": CAVE_PASSIVE_SANITY_DRAIN_PER_MIN,
            },
            "season": resolved_season,
            "seasonal_notes": seasonal_notes,
            "recommended_slot": None,
            "recommended_character": None,
            "recommended_reason": f"未知洞穴目标({target!r})，有效目标为 lightbulb / bunnymen / ruins。",
            "recommendations": [],
            "candidates": [],
        }
        plan["summary_lines"] = _build_summary_lines(plan)
        return plan

    candidates: list[dict[str, Any]] = []
    self_eval = _evaluate_single_candidate(
        obs, default_slot="self", target=canonical_target, season=resolved_season
    )
    if self_eval is not None:
        candidates.append(self_eval)

    peer_eval = _evaluate_single_candidate(
        peer_obs, default_slot="peer", target=canonical_target, season=resolved_season
    )
    if peer_eval is not None:
        candidates.append(peer_eval)

    if not candidates:
        seasonal_notes = _build_seasonal_notes(resolved_season, set())
        plan = {
            "ready_to_enter": False,
            "target": canonical_target,
            "target_label": TARGET_LABELS_ZH[canonical_target],
            "missing_prerequisites": ["no_valid_alive_buddy_observation"],
            "meat_ban_violations": [],
            "safe_non_meat_foods": [],
            "safe_food_meals": 0,
            "light_budget_s": 0.0,
            "turnaround_light_s": 0.0,
            "outbound_light_budget_s": 0.0,
            "turnaround_light_ratio": TURNAROUND_LIGHT_RATIO,
            "has_cave_grade_light": False,
            "armor_count": 0,
            "has_strong_weapon": False,
            "has_healing_food": False,
            "has_sanity_food": False,
            "vitals": {
                "health_ratio": None,
                "hunger_ratio": None,
                "sanity_ratio": None,
                "cave_sanity_drain_per_min": CAVE_PASSIVE_SANITY_DRAIN_PER_MIN,
            },
            "season": resolved_season,
            "seasonal_notes": seasonal_notes,
            "recommended_slot": None,
            "recommended_character": None,
            "recommended_reason": "无有效存活伙伴观测数据，禁止下洞。",
            "recommendations": [],
            "candidates": [],
        }
        plan["summary_lines"] = _build_summary_lines(plan)
        return plan

    # Deterministic best candidate selection (highest score; tie-break by slot name)
    candidates_sorted = sorted(
        candidates,
        key=lambda c: (-c["score"], c["slot"]),
    )
    chosen = candidates_sorted[0]
    recommended_reason = _build_slot_reason(chosen, multi_candidate=len(candidates) > 1)

    candidate_summaries = [
        {
            "slot": c["slot"],
            "character": c["character"],
            "ready_to_enter": c["ready_to_enter"],
            "light_budget_s": c["light_budget_s"],
            "meat_ban_violations": list(c["meat_ban_violations"]),
            "missing_prerequisites": list(c["missing_prerequisites"]),
            "score": c["score"],
        }
        for c in candidates_sorted
    ]

    plan = {
        "ready_to_enter": chosen["ready_to_enter"],
        "target": canonical_target,
        "target_label": TARGET_LABELS_ZH[canonical_target],
        "missing_prerequisites": list(chosen["missing_prerequisites"]),
        "meat_ban_violations": list(chosen["meat_ban_violations"]),
        "safe_non_meat_foods": list(chosen["safe_non_meat_foods"]),
        "safe_food_meals": chosen["safe_food_meals"],
        "light_budget_s": chosen["light_budget_s"],
        "turnaround_light_s": chosen["turnaround_light_s"],
        "outbound_light_budget_s": chosen["outbound_light_budget_s"],
        "turnaround_light_ratio": TURNAROUND_LIGHT_RATIO,
        "has_cave_grade_light": chosen["has_cave_grade_light"],
        "armor_count": chosen["armor_count"],
        "has_strong_weapon": chosen["has_strong_weapon"],
        "has_healing_food": chosen["has_healing_food"],
        "has_sanity_food": chosen["has_sanity_food"],
        "vitals": dict(chosen["vitals"]),
        "season": resolved_season,
        "seasonal_notes": list(chosen["seasonal_notes"]),
        "recommended_slot": chosen["slot"],
        "recommended_character": chosen["character"],
        "recommended_reason": recommended_reason,
        "recommendations": list(chosen["recommendations"]),
        "candidates": candidate_summaries,
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_cave_brief(plan: Any) -> str:
    """Format a concise 1–3 line Chinese summary of a cave readiness plan."""
    if not isinstance(plan, dict) or not plan:
        return "【洞穴探险·暂缓下洞】缺少有效的洞穴评估结果。"
    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [s.strip() for s in raw_lines if isinstance(s, str) and s.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])
    return "\n".join(_build_summary_lines(plan)[:3])
