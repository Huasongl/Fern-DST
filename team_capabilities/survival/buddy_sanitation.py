"""Inventory sanitation, craft-bloat guard, spoilage triage, and safe cleanup advice.

Pure, deterministic, zero-I/O, zero-mutation policy helper for DST-Buddy.
"""
from collections import Counter
import math
import re

from team_capabilities.food.buddy_fields import SEEDS, SOURCES
from team_capabilities.perception.buddy_household import KEEP

KEY_RE = re.compile(r"[a-z0-9_]{1,64}")

STANDARD_TOOLS = (
    "axe",
    "pickaxe",
    "shovel",
    "hammer",
    "farm_hoe",
    "wateringcan",
)
GOLDEN_TOOLS = (
    "goldenaxe",
    "goldenpickaxe",
    "goldenshovel",
)
LIGHTS = (
    "torch",
    "lantern",
)
GUARDED_ITEMS = frozenset(STANDARD_TOOLS + GOLDEN_TOOLS + LIGHTS)

# Standard tool -> upgraded golden equivalent that supersedes crafting another basic copy.
TOOL_UPGRADE_MAP = {
    "axe": "goldenaxe",
    "pickaxe": "goldenpickaxe",
    "shovel": "goldenshovel",
}

TOOL_LOW_DURABILITY = 0.15
TORCH_LOW_DURABILITY = 0.25
EAT_OR_COOK_NOW_THRESHOLD = 0.30

DRYABLE_MEATS = frozenset((
    "meat",
    "smallmeat",
    "monstermeat",
    "drumstick",
    "froglegs",
))

# Farm fertilizers derived from spoiled foods (aligned with buddy_fields.SOURCES).
GROWTH_FERTILIZERS = frozenset(("spoiled_fish", "spoiled_fish_small"))
COMPOST_FERTILIZERS = frozenset(("spoiled_food", "rottenegg"))
ALL_SPOILED_FERTILIZERS = GROWTH_FERTILIZERS | COMPOST_FERTILIZERS
ALL_FERTILIZER_SOURCES = frozenset(
    item for group in SOURCES for item in group
)

# Default DST shelf life in game days (shorter = spoils faster).
DEFAULT_SHELF_LIFE_DAYS = {
    "berries_juicy_cooked": 1.0,
    "berries_juicy": 2.0,
    "cutlichen": 2.0,
    "berries_cooked": 3.0,
    "fish": 3.0,
    "pondfish": 3.0,
    "pondeel": 3.0,
    "ice": 3.0,
    "berries": 6.0,
    "meat": 6.0,
    "smallmeat": 6.0,
    "monstermeat": 6.0,
    "drumstick": 6.0,
    "froglegs": 6.0,
    "batwing": 6.0,
    "plantmeat": 6.0,
    "eel": 6.0,
    "kelp": 6.0,
    "petals": 6.0,
    "lightbulb": 6.0,
    "carrot_cooked": 6.0,
    "bird_egg_cooked": 6.0,
    "pomegranate": 6.0,
    "dragonfruit": 6.0,
    "watermelon": 6.0,
    "asparagus": 6.0,
    "turkeydinner": 6.0,
    "waffles": 6.0,
    "carrot": 10.0,
    "corn": 10.0,
    "pumpkin": 10.0,
    "eggplant": 10.0,
    "durian": 10.0,
    "tomato": 10.0,
    "potato": 10.0,
    "bird_egg": 10.0,
    "cookedmeat": 10.0,
    "cookedsmallmeat": 10.0,
    "drumstick_cooked": 10.0,
    "froglegs_cooked": 10.0,
    "red_cap": 10.0,
    "green_cap": 10.0,
    "blue_cap": 10.0,
    "cactus_meat": 10.0,
    "meatballs": 10.0,
    "bonestew": 10.0,
    "ratatouille": 10.0,
    "fishsticks": 10.0,
    "seeds_cooked": 10.0,
    "onion": 15.0,
    "garlic": 15.0,
    "pepper": 15.0,
    "dragonpie": 15.0,
    "fistfullofjam": 15.0,
    "butterflymuffin": 15.0,
    "frogglebunwich": 15.0,
    "trailmix": 15.0,
    "honeynuggets": 15.0,
    "honeyham": 15.0,
    "taffy": 15.0,
    "kabobs": 15.0,
    "baconeggs": 20.0,
    "pierogi": 20.0,
    "jerky": 20.0,
    "meat_dried": 20.0,
    "smallmeat_dried": 20.0,
    "monstermeat_dried": 20.0,
    "honey": 40.0,
    "butter": 40.0,
    "seeds": 40.0,
}

# Conservative fallback table used only when obs["foods"] is absent.
KNOWN_SAFE_FOODS = {
    "berries": 9.375,
    "berries_cooked": 12.5,
    "berries_juicy": 12.5,
    "berries_juicy_cooked": 18.75,
    "carrot": 12.5,
    "carrot_cooked": 12.5,
    "corn": 25.0,
    "potato": 12.5,
    "tomato": 12.5,
    "pumpkin": 37.5,
    "eggplant": 25.0,
    "pomegranate": 9.375,
    "dragonfruit": 9.375,
    "watermelon": 12.5,
    "asparagus": 12.5,
    "cookedmeat": 25.0,
    "cookedsmallmeat": 12.5,
    "drumstick_cooked": 12.5,
    "froglegs_cooked": 12.5,
    "bird_egg_cooked": 12.5,
    "meatballs": 62.5,
    "bonestew": 150.0,
    "baconeggs": 75.0,
    "pierogi": 37.5,
    "ratatouille": 25.0,
    "dragonpie": 75.0,
    "fistfullofjam": 37.5,
    "butterflymuffin": 37.5,
    "frogglebunwich": 37.5,
    "trailmix": 12.5,
    "honeynuggets": 37.5,
    "honeyham": 75.0,
    "fishsticks": 37.5,
    "kabobs": 37.5,
    "jerky": 25.0,
    "meat_dried": 25.0,
    "smallmeat_dried": 12.5,
    "honey": 9.375,
}

KNOWN_UNSAFE_RAW_FOODS = frozenset((
    "monstermeat",
    "cookedmonstermeat",
    "monstermeat_dried",
    "red_cap",
    "green_cap",
    "blue_cap",
    "durian",
    "meat",
    "smallmeat",
    "drumstick",
    "froglegs",
    "batwing",
    "plantmeat",
    "spoiled_food",
    "rottenegg",
    "spoiled_fish",
    "spoiled_fish_small",
    "glommerfuel",
))

