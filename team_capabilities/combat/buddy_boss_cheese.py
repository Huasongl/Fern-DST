"""Pure, deterministic, zero-I/O Boss cheese & gunpowder wave planner for DST-Buddy.

Zero file I/O, zero network/model calls, zero side effects, zero mutation of inputs.

Encodes authentic Don't Starve Together scarce Boss farming mechanics:
1. Gunpowder Wave & Explosive Resistance Cooldown Math (``calculate_gunpowder_plan``):
   - ``GUNPOWDER_DAMAGE = 200``, ``GUNPOWDER_MAX_STACK = 40`` (8,000 dmg/stack),
     ``EXPLOSIVE_RESIST_COOLDOWN_S = 12.0`` (safe wait for DST explosive resistance
     decay between multi-wave blasts).
   - Strict floor division against ``max(0, hp - reserve_hp_for_melee)`` so
     gunpowder NEVER accidentally deals the killing blow when
     ``reserve_hp_for_melee > 0``, preventing flammable core drops (eyeball,
     thick fur, down feathers, honeycomb/royal jelly, meat) from burning to ash.
   - Exact raw crafting BOM: ``1 gunpowder = 1 nitre + 1 charcoal + 1 rottenegg``.
2. Strategy Selection & Verified Inventory Readiness Audit
   (``evaluate_boss_cheese_readiness``):
   - Dragonfly (27,500 HP): prefers ``wicker_tentacle_trap`` when Wickerbottom
     has ``book_tentacles`` or ``tentaclespots`` + sanity food; otherwise falls
     back to ``sleep_gunpowder_waves`` (137 gunpowder in ``[40, 40, 40, 17]`` +
     100 melee HP, 12s between waves, stone wall arena for Lavae).
   - Deerclops (4,000 HP) & Bearger (6,000 HP): prefers free ``treeguard_lure``
     when a forest landmark is known; otherwise ``sleep_gunpowder_waves``
     (19 / 29 gunpowder + 200 melee HP to protect flammable drops).
   - Moose/Goose (6,000 HP): prefers ``frog_rain_lure`` when frog rain or a
     pond/frog landmark is available; otherwise ``sleep_gunpowder_waves``.
   - Antlion (6,000 HP): ``chilled_heatrock_gunpowder`` (feed chilled thermal
     stone to freeze Antlion, then 29 gunpowder + 200 melee HP).
   - Bee Queen (22,500 HP): prefers ``bunnymen_and_abigail`` when Wendy is
     present (with strict anti-meat hostility guard for Bunnymen), or
     ``wicker_tentacle_trap``.
   - Explicitly declares ``executor_capabilities_needed`` (e.g.
     ``ignite_ground_item``, ``use_book``, ``play_panflute``,
     ``kite_to_landmark``) so planners never pretend unimplemented Lua
     primitives exist.
3. Concise Chinese Telemetry Brief (``format_boss_cheese_brief``).
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Boss & Gunpowder Constants
# ---------------------------------------------------------------------------

GUNPOWDER_DAMAGE: int = 200
GUNPOWDER_MAX_STACK: int = 40  # 8,000 dmg per full stack
EXPLOSIVE_RESIST_COOLDOWN_S: float = 12.0
DEFAULT_RESERVE_HP_FOR_MELEE: int = 100

TENTACLE_TRAP_MIN_CAMP_DISTANCE: float = 40.0
PANFLUTE_USES_PER_ITEM: int = 10
BOOK_TENTACLES_USES_PER_ITEM: int = 5
BOOK_SLEEP_USES_PER_ITEM: int = 5
PAPYRUS_PER_TENTACLE_BOOK: int = 2
TENTACLESPOTS_PER_TENTACLE_BOOK: int = 1
DRAGONFLY_WALL_ITEMS_REQUIRED: int = 20
BEEQUEEN_BUNNYMEN_HUTCHES_REQUIRED: int = 16

GUNPOWDER_RAW_RECIPE: dict[str, int] = {
    "nitre": 1,
    "charcoal": 1,
    "rottenegg": 1,
}

BOSS_SPECS: dict[str, dict[str, Any]] = {
    "dragonfly": {
        "prefab": "dragonfly",
        "label": "龙蝇",
        "hp": 27500,
        "reward": ("dragon_scales", "dragonflyfurnace_blueprint"),
        "fireproof_rewards": True,
        "best_strategies": ("wicker_tentacle_trap", "sleep_gunpowder_waves"),
        "needs_sleep_between_waves": True,
        "needs_wall_arena": True,
        "sleep_immune": False,
        "tentacle_books_needed": 5,
    },
    "deerclops": {
        "prefab": "deerclops",
        "label": "独眼巨鹿",
        "hp": 4000,
        "reward": ("deerclops_eyeball",),
        "fireproof_rewards": False,
        "best_strategies": ("treeguard_lure", "sleep_gunpowder_waves"),
        "needs_sleep_between_waves": False,
        "needs_wall_arena": False,
        "sleep_immune": False,
        "tentacle_books_needed": 2,
    },
    "bearger": {
        "prefab": "bearger",
        "label": "熊獾",
        "hp": 6000,
        "reward": ("bearger_fur",),
        "fireproof_rewards": False,
        "best_strategies": ("treeguard_lure", "sleep_gunpowder_waves"),
        "needs_sleep_between_waves": False,
        "needs_wall_arena": False,
        "sleep_immune": False,
        "tentacle_books_needed": 2,
    },
    "moose": {
        "prefab": "moose",
        "label": "鹿角鹅",
        "hp": 6000,
        "reward": ("goose_feather",),
        "fireproof_rewards": False,
        "best_strategies": ("frog_rain_lure", "sleep_gunpowder_waves"),
        "needs_sleep_between_waves": False,
        "needs_wall_arena": False,
        "sleep_immune": False,
        "tentacle_books_needed": 2,
    },
    "antlion": {
        "prefab": "antlion",
        "label": "蚁狮",
        "hp": 6000,
        "reward": ("townportal_blueprint", "turf_desertstones"),
        "fireproof_rewards": True,
        "best_strategies": ("chilled_heatrock_gunpowder",),
        "needs_sleep_between_waves": False,
        "needs_wall_arena": False,
        "sleep_immune": True,
        "tentacle_books_needed": 2,
    },
    "beequeen": {
        "prefab": "beequeen",
        "label": "蜂王",
        "hp": 22500,
        "reward": ("bundlewrap_blueprint", "hivehat"),
        "fireproof_rewards": False,
        "best_strategies": ("bunnymen_and_abigail", "wicker_tentacle_trap"),
        "needs_sleep_between_waves": True,
        "needs_wall_arena": False,
        "sleep_immune": False,
        "tentacle_books_needed": 5,
    },
}

_BOSS_ALIASES: dict[str, str] = {
    "dragon_fly": "dragonfly",
    "dfly": "dragonfly",
    "moosegoose": "moose",
    "moose_goose": "moose",
    "goose": "moose",
    "bee_queen": "beequeen",
    "bq": "beequeen",
}

STRATEGY_LABELS: dict[str, str] = {
    "wicker_tentacle_trap": "老奶奶触手书阵",
    "sleep_gunpowder_waves": "催眠分波火药炸杀",
    "treeguard_lure": "森林引树精白嫖",
    "frog_rain_lure": "青蛙雨/池塘引怪白嫖",
    "chilled_heatrock_gunpowder": "冰暖石冻住+火药炸杀",
    "bunnymen_and_abigail": "兔人房+阿比盖尔围杀",
}

KNOWN_STRATEGIES: frozenset[str] = frozenset(STRATEGY_LABELS.keys())

IGNITER_PREFABS: tuple[str, ...] = (
    "torch",
    "lighter",
    "firestaff",
)

MELEE_FINISHER_PREFABS: tuple[str, ...] = (
    "hambat",
    "darksword",
    "nightsword",
    "tentaclespike",
    "batbat",
    "glasscutter",
    "ruins_bat",
    "spear_wathgrithr",
    "spear",
    "morningstar",
    "trident",
    "whip",
    "blowdart_pipe",
    "boomerang",
)

ARMOR_PREFABS: tuple[str, ...] = (
    "footballhat",
    "armorwood",
    "armormarble",
    "beehat",
    "wathgrithrhat",
    "ruinshat",
    "armorruins",
    "armordragonfly",
    "armor_sanity",
    "armorgrass",
    "woodcarvedhat",
)

LIGHT_PREFABS: tuple[str, ...] = (
    "lantern",
    "minerhat",
    "torch",
    "molehat",
    "yellowamulet",
    "lighter",
    "pumpkin_lantern",
)

HEATROCK_PREFABS: tuple[str, ...] = (
    "heatrock",
    "thermalstone",
)

SANITY_FOOD_PREFABS: frozenset[str] = frozenset(
    {
        "cooked_cactus_meat",
        "cactus_meat_cooked",
        "cooked_cactus_flower",
        "cactus_flower",
        "green_cap_cooked",
        "cooked_green_cap",
        "blue_cap_cooked",
        "cooked_blue_cap",
        "taffy",
        "icecream",
        "surfnturf",
        "bananapop",
        "frozenbananadaiquiri",
        "watermelonicle",
        "jellybean",
        "meat_dried",
        "smallmeat_dried",
        "jerky",
        "butterflymuffin",
        "pumpkincookie",
        "cookedmandrake",
        "mandrakesoup",
        "figkabab",
        "seafoodgumbo",
        "lobsterdinner",
        "shroomcake",
        "leafymeatsouffle",
        "vegstinger",
        "sweettea",
        "soothingtea",
    }
)

# Carrying any of these makes Bunnymen immediately hostile in DST!
BUNNYMAN_HOSTILE_MEAT_PREFABS: frozenset[str] = frozenset(
    {
        "meat",
        "cookedmeat",
        "meat_dried",
        "smallmeat",
        "cookedsmallmeat",
        "smallmeat_dried",
        "monstermeat",
        "cookedmonstermeat",
        "monstermeat_dried",
        "drumstick",
        "drumstick_cooked",
        "froglegs",
        "froglegs_cooked",
        "batwing",
        "batwing_cooked",
        "plantmeat",
        "plantmeat_cooked",
        "fish",
        "fish_cooked",
        "eel",
        "eel_cooked",
        "pondfish",
        "pondeel",
        "fishmeat",
        "fishmeat_cooked",
        "fishmeat_small",
        "fishmeat_small_cooked",
        "meatballs",
        "bonestew",
        "baconeggs",
        "turkeydinner",
        "honeyham",
        "honeynuggets",
        "kabobs",
        "perogies",
        "pierogi",
        "frogglebunwich",
        "fishtacos",
        "fishsticks",
        "surfnturf",
        "hotchili",
        "monsterlasagna",
        "guacamole",
        "hambat",
        "jerky",
        "trunk_summer",
        "trunk_winter",
        "trunk_cooked",
        "deerclops_eyeball",
        "barnacle",
        "barnacle_cooked",
    }
)

FOREST_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {"forest", "evergreen", "dense_forest", "pine", "trees", "wood"}
)

FROG_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {"pond", "frog", "frog_pond", "frograin", "frog_rain", "moose", "moose_nest"}
)

BUNNYMEN_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {"rabbithouse", "bunnyman", "bunnymen", "bunny_village", "beequeen", "beequeenhive"}
)

WALL_ARENA_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {"dragonfly", "dragonfly_arena", "wall_arena", "lava_pond"}
)

_UNVERIFIED_STATUSES: frozenset[str] = frozenset(
    {"unverified", "guessed", "stale", "missing", "invalid"}
)


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers (Zero Mutation)
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _norm_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned if cleaned else None
    return None


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _distance_2d(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _extract_xy(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        if _valid_num(raw[0]) and _valid_num(raw[1]):
            return (float(raw[0]), float(raw[1]))
        return None
    if isinstance(raw, dict):
        if _valid_num(raw.get("x")) and _valid_num(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        if _valid_num(raw.get("x")) and _valid_num(raw.get("y")):
            return (float(raw["x"]), float(raw["y"]))
        for nested in ("pos", "position", "center", "anchor"):
            if nested in raw:
                xy = _extract_xy(raw[nested])
                if xy is not None:
                    return xy
    return None


def _resolve_boss_prefab(raw_boss: Any) -> str | None:
    norm = _norm_str(raw_boss)
    if not norm:
        return None
    if norm in BOSS_SPECS:
        return norm
    return _BOSS_ALIASES.get(norm)


def _entry_usable(row: dict[str, Any]) -> bool:
    if row.get("usable") is False:
        return False
    status = _norm_str(row.get("status"))
    if status in _UNVERIFIED_STATUSES:
        return False
    if row.get("verified") is False:
        return False
    for key in ("durability", "percentused", "finiteuses", "fueled", "armor"):
        val = row.get(key)
        if _valid_num(val) and float(val) <= 0.0:
            return False
    return True


def _parse_buddy_obs(obs: Any, *, default_slot: str) -> dict[str, Any] | None:
    if not isinstance(obs, dict) or not obs:
        return None

    inv_status = _norm_str(obs.get("inventory_status"))
    buddy = _as_dict(obs.get("buddy"))
    buddy_inv_status = _norm_str(buddy.get("inventory_status"))
    inventory_unverified = (
        obs.get("inventory_verified") is False
        or buddy.get("inventory_verified") is False
        or inv_status in _UNVERIFIED_STATUSES
        or buddy_inv_status in _UNVERIFIED_STATUSES
    )

    slot = (
        _norm_str(buddy.get("slot"))
        or _norm_str(obs.get("slot"))
        or default_slot
    )
    character = (
        _norm_str(buddy.get("character"))
        or _norm_str(buddy.get("prefab"))
        or _norm_str(obs.get("character"))
        or _norm_str(obs.get("prefab"))
        or slot
    )
    position = (
        _extract_xy(buddy.get("position"))
        or _extract_xy(buddy.get("pos"))
        or _extract_xy(obs.get("position"))
        or _extract_xy(obs.get("pos"))
    )

    inventory: dict[str, int] = {}
    equipped: set[str] = set()
    item_uses: dict[str, int] = {}
    heatrock_chilled: bool | None = None

    def _record_item_meta(prefab: str, row: dict[str, Any], count: int) -> None:
        nonlocal heatrock_chilled
        uses = row.get("uses", row.get("finiteuses"))
        if _valid_num(uses) and float(uses) > 0:
            # Handle either absolute uses (e.g. 8) or ratio (e.g. 0.5)
            u_val = float(uses)
            if prefab == "panflute" and u_val <= 1.0:
                item_uses[prefab] = item_uses.get(prefab, 0) + max(1, int(round(u_val * PANFLUTE_USES_PER_ITEM)))
            elif prefab == "book_tentacles" and u_val <= 1.0:
                item_uses[prefab] = item_uses.get(prefab, 0) + max(1, int(round(u_val * BOOK_TENTACLES_USES_PER_ITEM)))
            elif prefab == "book_sleep" and u_val <= 1.0:
                item_uses[prefab] = item_uses.get(prefab, 0) + max(1, int(round(u_val * BOOK_SLEEP_USES_PER_ITEM)))
            else:
                item_uses[prefab] = item_uses.get(prefab, 0) + int(u_val)
        if prefab in HEATROCK_PREFABS:
            if row.get("chilled") is True or row.get("frozen") is True:
                heatrock_chilled = True
            temp = row.get("temperature")
            if _valid_num(temp):
                if float(temp) <= 10.0:
                    heatrock_chilled = True
                elif heatrock_chilled is None:
                    heatrock_chilled = False
            state = _norm_str(row.get("state") or row.get("thermal_state"))
            if state in ("cold", "freezing", "chilled", "frozen", "ice"):
                heatrock_chilled = True
            elif state in ("warm", "hot", "neutral", "ambient") and heatrock_chilled is None:
                heatrock_chilled = False

    def _scan_inventory(raw_inv: Any) -> None:
        if inventory_unverified:
            return
        if isinstance(raw_inv, dict):
            for k, v in raw_inv.items():
                prefab = _norm_str(k)
                if not prefab:
                    continue
                if isinstance(v, dict):
                    if not _entry_usable(v):
                        continue
                    qty = _pos_int(v.get("count", 1))
                    if qty > 0:
                        inventory[prefab] = inventory.get(prefab, 0) + qty
                        _record_item_meta(prefab, v, qty)
                else:
                    qty = _pos_int(v)
                    if qty > 0:
                        inventory[prefab] = inventory.get(prefab, 0) + qty
        elif isinstance(raw_inv, (list, tuple)):
            for item in raw_inv:
                if isinstance(item, str):
                    prefab = _norm_str(item)
                    if prefab:
                        inventory[prefab] = inventory.get(prefab, 0) + 1
                elif isinstance(item, dict):
                    prefab = _norm_str(item.get("prefab") or item.get("name"))
                    if not prefab or not _entry_usable(item):
                        continue
                    raw_cnt = item.get("count", 1)
                    qty = _pos_int(raw_cnt)
                    if qty <= 0:
                        continue
                    inventory[prefab] = inventory.get(prefab, 0) + qty
                    if item.get("equipped") is True:
                        equipped.add(prefab)
                    _record_item_meta(prefab, item, qty)

    # Prefer buddy.inventory if present; also scan top-level inventory only if buddy.inventory absent
    if "inventory" in buddy and buddy.get("inventory") is not None:
        _scan_inventory(buddy.get("inventory"))
    elif "inventory" in obs and obs.get("inventory") is not None:
        _scan_inventory(obs.get("inventory"))

    def _scan_equipment(raw_eq: Any) -> None:
        if inventory_unverified:
            return
        if isinstance(raw_eq, dict):
            for _eq_slot, val in raw_eq.items():
                if isinstance(val, str):
                    prefab = _norm_str(val)
                    if prefab:
                        equipped.add(prefab)
                        inventory[prefab] = max(inventory.get(prefab, 0), 1)
                elif isinstance(val, dict):
                    prefab = _norm_str(val.get("prefab") or val.get("name"))
                    if not prefab or not _entry_usable(val):
                        continue
                    if val.get("equipped") is not False:
                        equipped.add(prefab)
                    inventory[prefab] = max(inventory.get(prefab, 0), 1)
                    _record_item_meta(prefab, val, 1)
        elif isinstance(raw_eq, (list, tuple)):
            for entry in raw_eq:
                if not isinstance(entry, dict):
                    continue
                prefab = _norm_str(entry.get("prefab") or entry.get("name"))
                if not prefab or not _entry_usable(entry):
                    continue
                if entry.get("equipped") is not False:
                    equipped.add(prefab)
                inventory[prefab] = max(inventory.get(prefab, 0), 1)
                _record_item_meta(prefab, entry, 1)

    _scan_equipment(buddy.get("equipment"))
    _scan_equipment(obs.get("equipment"))

    nearby_raw = _as_list(obs.get("nearby")) + _as_list(buddy.get("nearby"))
    nearby_counts: dict[str, int] = {}
    for row in nearby_raw:
        if isinstance(row, str):
            prefab = _norm_str(row)
            if prefab:
                nearby_counts[prefab] = nearby_counts.get(prefab, 0) + 1
        elif isinstance(row, dict):
            prefab = _norm_str(row.get("prefab") or row.get("name"))
            if prefab:
                cnt = _pos_int(row.get("count", 1)) or 1
                nearby_counts[prefab] = nearby_counts.get(prefab, 0) + cnt

    world = _as_dict(obs.get("world"))
    season = _norm_str(world.get("season") or obs.get("season"))
    phase = _norm_str(world.get("phase") or obs.get("phase"))
    weather = _norm_str(world.get("weather") or obs.get("weather"))
    frog_rain = bool(
        world.get("frog_rain") is True
        or obs.get("frog_rain") is True
        or weather in ("frog_rain", "frograin")
    )

    abigail_active = bool(
        buddy.get("abigail_summoned") is True
        or buddy.get("abigail_active") is True
        or obs.get("abigail_summoned") is True
        or nearby_counts.get("abigail", 0) > 0
    )

    return {
        "slot": slot,
        "character": character,
        "position": position,
        "inventory": inventory,
        "equipped": equipped,
        "item_uses": item_uses,
        "heatrock_chilled": heatrock_chilled,
        "inventory_unverified": inventory_unverified,
        "nearby_counts": nearby_counts,
        "season": season,
        "phase": phase,
        "frog_rain": frog_rain,
        "abigail_active": abigail_active,
    }


def _parse_explore_landmarks(raw: Any) -> list[dict[str, Any]]:
    """Normalize landmarks from list[dict], dict[category, list[dict]], or wrapper dict."""
    results: list[dict[str, Any]] = []

    def _add_entry(entry: Any, fallback_cat: str | None = None) -> None:
        if isinstance(entry, str):
            cat = _norm_str(entry) or fallback_cat
            if cat:
                results.append({"category": cat, "position": None, "count": 1})
            return
        if not isinstance(entry, dict):
            return
        cat = (
            _norm_str(entry.get("category"))
            or _norm_str(entry.get("type"))
            or _norm_str(entry.get("prefab"))
            or _norm_str(entry.get("name"))
            or fallback_cat
        )
        if not cat:
            return
        pos = _extract_xy(entry)
        cnt = _pos_int(entry.get("count", 1)) or 1
        results.append({"category": cat, "position": pos, "count": cnt})

    if isinstance(raw, (list, tuple)):
        for item in raw:
            _add_entry(item)
    elif isinstance(raw, dict):
        if isinstance(raw.get("landmarks"), (list, tuple, dict)):
            return _parse_explore_landmarks(raw["landmarks"])
        for key, val in raw.items():
            cat = _norm_str(key)
            if isinstance(val, (list, tuple)):
                for item in val:
                    _add_entry(item, fallback_cat=cat)
            elif isinstance(val, dict):
                _add_entry(val, fallback_cat=cat)
            elif _pos_int(val) > 0 and cat:
                results.append({"category": cat, "position": None, "count": _pos_int(val)})
    return results


def _find_matching_landmarks(
    landmarks: list[dict[str, Any]],
    categories: frozenset[str],
) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for lm in landmarks:
        cat = lm.get("category")
        if cat in categories:
            matched.append(lm)
    return matched


def _sum_matching_prefabs(inventory: dict[str, int], prefabs: tuple[str, ...] | frozenset[str]) -> int:
    total = 0
    for prefab in prefabs:
        total += inventory.get(prefab, 0)
    return total


def _has_any_prefab(
    inventory: dict[str, int],
    equipped: set[str],
    prefabs: tuple[str, ...] | frozenset[str],
) -> bool:
    for prefab in prefabs:
        if inventory.get(prefab, 0) > 0 or prefab in equipped:
            return True
    return False


# ---------------------------------------------------------------------------
# Public API 1: calculate_gunpowder_plan
# ---------------------------------------------------------------------------


def calculate_gunpowder_plan(
    boss_prefab: str,
    *,
    reserve_hp_for_melee: int = DEFAULT_RESERVE_HP_FOR_MELEE,
    max_per_wave: int = GUNPOWDER_MAX_STACK,
) -> dict[str, Any]:
    """Calculate exact gunpowder waves, explosive resistance wait, melee reserve, and BOM.

    Uses floor division against ``max(0, boss_hp - reserve_hp_for_melee)`` so
    gunpowder NEVER accidentally deals the killing blow when
    ``reserve_hp_for_melee > 0``.
    """
    canonical = _resolve_boss_prefab(boss_prefab)
    if canonical is None:
        raw_label = boss_prefab.strip() if isinstance(boss_prefab, str) else ""
        return {
            "known_boss": False,
            "valid": False,
            "error": "unknown_boss",
            "boss_prefab": raw_label,
            "boss_label": raw_label or "未知Boss",
            "boss_hp": 0,
            "reserve_hp_for_melee": DEFAULT_RESERVE_HP_FOR_MELEE,
            "max_per_wave": GUNPOWDER_MAX_STACK,
            "target_blast_damage": 0,
            "actual_blast_damage": 0,
            "total_gunpowder": 0,
            "stacks_of_40": 0.0,
            "waves": [],
            "wave_count": 0,
            "min_wait_between_waves_s": 0.0,
            "remaining_melee_hp": 0,
            "kills_with_gunpowder": False,
            "raw_bom": {"nitre": 0, "charcoal": 0, "rottenegg": 0},
            "sleep_uses_needed": 0,
            "fireproof_rewards": False,
            "reward": [],
            "loot_burn_warning": f"未知Boss({raw_label or '空值'})，无法计算火药分波方案。",
            "needs_wall_arena": False,
            "needs_sleep_between_waves": False,
        }

    spec = BOSS_SPECS[canonical]
    boss_hp: int = int(spec["hp"])

    if _valid_num(reserve_hp_for_melee):
        safe_reserve = max(0, int(reserve_hp_for_melee))
    else:
        safe_reserve = DEFAULT_RESERVE_HP_FOR_MELEE

    if _valid_num(max_per_wave) and int(max_per_wave) >= 1:
        safe_max_per_wave = min(GUNPOWDER_MAX_STACK, int(max_per_wave))
    else:
        safe_max_per_wave = GUNPOWDER_MAX_STACK

    target_blast_damage = max(0, boss_hp - safe_reserve)
    # Floor division guarantees actual_blast_damage <= target_blast_damage < boss_hp
    # whenever safe_reserve > 0 (NEVER deals an accidental killing blow).
    total_gunpowder = target_blast_damage // GUNPOWDER_DAMAGE
    actual_blast_damage = total_gunpowder * GUNPOWDER_DAMAGE
    remaining_melee_hp = boss_hp - actual_blast_damage
    stacks_of_40 = round(total_gunpowder / GUNPOWDER_MAX_STACK, 4)

    waves: list[int] = []
    remaining_gp = total_gunpowder
    while remaining_gp > 0:
        chunk = min(remaining_gp, safe_max_per_wave)
        waves.append(chunk)
        remaining_gp -= chunk

    min_wait_between_waves_s = (
        EXPLOSIVE_RESIST_COOLDOWN_S if len(waves) > 1 else 0.0
    )
    raw_bom = {
        "nitre": total_gunpowder * GUNPOWDER_RAW_RECIPE["nitre"],
        "charcoal": total_gunpowder * GUNPOWDER_RAW_RECIPE["charcoal"],
        "rottenegg": total_gunpowder * GUNPOWDER_RAW_RECIPE["rottenegg"],
    }

    if total_gunpowder == 0:
        sleep_uses_needed = 0
    elif spec.get("sleep_immune"):
        sleep_uses_needed = 0
    else:
        sleep_uses_needed = len(waves)

    rewards_str = "/".join(spec["reward"])
    kills_with_gunpowder = remaining_melee_hp == 0
    if kills_with_gunpowder:
        if spec["fireproof_rewards"]:
            loot_burn_warning = (
                f"提示：{spec['label']}核心掉落({rewards_str})防火，但火药直接击杀仍会烧焦肉类等附属掉落，建议预留近战补刀血量。"
            )
        else:
            loot_burn_warning = (
                f"高危烧毁警告：火药直接击杀{spec['label']}会烧毁怕火核心掉落({rewards_str})为灰烬！必须设置 reserve_hp_for_melee>=100 并近战补刀。"
            )
    else:
        if spec["fireproof_rewards"]:
            loot_burn_warning = (
                f"防烧提示：{spec['label']}核心掉落({rewards_str})防火，但肉类等易燃附属掉落会烧焦；已预留{remaining_melee_hp}HP非火焰补刀。"
            )
        else:
            loot_burn_warning = (
                f"防烧掉落警告：{spec['label']}核心掉落({rewards_str})怕火！严禁火药炸死，已预留{remaining_melee_hp}HP供近战安全尾刀。"
            )

    return {
        "known_boss": True,
        "valid": True,
        "boss_prefab": canonical,
        "boss_label": spec["label"],
        "boss_hp": boss_hp,
        "reserve_hp_for_melee": safe_reserve,
        "max_per_wave": safe_max_per_wave,
        "target_blast_damage": target_blast_damage,
        "actual_blast_damage": actual_blast_damage,
        "total_gunpowder": total_gunpowder,
        "stacks_of_40": stacks_of_40,
        "waves": waves,
        "wave_count": len(waves),
        "min_wait_between_waves_s": min_wait_between_waves_s,
        "remaining_melee_hp": remaining_melee_hp,
        "kills_with_gunpowder": kills_with_gunpowder,
        "raw_bom": raw_bom,
        "sleep_uses_needed": sleep_uses_needed,
        "fireproof_rewards": bool(spec["fireproof_rewards"]),
        "reward": list(spec["reward"]),
        "loot_burn_warning": loot_burn_warning,
        "needs_wall_arena": bool(spec["needs_wall_arena"]),
        "needs_sleep_between_waves": bool(spec["needs_sleep_between_waves"]),
    }


# ---------------------------------------------------------------------------
# Internal Strategy Selection & Readiness Evaluation Helpers
# ---------------------------------------------------------------------------


def _select_auto_strategy(
    boss_prefab: str,
    *,
    has_wickerbottom: bool,
    has_wendy: bool,
    has_wicker_tentacle_kit: bool,
    has_forest_landmark: bool,
    has_frog_opportunity: bool,
    combined_inventory: dict[str, int],
) -> str:
    spec = BOSS_SPECS[boss_prefab]
    if boss_prefab == "dragonfly":
        if has_wickerbottom and has_wicker_tentacle_kit:
            return "wicker_tentacle_trap"
        return "sleep_gunpowder_waves"
    if boss_prefab in ("deerclops", "bearger"):
        if has_forest_landmark:
            return "treeguard_lure"
        return "sleep_gunpowder_waves"
    if boss_prefab == "moose":
        if has_frog_opportunity:
            return "frog_rain_lure"
        return "sleep_gunpowder_waves"
    if boss_prefab == "antlion":
        return "chilled_heatrock_gunpowder"
    if boss_prefab == "beequeen":
        if has_wendy:
            return "bunnymen_and_abigail"
        if has_wickerbottom and has_wicker_tentacle_kit:
            return "wicker_tentacle_trap"
        if has_wickerbottom:
            return "wicker_tentacle_trap"
        if combined_inventory.get("gunpowder", 0) > 0:
            return "sleep_gunpowder_waves"
        return "bunnymen_and_abigail"
    return str(spec["best_strategies"][0])


def _count_sleep_uses(
    inventory: dict[str, int],
    item_uses: dict[str, int],
    *,
    has_wickerbottom: bool,
) -> int:
    total = 0
    if inventory.get("panflute", 0) > 0:
        if "panflute" in item_uses:
            total += item_uses["panflute"]
        else:
            total += inventory["panflute"] * PANFLUTE_USES_PER_ITEM
    if has_wickerbottom and inventory.get("book_sleep", 0) > 0:
        if "book_sleep" in item_uses:
            total += item_uses["book_sleep"]
        else:
            total += inventory["book_sleep"] * BOOK_SLEEP_USES_PER_ITEM
    total += inventory.get("sleepbomb", 0)
    total += inventory.get("blowdart_sleep", 0)
    return total


# ---------------------------------------------------------------------------
# Public API 2: evaluate_boss_cheese_readiness
# ---------------------------------------------------------------------------


def evaluate_boss_cheese_readiness(
    boss_prefab: str,
    manager_obs: Any,
    peer_obs: Any = None,
    *,
    strategy: str = "auto",
    camp_anchor: Any = None,
    explore_landmarks: Any = None,
) -> dict[str, Any]:
    """Select the optimal DST cheese strategy and audit verified team readiness.

    Never mutates ``manager_obs``, ``peer_obs``, ``camp_anchor``, or
    ``explore_landmarks``. Explicitly surfaces ``executor_capabilities_needed``
    so callers never assume unimplemented Lua primitives exist.
    """
    canonical = _resolve_boss_prefab(boss_prefab)
    if canonical is None:
        raw_label = boss_prefab.strip() if isinstance(boss_prefab, str) else ""
        return {
            "known_boss": False,
            "valid": False,
            "error": "unknown_boss",
            "boss_prefab": raw_label,
            "boss_label": raw_label or "未知Boss",
            "strategy": None,
            "strategy_label": "未知策略",
            "ready_to_execute": False,
            "missing_items": {},
            "blocking_reasons": [f"未知Boss({raw_label or '空值'})，无法制定刷取方案"],
            "warnings": [f"未知Boss({raw_label or '空值'})，请检查 prefab 名称"],
            "step_plan": [],
            "executor_capabilities_needed": [],
            "gunpowder_plan": calculate_gunpowder_plan(boss_prefab),
            "reward": [],
            "fireproof_rewards": False,
            "selected_landmark": None,
            "inventory_audit": {},
        }

    spec = BOSS_SPECS[canonical]
    gp_plan = calculate_gunpowder_plan(canonical)

    req_strategy = _norm_str(strategy) or "auto"
    if req_strategy != "auto" and req_strategy not in KNOWN_STRATEGIES:
        return {
            "known_boss": True,
            "valid": False,
            "error": "unknown_strategy",
            "boss_prefab": canonical,
            "boss_label": spec["label"],
            "strategy": req_strategy,
            "strategy_label": "未知策略",
            "ready_to_execute": False,
            "missing_items": {},
            "blocking_reasons": [f"未知Boss逃课策略: {req_strategy}"],
            "warnings": [f"策略 {req_strategy} 不受支持，支持策略: {', '.join(sorted(KNOWN_STRATEGIES))}"],
            "step_plan": [],
            "executor_capabilities_needed": [],
            "gunpowder_plan": gp_plan,
            "reward": list(spec["reward"]),
            "fireproof_rewards": bool(spec["fireproof_rewards"]),
            "selected_landmark": None,
            "inventory_audit": {},
        }

    profiles: list[dict[str, Any]] = []
    mgr = _parse_buddy_obs(manager_obs, default_slot="manager")
    if mgr is not None:
        profiles.append(mgr)
    peer = _parse_buddy_obs(peer_obs, default_slot="peer")
    if peer is not None:
        profiles.append(peer)

    combined_inventory: dict[str, int] = {}
    combined_equipped: set[str] = set()
    combined_uses: dict[str, int] = {}
    combined_nearby: dict[str, int] = {}
    characters: set[str] = set()
    any_unverified = False
    frog_rain_active = False
    abigail_active = False
    heatrock_chilled: bool | None = None
    wicker_profile: dict[str, Any] | None = None
    wendy_profile: dict[str, Any] | None = None

    for prof in profiles:
        char = prof["character"]
        if char:
            characters.add(char)
        if char == "wickerbottom":
            wicker_profile = prof
        if char == "wendy":
            wendy_profile = prof
        if prof["inventory_unverified"]:
            any_unverified = True
        if prof["frog_rain"]:
            frog_rain_active = True
        if prof["abigail_active"]:
            abigail_active = True
        if prof["heatrock_chilled"] is True:
            heatrock_chilled = True
        elif prof["heatrock_chilled"] is False and heatrock_chilled is None:
            heatrock_chilled = False
        for prefab, qty in prof["inventory"].items():
            combined_inventory[prefab] = combined_inventory.get(prefab, 0) + qty
        combined_equipped.update(prof["equipped"])
        for prefab, uses in prof["item_uses"].items():
            combined_uses[prefab] = combined_uses.get(prefab, 0) + uses
        for prefab, cnt in prof["nearby_counts"].items():
            combined_nearby[prefab] = combined_nearby.get(prefab, 0) + cnt

    has_wickerbottom = wicker_profile is not None
    has_wendy = wendy_profile is not None

    landmarks = _parse_explore_landmarks(explore_landmarks)
    camp_xy = _extract_xy(camp_anchor)
    if camp_xy is None:
        camp_lms = _find_matching_landmarks(landmarks, frozenset({"camp_anchor"}))
        if camp_lms and camp_lms[0]["position"] is not None:
            camp_xy = camp_lms[0]["position"]

    forest_landmarks = _find_matching_landmarks(landmarks, FOREST_LANDMARK_CATEGORIES)
    frog_landmarks = _find_matching_landmarks(landmarks, FROG_LANDMARK_CATEGORIES)
    bunnymen_landmarks = _find_matching_landmarks(landmarks, BUNNYMEN_LANDMARK_CATEGORIES)
    wall_arena_landmarks = _find_matching_landmarks(landmarks, WALL_ARENA_LANDMARK_CATEGORIES)

    has_forest_landmark = bool(forest_landmarks) or combined_nearby.get("evergreen", 0) >= 8
    has_frog_opportunity = (
        frog_rain_active
        or bool(frog_landmarks)
        or combined_nearby.get("frog", 0) >= 4
        or combined_nearby.get("pond", 0) >= 2
    )

    owned_tentacle_books = combined_inventory.get("book_tentacles", 0)
    owned_tentaclespots = combined_inventory.get("tentaclespots", 0)
    owned_papyrus = combined_inventory.get("papyrus", 0)
    owned_sanity_food = _sum_matching_prefabs(combined_inventory, SANITY_FOOD_PREFABS)
    has_wicker_tentacle_kit = (
        (owned_tentacle_books > 0 or owned_tentaclespots > 0)
        and owned_sanity_food > 0
    )

    if req_strategy == "auto":
        selected_strategy = _select_auto_strategy(
            canonical,
            has_wickerbottom=has_wickerbottom,
            has_wendy=has_wendy,
            has_wicker_tentacle_kit=has_wicker_tentacle_kit,
            has_forest_landmark=has_forest_landmark,
            has_frog_opportunity=has_frog_opportunity,
            combined_inventory=combined_inventory,
        )
    else:
        selected_strategy = req_strategy

    missing_items: dict[str, int] = {}
    blocking_reasons: list[str] = []
    warnings: list[str] = []
    step_plan: list[str] = []
    capabilities: list[str] = []
    selected_landmark: dict[str, Any] | None = None

    if not profiles:
        warnings.append("未提供有效的角色观测数据(manager_obs)，所有物品均按缺失处理。")
    if any_unverified:
        warnings.append("检测到未验证的背包状态(inventory_unverified)，已拒绝采信未核实物品。")
    if selected_strategy not in spec["best_strategies"]:
        warnings.append(
            f"当前手动指定策略 {selected_strategy} 不在 {spec['label']} 推荐策略({', '.join(spec['best_strategies'])})中，请谨慎执行。"
        )

    has_armor = _has_any_prefab(combined_inventory, combined_equipped, ARMOR_PREFABS)
    has_melee_weapon = _has_any_prefab(combined_inventory, combined_equipped, MELEE_FINISHER_PREFABS)
    has_igniter = _has_any_prefab(combined_inventory, combined_equipped, IGNITER_PREFABS)
    has_light = _has_any_prefab(combined_inventory, combined_equipped, LIGHT_PREFABS)

    # ------------------------------------------------------------------
    # Strategy-Specific Audits, Capabilities, Warnings & Step Plans
    # ------------------------------------------------------------------

    if selected_strategy == "sleep_gunpowder_waves":
        capabilities = [
            "play_panflute",
            "drop_stack_at_target",
            "ignite_ground_item",
        ]
        if len(gp_plan["waves"]) > 1:
            capabilities.append("wait_cooldown_timer")
        if gp_plan["remaining_melee_hp"] > 0:
            capabilities.append("melee_finisher")
        if spec["needs_wall_arena"]:
            capabilities.append("build_wall_arena")

        owned_gp = combined_inventory.get("gunpowder", 0)
        needed_gp = gp_plan["total_gunpowder"]
        if owned_gp < needed_gp:
            missing_items["gunpowder"] = needed_gp - owned_gp

        sleep_uses_owned = _count_sleep_uses(
            combined_inventory,
            combined_uses,
            has_wickerbottom=has_wickerbottom,
        )
        sleep_uses_needed = gp_plan["sleep_uses_needed"]
        if sleep_uses_owned < sleep_uses_needed:
            missing_items["panflute"] = max(
                1,
                math.ceil((sleep_uses_needed - sleep_uses_owned) / PANFLUTE_USES_PER_ITEM),
            )

        if not has_igniter:
            missing_items["torch"] = 1
        if gp_plan["remaining_melee_hp"] > 0 and not has_melee_weapon:
            missing_items["melee_weapon"] = 1
        if not has_armor:
            missing_items["armor"] = 1

        if spec["needs_wall_arena"]:
            wall_built = combined_nearby.get("wall_stone", 0) >= DRAGONFLY_WALL_ITEMS_REQUIRED or bool(wall_arena_landmarks)
            owned_walls = combined_inventory.get("wall_stone_item", 0)
            if not wall_built and owned_walls < DRAGONFLY_WALL_ITEMS_REQUIRED:
                missing_items["wall_stone_item"] = DRAGONFLY_WALL_ITEMS_REQUIRED - owned_walls
            if wall_arena_landmarks:
                selected_landmark = wall_arena_landmarks[0]

        warnings.append(gp_plan["loot_burn_warning"])
        if len(gp_plan["waves"]) > 1:
            warnings.append(
                f"抗性冷却机制：多波火药({gp_plan['waves']})每波爆炸后必须等待至少 {gp_plan['min_wait_between_waves_s']:.0f} 秒待爆炸抗性衰减，切勿连续引爆！"
            )
        if spec["needs_wall_arena"]:
            warnings.append("龙蝇岩浆虫防护：务必先用石墙围堵岩浆池或搭建防虫墙阵。")

        if spec["needs_wall_arena"]:
            step_plan.append("1. 在龙蝇领地外围布置石墙阵阻挡岩浆虫并穿戴护甲。")
        step_plan.append(
            f"使用排箫催眠{spec['label']}，在脚下精准放置单波火药(共{needed_gp}个，分波{gp_plan['waves']})并用火把/打火机点燃。"
        )
        if len(gp_plan["waves"]) > 1:
            step_plan.append(
                f"每波引爆后拉开安全距离等待至少 {gp_plan['min_wait_between_waves_s']:.0f} 秒清除爆炸抗性，再次催眠后执行下一波。"
            )
        step_plan.append(
            f"最后剩余约 {gp_plan['remaining_melee_hp']} HP 时改用非火焰近战武器补刀收尾，确保战利品不被烧毁。"
        )

    elif selected_strategy == "wicker_tentacle_trap":
        capabilities = [
            "use_book",
            "consume_sanity_food",
            "kite_to_landmark",
            "pickup_boss_loot",
        ]
        if spec["needs_wall_arena"]:
            capabilities.append("build_wall_arena")

        books_needed = int(spec.get("tentacle_books_needed", 4))
        craftable_books = min(
            owned_tentaclespots // TENTACLESPOTS_PER_TENTACLE_BOOK,
            owned_papyrus // PAPYRUS_PER_TENTACLE_BOOK,
        )

        if not has_wickerbottom:
            missing_items["wickerbottom"] = 1
            blocking_reasons.append("队伍中缺少薇克巴顿(Wickerbottom)，无法阅读触手之上(book_tentacles)")

        if owned_tentacle_books < books_needed:
            missing_items["book_tentacles"] = books_needed - owned_tentacle_books
            if craftable_books > 0:
                warnings.append(
                    f"检测到背包材料可额外合成 {craftable_books} 本触手之上(book_tentacles)，请先合成后再布阵。"
                )

        if owned_sanity_food < books_needed:
            missing_items["sanity_food"] = books_needed - owned_sanity_food

        if not has_armor:
            missing_items["armor"] = 1

        if spec["needs_wall_arena"]:
            wall_built = combined_nearby.get("wall_stone", 0) >= DRAGONFLY_WALL_ITEMS_REQUIRED or bool(wall_arena_landmarks)
            owned_walls = combined_inventory.get("wall_stone_item", 0)
            if not wall_built and owned_walls < DRAGONFLY_WALL_ITEMS_REQUIRED:
                missing_items["wall_stone_item"] = DRAGONFLY_WALL_ITEMS_REQUIRED - owned_walls
            if wall_arena_landmarks:
                selected_landmark = wall_arena_landmarks[0]

        warnings.append(
            f"营地禁区红线：严禁在距营地 {TENTACLE_TRAP_MIN_CAMP_DISTANCE:.0f} 格内阅读触手之上(book_tentacles)，否则触手将永久封死基地！"
        )
        warnings.append("理智红线：每读1次触手之上消耗50理智，期间穿插食用回理智料理防止影怪围攻。")

        # Check if a provided arena landmark violates the 40-unit camp safety radius
        if camp_xy is not None and selected_landmark and selected_landmark.get("position") is not None:
            dist = _distance_2d(camp_xy, selected_landmark["position"])
            if dist < TENTACLE_TRAP_MIN_CAMP_DISTANCE:
                blocking_reasons.append(
                    f"目标触手阵坐标距营地仅 {dist:.1f} 格(< {TENTACLE_TRAP_MIN_CAMP_DISTANCE:.0f} 格安全红线)，禁止在此布阵"
                )

        step_plan.append(
            f"前往距营地至少 {TENTACLE_TRAP_MIN_CAMP_DISTANCE:.0f} 格外的专用战区（优先Boss领地外围）。"
        )
        if spec["needs_wall_arena"]:
            step_plan.append("先搭建石墙围栏隔离龙蝇岩浆虫并留出走位通道。")
        step_plan.append(
            f"由薇克巴顿分批阅读 {books_needed} 本触手之上(book_tentacles)铺设高密度触手阵，间隙食用回理智食物维持理智 > 25%。"
        )
        step_plan.append(
            f"穿戴护甲将{spec['label']}引入触手阵中心绕圈拉扯，待触手群无伤击杀后安全回收掉落物。"
        )

    elif selected_strategy == "treeguard_lure":
        capabilities = [
            "kite_to_landmark",
            "dodge_boss_aoe",
            "disengage_and_loot",
        ]
        if forest_landmarks:
            selected_landmark = forest_landmarks[0]
        elif not has_forest_landmark:
            missing_items["forest_landmark"] = 1

        if not has_light:
            missing_items["light_source"] = 1
        if not has_armor:
            missing_items["armor"] = 1

        warnings.append(
            f"零火药白嫖方案：将{spec['label']}远离营地引入密集常青树林，利用其摧毁树木触发树精守卫(Treeguard)仇恨互殴。"
        )
        if not spec["fireproof_rewards"]:
            warnings.append(
                f"战利品保护：树精击杀后第一时间捡取{ '/'.join(spec['reward']) }，防止猪人/猎犬啃食或火灾波及。"
            )

        step_plan.append(f"听到{spec['label']}预警后立刻远离营地，避免建筑被毁。")
        step_plan.append("携带光源与护甲，将Boss引入已探明的密集森林地标持续绕树走位。")
        step_plan.append("Boss撞倒大量常青树唤醒2-3只树精守卫并转移仇恨后脱离战场，待击杀完成捡取核心掉落与免费原木。")

    elif selected_strategy == "frog_rain_lure":
        capabilities = [
            "kite_to_landmark",
            "dodge_boss_aoe",
            "disengage_and_loot",
        ]
        if frog_landmarks:
            selected_landmark = frog_landmarks[0]
        if not has_frog_opportunity:
            missing_items["frog_rain_or_pond_landmark"] = 1
        if not has_armor:
            missing_items["armor"] = 1

        warnings.append(
            "青蛙雨/池塘白嫖：注意鹿角鹅吼叫会击落手中武器，优先依靠海量青蛙群仇恨耗死Boss。"
        )
        warnings.append("切勿让青蛙把鹿角鹅掉落的绒羽和肉类打落背包，保持距离待青蛙散开后再拾取。")

        step_plan.append("趁春季青蛙雨或将鹿角鹅引向密集青蛙池塘地标。")
        step_plan.append("穿戴护甲在青蛙群边缘绕圈，让鹿角鹅AOE波及青蛙触发群殴。")
        step_plan.append("待鹿角鹅被青蛙群击杀后清理/等夜幕青蛙归巢，安全回收鹅毛(goose_feather)。")

    elif selected_strategy == "chilled_heatrock_gunpowder":
        capabilities = [
            "chill_thermal_stone",
            "give_item_to_boss",
            "drop_stack_at_target",
            "ignite_ground_item",
            "melee_finisher",
        ]
        owned_heatrock = _sum_matching_prefabs(combined_inventory, HEATROCK_PREFABS)
        if owned_heatrock < 1:
            missing_items["heatrock"] = 1
        owned_gp = combined_inventory.get("gunpowder", 0)
        needed_gp = gp_plan["total_gunpowder"]
        if owned_gp < needed_gp:
            missing_items["gunpowder"] = needed_gp - owned_gp
        if not has_igniter:
            missing_items["torch"] = 1
        if gp_plan["remaining_melee_hp"] > 0 and not has_melee_weapon:
            missing_items["melee_weapon"] = 1
        if not has_armor:
            missing_items["armor"] = 1

        if heatrock_chilled is False:
            blocking_reasons.append("暖石(heatrock)尚未冰镇，必须先放冰火堆/冰箱冻至冰冷状态再喂给蚁狮")
        elif heatrock_chilled is None and owned_heatrock >= 1:
            warnings.append("冰暖石确认：喂给蚁狮前务必先用吸热火坑(coldfirepit)或冰箱将暖石(heatrock)冻至冰蓝低温状态。")

        if not _has_any_prefab(combined_inventory, combined_equipped, ("deserthat",)):
            warnings.append("沙漠护目镜建议：夏季绿洲沙尘暴会大幅减速并遮挡视野，建议佩戴沙漠护目镜(deserthat)。")
        warnings.append(gp_plan["loot_burn_warning"])

        step_plan.append("在吸热火坑或冰箱将暖石(heatrock)冻至极寒状态，佩戴沙漠护目镜前往绿洲沙漠找蚁狮。")
        step_plan.append("将冰暖石喂给蚁狮触发冻结硬直并进入敌对状态。")
        step_plan.append(
            f"趁蚁狮冻僵期间，立刻在其身旁放下 {needed_gp} 个火药(单波{gp_plan['waves']})并点燃引爆。"
        )
        step_plan.append(
            f"蚁狮剩余约 {gp_plan['remaining_melee_hp']} HP 时立刻用近战武器补刀击杀，拾取懒人传送塔蓝图与沙漠石地皮。"
        )

    elif selected_strategy == "bunnymen_and_abigail":
        capabilities = [
            "build_bunnymen_hutches",
            "summon_abigail",
            "befriend_bunnymen",
            "kite_to_landmark",
            "disengage_and_loot",
        ]
        if bunnymen_landmarks:
            selected_landmark = bunnymen_landmarks[0]

        if not has_wendy:
            missing_items["wendy"] = 1
            blocking_reasons.append("队伍中缺少温蒂(Wendy)，无法借助阿比盖尔高效清剿雄蜂群")

        has_abigail = abigail_active or combined_inventory.get("abigail_flower", 0) > 0
        if has_wendy and not has_abigail:
            missing_items["abigail_flower"] = 1

        built_hutches = combined_nearby.get("rabbithouse", 0)
        for lm in bunnymen_landmarks:
            if lm.get("category") in ("rabbithouse", "bunny_village", "bunnymen"):
                built_hutches = max(built_hutches, int(lm.get("count", 1)))
        owned_hutches = combined_inventory.get("rabbithouse", 0)
        craftable_hutches = min(
            combined_inventory.get("manrabbit_tail", 0) // 4,
            combined_inventory.get("boards", 0) // 4,
            combined_inventory.get("carrot", 0) // 10,
        )
        total_hutches = built_hutches + owned_hutches + craftable_hutches
        if total_hutches < BEEQUEEN_BUNNYMEN_HUTCHES_REQUIRED:
            missing_items["rabbithouse"] = BEEQUEEN_BUNNYMEN_HUTCHES_REQUIRED - total_hutches

        if combined_inventory.get("carrot", 0) < 1:
            missing_items["carrot"] = 1

        if not has_armor:
            missing_items["beehat"] = 1
        elif not _has_any_prefab(combined_inventory, combined_equipped, ("beehat",)):
            warnings.append("蜂帽建议：蜂王战强烈推荐佩戴养蜂帽(beehat)减免80%蜜蜂伤害。")

        # Critical DST Bunnyman Meat Hostility Guard
        carried_meats = sorted(
            prefab
            for prefab in BUNNYMAN_HOSTILE_MEAT_PREFABS
            if combined_inventory.get(prefab, 0) > 0 or prefab in combined_equipped
        )
        if carried_meats:
            blocking_reasons.append(
                f"背包携带肉类({', '.join(carried_meats)})会触发兔人全面敌对，必须先存入远离兔人房的箱子"
            )
            warnings.append(
                f"兔人仇恨红线：严禁携带任何肉类({', '.join(carried_meats)})接近兔人房！"
            )

        warnings.append("时间窗口：务必在黄昏或黑夜开启蜂王战，此时兔人出房且阿比盖尔伤害提升至2倍/4倍。")

        step_plan.append(
            f"在巨大蜂巢周围预先建造至少 {BEEQUEEN_BUNNYMEN_HUTCHES_REQUIRED} 座兔人房(rabbithouse)，清空全队背包中所有肉类。"
        )
        step_plan.append("黄昏/黑夜时温蒂召唤并激怒(rile)阿比盖尔清理蜜蜂群，佩戴养蜂帽。")
        step_plan.append("锤击巨大蜂巢唤醒蜂王，给1只兔人喂食胡萝卜(carrot)并假动作拉动兔人群集体围攻蜂王。")
        step_plan.append("外围走位补刀与保护阿比盖尔，击杀后回收捆绑包装蓝图(bundlewrap_blueprint)与蜂王冠(hivehat)。")

    ready_to_execute = (len(missing_items) == 0) and (len(blocking_reasons) == 0)

    inventory_audit = {
        "characters": sorted(characters),
        "gunpowder": combined_inventory.get("gunpowder", 0),
        "book_tentacles": owned_tentacle_books,
        "tentaclespots": owned_tentaclespots,
        "papyrus": owned_papyrus,
        "sanity_food_count": owned_sanity_food,
        "sleep_uses_available": _count_sleep_uses(
            combined_inventory,
            combined_uses,
            has_wickerbottom=has_wickerbottom,
        ),
        "has_igniter": has_igniter,
        "has_melee_weapon": has_melee_weapon,
        "has_armor": has_armor,
        "has_light": has_light,
        "heatrock_count": _sum_matching_prefabs(combined_inventory, HEATROCK_PREFABS),
        "heatrock_chilled": heatrock_chilled,
        "has_forest_landmark": has_forest_landmark,
        "has_frog_opportunity": has_frog_opportunity,
        "abigail_ready": has_wendy and (abigail_active or combined_inventory.get("abigail_flower", 0) > 0),
    }

    return {
        "known_boss": True,
        "valid": True,
        "boss_prefab": canonical,
        "boss_label": spec["label"],
        "boss_hp": spec["hp"],
        "strategy": selected_strategy,
        "strategy_label": STRATEGY_LABELS.get(selected_strategy, selected_strategy),
        "ready_to_execute": ready_to_execute,
        "missing_items": missing_items,
        "blocking_reasons": blocking_reasons,
        "warnings": warnings,
        "step_plan": step_plan,
        "executor_capabilities_needed": capabilities,
        "gunpowder_plan": gp_plan,
        "reward": list(spec["reward"]),
        "fireproof_rewards": bool(spec["fireproof_rewards"]),
        "selected_landmark": selected_landmark,
        "inventory_audit": inventory_audit,
    }


# ---------------------------------------------------------------------------
# Public API 3: format_boss_cheese_brief
# ---------------------------------------------------------------------------


def format_boss_cheese_brief(plan: Any) -> str:
    """Format a concise Chinese tactical brief from a readiness or gunpowder plan."""
    if not isinstance(plan, dict) or not plan:
        return "【Boss机制刷取】输入方案无效，暂无法生成摘要。"

    if plan.get("valid") is False or plan.get("known_boss") is False:
        err = plan.get("error") or "invalid_plan"
        label = plan.get("boss_label") or plan.get("boss_prefab") or "未知Boss"
        return f"【Boss机制刷取】{label}：方案不可用({err})。"

    # Support passing a raw calculate_gunpowder_plan() dict directly
    if "strategy" not in plan and "total_gunpowder" in plan:
        label = plan.get("boss_label") or plan.get("boss_prefab") or "Boss"
        hp = plan.get("boss_hp", 0)
        gp = plan.get("total_gunpowder", 0)
        waves = plan.get("waves") or []
        wait_s = plan.get("min_wait_between_waves_s", 0.0)
        rem_hp = plan.get("remaining_melee_hp", 0)
        bom = plan.get("raw_bom") or {}
        line1 = (
            f"【火药方案】{label}({hp}HP)：需火药{gp}个({plan.get('stacks_of_40', 0)}组)，"
            f"分波{waves}，波间冷却{wait_s:.0f}s，预留{rem_hp}HP近战补刀。"
        )
        line2 = (
            f"原料BOM：硝石{bom.get('nitre', 0)}/木炭{bom.get('charcoal', 0)}/臭蛋{bom.get('rottenegg', 0)}。"
            f"{plan.get('loot_burn_warning', '')}"
        )
        return f"{line1}\n{line2}"

    label = plan.get("boss_label") or plan.get("boss_prefab") or "Boss"
    hp = plan.get("boss_hp", 0)
    strategy = plan.get("strategy") or "unknown"
    strat_label = plan.get("strategy_label") or STRATEGY_LABELS.get(strategy, strategy)
    status = "已就绪" if plan.get("ready_to_execute") else "未就绪"

    lines: list[str] = []
    header = f"【Boss逃课】{label}({hp}HP) | 策略：{strat_label}({strategy}) | 状态：{status}"
    if strategy in ("sleep_gunpowder_waves", "chilled_heatrock_gunpowder"):
        gp = _as_dict(plan.get("gunpowder_plan"))
        header += (
            f" | 火药{gp.get('total_gunpowder', 0)}个(分波{gp.get('waves', [])}, "
            f"间隔{gp.get('min_wait_between_waves_s', 0.0):.0f}s, 补刀{gp.get('remaining_melee_hp', 0)}HP)"
        )
    lines.append(header)

    missing = _as_dict(plan.get("missing_items"))
    blockers = _as_list(plan.get("blocking_reasons"))
    if missing or blockers:
        parts: list[str] = []
        if missing:
            miss_str = ", ".join(f"{k}x{v}" for k, v in missing.items())
            parts.append(f"缺口：{miss_str}")
        if blockers:
            parts.append(f"阻塞：{blockers[0]}")
        lines.append("；".join(parts))

    caps = _as_list(plan.get("executor_capabilities_needed"))
    warnings = _as_list(plan.get("warnings"))
    tail_parts: list[str] = []
    if caps:
        tail_parts.append("需执行原语：" + "/".join(str(c) for c in caps))
    if warnings:
        tail_parts.append("注意：" + str(warnings[0]))
    if tail_parts:
        lines.append(" | ".join(tail_parts))

    return "\n".join(lines)
