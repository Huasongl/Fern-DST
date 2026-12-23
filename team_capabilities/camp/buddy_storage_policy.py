"""Pure multi-chest classification, icebox preservation, and carry-quota storage policy for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy module:
- Classifies item prefabs into strict storage domains (``carry_always``,
  ``seed_chest``, ``icebox``, ``armor_tools_chest``, ``supply_chest``, ``unknown``).
- Enforces strict container verification (``contents_known is True`` and
  ``items_complete is True`` and neither ``player_private`` nor ``owner_private``).
- Protects personal emergency reserves (``cutgrass: 5``, ``twigs: 2``, ``log: 2``),
  working light (``1``), role-specific core tools (``1`` each), safe meals (``2``),
  and always-carry companion/active items (``abigail_flower``, ``lucy``,
  ``bernie_inactive``, active ``heatrock``).
- Plans verified withdrawals for ``needed_items`` and domain-pure deposits with
  partial-stack consolidation and ``household`` available-stock caps.
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Public domain & quota constants
# ---------------------------------------------------------------------------

CARRY_ALWAYS_PREFABS: frozenset[str] = frozenset({
    "abigail_flower",
    "lucy",
    "bernie_inactive",
})

SEASONAL_CARRY_PREFABS: frozenset[str] = frozenset({
    "heatrock",
})

ICEBOX_PREFABS: frozenset[str] = frozenset({
    # Core perishable foods, crops, meats, eggs, cooling & crockpot dishes
    "berries",
    "berries_juicy",
    "carrot",
    "potato",
    "tomato",
    "corn",
    "pumpkin",
    "eggplant",
    "dragonfruit",
    "watermelon",
    "meat",
    "smallmeat",
    "monstermeat",
    "drumstick",
    "froglegs",
    "pondfish",
    "bird_egg",
    "ice",
    "butter",
    "goatmilk",
    "meatballs",
    "perogies",
    "dragonpie",
    "honeyham",
    "jerky",
    "taffy",
    "blue_cap",
    "green_cap",
    "cactus_meat",
    # Extended authentic DST perishable crops, meats, mushrooms & prepared dishes
    "asparagus",
    "durian",
    "garlic",
    "onion",
    "pepper",
    "pomegranate",
    "honey",
    "red_cap",
    "kelp",
    "fishmeat",
    "fishmeat_small",
    "batwing",
    "plantmeat",
    "barnacle",
    "fig",
    "eel",
    "pondeel",
    "tallbirdegg",
    "cactus_flower",
    "trailmix",
    "baconeggs",
    "bonestew",
    "ratatouille",
    "fistfullofjam",
    "kabobs",
    "frogglebunwich",
    "butterflymuffin",
    "flowersalad",
    "surfnturf",
    "waffles",
    "icecream",
    "watermelonicle",
    "smallmeat_dried",
    "meat_dried",
    "monstermeat_dried",
    "cookedmeat",
    "cookedsmallmeat",
    "cookedmonstermeat",
    "berries_cooked",
    "berries_juicy_cooked",
    "carrot_cooked",
    "potato_cooked",
    "tomato_cooked",
    "corn_cooked",
    "pumpkin_cooked",
    "eggplant_cooked",
    "dragonfruit_cooked",
    "watermelon_cooked",
    "drumstick_cooked",
    "froglegs_cooked",
    "bird_egg_cooked",
    "blue_cap_cooked",
    "green_cap_cooked",
    "cactus_meat_cooked",
    "eel_cooked",
    "tallbirdegg_cooked",
})

ARMOR_TOOLS_PREFABS: frozenset[str] = frozenset({
    # Core combat, seasonal wearables, hats, and tools
    "footballhat",
    "armorwood",
    "spear",
    "hambat",
    "winterhat",
    "beefalohat",
    "earmuffshat",
    "eyebrella",
    "umbrella",
    "strawhat",
    "rainhat",
    "tophat",
    "axe",
    "pickaxe",
    "shovel",
    "hammer",
    "farm_hoe",
    "wateringcan",
    # Extended authentic DST tools, lights, weapons & armor
    "goldenaxe",
    "goldenpickaxe",
    "goldenshovel",
    "golden_farm_hoe",
    "pitchfork",
    "razor",
    "bugnet",
    "fishingrod",
    "oceanfishingrod",
    "torch",
    "lantern",
    "minerhat",
    "armorgrass",
    "armormarble",
    "nightsword",
    "tentaclespike",
    "batbat",
    "boomerang",
    "trunkvest_summer",
    "trunkvest_winter",
    "beargervest",
    "sweatervest",
    "hawaiianshirt",
    "walrushat",
    "catcoonhat",
    "watermelonhat",
    "icehat",
    "featherhat",
    "flowerhat",
    "bushhat",
    "sewing_kit",
    "trap",
    "birdtrap",
    "cane",
})

SUPPLY_PREFABS: frozenset[str] = frozenset({
    # Core raw & refined camp resources, fertilizers, monster drops & light fuel
    "log",
    "twigs",
    "cutgrass",
    "rocks",
    "flint",
    "goldnugget",
    "nitre",
    "charcoal",
    "boards",
    "cutstone",
    "rope",
    "papyrus",
    "transistor",
    "silk",
    "spidergland",
    "pigskin",
    "beefalowool",
    "poop",
    "guano",
    "spoiled_food",
    "gears",
    "pinecone",
    "acorn",
    "houndstooth",
    "stinger",
    "livinglog",
    "reeds",
    "lightbulb",
    # Extended authentic DST non-perishable materials & supplies
    "cutreeds",
    "marble",
    "moonrocknugget",
    "nightmarefuel",
    "purplegem",
    "redgem",
    "bluegem",
    "orangegem",
    "yellowgem",
    "greengem",
    "thulecite",
    "thulecite_pieces",
    "ash",
    "petals",
    "petals_evil",
    "foliage",
    "manrabbit_tail",
    "tentaclespots",
    "feather_crow",
    "feather_robin",
    "feather_robin_winter",
    "feather_canary",
    "horn",
    "walrus_tusk",
    "beardhair",
    "slurtleslime",
    "slurtle_shellpieces",
    "mosquitosack",
    "boneshard",
    "rottenegg",
    "compost",
    "fertilizer",
    "twiggy_nut",
    "driftwood_log",
    "saltrock",
    "steelwool",
    "glommerfuel",
    "waxpaper",
    "beeswax",
    "healingsalve",
    "bandage",
    "lifeinjector",
    "reviver",
    "fireflies",
})

# Default carry quotas (integers for emergency reserves, companion item, light, and meals).
DEFAULT_CARRY_QUOTAS: dict[str, int] = {
    "cutgrass": 5,
    "twigs": 2,
    "log": 2,
    "abigail_flower": 1,
    "working_light": 1,
    "safe_meals": 2,
}

# Role-specific core tools (1 of each kept on the buddy).
ROLE_CORE_TOOLS: dict[str, tuple[str, ...]] = {
    "forager": ("axe", "pickaxe"),
    "camp_manager": ("hammer", "shovel", "farm_hoe", "wateringcan"),
}

_ROLE_ALIASES: dict[str, str] = {
    "forager": "forager",
    "gatherer": "forager",
    "scout": "forager",
    "buddy1": "forager",
    "camp_manager": "camp_manager",
    "manager": "camp_manager",
    "keeper": "camp_manager",
    "builder": "camp_manager",
    "buddy2": "camp_manager",
}

# Preferred tool variants satisfying each core tool slot (higher priority kept first).
_TOOL_SLOTS: dict[str, tuple[str, ...]] = {
    "axe": ("goldenaxe", "axe"),
    "pickaxe": ("goldenpickaxe", "pickaxe"),
    "shovel": ("goldenshovel", "shovel"),
    "farm_hoe": ("golden_farm_hoe", "farm_hoe"),
    "hammer": ("hammer",),
    "wateringcan": ("wateringcan",),
}

# Preferred working lights (higher priority kept first).
WORKING_LIGHT_RANK: tuple[str, ...] = (
    "lantern",
    "minerhat",
    "torch",
)

# Safe prepared/cooked meals counted toward the carry-quota safe meal reserve.
# Raw perishable ingredients (berries, carrot, meat, ice, etc.) are intentionally
# excluded so they route to the icebox for preservation and cooking.
SAFE_MEAL_RANK: tuple[str, ...] = (
    "perogies",
    "dragonpie",
    "honeyham",
    "baconeggs",
    "bonestew",
    "meatballs",
    "jerky",
    "meat_dried",
    "smallmeat_dried",
    "surfnturf",
    "waffles",
    "flowersalad",
    "trailmix",
    "frogglebunwich",
    "butterflymuffin",
    "kabobs",
    "ratatouille",
    "fistfullofjam",
    "taffy",
    "icecream",
    "watermelonicle",
    "cookedmeat",
    "cookedsmallmeat",
    "drumstick_cooked",
    "froglegs_cooked",
    "bird_egg_cooked",
    "tallbirdegg_cooked",
    "eel_cooked",
    "potato_cooked",
    "pumpkin_cooked",
    "eggplant_cooked",
    "dragonfruit_cooked",
    "corn_cooked",
    "tomato_cooked",
    "carrot_cooked",
    "watermelon_cooked",
    "cactus_meat_cooked",
    "berries_cooked",
    "berries_juicy_cooked",
)

_CHEST_PREFABS: frozenset[str] = frozenset({
    "treasurechest",
    "dragonflychest",
})

_DEFAULT_SLOT_COUNTS: dict[str, int] = {
    "icebox": 9,
    "treasurechest": 9,
    "dragonflychest": 12,
}

# Authentic DST max stack sizes for stack-consolidation planning.
_STACK_SIZE_10: frozenset[str] = frozenset({
    "boards",
    "cutstone",
    "transistor",
    "marble",
    "moonrocknugget",
})

_STACK_SIZE_20: frozenset[str] = frozenset({
    "log",
    "livinglog",
    "driftwood_log",
    "goldnugget",
    "rope",
    "papyrus",
    "pigskin",
    "gears",
    "meat",
    "monstermeat",
    "cookedmeat",
    "cookedmonstermeat",
    "meat_dried",
    "monstermeat_dried",
    "jerky",
    "nightmarefuel",
    "manrabbit_tail",
    "tentaclespots",
    "walrus_tusk",
    "horn",
    "steelwool",
    "waxpaper",
    "beeswax",
    "healingsalve",
    "bandage",
    "fertilizer",
    "compost",
})

_DOMAIN_TO_BUCKET: dict[str, str] = {
    "seed_chest": "seed_chests",
    "icebox": "iceboxes",
    "supply_chest": "supply_chests",
    "armor_tools_chest": "armor_tools_chests",
}

_DOMAIN_LABELS_ZH: dict[str, str] = {
    "seed_chest": "种子箱",
    "icebox": "冰箱",
    "supply_chest": "物资箱",
    "armor_tools_chest": "装备工具箱",
    "carry_always": "随身常备",
    "unknown": "未分类",
}

_ACTIVE_HEATROCK_SEASONS: frozenset[str] = frozenset({"winter", "summer"})
_OFF_HEATROCK_SEASONS: frozenset[str] = frozenset({"autumn", "spring"})
_PRE_WINTER_DAY: int = 15
_PRE_WINTER_REMAINING_DAYS: int = 6


# ---------------------------------------------------------------------------
# Pure sanitization helpers
# ---------------------------------------------------------------------------

def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _valid_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _positive_int(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def _non_negative_int(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _valid_guid(value: Any) -> bool:
    if type(value) is int:
        return 0 < value < 2**53
    if isinstance(value, str):
        return bool(value.strip())
    return False


def _normalize_prefab(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _normalize_role(role: Any) -> str:
    if isinstance(role, str):
        key = role.strip().lower()
        if key in _ROLE_ALIASES:
            return _ROLE_ALIASES[key]
    return "camp_manager"


def _effective_season(obs: dict[str, Any]) -> str | None:
    world = _as_dict(obs.get("world"))
    raw = world.get("season")
    if not isinstance(raw, str) or not raw.strip():
        return None
    season = raw.strip().lower()
    if season == "autumn":
        left = world.get("remaining_days_in_season")
        day = world.get("day")
        if (_valid_number(left) and left >= 0 and left <= _PRE_WINTER_REMAINING_DAYS) or (
            _valid_number(day) and day >= _PRE_WINTER_DAY
        ):
            # Pre-winter autumn keeps thermal stone active on buddy.
            return "winter"
    return season


def _is_seed_prefab(name: str) -> bool:
    return name == "seeds" or (name.endswith("_seeds") and len(name) > len("_seeds"))


def _max_stack_size(prefab: str, explicit_max: Any = None) -> int:
    override = _positive_int(explicit_max)
    if override > 0:
        return override
    domain = classify_item_domain(prefab)
    if domain in ("carry_always", "armor_tools_chest"):
        return 1
    if prefab in _STACK_SIZE_10:
        return 10
    if prefab in _STACK_SIZE_20:
        return 20
    return 40


def _normalize_inventory(inventory: Any) -> dict[str, int]:
    """Build a fresh ``{prefab: positive_int}`` dict without mutating input."""
    counts: dict[str, int] = {}
    if isinstance(inventory, dict):
        if ("items" in inventory or "equipped" in inventory) and (
            isinstance(inventory.get("items"), list)
            or isinstance(inventory.get("equipped"), list)
        ):
            for group in ("items", "equipped"):
                for entry in _as_list(inventory.get(group)):
                    item = _as_dict(entry)
                    prefab = _normalize_prefab(item.get("prefab"))
                    qty = _positive_int(item.get("count", 1))
                    if prefab and qty > 0:
                        counts[prefab] = counts.get(prefab, 0) + qty
            return counts
        for raw_prefab, raw_qty in inventory.items():
            prefab = _normalize_prefab(raw_prefab)
            qty = _positive_int(raw_qty)
            if prefab and qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
        return counts
    if isinstance(inventory, list):
        for entry in inventory:
            item = _as_dict(entry)
            prefab = _normalize_prefab(item.get("prefab"))
            qty = _positive_int(item.get("count", 1))
            if prefab and qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
    return counts


def _normalize_needed_items(needed_items: Any) -> dict[str, int]:
    if not isinstance(needed_items, dict):
        return {}
    result: dict[str, int] = {}
    for raw_prefab, raw_qty in needed_items.items():
        prefab = _normalize_prefab(raw_prefab)
        qty = _positive_int(raw_qty)
        if prefab and qty > 0:
            result[prefab] = qty
    return result


def _extract_household_available(household: Any, slot: Any) -> dict[str, int] | None:
    """Extract sanitized available-item cap from ``household``.

    Supports both ``household["members"][slot]["available"]`` (when ``slot`` matches)
    and top-level ``household["available"]``. Returns ``None`` when no valid cap
    mapping is provided, or ``{}`` when an empty dict cap is explicitly given.
    """
    if not isinstance(household, dict):
        return None
    raw_avail: Any = None
    if isinstance(slot, str) and slot.strip():
        members = _as_dict(household.get("members"))
        member = _as_dict(members.get(slot.strip()))
        if isinstance(member.get("available"), dict):
            raw_avail = member.get("available")
    if raw_avail is None and isinstance(household.get("available"), dict):
        raw_avail = household.get("available")
    if not isinstance(raw_avail, dict):
        return None
    avail: dict[str, int] = {}
    for raw_prefab, raw_qty in raw_avail.items():
        prefab = _normalize_prefab(raw_prefab)
        qty = _positive_int(raw_qty)
        if prefab and qty > 0:
            avail[prefab] = qty
    return avail


# ---------------------------------------------------------------------------
# 1. Storage Domain Classifier
# ---------------------------------------------------------------------------

def classify_item_domain(prefab: Any, *, season: str | None = None) -> str:
    """Classify a DST item prefab into a strict storage domain.

    Returns one of:
    - ``"carry_always"``: companion/signature items and active-season ``heatrock``
    - ``"seed_chest"``: ``seeds`` and all ``*_seeds`` (strictly seeds only)
    - ``"icebox"``: perishable foods & cooling/edible ingredients (never rocks/logs/etc.)
    - ``"armor_tools_chest"``: spare combat gear, wearables, tools, and lights
    - ``"supply_chest"``: raw & refined building supplies, fuels, fertilizers, drops
    - ``"unknown"``: unrecognized or invalid prefab
    """
    name = _normalize_prefab(prefab)
    if not name:
        return "unknown"

    if name in CARRY_ALWAYS_PREFABS:
        return "carry_always"

    if name in SEASONAL_CARRY_PREFABS:
        norm_season = season.strip().lower() if isinstance(season, str) and season.strip() else None
        if norm_season is None or norm_season in _ACTIVE_HEATROCK_SEASONS:
            return "carry_always"
        if norm_season in _OFF_HEATROCK_SEASONS:
            return "armor_tools_chest"
        return "carry_always"

    if _is_seed_prefab(name):
        return "seed_chest"

    # Check armor/tools before icebox so perishable weapons like hambat route to armor_tools_chest.
    if name in ARMOR_TOOLS_PREFABS:
        return "armor_tools_chest"

    if name in ICEBOX_PREFABS:
        return "icebox"

    if name in SUPPLY_PREFABS or name.startswith(("turf_", "dug_")):
        return "supply_chest"

    return "unknown"


# ---------------------------------------------------------------------------
# 2. Carry Quota Computation
# ---------------------------------------------------------------------------

def compute_carry_quotas(
    inventory: Any,
    *,
    role: str = "camp_manager",
    season: str | None = None,
) -> dict[str, int]:
    """Compute per-prefab minimum carried counts to protect before depositing surplus."""
    inv = _normalize_inventory(inventory)
    norm_role = _normalize_role(role)
    quotas: dict[str, int] = {}

    # Emergency reserves (cutgrass: 5, twigs: 2, log: 2)
    for key in ("cutgrass", "twigs", "log"):
        if key in inv:
            quotas[key] = max(quotas.get(key, 0), DEFAULT_CARRY_QUOTAS[key])

    # Always-carry items are kept in full.
    for prefab, qty in inv.items():
        if classify_item_domain(prefab, season=season) == "carry_always":
            quotas[prefab] = max(quotas.get(prefab, 0), qty)

    # 1 working light (preferring lantern > minerhat > torch).
    light_needed = DEFAULT_CARRY_QUOTAS["working_light"]
    for light in WORKING_LIGHT_RANK:
        if light_needed <= 0:
            break
        have = inv.get(light, 0)
        if have > 0:
            keep = min(have, light_needed)
            quotas[light] = max(quotas.get(light, 0), keep)
            light_needed -= keep

    # 1 of each role core tool (golden variant satisfies the base slot first).
    for tool_slot in ROLE_CORE_TOOLS.get(norm_role, ()):
        variants = _TOOL_SLOTS.get(tool_slot, (tool_slot,))
        for variant in variants:
            if inv.get(variant, 0) > 0:
                quotas[variant] = max(quotas.get(variant, 0), 1)
                break

    # 2 safe meals across prepared/cooked safe foods.
    meals_needed = DEFAULT_CARRY_QUOTAS["safe_meals"]
    for meal in SAFE_MEAL_RANK:
        if meals_needed <= 0:
            break
        have = inv.get(meal, 0)
        if have > 0:
            keep = min(have, meals_needed)
            quotas[meal] = max(quotas.get(meal, 0), keep)
            meals_needed -= keep

    return quotas


# ---------------------------------------------------------------------------
# 3. Verified Container Classification
# ---------------------------------------------------------------------------

def _explicit_container_domain(container: dict[str, Any]) -> str | None:
    for key in ("domain", "role", "purpose", "category"):
        raw = container.get(key)
        if not isinstance(raw, str):
            continue
        tag = raw.strip().lower()
        if tag in ("seed_chest", "seed_bin", "seeds"):
            return "seed_chest"
        if tag in ("icebox", "fridge", "food"):
            return "icebox"
        if tag in ("armor_tools_chest", "armor_tools", "equipment", "tools", "gear"):
            return "armor_tools_chest"
        if tag in ("supply_chest", "supplies_bin", "supplies", "supply", "materials"):
            return "supply_chest"
    return None


def _parse_container_items(raw_items: Any) -> tuple[bool, list[dict[str, Any]]]:
    """Validate and copy container item stacks. Returns ``(ok, normalized_items)``."""
    if raw_items is None or raw_items == {}:
        return True, []
    if not isinstance(raw_items, list):
        return False, []
    normalized: list[dict[str, Any]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            return False, []
        prefab = _normalize_prefab(entry.get("prefab"))
        qty = _positive_int(entry.get("count", 0))
        if not prefab or qty <= 0:
            return False, []
        stack: dict[str, Any] = {
            "prefab": prefab,
            "count": qty,
            "max_stack": _max_stack_size(prefab, entry.get("max_stack")),
        }
        slot_idx = _positive_int(entry.get("slot"))
        if slot_idx > 0:
            stack["slot"] = slot_idx
        normalized.append(stack)
    return True, normalized


def classify_containers(
    containers: Any,
    *,
    seed_bin_guid: Any = None,
) -> dict[str, list[dict[str, Any]]]:
    """Strictly filter and classify verified accessible containers.

    Only containers with ``contents_known is True``, ``items_complete is True``,
    and neither ``player_private is True`` nor ``owner_private is True`` are
    admitted. All rejected entries are recorded in ``ignored_unverified``.
    """
    result: dict[str, list[dict[str, Any]]] = {
        "seed_chests": [],
        "iceboxes": [],
        "supply_chests": [],
        "armor_tools_chests": [],
        "ignored_unverified": [],
    }
    if not isinstance(containers, list):
        return result

    seen_guids: set[Any] = set()
    valid_seed_guid = seed_bin_guid if _valid_guid(seed_bin_guid) else None

    for raw in containers:
        if not isinstance(raw, dict):
            result["ignored_unverified"].append({
                "guid": None,
                "prefab": None,
                "reason": "malformed_entry",
            })
            continue

        guid = raw.get("guid")
        prefab = _normalize_prefab(raw.get("prefab"))

        def _reject(reason: str) -> None:
            result["ignored_unverified"].append({
                "guid": guid if _valid_guid(guid) else None,
                "prefab": prefab or None,
                "reason": reason,
            })

        if not _valid_guid(guid):
            _reject("invalid_guid")
            continue
        if guid in seen_guids:
            _reject("duplicate_guid")
            continue

        if raw.get("player_private") is True:
            _reject("player_private")
            continue
        if raw.get("owner_private") is True:
            _reject("owner_private")
            continue
        if raw.get("private") is True or raw.get("accessible") is False:
            _reject("not_accessible")
            continue

        if raw.get("contents_known") is not True or raw.get("items_complete") is not True:
            _reject("unverified_contents")
            continue

        if (
            raw.get("busy") is True
            or raw.get("busy_openers")
            or _positive_int(raw.get("opener_count")) > 0
            or (isinstance(raw.get("reason"), str) and raw["reason"].strip())
        ):
            _reject("container_busy")
            continue

        if prefab != "icebox" and prefab not in _CHEST_PREFABS:
            _reject("unsupported_container_prefab")
            continue

        items_ok, items = _parse_container_items(raw.get("items"))
        if not items_ok:
            _reject("malformed_items")
            continue

        default_slots = _DEFAULT_SLOT_COUNTS.get(prefab, 9)
        raw_slot_count = _positive_int(raw.get("slot_count"))
        slot_count = raw_slot_count if raw_slot_count > 0 else max(default_slots, len(items))
        raw_free = _non_negative_int(raw.get("free_slots"))
        if raw_free is not None:
            free_slots = raw_free
        else:
            free_slots = max(0, slot_count - len(items))

        stock: dict[str, int] = {}
        for item in items:
            p = item["prefab"]
            stock[p] = stock.get(p, 0) + item["count"]

        distance: float | None = None
        if _valid_number(raw.get("distance")) and raw["distance"] >= 0:
            distance = float(raw["distance"])

        # Determine container domain strictly.
        domain: str
        if prefab == "icebox":
            domain = "icebox"
        else:
            explicit = _explicit_container_domain(raw)
            all_seeds = all(_is_seed_prefab(item["prefab"]) for item in items)
            if valid_seed_guid is not None and guid == valid_seed_guid and all_seeds:
                domain = "seed_chest"
            elif explicit == "seed_chest" and all_seeds:
                domain = "seed_chest"
            elif items and all_seeds:
                domain = "seed_chest"
            elif explicit == "armor_tools_chest":
                domain = "armor_tools_chest"
            elif explicit == "supply_chest":
                domain = "supply_chest"
            elif items:
                armor_stacks = sum(
                    1
                    for item in items
                    if classify_item_domain(item["prefab"]) == "armor_tools_chest"
                )
                supply_stacks = sum(
                    1
                    for item in items
                    if classify_item_domain(item["prefab"]) == "supply_chest"
                )
                if armor_stacks > 0 and armor_stacks > supply_stacks:
                    domain = "armor_tools_chest"
                else:
                    domain = "supply_chest"
            else:
                domain = "supply_chest"

        seen_guids.add(guid)
        bucket = _DOMAIN_TO_BUCKET[domain]
        entry_copy: dict[str, Any] = {
            "guid": guid,
            "prefab": prefab,
            "domain": domain,
            "slot_count": slot_count,
            "free_slots": free_slots,
            "items": items,
            "stock": stock,
        }
        if distance is not None:
            entry_copy["distance"] = distance
        result[bucket].append(entry_copy)

    return result


# ---------------------------------------------------------------------------
# 4. Storage Operation Planner (Withdraw + Deposit)
# ---------------------------------------------------------------------------

def _container_partial_room(container: dict[str, Any], prefab: str) -> int:
    max_stack = _max_stack_size(prefab)
    if max_stack <= 1:
        return 0
    room = 0
    for stack in container["items"]:
        if stack["prefab"] == prefab:
            stack_cap = _max_stack_size(prefab, stack.get("max_stack"))
            if stack_cap > stack["count"]:
                room += stack_cap - stack["count"]
    return room


def _apply_simulated_deposit(container: dict[str, Any], prefab: str, count: int) -> bool:
    """Update working simulation copy of ``container``. Returns True if any partial stack was used."""
    remaining = count
    used_partial = False
    max_stack = _max_stack_size(prefab)

    if max_stack > 1:
        for stack in container["items"]:
            if remaining <= 0:
                break
            if stack["prefab"] != prefab:
                continue
            stack_cap = _max_stack_size(prefab, stack.get("max_stack"))
            room = max(0, stack_cap - stack["count"])
            if room > 0:
                add = min(remaining, room)
                stack["count"] += add
                remaining -= add
                used_partial = True

    while remaining > 0 and container["free_slots"] > 0:
        add = min(remaining, max_stack)
        container["items"].append({
            "prefab": prefab,
            "count": add,
            "max_stack": max_stack,
        })
        container["free_slots"] -= 1
        remaining -= add

    container["stock"][prefab] = container["stock"].get(prefab, 0) + (count - remaining)
    return used_partial


def _apply_simulated_withdraw(container: dict[str, Any], prefab: str, count: int) -> int:
    """Update working simulation copy of ``container`` after withdrawing up to ``count``."""
    remaining = count
    new_items: list[dict[str, Any]] = []
    # Drain smallest stacks first to free slots cleanly.
    matching_indices = [
        idx for idx, s in enumerate(container["items"]) if s["prefab"] == prefab
    ]
    matching_indices.sort(key=lambda idx: container["items"][idx]["count"])
    removed_per_idx: dict[int, int] = {}
    for idx in matching_indices:
        if remaining <= 0:
            break
        have = container["items"][idx]["count"]
        take = min(remaining, have)
        removed_per_idx[idx] = take
        remaining -= take

    freed_slots = 0
    for idx, stack in enumerate(container["items"]):
        taken = removed_per_idx.get(idx, 0)
        left = stack["count"] - taken
        if left > 0:
            stack["count"] = left
            new_items.append(stack)
        else:
            freed_slots += 1

    container["items"] = new_items
    container["free_slots"] += freed_slots
    taken_total = count - remaining
    new_stock = container["stock"].get(prefab, 0) - taken_total
    if new_stock > 0:
        container["stock"][prefab] = new_stock
    else:
        container["stock"].pop(prefab, None)
    return taken_total


def _sort_key_guid(guid: Any) -> tuple[int, Any]:
    return (0, guid) if type(guid) is int else (1, str(guid))


def _is_domain_compatible(item_domain: str, container_domain: str) -> bool:
    """Strict domain compatibility guard (defense-in-depth)."""
    if item_domain == "seed_chest":
        return container_domain == "seed_chest"
    if item_domain == "icebox":
        return container_domain == "icebox"
    if item_domain == "armor_tools_chest":
        return container_domain == "armor_tools_chest"
    if item_domain == "supply_chest":
        return container_domain == "supply_chest"
    return False


def _build_containers_summary(classified: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    total_verified = 0
    for bucket in ("seed_chests", "iceboxes", "supply_chests", "armor_tools_chests"):
        rows = classified[bucket]
        total_verified += len(rows)
        summary[bucket] = {
            "count": len(rows),
            "free_slots": sum(c["free_slots"] for c in rows),
            "guids": [c["guid"] for c in rows],
        }
    summary["total_verified"] = total_verified
    return summary


def _build_summary_lines(
    withdraw_actions: list[dict[str, Any]],
    deposit_actions: list[dict[str, Any]],
    containers_summary: dict[str, Any],
    unroutable_surplus: list[dict[str, Any]],
    ignored_unverified_count: int,
) -> list[str]:
    lines: list[str] = []

    container_parts: list[str] = []
    for bucket, label in (
        ("seed_chests", "种子箱"),
        ("iceboxes", "冰箱"),
        ("supply_chests", "物资箱"),
        ("armor_tools_chests", "装备箱"),
    ):
        info = _as_dict(containers_summary.get(bucket))
        cnt = _positive_int(info.get("count"))
        free = _non_negative_int(info.get("free_slots")) or 0
        if cnt > 0:
            container_parts.append(f"{label}{cnt}个(空{free}格)")
    if container_parts:
        line1 = "已核实容器：" + "、".join(container_parts)
    else:
        line1 = "已核实容器：无可用容器"
    if ignored_unverified_count > 0:
        line1 += f"；忽略未核实/私箱{ignored_unverified_count}个"
    lines.append(line1)

    op_parts: list[str] = []
    if withdraw_actions:
        w_text = "、".join(f"{a['prefab']}x{a['count']}" for a in withdraw_actions[:4])
        if len(withdraw_actions) > 4:
            w_text += f"等{len(withdraw_actions)}项"
        op_parts.append(f"取用：{w_text}")
    if deposit_actions:
        d_text = "、".join(f"{a['prefab']}x{a['count']}" for a in deposit_actions[:4])
        if len(deposit_actions) > 4:
            d_text += f"等{len(deposit_actions)}项"
        op_parts.append(f"归档：{d_text}")
    if op_parts:
        lines.append("；".join(op_parts))
    else:
        lines.append("存取动作：当前无需存取，保留随身配额")

    if unroutable_surplus:
        u_text = "、".join(f"{u['prefab']}x{u['count']}" for u in unroutable_surplus[:4])
        if len(unroutable_surplus) > 4:
            u_text += f"等{len(unroutable_surplus)}项"
        lines.append(f"暂无法归档：{u_text}（缺对应已核实容器或已满）")

    return lines[:3]


def plan_storage_operations(
    obs: Any,
    *,
    needed_items: dict[str, int] | None = None,
    seed_bin_guid: Any = None,
    role: str = "camp_manager",
    household: dict[str, Any] | None = None,
    slot: str | None = None,
) -> dict[str, Any]:
    """Plan verified withdraw and domain-pure deposit actions without mutating inputs."""
    obs_map = _as_dict(obs)
    buddy = _as_dict(obs_map.get("buddy"))
    raw_inv = buddy.get("inventory") if "inventory" in buddy else obs_map.get("inventory")
    inv = _normalize_inventory(raw_inv)
    needed = _normalize_needed_items(needed_items)
    norm_role = _normalize_role(role)
    season = _effective_season(obs_map)
    avail_cap = _extract_household_available(household, slot)

    resolved_seed_guid = seed_bin_guid
    if resolved_seed_guid is None:
        resolved_seed_guid = _as_dict(obs_map.get("farm")).get("seed_bin")

    classified = classify_containers(
        obs_map.get("containers"),
        seed_bin_guid=resolved_seed_guid,
    )
    containers_summary = _build_containers_summary(classified)
    ignored_unverified_count = len(classified["ignored_unverified"])

    # Work on fresh copies of verified containers during simulation.
    sim_by_bucket: dict[str, list[dict[str, Any]]] = {
        bucket: [
            {
                **c,
                "items": [dict(stack) for stack in c["items"]],
                "stock": dict(c["stock"]),
            }
            for c in classified[bucket]
        ]
        for bucket in ("seed_chests", "iceboxes", "supply_chests", "armor_tools_chests")
    }
    all_sim_containers: list[dict[str, Any]] = [
        c
        for bucket in ("seed_chests", "iceboxes", "supply_chests", "armor_tools_chests")
        for c in sim_by_bucket[bucket]
    ]

    # --- Phase 1: Withdraw plan for needed_items exceeding carried stock ---
    withdraw_actions: list[dict[str, Any]] = []
    for prefab, need_qty in sorted(needed.items()):
        carried = inv.get(prefab, 0)
        deficit = need_qty - carried
        if deficit <= 0:
            continue

        item_domain = classify_item_domain(prefab, season=season)
        candidates = [
            c for c in all_sim_containers if c["stock"].get(prefab, 0) > 0
        ]
        candidates.sort(
            key=lambda c: (
                0 if c["domain"] == item_domain else 1,
                c.get("distance", float("inf")),
                -c["stock"].get(prefab, 0),
                _sort_key_guid(c["guid"]),
            )
        )
        for container in candidates:
            if deficit <= 0:
                break
            have = container["stock"].get(prefab, 0)
            if have <= 0:
                continue
            take = min(deficit, have)
            actual = _apply_simulated_withdraw(container, prefab, take)
            if actual > 0:
                withdraw_actions.append({
                    "type": "withdraw",
                    "prefab": prefab,
                    "count": actual,
                    "container_guid": container["guid"],
                    "domain": container["domain"],
                })
                deficit -= actual

    # --- Phase 2: Deposit plan for carried surplus above carry quotas ---
    quotas = compute_carry_quotas(inv, role=norm_role, season=season)
    deposit_actions: list[dict[str, Any]] = []
    unroutable_surplus: list[dict[str, Any]] = []

    for prefab, carried in sorted(inv.items()):
        item_domain = classify_item_domain(prefab, season=season)
        if item_domain == "carry_always":
            continue

        keep_qty = max(quotas.get(prefab, 0), needed.get(prefab, 0))
        raw_surplus = max(0, carried - keep_qty)
        if raw_surplus <= 0:
            continue

        if avail_cap is not None:
            surplus = min(raw_surplus, avail_cap.get(prefab, 0))
        else:
            surplus = raw_surplus
        if surplus <= 0:
            continue

        bucket = _DOMAIN_TO_BUCKET.get(item_domain)
        if bucket is None:
            unroutable_surplus.append({
                "prefab": prefab,
                "count": surplus,
                "domain": item_domain,
                "reason": "unknown_domain",
            })
            continue

        matching_containers = [
            c
            for c in sim_by_bucket[bucket]
            if _is_domain_compatible(item_domain, c["domain"])
        ]
        if not matching_containers:
            unroutable_surplus.append({
                "prefab": prefab,
                "count": surplus,
                "domain": item_domain,
                "reason": "no_verified_container",
            })
            continue

        remaining = surplus
        max_stack = _max_stack_size(prefab)

        # Prefer containers with existing partial stacks (consolidation),
        # then containers with free slots (already holding prefab first).
        ordered = sorted(
            matching_containers,
            key=lambda c: (
                0 if _container_partial_room(c, prefab) > 0 else 1,
                0 if c["stock"].get(prefab, 0) > 0 and c["free_slots"] > 0 else 1,
                -c["free_slots"],
                c.get("distance", float("inf")),
                _sort_key_guid(c["guid"]),
            ),
        )

        for container in ordered:
            if remaining <= 0:
                break
            partial_room = _container_partial_room(container, prefab)
            slot_room = container["free_slots"] * max_stack
            can_fit = partial_room + slot_room
            if can_fit <= 0:
                continue

            put = min(remaining, can_fit)
            _apply_simulated_deposit(container, prefab, put)
            deposit_actions.append({
                "type": "deposit",
                "prefab": prefab,
                "count": put,
                "container_guid": container["guid"],
                "domain": container["domain"],
            })
            remaining -= put

        if remaining > 0:
            unroutable_surplus.append({
                "prefab": prefab,
                "count": remaining,
                "domain": item_domain,
                "reason": "containers_full",
            })

    summary_lines = _build_summary_lines(
        withdraw_actions,
        deposit_actions,
        containers_summary,
        unroutable_surplus,
        ignored_unverified_count,
    )

    return {
        "withdraw_actions": withdraw_actions,
        "deposit_actions": deposit_actions,
        "containers_summary": containers_summary,
        "unroutable_surplus": unroutable_surplus,
        "ignored_unverified_count": ignored_unverified_count,
        "summary_lines": summary_lines,
        "carry_quotas": quotas,
        "role": norm_role,
    }


# ---------------------------------------------------------------------------
# 5. Concise Chinese Storage Brief Formatter
# ---------------------------------------------------------------------------

def format_storage_brief(plan: Any) -> str:
    """Return a concise 1-3 line Chinese summary for a storage plan."""
    if not isinstance(plan, dict):
        return "仓储策略：暂无有效仓储规划"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        clean_lines = [
            line.strip()
            for line in raw_lines
            if isinstance(line, str) and line.strip()
        ]
        if clean_lines:
            return "\n".join(clean_lines[:3])

    withdraw_actions = _as_list(plan.get("withdraw_actions"))
    deposit_actions = _as_list(plan.get("deposit_actions"))
    containers_summary = _as_dict(plan.get("containers_summary"))
    unroutable_surplus = _as_list(plan.get("unroutable_surplus"))
    ignored_count = _non_negative_int(plan.get("ignored_unverified_count")) or 0

    valid_w = [
        a for a in withdraw_actions
        if isinstance(a, dict) and isinstance(a.get("prefab"), str) and _positive_int(a.get("count")) > 0
    ]
    valid_d = [
        a for a in deposit_actions
        if isinstance(a, dict) and isinstance(a.get("prefab"), str) and _positive_int(a.get("count")) > 0
    ]
    valid_u = [
        u for u in unroutable_surplus
        if isinstance(u, dict) and isinstance(u.get("prefab"), str) and _positive_int(u.get("count")) > 0
    ]
    lines = _build_summary_lines(
        valid_w,
        valid_d,
        containers_summary,
        valid_u,
        ignored_count,
    )
    return "\n".join(lines[:3])