# Items never deposited during automated cleanup.
ALWAYS_PROTECTED_ITEMS = frozenset((
    "abigail_flower",
    "lighter",
    "lucy",
    "bernie_inactive",
    "bernie_active",
    "waxwelljournal",
    "slingshot",
))

# Bulk materials prioritized for safe storage deposit when inventory is tight/full.
BULK_DEPOSIT_PREFABS = frozenset((
    "rocks",
    "log",
    "cutgrass",
    "twigs",
    "flint",
    "goldnugget",
    "nitre",
    "charcoal",
    "silk",
    "beefalowool",
    "pinecone",
    "acorn",
    "twiggy_nut",
    "ash",
    "boards",
    "cutstone",
    "rope",
    "papyrus",
    "poop",
    "guano",
    "houndstooth",
    "stinger",
    "spidergland",
    "pigskin",
    "manrabbit_tail",
    "marble",
    "moonrocknugget",
    "transistor",
    "gears",
    "mosquitosack",
    "feather_crow",
    "feather_robin",
    "feather_robin_winter",
    "feather_canary",
    "boneshard",
    "petals",
    "reeds",
))

GENERAL_CHEST_PREFABS = frozenset((
    "treasurechest",
    "dragonflychest",
    "chest",
))

# Stack sizes for slot inference when only inventory counts + inventory_slots are provided.
STACK_SIZE_40 = frozenset((
    "cutgrass", "twigs", "flint", "rocks", "goldnugget", "nitre", "charcoal",
    "ash", "petals", "silk", "spidergland", "houndstooth", "stinger",
    "beefalowool", "poop", "guano", "ice", "honey", "berries", "berries_cooked",
    "berries_juicy", "seeds", "spoiled_food", "rottenegg", "spoiled_fish",
    "spoiled_fish_small", "reeds", "pinecone", "acorn", "twiggy_nut",
    "feather_crow", "feather_robin", "feather_robin_winter", "feather_canary",
    "mosquitosack", "boneshard", "lightbulb", "kelp",
))
STACK_SIZE_20 = frozenset((
    "log", "boards", "cutstone", "rope", "papyrus", "meat", "smallmeat",
    "monstermeat", "drumstick", "froglegs", "carrot", "corn", "potato",
    "tomato", "onion", "garlic", "pepper", "asparagus", "meat_dried",
    "smallmeat_dried", "monstermeat_dried", "jerky", "cookedmeat",
    "cookedsmallmeat", "drumstick_cooked", "froglegs_cooked", "bird_egg",
    "bird_egg_cooked", "pigskin", "marble", "moonrocknugget", "gears",
    "transistor", "fish", "pondfish", "eel", "red_cap", "green_cap", "blue_cap",
))
STACK_SIZE_10 = frozenset((
    "livinglog", "dragonfruit", "pumpkin", "eggplant", "watermelon",
    "pomegranate", "durian", "meatballs", "dragonpie", "pierogi",
    "baconeggs", "bonestew", "ratatouille", "fistfullofjam", "honeyham",
    "honeynuggets", "fishsticks", "kabobs", "trailmix", "butterflymuffin",
    "frogglebunwich", "turkeydinner", "taffy", "waffles",
))
NON_STACKABLE_PREFABS = GUARDED_ITEMS | ALWAYS_PROTECTED_ITEMS | frozenset((
    "spear", "hambat", "tentaclespike", "armorwood", "armorgrass",
    "armormarble", "footballhat", "strawhat", "winterhat", "beefalohat",
    "earmuffshat", "umbrella", "grass_umbrella", "rainhat", "heatrock",
    "backpack", "piggyback", "krampus_sack", "bugnet", "fishingrod",
    "trap", "birdtrap", "razor", "pitchfork", "compass", "cane",
))


def _as_map(value):
    return value if isinstance(value, dict) else {}


def _as_list(value):
    return value if isinstance(value, list) else []


def _valid_num(value):
    return type(value) in (int, float) and math.isfinite(value)


def _pos_int(value):
    return value if type(value) is int and value > 0 else 0


def _nonneg_int(value):
    return value if type(value) is int and value >= 0 else None


def _valid_guid(value):
    return type(value) is int and 0 < value < 2**53


def _valid_prefab(value):
    return isinstance(value, str) and bool(KEY_RE.fullmatch(value))


def _counts(mapping):
    if not isinstance(mapping, dict):
        return Counter()
    return Counter({
        k: n for k, n in mapping.items()
        if _valid_prefab(k) and _pos_int(n) > 0
    })


def _is_named_seed(prefab):
    return isinstance(prefab, str) and prefab.endswith("_seeds")


def _is_any_seed(prefab):
    return isinstance(prefab, str) and (prefab == "seeds" or prefab in SEEDS or prefab.endswith("_seeds"))


def _normalize_ratio(value):
    """Normalize a 0..1 or 0..100 float/int ratio into [0.0, 1.0], or None."""
    if not _valid_num(value):
        return None
    val = float(value)
    if val < 0.0:
        return 0.0
    if val <= 1.0:
        return round(val, 4)
    if val <= 100.0:
        return round(val / 100.0, 4)
    return 1.0


def _extract_durability(entry):
    """Extract normalized durability (0..1) and usability from an equipment/item dict."""
    row = _as_map(entry)
    usable = row.get("usable")
    usable_flag = False if usable is False else True

    dur = None
    for key in ("durability", "percent", "fuel_percent", "condition"):
        if key in row and _valid_num(row[key]):
            dur = _normalize_ratio(row[key])
            break

    if dur is None and "uses" in row and _valid_num(row["uses"]):
        uses = float(row["uses"])
        max_uses = row.get("max_uses")
        if _valid_num(max_uses) and float(max_uses) > 0:
            dur = _normalize_ratio(max(0.0, min(1.0, uses / float(max_uses))))
        else:
            dur = _normalize_ratio(uses)

    if dur is not None and dur <= 0.0:
        usable_flag = False

    low_flag = bool(row.get("low_durability") is True)
    return dur, usable_flag, low_flag


