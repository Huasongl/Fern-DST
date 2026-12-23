"""Pure, deterministic, zero-I/O DST gear acquisition, Rook charge cheese,
and zero-combat tumbleweed / grave-digging planner for DST-Buddy.

Zero file I/O, zero network/model calls, zero side effects, zero mutation of inputs.

Authentic Don't Starve Together gear economics & safety rules:
1. Gear Demand (``GEAR_COSTS``):
   - ``icebox``: 1 gear (Food preservation; doubles spoil time and keeps ice frozen forever).
   - ``firesuppressor``: 2 gears (Ice Flingomatic; mandatory summer wildfire protection).
   - Counts ONLY verified carried ``obs`` + ``peer_obs`` gears against remaining unbuilt
     structures from ``needed_structures`` minus ``existing_structures`` / observed buildings.
2. Authentic DST Gear Sources (ranked by safety):
   1) ``"tumbleweed_desert"``: Zero combat! Renewable tumbleweeds in Dragonfly / Oasis desert
      (~1% gears + twigs, grass, gems, trinkets). Safest fallback when unarmed.
   2) ``"rook_charge_cheese"``: When ``rook`` + (``knight`` / ``bishop`` / ``chessjunk``) are
      observed together, lure the Rook's charge to smash other clockworks and marble statues
      for FREE with zero weapon wear — strictly requires usable armor for safety.
   3) ``"grave_digging"``: Requires usable ``shovel`` / ``goldenshovel`` + observed ``mound``;
      costs ``-10`` sanity per grave with a small ghost spawn risk — STRICTLY blocked if
      ``sanity_ratio < 0.45`` (or unverified).
   4) ``"clockwork_combat"``: ``knight`` melee is kitable with usable armor + weapon;
      ``bishop`` fires unavoidable ranged magic -> STRICTLY requires usable armor + weapon +
      high health ``>= 75%`` + healing food.
3. Role Synergy:
   - Recommends Wendy (``buddy1``) for rapid desert tumbleweed runs and Abigail cleanup of
     any ghosts spawned during grave digging.
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Gear Costs, Source Safety Ranking & Constants
# ---------------------------------------------------------------------------

GEAR_COSTS: dict[str, int] = {
    "icebox": 1,
    "firesuppressor": 2,
}

_EXTRA_GEAR_COSTS: dict[str, int] = {
    "eyeturret": 1,
    "telestaff": 1,
    "telebase": 1,
    "winona_catapult": 1,
    "winona_battery_high": 1,
    "oceantrawlerkit": 1,
}

SOURCE_SAFETY_RANK: tuple[str, ...] = (
    "tumbleweed_desert",
    "rook_charge_cheese",
    "grave_digging",
    "clockwork_combat",
)

VALID_STRATEGIES: tuple[str, ...] = (
    "sufficient",
    "rook_charge_cheese",
    "tumbleweed_desert",
    "grave_digging",
    "clockwork_combat",
    "prepare_combat_gear",
)

STRATEGY_LABELS_ZH: dict[str, str] = {
    "sufficient": "齿轮充足",
    "rook_charge_cheese": "战车撞毁白嫖",
    "tumbleweed_desert": "沙漠风滚草(零战斗)",
    "grave_digging": "铲子挖坟",
    "clockwork_combat": "发条正面击杀",
    "prepare_combat_gear": "先备战再取齿轮",
}

# Authentic DST thresholds
GRAVE_DIG_SANITY_COST: int = 10
GRAVE_DIG_MIN_SANITY_RATIO: float = 0.45
GRAVE_DIG_COMFORT_SANITY_RATIO: float = 0.60
BISHOP_MIN_HEALTH_RATIO: float = 0.75
KNIGHT_MIN_HEALTH_RATIO: float = 0.50
ROOK_SOLO_MIN_HEALTH_RATIO: float = 0.60
TUMBLEWEED_GEAR_DROP_RATE: float = 0.01

# Prefab classification sets
ROOK_PREFABS: frozenset[str] = frozenset({"rook", "rook_nightmare"})
KNIGHT_PREFABS: frozenset[str] = frozenset({"knight", "knight_nightmare"})
BISHOP_PREFABS: frozenset[str] = frozenset({"bishop", "bishop_nightmare"})
CHESSJUNK_PREFABS: frozenset[str] = frozenset({"chessjunk", "chessjunk1", "chessjunk2", "chessjunk3"})
MARBLE_STATUE_PREFABS: frozenset[str] = frozenset(
    {
        "marblepillar",
        "marbletree",
        "statuemaxwell",
        "statueharp",
        "statue_marble",
        "statue_marble_muse",
        "statue_marble_pawn",
        "sculpture_knight",
        "sculpture_bishop",
        "sculpture_rook",
    }
)

GRAVE_MOUND_PREFABS: frozenset[str] = frozenset({"mound", "grave", "gravestone"})
GRAVE_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {"mound", "mounds", "grave", "graves", "graveyard", "gravestone"}
)

TUMBLEWEED_ENTITY_PREFABS: frozenset[str] = frozenset(
    {
        "tumbleweed",
        "tumbleweedspawner",
        "cactus",
        "oasis_cactus",
        "oasislake",
        "dragonfly",
        "lava_pond",
        "antlion",
        "houndbone",
    }
)

DESERT_LANDMARK_CATEGORIES: frozenset[str] = frozenset(
    {
        "tumbleweed",
        "tumbleweeds",
        "tumbleweed_desert",
        "desert",
        "dragonfly_desert",
        "oasis_desert",
        "oasis",
        "antlion_desert",
        "cactus",
    }
)

SHOVEL_PREFABS: frozenset[str] = frozenset({"shovel", "goldenshovel"})

COMBAT_ARMOR_PREFABS: frozenset[str] = frozenset(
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
        "armor_bramble",
        "dreadstonehat",
        "armordreadstone",
        "lunarplanthat",
        "armor_lunarplant",
        "voidclothhat",
        "armor_voidcloth",
    }
)

COMBAT_WEAPON_PREFABS: frozenset[str] = frozenset(
    {
        "hambat",
        "darksword",
        "nightsword",
        "tentaclespike",
        "ruins_bat",
        "glasscutter",
        "batbat",
        "spear_wathgrithr",
        "spear",
        "morningstar",
        "trident",
        "whip",
        "blowdart_pipe",
        "blowdart_yellow",
        "boomerang",
        "sword_lunarplant",
        "staff_lunarplant",
        "voidcloth_scythe",
        "fence_rotator",
    }
)

HEALING_FOOD_PREFABS: frozenset[str] = frozenset(
    {
        "perogies",
        "pierogi",
        "dragonpie",
        "trailmix",
        "honeyham",
        "surfnturf",
        "fishsticks",
        "flowersalad",
        "waffles",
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
        "healingsalve",
        "bandage",
        "tillweedsalve",
        "blue_cap",
        "spidergland",
    }
)

_VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})

_CHARACTER_DEFAULTS: dict[str, dict[str, float]] = {
    "wendy": {"health_max": 150.0, "sanity_max": 200.0},
    "wickerbottom": {"health_max": 150.0, "sanity_max": 250.0},
    "wilson": {"health_max": 150.0, "sanity_max": 200.0},
    "default": {"health_max": 150.0, "sanity_max": 200.0},
}

_STRUCTURE_LABELS_ZH: dict[str, str] = {
    "icebox": "冰箱",
    "firesuppressor": "雪球发射器",
    "eyeturret": "眼球炮塔",
    "telestaff": "传送法杖",
    "telebase": "传送焦点",
    "winona_catapult": "投石机",
    "winona_battery_high": "G.E.M.发电机",
    "oceantrawlerkit": "海洋拖网",
}


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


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


def _clean_lower(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().lower()
    return ""


def _normalize_ratio(raw: Any) -> float | None:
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


def _structure_gear_cost(prefab: str) -> int:
    if prefab in GEAR_COSTS:
        return GEAR_COSTS[prefab]
    return _EXTRA_GEAR_COSTS.get(prefab, 0)


def _is_known_gear_structure(prefab: str) -> bool:
    return prefab in GEAR_COSTS or prefab in _EXTRA_GEAR_COSTS


def _is_dead_obs(obs_map: dict[str, Any]) -> bool:
    buddy = _as_dict(obs_map.get("buddy"))
    return buddy.get("dead") is True or obs_map.get("dead") is True


def _is_inventory_unverified(obs_map: dict[str, Any]) -> bool:
    buddy = _as_dict(obs_map.get("buddy"))
    return (
        buddy.get("inventory_unverified") is True
        or obs_map.get("inventory_unverified") is True
    )


def _extract_identity(obs_map: dict[str, Any]) -> tuple[str, str]:
    """Return ``(slot, character)`` normalized lowercase strings."""
    buddy = _as_dict(obs_map.get("buddy"))
    slot = (
        _clean_lower(buddy.get("slot"))
        or _clean_lower(obs_map.get("slot"))
        or _clean_lower(obs_map.get("buddy_slot"))
    )
    character = (
        _clean_lower(buddy.get("character"))
        or _clean_lower(buddy.get("prefab"))
        or _clean_lower(obs_map.get("character"))
        or _clean_lower(obs_map.get("prefab"))
    )
    if not character and slot == "buddy1":
        # Conventional DST-Buddy slot1 default is Wendy only if explicitly hinted elsewhere;
        # keep empty if truly unknown so we never fabricate character identity.
        pass
    return slot, character


def _normalize_season(season: Any, obs_map: dict[str, Any], peer_map: dict[str, Any]) -> str | None:
    cleaned = _clean_lower(season)
    if cleaned in _VALID_SEASONS:
        return cleaned
    for src in (obs_map, peer_map):
        if not src:
            continue
        world = _as_dict(src.get("world"))
        for candidate in (world.get("season"), src.get("season")):
            c = _clean_lower(candidate)
            if c in _VALID_SEASONS:
                return c
    return None


def _extract_entry_durability(entry: dict[str, Any]) -> tuple[float | None, bool]:
    """Return ``(durability_ratio_or_None, usable_flag)``."""
    usable = False if entry.get("usable") is False else True
    dur: float | None = None
    for key in ("durability", "percent", "durability_percent", "condition", "finiteuses", "fuel_percent"):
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


def _extract_vital(
    obs_map: dict[str, Any],
    key: str,
    default_max: float,
) -> tuple[float | None, float | None, float]:
    """Return ``(ratio_0_1_or_None, current_or_None, max_val)``."""
    buddy = _as_dict(obs_map.get("buddy"))
    stats = _as_dict(obs_map.get("stats"))
    buddy_stats = _as_dict(buddy.get("stats"))
    max_keys = (f"{key}_max", f"max_{key}")
    pct_keys = (f"{key}_percent", f"{key}_ratio", f"{key}_pct")

    for src in (buddy, buddy_stats, stats, obs_map):
        if not src:
            continue
        explicit_max: float | None = None
        for mk in max_keys:
            if mk in src and _valid_num(src.get(mk)) and float(src[mk]) > 0.0:
                explicit_max = float(src[mk])
                break
        max_val = explicit_max if explicit_max is not None else default_max

        for pk in pct_keys:
            if pk in src and _valid_num(src.get(pk)):
                ratio = _normalize_ratio(src.get(pk))
                if ratio is not None:
                    return ratio, round(ratio * max_val, 2), max_val

        raw = src.get(key)
        if isinstance(raw, dict):
            cur = raw.get("current", raw.get("value"))
            mx = raw.get("max")
            if _valid_num(cur) and _valid_num(mx) and float(mx) > 0.0:
                mx_f = float(mx)
                cur_f = max(0.0, float(cur))
                ratio = round(max(0.0, min(1.0, cur_f / mx_f)), 4)
                return ratio, round(cur_f, 2), mx_f
            for sub_pk in ("percent", "ratio", "pct"):
                if sub_pk in raw and _valid_num(raw.get(sub_pk)):
                    ratio = _normalize_ratio(raw.get(sub_pk))
                    if ratio is not None:
                        return ratio, round(ratio * max_val, 2), max_val
            if _valid_num(cur):
                val = float(cur)
                if val <= 0.0:
                    return 0.0, 0.0, max_val
                if val <= 1.0:
                    return round(val, 4), round(val * max_val, 2), max_val
                ratio = round(max(0.0, min(1.0, val / max_val)), 4)
                return ratio, round(val, 2), max_val
        elif _valid_num(raw):
            val = float(raw)
            if val <= 0.0:
                return 0.0, 0.0, max_val
            if explicit_max is not None:
                ratio = round(max(0.0, min(1.0, val / explicit_max)), 4)
                return ratio, round(val, 2), explicit_max
            if val <= 1.0:
                return round(val, 4), round(val * default_max, 2), default_max
            ratio = round(max(0.0, min(1.0, val / default_max)), 4)
            return ratio, round(val, 2), default_max

    return None, None, default_max


def _collect_inventory_and_equipment(
    obs_map: dict[str, Any],
) -> tuple[dict[str, int], dict[str, list[tuple[float | None, bool]]], bool]:
    """Return ``(inv_counts, eq_records, inv_verified)`` for an observation."""
    if not obs_map or _is_dead_obs(obs_map):
        return {}, {}, False

    inv_verified = not _is_inventory_unverified(obs_map)
    buddy = _as_dict(obs_map.get("buddy"))
    inv_counts: dict[str, int] = {}
    eq_records: dict[str, list[tuple[float | None, bool]]] = {}

    def _ingest_container(raw: Any, *, additive: bool = True) -> None:
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _clean_lower(k)
                if not prefab:
                    continue
                if isinstance(v, dict):
                    qty = _pos_int(v.get("count", v.get("qty", v.get("amount", 1))))
                    dur, usable = _extract_entry_durability(v)
                    if qty > 0 and usable:
                        inv_counts[prefab] = (
                            (inv_counts.get(prefab, 0) + qty)
                            if additive
                            else max(inv_counts.get(prefab, 0), qty)
                        )
                    if "durability" in v or "usable" in v or "uses" in v or "percent" in v:
                        eq_records.setdefault(prefab, []).append((dur, usable))
                else:
                    qty = _pos_int(v)
                    if qty > 0:
                        inv_counts[prefab] = (
                            (inv_counts.get(prefab, 0) + qty)
                            if additive
                            else max(inv_counts.get(prefab, 0), qty)
                        )
        elif isinstance(raw, (list, tuple)):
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
                    dur, usable = _extract_entry_durability(entry)
                    if "durability" in entry or "usable" in entry or "uses" in entry or "percent" in entry:
                        eq_records.setdefault(prefab, []).append((dur, usable))
                    if not usable:
                        continue
                    qty = _pos_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
                    if qty > 0:
                        local_counts[prefab] = local_counts.get(prefab, 0) + qty
            for prefab, qty in local_counts.items():
                inv_counts[prefab] = (
                    (inv_counts.get(prefab, 0) + qty)
                    if additive
                    else max(inv_counts.get(prefab, 0), qty)
                )

    if inv_verified:
        if buddy.get("inventory") is not None:
            _ingest_container(buddy.get("inventory"), additive=True)
        elif obs_map.get("inventory") is not None:
            _ingest_container(obs_map.get("inventory"), additive=True)

        for bp_raw in (
            buddy.get("backpack_inventory"),
            buddy.get("backpack"),
            obs_map.get("backpack_inventory"),
            obs_map.get("backpack"),
        ):
            if isinstance(bp_raw, (dict, list, tuple)):
                _ingest_container(bp_raw, additive=True)

        for foods_raw in (obs_map.get("foods"), buddy.get("foods")):
            if isinstance(foods_raw, (dict, list, tuple)):
                _ingest_container(foods_raw, additive=False)

    def _ingest_equipment(raw_eq: Any) -> None:
        if isinstance(raw_eq, (list, tuple)):
            for entry in raw_eq:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    if prefab:
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    dur, usable = _extract_entry_durability(entry)
                    qty = _pos_int(entry.get("count", 1)) or 1
                    for _ in range(min(qty, 20)):
                        eq_records.setdefault(prefab, []).append((dur, usable))
        elif isinstance(raw_eq, dict):
            for _slot, val in raw_eq.items():
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab:
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name"))
                    if not prefab:
                        continue
                    dur, usable = _extract_entry_durability(val)
                    eq_records.setdefault(prefab, []).append((dur, usable))

    if obs_map.get("equipment") is not None:
        _ingest_equipment(obs_map.get("equipment"))
    elif buddy.get("equipment") is not None:
        _ingest_equipment(buddy.get("equipment"))

    for eq_src in (buddy.get("equipped"), obs_map.get("equipped")):
        if isinstance(eq_src, dict):
            for _slot, val in eq_src.items():
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab and prefab not in eq_records:
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name"))
                    if prefab and prefab not in eq_records:
                        dur, usable = _extract_entry_durability(val)
                        eq_records.setdefault(prefab, []).append((dur, usable))
        elif isinstance(eq_src, (list, tuple)):
            for val in eq_src:
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab and prefab not in eq_records:
                        eq_records.setdefault(prefab, []).append((None, True))
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name"))
                    if prefab and prefab not in eq_records:
                        dur, usable = _extract_entry_durability(val)
                        eq_records.setdefault(prefab, []).append((dur, usable))

    return inv_counts, eq_records, inv_verified


def _count_usable_prefabs(
    prefabs: frozenset[str],
    inv_counts: dict[str, int],
    eq_records: dict[str, list[tuple[float | None, bool]]],
) -> int:
    """Count total usable instances across ``prefabs``, deduplicating inv vs eq records."""
    total = 0
    for prefab in prefabs:
        records = eq_records.get(prefab, [])
        usable_in_eq = sum(1 for _dur, usable in records if usable)
        inv_qty = inv_counts.get(prefab, 0)
        extra_inv = max(0, inv_qty - len(records))
        total += usable_in_eq + extra_inv
    return total


def _parse_needed_structures(raw: Any) -> dict[str, int]:
    """Parse ``needed_structures`` into ``{structure_prefab: count}``."""
    counts: dict[str, int] = {}
    if isinstance(raw, str):
        p = _clean_lower(raw)
        if p and _is_known_gear_structure(p):
            counts[p] = 1
        return counts
    if isinstance(raw, dict):
        for k, v in raw.items():
            p = _clean_lower(k)
            if not p or not _is_known_gear_structure(p):
                continue
            qty = 1 if v is True else _pos_int(v)
            if qty > 0:
                counts[p] = counts.get(p, 0) + qty
        return counts
    if isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            if isinstance(item, str):
                p = _clean_lower(item)
                if p and _is_known_gear_structure(p):
                    counts[p] = counts.get(p, 0) + 1
            elif isinstance(item, dict):
                p = _clean_lower(item.get("prefab") or item.get("name"))
                if p and _is_known_gear_structure(p):
                    qty = _pos_int(item.get("count", 1)) or 1
                    counts[p] = counts.get(p, 0) + qty
    return counts


def _parse_existing_structures(
    explicit_existing: Any,
    obs_map: dict[str, Any],
    peer_map: dict[str, Any],
) -> dict[str, int]:
    """Merge explicit ``existing_structures`` with observed built structures."""
    explicit_counts: dict[str, int] = {}

    def _ingest_struct_collection(raw: Any, target: dict[str, int]) -> None:
        if isinstance(raw, str):
            p = _clean_lower(raw)
            if p and _is_known_gear_structure(p):
                target[p] = target.get(p, 0) + 1
        elif isinstance(raw, dict):
            for k, v in raw.items():
                p = _clean_lower(k)
                if not p or not _is_known_gear_structure(p):
                    continue
                qty = 1 if v is True else _pos_int(v)
                if qty > 0:
                    target[p] = target.get(p, 0) + qty
        elif isinstance(raw, (list, tuple, set, frozenset)):
            for item in raw:
                if isinstance(item, str):
                    p = _clean_lower(item)
                    if p and _is_known_gear_structure(p):
                        target[p] = target.get(p, 0) + 1
                elif isinstance(item, dict):
                    p = _clean_lower(item.get("prefab") or item.get("name"))
                    if p and _is_known_gear_structure(p):
                        qty = _pos_int(item.get("count", 1)) or 1
                        target[p] = target.get(p, 0) + qty

    _ingest_struct_collection(explicit_existing, explicit_counts)

    observed_counts: dict[str, int] = {}
    for src in (obs_map, peer_map):
        if not src:
            continue
        seen_ids: set[str] = set()
        src_counts: dict[str, int] = {}
        buddy = _as_dict(src.get("buddy"))
        places = _as_dict(src.get("places"))
        world = _as_dict(src.get("world"))

        views = (
            src.get("structures"),
            src.get("nearby_structures"),
            src.get("camp_structures"),
            places.get("buildings"),
            world.get("structures"),
            src.get("nearby"),
            buddy.get("nearby"),
        )
        for view in views:
            view_counts: dict[str, int] = {}
            if isinstance(view, dict):
                for k, v in view.items():
                    p = _clean_lower(k)
                    if p and _is_known_gear_structure(p):
                        qty = 1 if v is True else _pos_int(v)
                        if qty > 0:
                            view_counts[p] = view_counts.get(p, 0) + qty
            elif isinstance(view, (list, tuple)):
                for row in view:
                    if isinstance(row, str):
                        p = _clean_lower(row)
                        if p and _is_known_gear_structure(p):
                            view_counts[p] = view_counts.get(p, 0) + 1
                    elif isinstance(row, dict):
                        p = _clean_lower(row.get("prefab") or row.get("name"))
                        if not p or not _is_known_gear_structure(p):
                            continue
                        ent_id = row.get("guid") or row.get("id")
                        if ent_id is not None:
                            key_id = f"{p}:{ent_id}"
                            if key_id in seen_ids:
                                continue
                            seen_ids.add(key_id)
                            src_counts[p] = src_counts.get(p, 0) + 1
                        else:
                            qty = _pos_int(row.get("count", 1)) or 1
                            view_counts[p] = view_counts.get(p, 0) + qty
            for p, qty in view_counts.items():
                src_counts[p] = max(src_counts.get(p, 0), qty)

        for p, qty in src_counts.items():
            observed_counts[p] = max(observed_counts.get(p, 0), qty)

    merged: dict[str, int] = {}
    for p in set(explicit_counts) | set(observed_counts):
        merged[p] = max(explicit_counts.get(p, 0), observed_counts.get(p, 0))
    return merged


def _collect_nearby_entities(obs_map: dict[str, Any]) -> dict[str, int]:
    """Collect deduplicated counts of nearby entities from an observation."""
    if not obs_map:
        return {}
    buddy = _as_dict(obs_map.get("buddy"))
    seen_ids: set[str] = set()
    id_counts: dict[str, int] = {}
    anon_counts: dict[str, int] = {}

    views = (
        obs_map.get("nearby"),
        obs_map.get("nearby_entities"),
        obs_map.get("entities"),
        obs_map.get("enemies"),
        obs_map.get("hostiles"),
        obs_map.get("resources"),
        buddy.get("nearby"),
        buddy.get("nearby_entities"),
        buddy.get("entities"),
        buddy.get("enemies"),
    )

    for view in views:
        if isinstance(view, dict):
            for k, v in view.items():
                p = _clean_lower(k)
                qty = 1 if v is True else _pos_int(v)
                if p and qty > 0:
                    anon_counts[p] = max(anon_counts.get(p, 0), qty)
        elif isinstance(view, (list, tuple)):
            view_anon: dict[str, int] = {}
            for row in view:
                if isinstance(row, str):
                    p = _clean_lower(row)
                    if p:
                        view_anon[p] = view_anon.get(p, 0) + 1
                elif isinstance(row, dict):
                    p = _clean_lower(row.get("prefab") or row.get("name"))
                    if not p:
                        continue
                    ent_id = row.get("guid") or row.get("id")
                    if ent_id is not None:
                        key_id = f"{p}:{ent_id}"
                        if key_id not in seen_ids:
                            seen_ids.add(key_id)
                            id_counts[p] = id_counts.get(p, 0) + 1
                    else:
                        qty = _pos_int(row.get("count", 1)) or 1
                        view_anon[p] = view_anon.get(p, 0) + qty
            for p, qty in view_anon.items():
                anon_counts[p] = max(anon_counts.get(p, 0), qty)

    merged: dict[str, int] = {}
    for p in set(id_counts) | set(anon_counts):
        merged[p] = max(id_counts.get(p, 0), anon_counts.get(p, 0))
    return merged


def _parse_explore_landmarks(raw: Any) -> dict[str, int]:
    """Normalize ``explore_landmarks`` into ``{category_or_prefab: count}``."""
    counts: dict[str, int] = {}

    def _add(cat_raw: Any, qty: int = 1) -> None:
        cat = _clean_lower(cat_raw)
        if cat and qty > 0:
            counts[cat] = counts.get(cat, 0) + qty

    def _visit_entry(entry: Any, fallback_cat: str = "") -> None:
        if isinstance(entry, str):
            _add(entry or fallback_cat, 1)
        elif isinstance(entry, dict):
            cat = (
                _clean_lower(entry.get("category"))
                or _clean_lower(entry.get("type"))
                or _clean_lower(entry.get("prefab"))
                or _clean_lower(entry.get("name"))
                or fallback_cat
            )
            qty = _pos_int(entry.get("count", 1)) or 1
            if cat:
                _add(cat, qty)

    if isinstance(raw, str):
        _add(raw, 1)
    elif isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            _visit_entry(item)
    elif isinstance(raw, dict):
        if isinstance(raw.get("landmarks"), (list, tuple, dict, set, frozenset)):
            return _parse_explore_landmarks(raw.get("landmarks"))
        for key, val in raw.items():
            cat = _clean_lower(key)
            if isinstance(val, (list, tuple, set, frozenset)):
                if not val:
                    continue
                for item in val:
                    _visit_entry(item, fallback_cat=cat)
            elif isinstance(val, dict):
                _visit_entry(val, fallback_cat=cat)
            elif val is True:
                _add(cat, 1)
            else:
                qty = _pos_int(val)
                if qty > 0:
                    _add(cat, qty)
    return counts


def _sum_prefabs(counts: dict[str, int], prefabs: frozenset[str]) -> int:
    return sum(counts.get(p, 0) for p in prefabs)


def _detect_wendy_slot(
    obs_slot: str,
    obs_char: str,
    peer_slot: str,
    peer_char: str,
) -> str | None:
    """Return the slot running Wendy (or ``'buddy1'`` if Wendy is identified)."""
    if obs_char == "wendy":
        return obs_slot or "buddy1"
    if peer_char == "wendy":
        return peer_slot or "buddy1"
    if obs_slot == "buddy1" and obs_char in ("", "wendy"):
        return "buddy1"
    if peer_slot == "buddy1" and peer_char in ("", "wendy"):
        return "buddy1"
    return None


# ---------------------------------------------------------------------------
# Core Public API
# ---------------------------------------------------------------------------


def evaluate_gear_plan(
    obs: Any,
    peer_obs: Any = None,
    *,
    needed_structures: Any = ("icebox", "firesuppressor"),
    existing_structures: Any = None,
    explore_landmarks: Any = None,
    season: Any = None,
) -> dict[str, Any]:
    """Evaluate verified gear inventory, safety gates, and optimal gear acquisition strategy.

    Pure, deterministic, zero-I/O, zero-mutation planner.
    """
    obs_map = _as_dict(obs)
    peer_map = _as_dict(peer_obs)

    obs_slot, obs_char = _extract_identity(obs_map)
    peer_slot, peer_char = _extract_identity(peer_map)
    wendy_slot = _detect_wendy_slot(obs_slot, obs_char, peer_slot, peer_char)
    resolved_season = _normalize_season(season, obs_map, peer_map)

    char_defaults = _CHARACTER_DEFAULTS.get(obs_char, _CHARACTER_DEFAULTS["default"])
    health_ratio, _health_cur, _health_max = _extract_vital(
        obs_map, "health", char_defaults["health_max"]
    )
    sanity_ratio, sanity_cur, sanity_max = _extract_vital(
        obs_map, "sanity", char_defaults["sanity_max"]
    )

    own_inv, own_eq, own_inv_verified = _collect_inventory_and_equipment(obs_map)
    peer_inv, peer_eq, peer_inv_verified = _collect_inventory_and_equipment(peer_map)

    own_gears = own_inv.get("gears", 0) if own_inv_verified else 0
    peer_gears = peer_inv.get("gears", 0) if peer_inv_verified else 0
    gears_owned = own_gears + peer_gears

    # Demand calculation: needed_structures minus existing/observed structures
    needed_counts = _parse_needed_structures(needed_structures)
    existing_counts = _parse_existing_structures(existing_structures, obs_map, peer_map)

    remaining_structure_counts: dict[str, int] = {}
    remaining_structures: list[str] = []
    gears_needed = 0
    for prefab, req_qty in needed_counts.items():
        have_qty = existing_counts.get(prefab, 0)
        rem = max(0, req_qty - have_qty)
        if rem > 0:
            remaining_structure_counts[prefab] = rem
            remaining_structures.extend([prefab] * rem)
            gears_needed += _structure_gear_cost(prefab) * rem

    built_structures = sorted(k for k, v in existing_counts.items() if v > 0)
    gear_deficit = max(0, gears_needed - gears_owned)

    # Capabilities audit (active actor)
    armor_count = _count_usable_prefabs(COMBAT_ARMOR_PREFABS, own_inv, own_eq)
    weapon_count = _count_usable_prefabs(COMBAT_WEAPON_PREFABS, own_inv, own_eq)
    healing_food_count = _count_usable_prefabs(HEALING_FOOD_PREFABS, own_inv, own_eq)
    shovel_count = _count_usable_prefabs(SHOVEL_PREFABS, own_inv, own_eq)
    peer_shovel_count = _count_usable_prefabs(SHOVEL_PREFABS, peer_inv, peer_eq)

    has_armor = armor_count > 0
    has_weapon = weapon_count > 0
    has_healing_food = healing_food_count > 0
    has_shovel = shovel_count > 0

    # Observe environment (nearby entities + explore_landmarks)
    own_nearby = _collect_nearby_entities(obs_map)
    peer_nearby = _collect_nearby_entities(peer_map)
    combined_nearby: dict[str, int] = {}
    for p in set(own_nearby) | set(peer_nearby):
        combined_nearby[p] = max(own_nearby.get(p, 0), peer_nearby.get(p, 0))

    landmarks = _parse_explore_landmarks(explore_landmarks)

    rooks_nearby = _sum_prefabs(combined_nearby, ROOK_PREFABS)
    knights_nearby = _sum_prefabs(combined_nearby, KNIGHT_PREFABS)
    bishops_nearby = _sum_prefabs(combined_nearby, BISHOP_PREFABS)
    chessjunk_nearby = _sum_prefabs(combined_nearby, CHESSJUNK_PREFABS)
    marble_statues_nearby = _sum_prefabs(combined_nearby, MARBLE_STATUE_PREFABS)
    mounds_nearby = _sum_prefabs(combined_nearby, GRAVE_MOUND_PREFABS)
    tumbleweeds_nearby = _sum_prefabs(combined_nearby, TUMBLEWEED_ENTITY_PREFABS)

    rooks_lm = _sum_prefabs(landmarks, ROOK_PREFABS)
    knights_lm = _sum_prefabs(landmarks, KNIGHT_PREFABS)
    bishops_lm = _sum_prefabs(landmarks, BISHOP_PREFABS)
    chessjunk_lm = _sum_prefabs(landmarks, CHESSJUNK_PREFABS)
    mounds_lm = _sum_prefabs(landmarks, GRAVE_LANDMARK_CATEGORIES)
    desert_lm = _sum_prefabs(landmarks, DESERT_LANDMARK_CATEGORIES)

    rooks_total = rooks_nearby + rooks_lm
    knights_total = knights_nearby + knights_lm
    bishops_total = bishops_nearby + bishops_lm
    chessjunk_total = chessjunk_nearby + chessjunk_lm
    mounds_total = mounds_nearby + mounds_lm

    rook_cheese_nearby = rooks_nearby > 0 and (
        knights_nearby > 0 or bishops_nearby > 0 or chessjunk_nearby > 0
    )
    rook_cheese_landmark = rooks_total > 0 and (
        knights_total > 0 or bishops_total > 0 or chessjunk_total > 0
    )
    rook_cheese_opportunity = rook_cheese_nearby or rook_cheese_landmark
    desert_available = tumbleweeds_nearby > 0 or desert_lm > 0
    mound_available = mounds_total > 0

    # Safety gates
    bishop_health_ok = health_ratio is not None and health_ratio >= BISHOP_MIN_HEALTH_RATIO
    knight_health_ok = health_ratio is None or health_ratio >= KNIGHT_MIN_HEALTH_RATIO
    rook_solo_health_ok = health_ratio is None or health_ratio >= ROOK_SOLO_MIN_HEALTH_RATIO

    bishop_combat_ready = bool(
        has_armor and has_weapon and bishop_health_ok and has_healing_food
    )
    knight_combat_ready = bool(has_armor and has_weapon and knight_health_ok)
    rook_solo_ready = bool(has_armor and has_weapon and rook_solo_health_ok)
    rook_cheese_ready = bool(rook_cheese_opportunity and has_armor)

    grave_sanity_ok = sanity_ratio is not None and sanity_ratio >= GRAVE_DIG_MIN_SANITY_RATIO
    grave_digging_allowed = bool(mound_available and grave_sanity_ok and has_shovel)

    max_safe_graves = 0
    if grave_sanity_ok and sanity_cur is not None and sanity_max > 0.0:
        sanity_floor = GRAVE_DIG_MIN_SANITY_RATIO * sanity_max
        margin = sanity_cur - sanity_floor
        max_safe_graves = max(1, int(margin // GRAVE_DIG_SANITY_COST)) if margin >= 0.0 else 0

    warnings: list[str] = []
    missing_gear: list[str] = []
    recommended_actions: list[str] = []
    recommended_actor: str | None = None

    if obs_map and not _is_dead_obs(obs_map) and not own_inv_verified:
        warnings.append("主角色背包未核验(inventory_unverified)，未计入其携带齿轮")
    if peer_map and not _is_dead_obs(peer_map) and not peer_inv_verified:
        warnings.append("队友背包未核验(inventory_unverified)，未计入其携带齿轮")
    if obs_map and _is_dead_obs(obs_map):
        warnings.append("当前角色处于死亡状态，需先复活再获取齿轮")

    is_dead = bool(obs_map and _is_dead_obs(obs_map))

    # Helper for bishop missing gear list
    def _bishop_missing() -> list[str]:
        miss: list[str] = []
        if not has_armor:
            miss.append("armor")
        if not has_weapon:
            miss.append("weapon")
        if not bishop_health_ok:
            miss.append("health>=75%")
        if not has_healing_food:
            miss.append("healing_food")
        return miss

    def _knight_missing() -> list[str]:
        miss: list[str] = []
        if not has_armor:
            miss.append("armor")
        if not has_weapon:
            miss.append("weapon")
        if not knight_health_ok:
            miss.append("health>=50%")
        return miss

    # ------------------------------------------------------------------
    # Strategy Selection
    # ------------------------------------------------------------------
    strategy: str
    ready_to_execute: bool

    if gear_deficit == 0:
        strategy = "sufficient"
        ready_to_execute = True
        if remaining_structures:
            struct_names = "、".join(
                _STRUCTURE_LABELS_ZH.get(s, s) for s in remaining_structures
            )
            if peer_gears > 0 and own_gears < gears_needed:
                recommended_actions.append(
                    f"先向队友汇合凑齐齿轮（己方{own_gears}+队友{peer_gears}={gears_owned}），再建造{struct_names}"
                )
            else:
                recommended_actions.append(
                    f"现有齿轮已满足需求（{gears_owned}/{gears_needed}），直接建造{struct_names}"
                )
        else:
            recommended_actions.append("目标齿轮建筑均已建成，当前无需额外获取齿轮")

    elif is_dead:
        strategy = "prepare_combat_gear"
        ready_to_execute = False
        missing_gear = ["revive"]
        recommended_actions.append("先通过绚丽之门、救赎之心或试金石复活，再执行齿轮获取计划")

    elif rook_cheese_nearby and has_armor:
        strategy = "rook_charge_cheese"
        ready_to_execute = True
        bonus_marble = (
            "并顺路撞碎附近大理石雕像白嫖大理石"
            if marble_statues_nearby > 0
            else "顺路可引撞大理石雕像/棋子废墟"
        )
        recommended_actions.append(
            f"穿戴护甲拉仇恨引诱发条战车(rook)冲撞发条骑士/主教，零武器损耗白嫖齿轮，{bonus_marble}"
        )
        recommended_actions.append("冲撞前横向侧移躲避战车路径，战车撞毁目标后及时拾取掉落齿轮")
        if bishops_nearby > 0 and not bishop_health_ok:
            warnings.append("场上有发条主教(bishop)必中远程魔法，请优先用战车冲撞击杀主教并保持满甲")

    elif desert_available:
        strategy = "tumbleweed_desert"
        ready_to_execute = True
        recommended_actor = wendy_slot or "buddy1"
        recommended_actions.append(
            f"优先派遣温蒂({recommended_actor})前往龙蝇/绿洲沙漠零战斗采风滚草（~1%概率出齿轮，副产草/树枝/宝石）"
        )
        recommended_actions.append("保持零战斗游走收集，凑够缺口齿轮后立即回营建造目标设施")
        if resolved_season == "summer":
            warnings.append("夏季绿洲沙漠存在沙尘暴且高温过热，优先选择龙蝇沙漠或备好沙漠护目镜与隔热装备")
        if rook_cheese_opportunity and not has_armor:
            warnings.append("发现战车+发条组合但缺少护甲，已优先改用沙漠风滚草零战斗路线")

    elif rook_cheese_landmark and has_armor:
        strategy = "rook_charge_cheese"
        ready_to_execute = True
        recommended_actions.append(
            "前往已探明发条区，穿戴护甲引诱发条战车(rook)冲撞骑士/主教，零武器损耗白嫖齿轮与大理石"
        )
        if bishops_total > 0 and not bishop_health_ok:
            warnings.append("目标发条区包含主教(bishop)，切勿与其站桩对拼，利用战车冲撞清除")

    elif grave_digging_allowed:
        strategy = "grave_digging"
        ready_to_execute = True
        recommended_actor = wendy_slot or "buddy1"
        recommended_actions.append(
            f"使用铲子挖掘附近坟堆(mound)获取齿轮（每挖1座-10理智，当前安全上限约{max_safe_graves}座）"
        )
        recommended_actions.append(
            f"建议由温蒂({recommended_actor})配合阿比盖尔(Abigail)速清可能刷出的幽灵(ghost)"
        )
        if sanity_ratio is not None and sanity_ratio < GRAVE_DIG_COMFORT_SANITY_RATIO:
            warnings.append(
                f"当前理智仅{int(round(sanity_ratio * 100))}%，挖坟每座扣10理智，低于45%必须立即停手"
            )

    elif (
        (bishops_total > 0 or knights_total > 0 or rooks_total > 0)
        and (
            (bishops_total > 0 and bishop_combat_ready)
            or (bishops_total == 0 and knights_total > 0 and knight_combat_ready)
            or (bishops_total == 0 and knights_total == 0 and rooks_total > 0 and rook_solo_ready)
        )
    ):
        strategy = "clockwork_combat"
        ready_to_execute = True
        if bishops_total > 0:
            recommended_actions.append(
                "已满足主教严苛开战门槛（护甲+武器+血量>=75%+回血食物），穿满甲贴身速杀发条主教(bishop)并及时吃回血食物"
            )
            if knights_total > 0:
                recommended_actions.append("优先击杀必中远程主教，再走位风筝发条骑士(knight)（打2走1）")
        elif knights_total > 0:
            recommended_actions.append(
                "穿戴护甲与武器走位风筝发条骑士(knight)（引出攻击后打2退1），击杀拾取2个齿轮"
            )
        else:
            recommended_actions.append(
                "穿戴护甲与武器侧闪发条战车(rook)冲撞后反打，击杀拾取2个齿轮"
            )

    elif bishops_total > 0 or knights_total > 0 or rooks_total > 0:
        # Clockworks are present, but safety prerequisites are NOT met!
        strategy = "prepare_combat_gear"
        ready_to_execute = False

        if rook_cheese_opportunity and not has_armor:
            missing_gear = ["armor"]
            warnings.append("发现战车+发条组合可触发战车撞毁白嫖，但缺少护甲，严禁无甲引怪")
            recommended_actions.append(
                "先制作猪皮头盔(footballhat)或木甲(armorwood)，再引诱战车(rook)冲撞骑士/主教白嫖齿轮"
            )
        elif bishops_total > 0:
            missing_gear = _bishop_missing()
            warnings.append(
                "发条主教(bishop)拥有必中远程魔法攻击，严禁在缺少护甲/武器/血量<75%/无回血食物时开战"
            )
            recommended_actions.append(
                "先补齐护甲(猪皮帽/木甲)、武器(火腿棒/长矛)、回血食物(饺子/火龙果派)并将血量回满至>=75%，或改去沙漠采风滚草"
            )
        elif knights_total > 0:
            missing_gear = _knight_missing()
            warnings.append("面对发条骑士(knight)装备/血量未达标，禁止无甲或徒手硬拼")
            recommended_actions.append(
                "先制作护甲(footballhat/armorwood)与武器(hambat/spear)，或转去沙漠零战斗采风滚草"
            )
        else:
            if not has_armor:
                missing_gear.append("armor")
            if not has_weapon:
                missing_gear.append("weapon")
            if not rook_solo_health_ok:
                missing_gear.append("health>=60%")
            warnings.append("发条战车(rook)冲撞伤害高，未备齐护甲武器前禁止正面迎战")
            recommended_actions.append(
                "先准备护甲与武器，或寻找龙蝇/绿洲沙漠风滚草零战斗获取齿轮"
            )

    else:
        # Zero-combat safest fallback when unarmed or no clockwork/ready grave observed
        strategy = "tumbleweed_desert"
        ready_to_execute = True
        recommended_actor = wendy_slot or "buddy1"
        if mound_available:
            if not grave_sanity_ok:
                if sanity_ratio is None:
                    warnings.append("理智状态未核验，禁止挖坟（每坟-10理智且有幽灵风险）")
                else:
                    warnings.append(
                        f"理智仅{int(round(sanity_ratio * 100))}%<45%，严格禁止挖坟（每坟-10理智+幽灵风险），已切换沙漠风滚草路线"
                    )
            elif not has_shovel:
                warnings.append("附近有坟堆(mound)但缺少铲子(shovel)，当前改走零战斗沙漠风滚草路线")
                if peer_shovel_count > 0:
                    recommended_actions.append("也可向队友借用铲子后再评估挖坟（需保持理智>=45%）")

        recommended_actions.insert(
            0,
            f"无须战斗，优先派遣温蒂({recommended_actor})探索并前往龙蝇/绿洲沙漠采风滚草（~1%齿轮+草/树枝/宝石，零战斗最安全）",
        )
        if not has_armor and not has_weapon:
            recommended_actions.append("当前徒手无甲，严禁主动挑衅发条怪；先靠风滚草零战斗过渡或回家补护甲")
        if resolved_season == "summer":
            warnings.append("夏季前往沙漠注意防暑降温；绿洲沙漠沙尘暴需佩戴沙漠护目镜")

    # Add grave sanity block warning if mound was observed with low sanity even on another strategy
    if mound_available and not grave_sanity_ok and strategy != "sufficient":
        san_warn_present = any("挖坟" in w for w in warnings)
        if not san_warn_present:
            if sanity_ratio is None:
                warnings.append("附近虽有坟堆但理智未核验，禁止贸然挖坟")
            else:
                warnings.append(
                    f"附近虽有坟堆但理智{int(round(sanity_ratio * 100))}%<45%，禁止挖坟（-10理智/座）"
                )

    # Build concise summary lines
    strat_label = STRATEGY_LABELS_ZH.get(strategy, strategy)
    status_tag = "可执行" if ready_to_execute else "未就绪"
    summary_lines: list[str] = [
        f"齿轮需求: 持有{gears_owned}（己方{own_gears}+队友{peer_gears}）/ 需要{gears_needed}（缺{gear_deficit}）| 策略: {strat_label} [{status_tag}]"
    ]
    if missing_gear:
        summary_lines.append(f"缺失条件: {', '.join(missing_gear)}")
    if recommended_actions:
        summary_lines.append(f"建议: {recommended_actions[0]}")
    if warnings:
        summary_lines.append(f"警戒: {warnings[0]}")

    return {
        "gears_owned": gears_owned,
        "own_gears": own_gears,
        "peer_gears": peer_gears,
        "gears_needed": gears_needed,
        "gear_deficit": gear_deficit,
        "remaining_structures": remaining_structures,
        "built_structures": built_structures,
        "strategy": strategy,
        "ready_to_execute": ready_to_execute,
        "missing_gear": missing_gear,
        "warnings": warnings,
        "recommended_actions": recommended_actions,
        "recommended_actor": recommended_actor,
        "summary_lines": summary_lines,
        "season": resolved_season,
        "source_safety_ranking": list(SOURCE_SAFETY_RANK),
        "safety_checks": {
            "health_ratio": health_ratio,
            "sanity_ratio": sanity_ratio,
            "has_armor": has_armor,
            "has_weapon": has_weapon,
            "has_healing_food": has_healing_food,
            "has_shovel": has_shovel,
            "bishop_combat_ready": bishop_combat_ready,
            "knight_combat_ready": knight_combat_ready,
            "rook_cheese_ready": rook_cheese_ready,
            "grave_digging_allowed": grave_digging_allowed,
            "max_safe_graves": max_safe_graves,
        },
        "observed_sources": {
            "rook": rooks_total,
            "knight": knights_total,
            "bishop": bishops_total,
            "chessjunk": chessjunk_total,
            "marble_statues": marble_statues_nearby,
            "mounds": mounds_total,
            "tumbleweeds": tumbleweeds_nearby,
            "desert_available": desert_available,
            "rook_cheese_opportunity": rook_cheese_opportunity,
        },
    }


def format_clockwork_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese brief from ``evaluate_gear_plan`` output."""
    if not isinstance(plan, dict) or not plan:
        return "【齿轮规划】数据异常，暂无法生成齿轮获取建议。"

    owned = _pos_int(plan.get("gears_owned"))
    needed = _pos_int(plan.get("gears_needed"))
    deficit = _pos_int(plan.get("gear_deficit"))
    strategy = _clean_lower(plan.get("strategy")) or "unknown"
    strat_label = STRATEGY_LABELS_ZH.get(strategy, strategy)
    ready = plan.get("ready_to_execute") is True
    ready_tag = "可执行" if ready else "未就绪"

    lines: list[str] = [
        f"【齿轮规划】齿轮 {owned}/{needed}（缺 {deficit}）| 策略：{strat_label}（{ready_tag}）"
    ]

    missing = [str(m).strip() for m in _as_list(plan.get("missing_gear")) if isinstance(m, str) and m.strip()]
    actions = [str(a).strip() for a in _as_list(plan.get("recommended_actions")) if isinstance(a, str) and a.strip()]
    warnings = [str(w).strip() for w in _as_list(plan.get("warnings")) if isinstance(w, str) and w.strip()]

    if missing:
        lines.append(f"缺口：{', '.join(missing)}" + (f" | {actions[0]}" if actions else ""))
    elif actions:
        lines.append(f"行动：{actions[0]}")

    if warnings:
        lines.append(f"警告：{warnings[0]}")

    return "\n".join(lines[:3])