def _extract_freshness(entry):
    """Extract normalized freshness (0..1, lower = closer to spoiling) or None."""
    row = _as_map(entry)
    for key in ("freshness", "perish_percent", "spoilage"):
        if key in row and _valid_num(row[key]):
            return _normalize_ratio(row[key])
    return None


def _shelf_life_days(prefab):
    if prefab in DEFAULT_SHELF_LIFE_DAYS:
        return DEFAULT_SHELF_LIFE_DAYS[prefab]
    if _is_any_seed(prefab):
        return 40.0
    if isinstance(prefab, str) and prefab.endswith("_dried"):
        return 20.0
    if isinstance(prefab, str) and prefab.endswith("_cooked"):
        return 10.0
    return 12.0


def _collect_item_instances(obs, prefab):
    """Collect owned count and per-instance durability/usability from inventory + equipment.

    Reconciles obs["buddy"]["inventory"] and obs["equipment"] (plus obs["buddy"]["items"])
    without double-counting items present in both views.
    """
    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))
    inv = _counts(buddy.get("inventory"))
    inv_count = inv.get(prefab, 0)

    equip_instances = []
    seen_guids = set()
    for raw in _as_list(obs_map.get("equipment")):
        row = _as_map(raw)
        if row.get("prefab") != prefab:
            continue
        guid = row.get("guid")
        if _valid_guid(guid):
            if guid in seen_guids:
                continue
            seen_guids.add(guid)
        dur, usable, low_flag = _extract_durability(row)
        equip_instances.append({
            "guid": guid if _valid_guid(guid) else None,
            "equipped": bool(row.get("equipped")),
            "durability": dur,
            "usable": usable,
            "low_durability": low_flag,
        })

    # Enrich from buddy["items"] if extra unrecorded instances carry durability metadata.
    for raw in _as_list(buddy.get("items")):
        row = _as_map(raw)
        if row.get("prefab") != prefab:
            continue
        guid = row.get("guid")
        if _valid_guid(guid) and guid in seen_guids:
            continue
        dur, usable, low_flag = _extract_durability(row)
        if dur is not None or usable is False or low_flag:
            if _valid_guid(guid):
                seen_guids.add(guid)
            equip_instances.append({
                "guid": guid if _valid_guid(guid) else None,
                "equipped": False,
                "durability": dur,
                "usable": usable,
                "low_durability": low_flag,
            })

    owned_count = max(inv_count, len(equip_instances))
    instances = list(equip_instances)
    # Any additional copies known only via inventory count have unknown durability (assumed usable).
    while len(instances) < owned_count:
        instances.append({
            "guid": None,
            "equipped": False,
            "durability": None,
            "usable": True,
            "low_durability": False,
        })

    return owned_count, instances


def _has_usable_lantern(obs):
    count, instances = _collect_item_instances(obs, "lantern")
    if count <= 0:
        return False
    for inst in instances:
        if not inst["usable"]:
            continue
        if inst["durability"] is None or inst["durability"] >= TORCH_LOW_DURABILITY:
            return True
    return False


def should_craft_item(obs, prefab, *, nearby_firepit=False):
    """Guard against crafting redundant tools and light sources.

    Returns:
        dict with keys: allow, prefab, owned_count, reason, alternative
    """
    if not _valid_prefab(prefab):
        return {
            "allow": False,
            "prefab": prefab,
            "owned_count": 0,
            "reason": "invalid_prefab",
            "alternative": None,
        }

    owned_count, instances = _collect_item_instances(obs, prefab)

    if prefab not in GUARDED_ITEMS:
        return {
            "allow": True,
            "prefab": prefab,
            "owned_count": owned_count,
            "reason": "not_guarded",
            "alternative": None,
        }

    obs_map = _as_map(obs)
    world = _as_map(obs_map.get("world"))
    phase = str(world.get("phase") or "").strip().lower()
    has_firepit = bool(nearby_firepit)

    # 1. Torch anti-bloat rules
    if prefab == "torch":
        if owned_count == 0:
            return {
                "allow": True,
                "prefab": prefab,
                "owned_count": 0,
                "reason": "no_torch_owned",
                "alternative": None,
            }
        if owned_count >= 2:
            return {
                "allow": False,
                "prefab": prefab,
                "owned_count": owned_count,
                "reason": "torch_bloat_limit_reached",
                "alternative": "use_nearby_firepit" if has_firepit else "use_existing_torch",
            }

        # A near-empty torch cannot light the trees needed for the first pot.
        # Keep the cap of two and require observed fuel, not a guessed lifetime.
        if (phase=="day" and world.get("season")=="autumn"
                and _as_map(obs_map.get("buddy")).get("prefab")=="winona"
                and "ignite_tree" in (obs_map.get("capabilities") or ())
                and instances and instances[0]["durability"] is not None
                and instances[0]["durability"] < .35 and not _has_usable_lantern(obs)):
            return dict(allow=True,prefab=prefab,owned_count=1,
                        reason="backup_torch_low_durability",alternative=None)
        # owned_count == 1
        if has_firepit:
            return {
                "allow": False,
                "prefab": prefab,
                "owned_count": 1,
                "reason": "nearby_firepit_available",
                "alternative": "use_nearby_firepit",
            }
        if phase not in ("dusk", "night"):
            return {
                "allow": False,
                "prefab": prefab,
                "owned_count": 1,
                "reason": "daytime_single_torch_sufficient",
                "alternative": "use_existing_torch",
            }
        if _has_usable_lantern(obs):
            return {
                "allow": False,
                "prefab": prefab,
                "owned_count": 1,
                "reason": "usable_lantern_available",
                "alternative": "equip_lantern",
            }

        inst = instances[0]
        dur = inst["durability"]
        if (dur is not None and dur < TORCH_LOW_DURABILITY) or inst["usable"] is False:
            return {
                "allow": True,
                "prefab": prefab,
                "owned_count": 1,
                "reason": "backup_torch_low_durability",
                "alternative": None,
            }
        if dur is None and phase == "night" and inst["low_durability"]:
            return {
                "allow": True,
                "prefab": prefab,
                "owned_count": 1,
                "reason": "backup_torch_low_durability_night",
                "alternative": None,
            }
        return {
            "allow": False,
            "prefab": prefab,
            "owned_count": 1,
            "reason": "existing_torch_sufficient",
            "alternative": "use_existing_torch",
        }

    # 2. Lantern anti-bloat rule (refuel instead of recrafting)
    if prefab == "lantern":
        if owned_count == 0:
            return {
                "allow": True,
                "prefab": prefab,
                "owned_count": 0,
                "reason": "no_lantern_owned",
                "alternative": None,
            }
        return {
            "allow": False,
            "prefab": prefab,
            "owned_count": owned_count,
            "reason": "lantern_already_owned",
            "alternative": "refuel_existing_lantern",
        }

    # 3. Standard and golden tools anti-bloat rules
    usable_instances = [inst for inst in instances if inst["usable"]]
    if owned_count == 0:
        # If crafting a basic tool while already holding a healthy golden upgrade, block bloat.
        upgrade = TOOL_UPGRADE_MAP.get(prefab)
        if upgrade:
            up_count, up_instances = _collect_item_instances(obs, upgrade)
            up_usable = [inst for inst in up_instances if inst["usable"]]
            if up_count > 0 and up_usable and not all(
                inst["durability"] is not None and inst["durability"] < TOOL_LOW_DURABILITY
                for inst in up_usable
            ):
                return {
                    "allow": False,
                    "prefab": prefab,
                    "owned_count": 0,
                    "reason": "usable_golden_upgrade_owned",
                    "alternative": f"use_existing_{upgrade}",
                }
        return {
            "allow": True,
            "prefab": prefab,
            "owned_count": 0,
            "reason": "no_usable_tool_owned",
            "alternative": None,
        }

    if not usable_instances:
        return {
            "allow": True,
            "prefab": prefab,
            "owned_count": owned_count,
            "reason": "existing_tool_unusable",
            "alternative": None,
        }

    all_known_low = all(
        inst["durability"] is not None and inst["durability"] < TOOL_LOW_DURABILITY
        for inst in usable_instances
    )
    if all_known_low:
        return {
            "allow": True,
            "prefab": prefab,
            "owned_count": owned_count,
            "reason": "existing_tool_low_durability",
            "alternative": None,
        }

    return {
        "allow": False,
        "prefab": prefab,
        "owned_count": owned_count,
        "reason": "duplicate_tool_blocked",
        "alternative": f"use_existing_{prefab}",
    }


def _extract_fixtures(obs, camp_fixtures):
    if isinstance(camp_fixtures, list):
        return [f for f in camp_fixtures if isinstance(f, dict)]
    if isinstance(camp_fixtures, dict):
        if isinstance(camp_fixtures.get("fixtures"), list):
            return [f for f in camp_fixtures["fixtures"] if isinstance(f, dict)]
        return [camp_fixtures]
    obs_map = _as_map(obs)
    camp_work = _as_map(obs_map.get("camp_work"))
    return [f for f in _as_list(camp_work.get("fixtures")) if isinstance(f, dict)]


def _idle_meatracks(obs, camp_fixtures):
    racks = []
    seen = set()
    for fixture in _extract_fixtures(obs, camp_fixtures):
        if fixture.get("prefab") != "meatrack":
            continue
        if fixture.get("burnt") is True:
            continue
        phase = str(fixture.get("phase") or fixture.get("state") or "").strip().lower()
        is_idle = phase in ("empty", "idle") or (
            not phase and (fixture.get("empty") is True or fixture.get("idle") is True)
        )
        if not is_idle:
            continue
        key = fixture.get("building_id") or fixture.get("guid") or ("rack", len(racks))
        if key in seen:
            continue
        seen.add(key)
        racks.append({
            "building_id": fixture.get("building_id"),
            "guid": fixture.get("guid") if _valid_guid(fixture.get("guid")) else None,
        })
    return racks


def plan_spoilage_triage(obs, *, camp_fixtures=None):
    """Triage carried foods for urgent eating/cooking, meatrack drying, and farm composting.

    Never recommends eating unsafe foods (health_delta < 0 or sanity_delta < 0) or named seeds.
    """
    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))
    raw_inv = buddy.get("inventory")
    inv = _counts(raw_inv)
    has_inv_map = isinstance(raw_inv, dict) and len(raw_inv) > 0

    # Index optional freshness metadata from buddy["items"] by guid and prefab.
    item_fresh_by_guid = {}
    item_fresh_by_prefab = {}
    for raw_item in _as_list(buddy.get("items")):
        row = _as_map(raw_item)
        prefab = row.get("prefab")
        if not _valid_prefab(prefab):
            continue
        fresh = _extract_freshness(row)
        if fresh is None:
            continue
        guid = row.get("guid")
        if _valid_guid(guid):
            item_fresh_by_guid[guid] = fresh
        prev = item_fresh_by_prefab.get(prefab)
        item_fresh_by_prefab[prefab] = fresh if prev is None else min(prev, fresh)

    raw_foods = _as_list(obs_map.get("foods"))
    safe_entries = []
    unsafe_excluded = set()
    food_fresh_by_prefab = {}
    seen_food_prefabs = set()

    for raw in raw_foods:
        row = _as_map(raw)
        prefab = row.get("prefab")
        if not _valid_prefab(prefab):
            continue

        # Determine carried count: ignore explicitly zeroed inventory items.
        if has_inv_map and prefab in raw_inv and inv.get(prefab, 0) <= 0:
            continue
        row_count = _pos_int(row.get("count"))
        count = row_count if row_count > 0 else inv.get(prefab, 0)
        if count <= 0:
            continue
        if has_inv_map and inv.get(prefab, 0) > 0:
            count = min(count, inv[prefab])

        seen_food_prefabs.add(prefab)
        fresh = _extract_freshness(row)
        if fresh is None and _valid_guid(row.get("guid")):
            fresh = item_fresh_by_guid.get(row["guid"])
        if fresh is None:
            fresh = item_fresh_by_prefab.get(prefab)
        if fresh is not None:
            prev = food_fresh_by_prefab.get(prefab)
            food_fresh_by_prefab[prefab] = fresh if prev is None else min(prev, fresh)

        # Never recommend named seeds or generic farm seeds as food.
        if _is_named_seed(prefab) or _is_any_seed(prefab):
            unsafe_excluded.add(prefab)
            continue

        # Never recommend spoiled fertilizer items as food.
        if prefab in ALL_SPOILED_FERTILIZERS:
            unsafe_excluded.add(prefab)
            continue

        hunger = row.get("hunger_delta")
        health = row.get("health_delta")
        sanity = row.get("sanity_delta")

        has_negative_delta = (
            (_valid_num(health) and float(health) < 0.0)
            or (_valid_num(sanity) and float(sanity) < 0.0)
        )
        if has_negative_delta:
            unsafe_excluded.add(prefab)
            continue

        # If deltas are omitted on a known unsafe raw item, still exclude it.
        if (health is None or sanity is None) and prefab in KNOWN_UNSAFE_RAW_FOODS:
            unsafe_excluded.add(prefab)
            continue

        hunger_val = float(hunger) if _valid_num(hunger) else KNOWN_SAFE_FOODS.get(prefab, 0.0)
        if hunger_val <= 0.0:
            unsafe_excluded.add(prefab)
            continue

        safe_entries.append({
            "prefab": prefab,
            "count": count,
            "freshness": fresh,
            "freshness_known": fresh is not None,
            "shelf_life_days": _shelf_life_days(prefab),
            "hunger_delta": round(hunger_val, 3),
        })

    # Fallback: if obs["foods"] was omitted, inspect inventory for conservatively known safe foods.
    if not raw_foods and inv:
        for prefab, count in sorted(inv.items()):
            if _is_named_seed(prefab) or _is_any_seed(prefab):
                unsafe_excluded.add(prefab)
                continue
            if prefab in ALL_SPOILED_FERTILIZERS or prefab in KNOWN_UNSAFE_RAW_FOODS:
                unsafe_excluded.add(prefab)
                continue
            if prefab not in KNOWN_SAFE_FOODS:
                continue
            fresh = item_fresh_by_prefab.get(prefab)
            safe_entries.append({
                "prefab": prefab,
                "count": count,
                "freshness": fresh,
                "freshness_known": fresh is not None,
                "shelf_life_days": _shelf_life_days(prefab),
                "hunger_delta": KNOWN_SAFE_FOODS[prefab],
            })

    # Sort safe foods: urgent known <= 0.30 first, then lowest freshness, then shortest shelf life.
    def _eat_sort_key(entry):
        fresh = entry["freshness"]
        known = entry["freshness_known"]
        urgent_rank = 0 if (known and fresh <= EAT_OR_COOK_NOW_THRESHOLD) else 1
        effective_fresh = fresh if known else 0.75
        return (urgent_rank, effective_fresh, entry["shelf_life_days"], entry["prefab"])

    ordered_eat_priority = sorted(safe_entries, key=_eat_sort_key)

    eat_or_cook_now = [
        {
            "prefab": item["prefab"],
            "count": item["count"],
            "freshness": item["freshness"],
            "shelf_life_days": item["shelf_life_days"],
            "hunger_delta": item["hunger_delta"],
            "reason": "low_freshness_eat_or_cook",
        }
        for item in ordered_eat_priority
        if item["freshness_known"] and item["freshness"] <= EAT_OR_COOK_NOW_THRESHOLD
    ]

    # Drying rack candidates (raw meats when an idle meatrack fixture is observed).
    racks = _idle_meatracks(obs_map, camp_fixtures)
    dry_candidates = []
    if racks:
        # Combine counts from inventory and raw foods for dryable meats.
        meat_counts = Counter()
        for prefab in DRYABLE_MEATS:
            if inv.get(prefab, 0) > 0:
                meat_counts[prefab] = inv[prefab]
        for raw in raw_foods:
            row = _as_map(raw)
            prefab = row.get("prefab")
            if prefab in DRYABLE_MEATS and meat_counts[prefab] == 0:
                cnt = _pos_int(row.get("count"))
                if cnt > 0 and not (has_inv_map and prefab in raw_inv and inv.get(prefab, 0) <= 0):
                    meat_counts[prefab] += cnt

        rack_primary = racks[0]
        for prefab, count in meat_counts.items():
            if count <= 0:
                continue
            fresh = food_fresh_by_prefab.get(prefab)
            if fresh is None:
                fresh = item_fresh_by_prefab.get(prefab)
            dry_candidates.append({
                "prefab": prefab,
                "count": count,
                "freshness": fresh,
                "shelf_life_days": _shelf_life_days(prefab),
                "meatrack_id": rack_primary["building_id"],
                "meatrack_guid": rack_primary["guid"],
                "action": "dry_meat",
            })
        dry_candidates.sort(
            key=lambda x: (
                x["freshness"] if x["freshness"] is not None else 0.75,
                x["shelf_life_days"],
                x["prefab"],
            )
        )

    # Farm compost/growth fertilizer classification (NEVER trash!).
    fert_counts = Counter()
    for prefab in ALL_SPOILED_FERTILIZERS:
        if inv.get(prefab, 0) > 0:
            fert_counts[prefab] = inv[prefab]
    for raw in raw_foods:
        row = _as_map(raw)
        prefab = row.get("prefab")
        if prefab in ALL_SPOILED_FERTILIZERS and fert_counts[prefab] == 0:
            cnt = _pos_int(row.get("count"))
            if cnt > 0 and not (has_inv_map and prefab in raw_inv and inv.get(prefab, 0) <= 0):
                fert_counts[prefab] += cnt

    compost_fertilizer = []
    for prefab in sorted(fert_counts):
        nutrient = "growth" if prefab in GROWTH_FERTILIZERS else "compost"
        compost_fertilizer.append({
            "prefab": prefab,
            "count": fert_counts[prefab],
            "nutrient": nutrient,
            "keep_for_farm": True,
            "is_trash": False,
            "note": "farm_growth_fertilizer" if nutrient == "growth" else "farm_compost_fertilizer",
        })

    return {
        "eat_or_cook_now": eat_or_cook_now,
        "dry_candidates": dry_candidates,
        "compost_fertilizer": compost_fertilizer,
        "ordered_eat_priority": ordered_eat_priority,
        "unsafe_excluded": sorted(unsafe_excluded),
        "idle_meatracks": len(racks),
    }


def _stack_limit(prefab):
    if prefab in NON_STACKABLE_PREFABS:
        return 1
    if prefab in STACK_SIZE_40 or _is_any_seed(prefab):
        return 40
    if prefab in STACK_SIZE_20:
        return 20
    if prefab in STACK_SIZE_10:
        return 10
    return 20


def _infer_free_slots(obs):
    """Return free inventory slots (int >= 0) if reported or inferable, else None."""
    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))

    direct = _nonneg_int(buddy.get("free_slots"))
    if direct is not None:
        return direct
    obs_direct = _nonneg_int(obs_map.get("free_slots"))
    if obs_direct is not None:
        return obs_direct

    total_slots = (
        _pos_int(buddy.get("inventory_slots"))
        or _pos_int(buddy.get("slot_count"))
        or _pos_int(obs_map.get("inventory_slots"))
    )
    if total_slots <= 0:
        return None

    used_direct = _nonneg_int(buddy.get("used_slots"))
    if used_direct is not None:
        return max(0, total_slots - used_direct)

    items = buddy.get("items")
    if isinstance(items, list) and items:
        equipped_guids = {
            _as_map(e).get("guid")
            for e in _as_list(obs_map.get("equipment"))
            if _as_map(e).get("equipped") and _valid_guid(_as_map(e).get("guid"))
        }
        used = 0
        for row in items:
            item = _as_map(row)
            if not _valid_prefab(item.get("prefab")):
                continue
            guid = item.get("guid")
            if _valid_guid(guid) and guid in equipped_guids:
                continue
            used += 1
        return max(0, total_slots - used)

    inv = _counts(buddy.get("inventory"))
    equipped_counts = Counter()
    for e in _as_list(obs_map.get("equipment")):
        row = _as_map(e)
        if row.get("equipped") and _valid_prefab(row.get("prefab")):
            equipped_counts[row["prefab"]] += 1

    used = 0
    for prefab, count in inv.items():
        # Equipped non-stackables occupy equip slots rather than bag slots.
        bag_count = max(0, count - equipped_counts.get(prefab, 0)) if prefab in NON_STACKABLE_PREFABS else count
        if bag_count <= 0:
            continue
        limit = _stack_limit(prefab)
        used += math.ceil(bag_count / limit)
    return max(0, total_slots - used)


def _classify_pressure(free_slots):
    if free_slots is None:
        return "ok"
    if free_slots == 0:
        return "full"
    if free_slots <= 2:
        return "tight"
    return "ok"


def _is_verified_owned_chest(chest, obs):
    """Return (is_verified_owned: bool, is_seed_chest: bool, free_slots: int)."""
    row = _as_map(chest)
    if not row:
        return False, False, 0

    guid = row.get("guid")
    if not _valid_guid(guid):
        return False, False, 0

    if row.get("contents_known") is not True or row.get("items_complete") is not True:
        return False, False, 0

    free_slots = _pos_int(row.get("free_slots"))
    if free_slots <= 0:
        return False, False, 0

    # Reject busy / errored / player-private containers unconditionally.
    if (
        row.get("busy")
        or row.get("reason")
        or row.get("busy_openers")
        or row.get("opener_count")
        or row.get("private") is True
        or row.get("player_owned") is True
        or row.get("is_player_chest") is True
        or row.get("owned") is False
        or row.get("verified_owned") is False
    ):
        return False, False, 0

    owner = row.get("owner")
    if isinstance(owner, str) and owner.strip().lower() in ("player", "host", "private", "other"):
        return False, False, 0

    obs_map = _as_map(obs)
    farm = _as_map(obs_map.get("farm"))
    buddy = _as_map(obs_map.get("buddy"))
    buddy_id = obs_map.get("buddy_id") or buddy.get("buddy_id")
    buddy_guid = buddy.get("guid")

    seed_bin_guid = farm.get("seed_bin")
    supplies_bin_guid = farm.get("supplies_bin")
    role = str(row.get("role") or "").strip().lower()

    owned_by_farm_id = (_valid_guid(seed_bin_guid) and guid == seed_bin_guid) or (
        _valid_guid(supplies_bin_guid) and guid == supplies_bin_guid
    )
    owned_by_flag = (
        row.get("owned") is True
        or row.get("verified_owned") is True
        or row.get("buddy_owned") is True
        or row.get("is_buddy_owned") is True
    )
    owned_by_owner = (
        (isinstance(owner, str) and owner.strip().lower() in ("buddy", "team", "household", "camp"))
        or (buddy_id is not None and owner == buddy_id)
        or (_valid_guid(buddy_guid) and owner == buddy_guid)
    )
    owned_by_role = role in ("supplies", "supplies_bin", "seed_bin", "seeds", "buddy_chest", "camp_storage")

    if not (owned_by_farm_id or owned_by_flag or owned_by_owner or owned_by_role):
        return False, False, 0

    prefab = row.get("prefab")
    if prefab is not None and prefab not in GENERAL_CHEST_PREFABS:
        return False, False, 0

    raw_items = row.get("items")
    if raw_items == {}:
        items = []
    elif isinstance(raw_items, list):
        items = [_as_map(x) for x in raw_items]
    elif raw_items is None:
        items = []
    else:
        return False, False, 0

    is_explicit_supplies = (_valid_guid(supplies_bin_guid) and guid == supplies_bin_guid) or role in (
        "supplies",
        "supplies_bin",
    )
    all_seed_contents = bool(items) and all(_is_any_seed(it.get("prefab")) for it in items)
    is_seed_chest = (
        (_valid_guid(seed_bin_guid) and guid == seed_bin_guid)
        or role in ("seed_bin", "seeds")
        or row.get("is_seed_chest") is True
        or (all_seed_contents and not is_explicit_supplies)
    )

    return True, is_seed_chest, free_slots


def _resolve_household_available(obs, household):
    """Return Counter of household-available items for this buddy, or None if not provided."""
    hh = _as_map(household)
    members = _as_map(hh.get("members"))
    if not members:
        return None

    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))
    slot = obs_map.get("buddy_id") or buddy.get("buddy_id") or buddy.get("slot")

    member = None
    if isinstance(slot, str) and slot in members:
        member = _as_map(members.get(slot))
    elif slot is None and len(members) == 1:
        member = _as_map(next(iter(members.values())))

    if not member:
        return None
    if member.get("verified") is False:
        return Counter()
    if "available" not in member or not isinstance(member.get("available"), dict):
        return None
    return _counts(member["available"])


def _compute_protected_reserves(obs, inv, spoilage):
    """Compute minimum quantities of emergency reserves that must never be deposited."""
    protected = Counter()

    # 1. Core emergency materials: cutgrass:5, twigs:2, log:2
    for prefab, qty in KEEP.items():
        if inv.get(prefab, 0) > 0:
            protected[prefab] = max(protected[prefab], min(inv[prefab], qty))

    # 2. Always-protected unique/character items (e.g., abigail_flower)
    for prefab in ALWAYS_PROTECTED_ITEMS:
        if inv.get(prefab, 0) > 0:
            protected[prefab] = inv[prefab]

    # 3. Keep at least 1 working light (prefer usable lantern, else torch)
    if _has_usable_lantern(obs) and inv.get("lantern", 0) > 0:
        protected["lantern"] = max(protected["lantern"], 1)
    elif inv.get("torch", 0) > 0:
        protected["torch"] = max(protected["torch"], 1)
    elif inv.get("lantern", 0) > 0:
        protected["lantern"] = max(protected["lantern"], 1)

    # 4. Keep at least 1 copy of each owned standard/golden tool (only excess duplicates can be stashed)
    for tool in STANDARD_TOOLS + GOLDEN_TOOLS:
        if inv.get(tool, 0) > 0:
            protected[tool] = max(protected[tool], 1)

    # 5. Keep at least 1 safe meal (highest hunger_delta, tie-break freshest/longest shelf life)
    safe_foods = spoilage.get("ordered_eat_priority") or []
    best_meal = None
    best_key = None
    for item in safe_foods:
        prefab = item.get("prefab")
        if not prefab or inv.get(prefab, 0) <= 0:
            continue
        fresh_val = item["freshness"] if item.get("freshness") is not None else 0.75
        key = (item.get("hunger_delta", 0.0), fresh_val, item.get("shelf_life_days", 0.0), prefab)
        if best_key is None or key > best_key:
            best_key = key
            best_meal = prefab
    if best_meal:
        protected[best_meal] = max(protected[best_meal], 1)

    return protected


def evaluate_sanitation(obs, *, household=None, camp_fixtures=None, nearby_firepit=False):
    """Evaluate craft bloat, spoilage triage, inventory pressure, and safe cleanup actions."""
    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))
    inv = _counts(buddy.get("inventory"))

    # 1. Bloat items & blocked crafts
    bloat_items = []
    blocked_crafts = {}

    for prefab in sorted(GUARDED_ITEMS):
        decision = should_craft_item(obs_map, prefab, nearby_firepit=nearby_firepit)
        if not decision["allow"]:
            blocked_crafts[prefab] = decision

        count = decision["owned_count"]
        if prefab == "torch" and count >= 2:
            bloat_items.append({
                "prefab": "torch",
                "count": count,
                "excess": count - 1,
                "severity": "high" if count >= 3 else "warning",
                "reason": "excess_torches" if count >= 3 else "duplicate_torch",
            })
        elif prefab != "torch" and count >= 2:
            bloat_items.append({
                "prefab": prefab,
                "count": count,
                "excess": count - 1,
                "severity": "high" if count >= 3 else "warning",
                "reason": "duplicate_light" if prefab == "lantern" else "duplicate_tool",
            })

    bloat_items.sort(
        key=lambda x: (0 if x["severity"] == "high" else 1, -x["excess"], x["prefab"])
    )

    # 2. Spoilage triage
    spoilage = plan_spoilage_triage(obs_map, camp_fixtures=camp_fixtures)

    # 3. Inventory pressure
    free_slots = _infer_free_slots(obs_map)
    inventory_pressure = _classify_pressure(free_slots)

    # 4. Safe cleanup actions using ONLY verified owned storage containers
    protected = _compute_protected_reserves(obs_map, inv, spoilage)
    surplus = Counter({p: n - protected.get(p, 0) for p, n in inv.items() if n > protected.get(p, 0)})

    hh_available = _resolve_household_available(obs_map, household)
    if hh_available is not None:
        depositable = Counter({
            p: min(n, hh_available.get(p, 0))
            for p, n in surplus.items()
            if min(n, hh_available.get(p, 0)) > 0
        })
    else:
        depositable = surplus

    general_chests = []
    seed_chests = []
    for raw_c in _as_list(obs_map.get("containers")):
        ok, is_seed, chest_free = _is_verified_owned_chest(raw_c, obs_map)
        if not ok:
            continue
        entry = {
            "guid": raw_c["guid"],
            "prefab": raw_c.get("prefab") or "treasurechest",
            "free_slots": chest_free,
            "distance": raw_c.get("distance") if _valid_num(raw_c.get("distance")) else 999.0,
        }
        if is_seed:
            seed_chests.append(entry)
        else:
            general_chests.append(entry)

    general_chests.sort(key=lambda c: (c["distance"], -c["free_slots"], c["guid"]))
    seed_chests.sort(key=lambda c: (c["distance"], -c["free_slots"], c["guid"]))

    cleanup_actions = []
    safe_food_prefabs = {item["prefab"] for item in spoilage["ordered_eat_priority"]}
    bloat_prefabs = {item["prefab"] for item in bloat_items}

    def _allocate_chest(chests):
        for chest in chests:
            if chest["free_slots"] > 0:
                return chest
        return None

    # 4a. Excess bloat items (duplicate torches/tools) can be stashed into verified general chest.
    if general_chests:
        for item in bloat_items:
            prefab = item["prefab"]
            qty = depositable.get(prefab, 0)
            if qty <= 0:
                continue
            chest = _allocate_chest(general_chests)
            if chest is None:
                break
            # Non-stackable duplicates occupy 1 slot each.
            move_qty = min(qty, chest["free_slots"]) if prefab in NON_STACKABLE_PREFABS else qty
            if move_qty <= 0:
                continue
            chest["free_slots"] -= move_qty if prefab in NON_STACKABLE_PREFABS else 1
            cleanup_actions.append({
                "action": "deposit",
                "prefab": prefab,
                "count": move_qty,
                "container_guid": chest["guid"],
                "container_prefab": chest["prefab"],
                "reason": "bloat_duplicate_stash",
            })
            depositable[prefab] = max(0, depositable[prefab] - move_qty)

    # 4b. When inventory pressure is tight/full, deposit surplus bulk items into verified owned chests.
    if inventory_pressure in ("tight", "full"):
        if general_chests:
            # Bulk non-seed, non-food, non-fertilizer items first, then other non-food surplus.
            bulk_candidates = []
            other_candidates = []
            for prefab, qty in depositable.items():
                if qty <= 0 or _is_any_seed(prefab) or prefab in bloat_prefabs:
                    continue
                if prefab in safe_food_prefabs or prefab in ALL_SPOILED_FERTILIZERS:
                    continue
                if prefab in BULK_DEPOSIT_PREFABS:
                    bulk_candidates.append((prefab, qty))
                else:
                    other_candidates.append((prefab, qty))

            bulk_candidates.sort(key=lambda x: (-x[1], x[0]))
            other_candidates.sort(key=lambda x: (-x[1], x[0]))

            for prefab, qty in bulk_candidates + other_candidates:
                chest = _allocate_chest(general_chests)
                if chest is None:
                    break
                slots_needed = math.ceil(qty / _stack_limit(prefab))
                if slots_needed > chest["free_slots"]:
                    move_qty = chest["free_slots"] * _stack_limit(prefab)
                    used = chest["free_slots"]
                else:
                    move_qty = qty
                    used = slots_needed
                if move_qty <= 0:
                    continue
                chest["free_slots"] -= used
                cleanup_actions.append({
                    "action": "deposit",
                    "prefab": prefab,
                    "count": move_qty,
                    "container_guid": chest["guid"],
                    "container_prefab": chest["prefab"],
                    "reason": "inventory_pressure_surplus",
                })
                depositable[prefab] = max(0, depositable[prefab] - move_qty)

        # Surplus seeds go ONLY into verified owned seed chests.
        if seed_chests:
            seed_candidates = sorted(
                ((p, q) for p, q in depositable.items() if q > 0 and _is_any_seed(p)),
                key=lambda x: (-x[1], x[0]),
            )
            for prefab, qty in seed_candidates:
                chest = _allocate_chest(seed_chests)
                if chest is None:
                    break
                slots_needed = math.ceil(qty / _stack_limit(prefab))
                if slots_needed > chest["free_slots"]:
                    move_qty = chest["free_slots"] * _stack_limit(prefab)
                    used = chest["free_slots"]
                else:
                    move_qty = qty
                    used = slots_needed
                if move_qty <= 0:
                    continue
                chest["free_slots"] -= used
                cleanup_actions.append({
                    "action": "deposit",
                    "prefab": prefab,
                    "count": move_qty,
                    "container_guid": chest["guid"],
                    "container_prefab": chest["prefab"],
                    "reason": "seed_bank_deposit",
                })

    # 5. Summary lines (concise Chinese diagnostics)
    summary_lines = []
    if inventory_pressure == "full":
        summary_lines.append("背包已满（空位0），禁止继续囤积冗余工具/火把。")
    elif inventory_pressure == "tight":
        summary_lines.append(f"背包紧张（空位{free_slots}），建议优先清理冗余与盈余物资。")

    if bloat_items:
        parts = [f"{item['prefab']}×{item['count']}" for item in bloat_items[:4]]
        summary_lines.append(f"检测到冗余工具/照明：{'、'.join(parts)}，已拦截重复制作。")

    spoil_parts = []
    if spoilage["eat_or_cook_now"]:
        urgent_txt = "、".join(
            f"{x['prefab']}({int(round(x['freshness'] * 100))}%)"
            for x in spoilage["eat_or_cook_now"][:3]
        )
        spoil_parts.append(f"临期先吃/先煮：{urgent_txt}")
    if spoilage["dry_candidates"]:
        dry_txt = "、".join(f"{x['prefab']}×{x['count']}" for x in spoilage["dry_candidates"][:3])
        spoil_parts.append(f"空闲晾肉架可晾：{dry_txt}")
    if spoilage["compost_fertilizer"]:
        fert_txt = "、".join(f"{x['prefab']}×{x['count']}" for x in spoilage["compost_fertilizer"][:3])
        spoil_parts.append(f"腐败肥留作农田施肥（非垃圾）：{fert_txt}")
    if spoil_parts:
        summary_lines.append("；".join(spoil_parts) + "。")

    if cleanup_actions:
        dep_txt = "、".join(
            f"{a['prefab']}×{a['count']}→箱#{a['container_guid']}"
            for a in cleanup_actions[:4]
        )
        summary_lines.append(f"安全清包存入已核实自有箱：{dep_txt}（已保留应急底线）。")
    elif inventory_pressure in ("tight", "full"):
        summary_lines.append("未见可用且已核实的自有储物箱，暂不乱存未核实/玩家私箱。")

    if not summary_lines:
        summary_lines.append("背包与工具状态正常，暂无清包或防冗余告警。")

    return {
        "bloat_items": bloat_items,
        "blocked_crafts": blocked_crafts,
        "spoilage": spoilage,
        "free_slots": free_slots,
        "inventory_pressure": inventory_pressure,
        "cleanup_actions": cleanup_actions,
        "summary_lines": summary_lines,
    }


def format_sanitation_brief(result):
    """Format a concise 1-3 line Chinese summary from evaluate_sanitation() output."""
    res = _as_map(result)
    lines = [
        line.strip()
        for line in _as_list(res.get("summary_lines"))
        if isinstance(line, str) and line.strip()
    ]
    if lines:
        if len(lines) <= 3:
            return "\n".join(lines)
        return "\n".join([lines[0], lines[1], "；".join(lines[2:])])

    # Fallback synthesis if caller passes a partial result dict without summary_lines.
    built = []
    pressure = res.get("inventory_pressure")
    free_slots = res.get("free_slots")
    if pressure == "full":
        built.append("背包已满（空位0），优先清包并禁止重复造工具/火把。")
    elif pressure == "tight":
        slot_txt = f"空位{free_slots}" if _nonneg_int(free_slots) is not None else "空位不足"
        built.append(f"背包紧张（{slot_txt}），建议及时整理。")

    bloat = _as_list(res.get("bloat_items"))
    if bloat:
        names = "、".join(
            f"{_as_map(x).get('prefab')}×{_as_map(x).get('count')}"
            for x in bloat[:3]
            if _as_map(x).get("prefab")
        )
        if names:
            built.append(f"冗余告警：{names}，已拦截重复制作。")

    actions = _as_list(res.get("cleanup_actions"))
    if actions:
        act_txt = "、".join(
            f"{_as_map(a).get('prefab')}×{_as_map(a).get('count')}"
            for a in actions[:3]
            if _as_map(a).get("prefab")
        )
        if act_txt:
            built.append(f"建议安全存箱：{act_txt}。")

    if not built:
        return "背包与工具状态正常，暂无清包或防冗余告警。"
    return "\n".join(built[:3])
