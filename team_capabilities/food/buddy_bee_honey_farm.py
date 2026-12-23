"""Pure, deterministic DST beebox placement, safe harvesting, and honey supply planner.

Read-only, zero-I/O, zero-network, zero-mutation module for DST-Buddy:
1. Authentic DST Beebox Rules:
   - ``BEEBOX_RECIPE = {"boards": 2, "honeycomb": 1, "bee": 4}`` (requires
     ``bugnet`` to catch 4 live ``bee``s and smashing a wild ``beehive`` for
     ``honeycomb``).
   - **Spring Red-Bee Placement Rule**: ``BEEBOX_MIN_CAMP_OFFSET = 26.0``,
     ``BEEBOX_MAX_CAMP_OFFSET = 42.0`` — NEVER place ``beebox`` ``< 24`` units
     from ``camp_anchor`` because in Spring ALL bees turn hostile (red) and
     swarm camp! Needs ``>= 6`` nearby ``flower``s for fast honey production.
2. Safe Harvesting & Character Guards:
   - ``beehat`` (80% bee damage reduction; ``8 silk + 1 rope``) is strongly
     required for daytime and Spring harvests.
   - Winter: bees stay dormant (no new honey production, safe to harvest
     leftover full/ready boxes without ``beehat``).
   - Wendy caution: set Abigail to ``soothe`` near own ``beebox``es so Abigail
     does not slaughter own worker bees!
3. Honey Supply Routing:
   - Prioritizes ``bandage`` (``1 papyrus + 2 honey``, ``+30 HP``) when health
     items are scarce, ``taffy`` (``3 honey + filler``, ``+15 sanity``) when
     sanity is low, and ``honeyham`` (``honey + >1.5 meat``, ``+75 hunger /
     +30 HP``) for winter sustain.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import math
from typing import Any

# ---------------------------------------------------------------------------
# Public Authentic DST Constants
# ---------------------------------------------------------------------------

BEEBOX_RECIPE: dict[str, int] = {
    "boards": 2,
    "honeycomb": 1,
    "bee": 4,
}

BEEHAT_RECIPE: dict[str, int] = {
    "silk": 8,
    "rope": 1,
}

BUGNET_RECIPE: dict[str, int] = {
    "twigs": 4,
    "silk": 2,
    "rope": 1,
}

BANDAGE_RECIPE: dict[str, int] = {
    "papyrus": 1,
    "honey": 2,
}

TAFFY_HONEY_COST: int = 3
HONEYHAM_HONEY_COST: int = 1
HONEYHAM_MIN_MEAT_VALUE: float = 1.5  # Strictly greater than 1.5 in DST crockpot
BEEHAT_DAMAGE_REDUCTION: float = 0.80

BEEBOX_MIN_CAMP_OFFSET: float = 26.0
BEEBOX_MAX_CAMP_OFFSET: float = 42.0
BEEBOX_DEFAULT_CAMP_OFFSET: float = 32.0
BEEBOX_TOO_CLOSE_TO_CAMP_DISTANCE: float = 24.0
BEEBOX_MIN_FLOWERS: int = 6
BEEBOX_HARVEST_READY_HONEY: int = 4
BEEBOX_FULL_HONEY: int = 6
BEEBOX_CAP_MIN: int = 2
BEEBOX_CAP_MAX: int = 4
BEEBOX_GRID_SPACING: float = 3.2

SUPPORTED_STAGES: tuple[str, ...] = (
    "harvest_ready",
    "need_beehat",
    "plant_flowers",
    "build_beebox",
    "winter_dormant",
    "spring_caution",
    "stable",
)

# Clearance & geometry parameters
_BOARDS_LOG_COST: int = 4
_ROPE_CUTGRASS_COST: int = 3
_PAPYRUS_REEDS_COST: int = 4
_HAZARD_BUFFER: float = 4.0
_RELAXED_HAZARD_BUFFER: float = 1.0
_STRUCTURE_CLEARANCE: float = 4.5
_RELAXED_STRUCTURE_CLEARANCE: float = 2.5
_CLEARANCE_SCORE_CAP: float = 24.0
_EPS: float = 1e-6

_CANDIDATE_RADII: tuple[float, ...] = (
    BEEBOX_DEFAULT_CAMP_OFFSET,
    30.0,
    34.0,
    28.0,
    36.0,
    26.5,
    38.0,
    40.0,
    41.5,
)
_CANDIDATE_ANGLE_STEPS: int = 36

_SEASON_ALIASES: dict[str, str] = {
    "autumn": "autumn",
    "fall": "autumn",
    "秋": "autumn",
    "秋季": "autumn",
    "winter": "winter",
    "冬": "winter",
    "冬季": "winter",
    "spring": "spring",
    "春": "spring",
    "春季": "spring",
    "summer": "summer",
    "夏": "summer",
    "夏季": "summer",
}

_PHASE_ALIASES: dict[str, str] = {
    "day": "day",
    "daytime": "day",
    "白天": "day",
    "dusk": "dusk",
    "黄昏": "dusk",
    "night": "night",
    "夜晚": "night",
    "黑夜": "night",
}

_SOOTHED_ABIGAIL_STATES: frozenset[str] = frozenset({
    "soothe",
    "soothed",
    "calm",
    "defensive",
    "passive",
    "peaceful",
    "安抚",
})

_DISMISSED_ABIGAIL_STATES: frozenset[str] = frozenset({
    "dismissed",
    "unsummoned",
    "inactive",
    "none",
    "off",
})

_FLOWER_PREFABS: frozenset[str] = frozenset({
    "flower",
    "flower_rose",
    "flower_planted",
    "planted_flower",
})

_HEALING_ITEM_PREFABS: frozenset[str] = frozenset({
    "bandage",
    "healingsalve",
    "perogies",
    "pierogi",
    "honeyham",
    "trailmix",
    "jellybean",
    "spidergland",
    "butterflywings",
    "blue_cap",
    "mosquito_sack",
    "mosquitosack",
})

_FULL_MEAT_PREFABS: frozenset[str] = frozenset({
    "meat",
    "cookedmeat",
    "meat_dried",
    "fishmeat",
    "fishmeat_cooked",
    "plantmeat",
    "plantmeat_cooked",
    "trunk_summer",
    "trunk_winter",
    "trunk_cooked",
})

_MONSTER_MEAT_PREFABS: frozenset[str] = frozenset({
    "monstermeat",
    "cookedmonstermeat",
    "monstermeat_dried",
})

_HALF_MEAT_PREFABS: frozenset[str] = frozenset({
    "smallmeat",
    "cookedsmallmeat",
    "smallmeat_dried",
    "drumstick",
    "drumstick_cooked",
    "froglegs",
    "froglegs_cooked",
    "batwing",
    "batwing_cooked",
    "pondfish",
    "fish",
    "fish_cooked",
    "fishmeat_small",
    "fishmeat_small_cooked",
    "eel",
    "eel_cooked",
    "pondeel",
    "barnacle",
    "barnacle_cooked",
})

_TAFFY_FILLER_PREFABS: frozenset[str] = frozenset({
    "honey",
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "ice",
    "carrot",
    "carrot_cooked",
    "red_cap",
    "green_cap",
    "blue_cap",
    "twigs",
    "butterflywings",
    "petals",
    "corn",
    "tomato",
    "potato",
    "pumpkin",
    "watermelon",
    "dragonfruit",
    "pomegranate",
    "eggplant",
    "cactus_meat",
    "kelp",
    "bird_egg",
    "bird_egg_cooked",
})

_ITEM_ALIASES: dict[str, str] = {
    "beebox": "beebox",
    "bee_box": "beebox",
    "beehat": "beehat",
    "bee_hat": "beehat",
    "beekeeper_hat": "beehat",
    "bugnet": "bugnet",
    "bug_net": "bugnet",
    "honeycomb": "honeycomb",
    "honey_comb": "honeycomb",
    "boards": "boards",
    "board": "boards",
    "log": "log",
    "logs": "log",
    "bee": "bee",
    "bees": "bee",
    "honey": "honey",
    "papyrus": "papyrus",
    "reeds": "reeds",
    "cutreeds": "reeds",
    "silk": "silk",
    "rope": "rope",
    "cutgrass": "cutgrass",
    "grass": "cutgrass",
    "twigs": "twigs",
    "twig": "twigs",
    "bandage": "bandage",
    "honey_poultice": "bandage",
    "pierogi": "perogies",
    "perogies": "perogies",
    "butterfly": "butterfly",
}

_STAGE_LABELS_ZH: dict[str, str] = {
    "harvest_ready": "可安全采蜜",
    "need_beehat": "缺蜂帽禁强采",
    "plant_flowers": "补种花朵促产",
    "build_beebox": "安全偏置建箱",
    "winter_dormant": "冬季休眠停产",
    "spring_caution": "春季红蜂警戒",
    "stable": "蜂场稳定运行",
}

_ROUTING_LABELS_ZH: dict[str, str] = {
    "bandage": "蜂蜜药膏(bandage,+30血)",
    "taffy": "太妃糖(taffy,+15理智)",
    "honeyham": "蜜汁火腿(honeyham,+75饥饿/+30血)",
    "stockpile": "囤积备用",
}

_MATERIAL_LABELS_ZH: dict[str, str] = {
    "boards": "木板",
    "honeycomb": "蜂巢",
    "bee": "活蜜蜂",
    "silk": "蜘蛛丝",
    "rope": "草绳",
    "twigs": "树枝",
    "papyrus": "莎草纸",
    "honey": "蜂蜜",
    "meat": "肉度(>1.5)",
}


# ---------------------------------------------------------------------------
# Pure Parsing & Geometry Helpers
# ---------------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _round_coord(value: float) -> float:
    rounded = round(float(value), 3)
    return 0.0 if rounded == 0.0 else rounded


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_sequence(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _clean_str(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().lower()
    return ""


def _non_neg_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float) and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _normalize_ratio(value: Any) -> float | None:
    if not _is_finite_number(value):
        return None
    val = float(value)
    if val < 0.0:
        return 0.0
    if val <= 1.0:
        return val
    if val <= 100.0:
        return val / 100.0
    return 1.0


def _parse_point(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, Mapping):
        if _is_finite_number(raw.get("x")) and _is_finite_number(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        for nested_key in ("position", "pos", "center", "anchor"):
            nested = raw.get(nested_key)
            if nested is not None and nested is not raw:
                pt = _parse_point(nested)
                if pt is not None:
                    return pt
        return None
    if isinstance(raw, (tuple, list)) and len(raw) == 2:
        if _is_finite_number(raw[0]) and _is_finite_number(raw[1]):
            return (float(raw[0]), float(raw[1]))
    return None


def _normalize_item_key(raw: Any) -> str:
    cleaned = _clean_str(raw)
    if not cleaned:
        return ""
    return _ITEM_ALIASES.get(cleaned, cleaned)


def _normalize_season(explicit: Any, obs: Mapping[str, Any], peer_obs: Mapping[str, Any]) -> str:
    candidates = (
        explicit,
        _as_mapping(obs.get("world")).get("season"),
        obs.get("season"),
        _as_mapping(peer_obs.get("world")).get("season"),
        peer_obs.get("season"),
    )
    for raw in candidates:
        cleaned = _clean_str(raw)
        if cleaned in _SEASON_ALIASES:
            return _SEASON_ALIASES[cleaned]
    return "autumn"


def _normalize_phase(obs: Mapping[str, Any], peer_obs: Mapping[str, Any]) -> str:
    world = _as_mapping(obs.get("world"))
    peer_world = _as_mapping(peer_obs.get("world"))
    for raw in (
        world.get("phase"),
        world.get("time_of_day"),
        obs.get("phase"),
        obs.get("time_of_day"),
        peer_world.get("phase"),
        peer_obs.get("phase"),
    ):
        cleaned = _clean_str(raw)
        if cleaned in _PHASE_ALIASES:
            return _PHASE_ALIASES[cleaned]
    if world.get("is_night") is True or obs.get("is_night") is True:
        return "night"
    if world.get("is_dusk") is True or obs.get("is_dusk") is True:
        return "dusk"
    return "day"


def _normalize_day(obs: Mapping[str, Any], peer_obs: Mapping[str, Any]) -> int:
    world = _as_mapping(obs.get("world"))
    peer_world = _as_mapping(peer_obs.get("world"))
    for raw in (
        world.get("day"),
        obs.get("day"),
        peer_world.get("day"),
        peer_obs.get("day"),
    ):
        if _is_finite_number(raw):
            return max(1, int(float(raw)))
    for raw_cycles in (world.get("cycles"), obs.get("cycles")):
        if _is_finite_number(raw_cycles):
            return max(1, int(float(raw_cycles)) + 1)
    return 1


def _extract_vital_ratio(
    obs: Mapping[str, Any],
    val_key: str,
    max_key: str,
    pct_keys: tuple[str, ...],
    default_max: float,
) -> float | None:
    containers = (
        _as_mapping(obs.get("buddy")),
        _as_mapping(obs.get("vitals")),
        obs,
    )
    for box in containers:
        if not box:
            continue
        for pk in pct_keys:
            if pk in box:
                ratio = _normalize_ratio(box.get(pk))
                if ratio is not None:
                    return ratio
        raw_val = box.get(val_key)
        if isinstance(raw_val, Mapping):
            cur = raw_val.get("current", raw_val.get("value"))
            mx = raw_val.get("max", default_max)
            pct = raw_val.get("pct", raw_val.get("percent", raw_val.get("ratio")))
            if pct is not None:
                ratio = _normalize_ratio(pct)
                if ratio is not None:
                    return ratio
            if _is_finite_number(cur):
                max_v = float(mx) if _is_finite_number(mx) and float(mx) > 0.0 else default_max
                return max(0.0, min(1.0, float(cur) / max_v))
        elif _is_finite_number(raw_val):
            cur_f = float(raw_val)
            raw_max = box.get(max_key)
            if _is_finite_number(raw_max) and float(raw_max) > 0.0:
                return max(0.0, min(1.0, cur_f / float(raw_max)))
            if 0.0 <= cur_f <= 1.0 and max_key not in box:
                return cur_f
            return max(0.0, min(1.0, cur_f / default_max))
    return None


def _parse_inventory_from_obs(obs: Mapping[str, Any]) -> tuple[Counter[str], set[str]]:
    """Extract carried inventory counts and equipped prefab names from one obs."""
    counts: Counter[str] = Counter()
    equipped: set[str] = set()
    if not obs:
        return counts, equipped

    buddy = _as_mapping(obs.get("buddy"))
    raw_inv = buddy.get("inventory") if "inventory" in buddy else obs.get("inventory")
    if isinstance(raw_inv, Mapping):
        for k, v in raw_inv.items():
            key = _normalize_item_key(k)
            qty = _non_neg_int(v)
            if key and qty > 0:
                counts[key] += qty
    elif isinstance(raw_inv, Iterable) and not isinstance(raw_inv, (str, bytes)):
        for entry in raw_inv:
            if not isinstance(entry, Mapping):
                continue
            key = _normalize_item_key(entry.get("prefab") or entry.get("item") or entry.get("name"))
            qty = _non_neg_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
            if key and qty > 0:
                counts[key] += qty

    if not counts:
        for list_source in (_as_sequence(buddy.get("items")), _as_sequence(obs.get("items"))):
            for entry in list_source:
                if not isinstance(entry, Mapping):
                    continue
                key = _normalize_item_key(entry.get("prefab") or entry.get("item") or entry.get("name"))
                qty = _non_neg_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
                if key and qty > 0:
                    counts[key] += qty

    # Equipped slots dict (e.g. {"head": "beehat", "hands": "bugnet"})
    for eq_source in (buddy.get("equipped"), obs.get("equipped")):
        if isinstance(eq_source, Mapping):
            for slot_val in eq_source.values():
                if isinstance(slot_val, str):
                    key = _normalize_item_key(slot_val)
                    if key:
                        equipped.add(key)
                elif isinstance(slot_val, Mapping):
                    if slot_val.get("usable") is False:
                        continue
                    dur = slot_val.get("durability", slot_val.get("uses"))
                    if _is_finite_number(dur) and float(dur) <= 0.0:
                        continue
                    key = _normalize_item_key(slot_val.get("prefab") or slot_val.get("name"))
                    if key:
                        equipped.add(key)
        elif isinstance(eq_source, Iterable) and not isinstance(eq_source, (str, bytes)):
            for entry in eq_source:
                if isinstance(entry, str):
                    key = _normalize_item_key(entry)
                    if key:
                        equipped.add(key)
                elif isinstance(entry, Mapping):
                    if entry.get("usable") is False:
                        continue
                    key = _normalize_item_key(entry.get("prefab") or entry.get("name"))
                    if key:
                        equipped.add(key)

    # Equipment list (obs["equipment"] / buddy["equipment"])
    for eq_list in (_as_sequence(buddy.get("equipment")), _as_sequence(obs.get("equipment"))):
        for entry in eq_list:
            if isinstance(entry, str):
                key = _normalize_item_key(entry)
                if key:
                    equipped.add(key)
            elif isinstance(entry, Mapping):
                if entry.get("usable") is False:
                    continue
                dur = entry.get("durability", entry.get("uses"))
                if _is_finite_number(dur) and float(dur) <= 0.0:
                    continue
                key = _normalize_item_key(entry.get("prefab") or entry.get("name"))
                if not key:
                    continue
                if entry.get("equipped") is True or entry.get("slot") in ("head", "hands", "body"):
                    equipped.add(key)
                elif counts.get(key, 0) <= 0:
                    counts[key] += 1

    return counts, equipped


def _detect_wendy_status(obs: Mapping[str, Any], peer_obs: Mapping[str, Any]) -> dict[str, Any]:
    """Detect whether Wendy is on the team and whether Abigail needs ``soothe``."""
    has_wendy = False
    wendy_is_self = False
    wendy_is_peer = False
    abigail_soothed = False
    abigail_dismissed = False
    abigail_riled = False
    abigail_seen_active = False

    def _inspect_one(src: Mapping[str, Any], is_self: bool) -> None:
        nonlocal has_wendy, wendy_is_self, wendy_is_peer
        nonlocal abigail_soothed, abigail_dismissed, abigail_riled, abigail_seen_active
        if not src:
            return
        buddy = _as_mapping(src.get("buddy"))
        char_candidates = (
            buddy.get("character"),
            buddy.get("prefab"),
            buddy.get("slot"),
            src.get("character"),
            src.get("prefab"),
            src.get("slot"),
        )
        is_w = any(_clean_str(c) == "wendy" for c in char_candidates)
        if not is_w:
            return
        has_wendy = True
        if is_self:
            wendy_is_self = True
        else:
            wendy_is_peer = True

        # Check explicit Abigail stance / state
        abigail_obj = _as_mapping(buddy.get("abigail") or src.get("abigail"))
        stance_candidates = (
            buddy.get("abigail_mode"),
            buddy.get("abigail_stance"),
            buddy.get("abigail_state"),
            src.get("abigail_mode"),
            src.get("abigail_stance"),
            src.get("abigail_state"),
            abigail_obj.get("mode"),
            abigail_obj.get("stance"),
            abigail_obj.get("state"),
        )
        for st in stance_candidates:
            cs = _clean_str(st)
            if not cs:
                continue
            if cs in _SOOTHED_ABIGAIL_STATES:
                abigail_soothed = True
            elif cs in _DISMISSED_ABIGAIL_STATES:
                abigail_dismissed = True
            elif cs in ("rile", "riled", "aggressive", "attack", "hostile", "激怒"):
                abigail_riled = True

        if buddy.get("abigail_soothed") is True or src.get("abigail_soothed") is True or abigail_obj.get("soothed") is True:
            abigail_soothed = True
        if buddy.get("abigail_riled") is True or src.get("abigail_riled") is True or abigail_obj.get("riled") is True:
            abigail_riled = True

        explicit_summoned = None
        for flag_val in (
            buddy.get("abigail_summoned"),
            buddy.get("abigail_active"),
            src.get("abigail_summoned"),
            src.get("abigail_active"),
            abigail_obj.get("summoned"),
            abigail_obj.get("active"),
        ):
            if isinstance(flag_val, bool):
                explicit_summoned = flag_val
                break
        if explicit_summoned is False:
            abigail_dismissed = True
        elif explicit_summoned is True:
            abigail_seen_active = True

        for ent_list in (_as_sequence(src.get("nearby")), _as_sequence(src.get("entities"))):
            for ent in ent_list:
                if isinstance(ent, Mapping):
                    p = _clean_str(ent.get("prefab") or ent.get("name"))
                    if p == "abigail":
                        abigail_seen_active = True

    _inspect_one(obs, is_self=True)
    _inspect_one(peer_obs, is_self=False)

    # If Abigail is explicitly seen nearby, she is not dismissed.
    if abigail_seen_active:
        abigail_dismissed = False
    if abigail_riled:
        abigail_soothed = False

    return {
        "has_wendy": has_wendy,
        "wendy_is_self": wendy_is_self,
        "wendy_is_peer": wendy_is_peer,
        "abigail_soothed": abigail_soothed,
        "abigail_dismissed": abigail_dismissed,
        "abigail_riled": abigail_riled,
        "abigail_seen_active": abigail_seen_active,
    }


def _parse_hazards(hazard_zones: Any) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    if hazard_zones is None:
        return parsed

    def _add_item(item: Any) -> None:
        if isinstance(item, Mapping):
            pt = _parse_point(item)
            radius = item.get("radius", item.get("r", 8.0))
            if pt is None or not _is_finite_number(radius) or float(radius) <= 0.0:
                return
            name = item.get("name") or item.get("kind") or item.get("reason")
            parsed.append({
                "x": pt[0],
                "z": pt[1],
                "radius": float(radius),
                "name": str(name) if name else None,
            })
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            if (
                _is_finite_number(item[0])
                and _is_finite_number(item[1])
                and _is_finite_number(item[2])
                and float(item[2]) > 0.0
            ):
                parsed.append({
                    "x": float(item[0]),
                    "z": float(item[1]),
                    "radius": float(item[2]),
                    "name": None,
                })

    if isinstance(hazard_zones, Mapping):
        if any(k in hazard_zones for k in ("x", "z", "position", "pos", "center")):
            _add_item(hazard_zones)
        else:
            for v in hazard_zones.values():
                if isinstance(v, (list, tuple)):
                    for sub in v:
                        _add_item(sub)
                else:
                    _add_item(v)
    elif isinstance(hazard_zones, Iterable) and not isinstance(hazard_zones, (str, bytes)):
        for item in hazard_zones:
            _add_item(item)
    return parsed


def _extract_honey_level(item: Mapping[str, Any]) -> int:
    for key in (
        "honey",
        "honey_level",
        "honey_count",
        "stored_honey",
        "level",
        "harvestable_level",
        "product_count",
        "stacks",
    ):
        raw = item.get(key)
        if _is_finite_number(raw):
            return max(0, min(BEEBOX_FULL_HONEY, int(float(raw))))
    if item.get("full") is True or item.get("is_full") is True:
        return BEEBOX_FULL_HONEY
    if item.get("ready_to_harvest") is True or item.get("harvestable") is True:
        return BEEBOX_HARVEST_READY_HONEY
    state = _clean_str(item.get("state") or item.get("honey_state"))
    if state in ("full", "max", "overflowing"):
        return BEEBOX_FULL_HONEY
    if state in ("ready", "harvestable", "high"):
        return BEEBOX_HARVEST_READY_HONEY
    return 0


def _parse_fixtures_and_entities(
    camp_fixtures: Any,
    obs: Mapping[str, Any],
    peer_obs: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, tuple[float, float] | None]:
    """Parse beeboxes, non-beebox structures, detected flower count, and fallback firepit anchor."""
    beeboxes: list[dict[str, Any]] = []
    structures: list[dict[str, Any]] = []
    detected_flowers = 0
    firepit_anchor: tuple[float, float] | None = None

    seen_beebox_keys: set[Any] = set()
    seen_flower_keys: set[Any] = set()

    def _is_dead_fixture(row: Mapping[str, Any]) -> bool:
        status = _clean_str(row.get("status"))
        if status in ("missing", "broken", "destroyed", "burnt"):
            return True
        return bool(row.get("missing") is True or row.get("destroyed") is True or row.get("burnt") is True)

    def _add_fixture_record(row: Mapping[str, Any], fallback_prefab: str = "") -> None:
        nonlocal detected_flowers, firepit_anchor
        if _is_dead_fixture(row):
            return
        raw_prefab = row.get("semantic_prefab") or row.get("prefab") or row.get("name") or fallback_prefab
        prefab = _normalize_item_key(raw_prefab)
        pt = _parse_point(row)

        if prefab in _FLOWER_PREFABS:
            guid = row.get("guid")
            fkey = ("guid", guid) if guid is not None and not isinstance(guid, (dict, list, set, bool)) else (
                ("pt", round(pt[0], 1), round(pt[1], 1)) if pt is not None else ("anon", detected_flowers)
            )
            if fkey not in seen_flower_keys:
                seen_flower_keys.add(fkey)
                detected_flowers += 1
            return

        if prefab == "beebox":
            guid = row.get("guid")
            bkey = ("guid", guid) if guid is not None and not isinstance(guid, (dict, list, set, bool)) else (
                ("pt", round(pt[0], 1), round(pt[1], 1)) if pt is not None else ("anon", len(beeboxes))
            )
            if bkey in seen_beebox_keys:
                return
            seen_beebox_keys.add(bkey)
            explicit_dist = None
            for dk in ("distance_from_camp", "camp_distance", "camp_dist"):
                if _is_finite_number(row.get(dk)) and float(row[dk]) >= 0.0:
                    explicit_dist = float(row[dk])
                    break
            beeboxes.append({
                "x": pt[0] if pt is not None else None,
                "z": pt[1] if pt is not None else None,
                "explicit_distance_from_camp": explicit_dist,
                "honey_level": _extract_honey_level(row),
                "guid": guid if not isinstance(guid, (dict, list, set, bool)) else None,
            })
            return

        if pt is not None:
            if prefab == "firepit" and firepit_anchor is None:
                firepit_anchor = pt
            structures.append({"prefab": prefab or "unknown", "x": pt[0], "z": pt[1]})

    def _consume_fixture_collection(raw: Any) -> None:
        if isinstance(raw, Mapping):
            if any(k in raw for k in ("prefab", "semantic_prefab", "x", "z", "position", "pos")):
                _add_fixture_record(raw)
                return
            for k, v in raw.items():
                norm_k = _normalize_item_key(k)
                if isinstance(v, Mapping):
                    _add_fixture_record(v, fallback_prefab=norm_k)
                elif isinstance(v, (list, tuple)):
                    for item in v:
                        if isinstance(item, Mapping):
                            _add_fixture_record(item, fallback_prefab=norm_k)
                        else:
                            pt = _parse_point(item)
                            if pt is not None:
                                _add_fixture_record({"prefab": norm_k, "x": pt[0], "z": pt[1]})
                elif norm_k == "beebox" and _non_neg_int(v) > 0:
                    for _ in range(_non_neg_int(v)):
                        _add_fixture_record({"prefab": "beebox"})
                elif norm_k in _FLOWER_PREFABS and _non_neg_int(v) > 0:
                    for _ in range(_non_neg_int(v)):
                        _add_fixture_record({"prefab": "flower"})
        elif isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
            for item in raw:
                if isinstance(item, Mapping):
                    _add_fixture_record(item)

    if camp_fixtures is not None:
        _consume_fixture_collection(camp_fixtures)

    for src in (obs, peer_obs):
        if not src:
            continue
        for key in ("camp_fixtures", "structures", "nearby", "entities"):
            if key in src:
                _consume_fixture_collection(src.get(key))

    return beeboxes, structures, detected_flowers, firepit_anchor


def _resolve_camp_anchor(
    explicit_anchor: Any,
    obs: Mapping[str, Any],
    peer_obs: Mapping[str, Any],
    firepit_anchor: tuple[float, float] | None,
) -> tuple[float, float] | None:
    for candidate in (
        explicit_anchor,
        obs.get("camp_anchor"),
        _as_mapping(obs.get("camp")).get("anchor"),
        _as_mapping(obs.get("camp")).get("center"),
        peer_obs.get("camp_anchor"),
        _as_mapping(peer_obs.get("camp")).get("anchor"),
        firepit_anchor,
    ):
        pt = _parse_point(candidate)
        if pt is not None:
            return pt
    return None


def _point_clear_of_hazards(
    point: tuple[float, float],
    hazards: list[dict[str, Any]],
    buffer: float,
) -> tuple[bool, float]:
    min_margin = math.inf
    for h in hazards:
        margin = _distance(point, (h["x"], h["z"])) - h["radius"]
        if margin < buffer - _EPS:
            return False, margin
        if margin < min_margin:
            min_margin = margin
    return True, min_margin


def _point_clear_of_points(
    point: tuple[float, float],
    obstacles: list[tuple[float, float]],
    min_clearance: float,
) -> tuple[bool, float]:
    min_dist = math.inf
    for obs_pt in obstacles:
        dist = _distance(point, obs_pt)
        if dist < min_clearance - _EPS:
            return False, dist
        if dist < min_dist:
            min_dist = dist
    return True, min_dist


def _in_safe_beebox_band(dist: float) -> bool:
    return (BEEBOX_MIN_CAMP_OFFSET - _EPS) <= dist <= (BEEBOX_MAX_CAMP_OFFSET + _EPS)


def _find_safe_beebox_positions(
    anchor: tuple[float, float],
    *,
    count_needed: int,
    safe_existing_pts: list[tuple[float, float]],
    structures: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministically propose up to ``count_needed`` beebox positions in [26..42] avoiding hazards."""
    if count_needed <= 0:
        return []

    struct_pts = [(s["x"], s["z"]) for s in structures]
    occupied_beeboxes = list(safe_existing_pts)
    chosen: list[dict[str, Any]] = []

    # Step 1: If safe existing beeboxes already exist, try clustering next to them first.
    if safe_existing_pts:
        cluster_angles = tuple((2.0 * math.pi * i) / 12 for i in range(12))
        for _ in range(count_needed):
            best_pt: tuple[float, float] | None = None
            best_score = -1.0
            for base_pt in list(occupied_beeboxes):
                for mult in (1.0, 1.5, 2.0):
                    step = BEEBOX_GRID_SPACING * mult
                    for ang in cluster_angles:
                        cand = (base_pt[0] + step * math.cos(ang), base_pt[1] + step * math.sin(ang))
                        dist_camp = _distance(cand, anchor)
                        if not _in_safe_beebox_band(dist_camp):
                            continue
                        ok_h, margin_h = _point_clear_of_hazards(cand, hazards, buffer=_HAZARD_BUFFER)
                        if not ok_h:
                            ok_h, margin_h = _point_clear_of_hazards(cand, hazards, buffer=_RELAXED_HAZARD_BUFFER)
                            if not ok_h:
                                continue
                        ok_b, _ = _point_clear_of_points(cand, occupied_beeboxes, BEEBOX_GRID_SPACING - 0.1)
                        if not ok_b:
                            continue
                        ok_s, dist_s = _point_clear_of_points(cand, struct_pts, _RELAXED_STRUCTURE_CLEARANCE)
                        if not ok_s:
                            continue
                        score = min(margin_h, dist_s, _CLEARANCE_SCORE_CAP)
                        if best_pt is None or score > best_score + _EPS:
                            best_pt = cand
                            best_score = score
            if best_pt is None:
                break
            occupied_beeboxes.append(best_pt)
            dist_camp = _distance(best_pt, anchor)
            chosen.append({
                "x": _round_coord(best_pt[0]),
                "z": _round_coord(best_pt[1]),
                "distance_from_camp": _round_coord(dist_camp),
                "safe_offset_band": [BEEBOX_MIN_CAMP_OFFSET, BEEBOX_MAX_CAMP_OFFSET],
                "clear_of_hazards": True,
            })

    # Step 2: Fill any remaining slots via deterministic annulus scan [26..42].
    passes = (
        (_HAZARD_BUFFER, _STRUCTURE_CLEARANCE),
        (_RELAXED_HAZARD_BUFFER, _RELAXED_STRUCTURE_CLEARANCE),
        (0.0, 2.0),
    )
    while len(chosen) < count_needed:
        found_pt: tuple[float, float] | None = None
        for hazard_buf, struct_clr in passes:
            for radius in _CANDIDATE_RADII:
                best_pt = None
                best_score = -1.0
                for idx in range(_CANDIDATE_ANGLE_STEPS):
                    angle = (2.0 * math.pi * idx) / _CANDIDATE_ANGLE_STEPS
                    cand = (
                        anchor[0] + radius * math.cos(angle),
                        anchor[1] + radius * math.sin(angle),
                    )
                    ok_h, margin_h = _point_clear_of_hazards(cand, hazards, buffer=hazard_buf)
                    if not ok_h:
                        continue
                    ok_b, _ = _point_clear_of_points(cand, occupied_beeboxes, BEEBOX_GRID_SPACING - 0.1)
                    if not ok_b:
                        continue
                    ok_s, dist_s = _point_clear_of_points(cand, struct_pts, struct_clr)
                    if not ok_s:
                        continue
                    score = min(margin_h, dist_s, _CLEARANCE_SCORE_CAP)
                    if best_pt is None or score > best_score + _EPS:
                        best_pt = cand
                        best_score = score
                if best_pt is not None:
                    found_pt = best_pt
                    break
            if found_pt is not None:
                break
        if found_pt is None:
            break
        occupied_beeboxes.append(found_pt)
        dist_camp = _distance(found_pt, anchor)
        chosen.append({
            "x": _round_coord(found_pt[0]),
            "z": _round_coord(found_pt[1]),
            "distance_from_camp": _round_coord(dist_camp),
            "safe_offset_band": [BEEBOX_MIN_CAMP_OFFSET, BEEBOX_MAX_CAMP_OFFSET],
            "clear_of_hazards": True,
        })

    return chosen


def _compute_honeyham_capacity(stock: Counter[str], total_honey: int) -> tuple[float, int]:
    """Compute safe crockpot meat value (capping monstermeat to <=1 per pot) and max honeyhams."""
    full_safe = sum(stock[p] for p in _FULL_MEAT_PREFABS)
    half_safe = sum(stock[p] for p in _HALF_MEAT_PREFABS)
    monster = sum(stock[p] for p in _MONSTER_MEAT_PREFABS)

    # Usable meat value for a single pot respects DST <=1 monstermeat rule (else Monster Lasagna).
    single_pot_meat_value = full_safe * 1.0 + half_safe * 0.5 + min(1, monster) * 1.0

    # Simulate exact pot count requiring > 1.5 meat value (at least 2.0 with 0.5 increments) and <= 1 monstermeat.
    rem_full = full_safe
    rem_half = half_safe
    rem_monster = monster
    rem_honey = total_honey
    pots = 0
    while rem_honey >= HONEYHAM_HONEY_COST:
        # Each pot needs 2.0 meat value (strictly > 1.5) using at most 3 non-honey slots and at most 1 monstermeat.
        # Valid combinations of <= 3 meat items summing to >= 2.0:
        # 1) 1 monster + 1 full (2.0, 2 slots)
        # 2) 1 monster + 2 half (2.0, 3 slots)
        # 3) 2 full (2.0, 2 slots)
        # 4) 1 full + 2 half (2.0, 3 slots)
        if rem_monster >= 1 and rem_full >= 1:
            rem_monster -= 1
            rem_full -= 1
        elif rem_monster >= 1 and rem_half >= 2:
            rem_monster -= 1
            rem_half -= 2
        elif rem_full >= 2:
            rem_full -= 2
        elif rem_full >= 1 and rem_half >= 2:
            rem_full -= 1
            rem_half -= 2
        else:
            break
        rem_honey -= HONEYHAM_HONEY_COST
        pots += 1

    return round(single_pot_meat_value, 2), pots


def _evaluate_honey_routing(
    *,
    combined_inv: Counter[str],
    harvestable_honey: int,
    norm_season: str,
    day: int,
    min_health_ratio: float | None,
    min_sanity_ratio: float | None,
) -> dict[str, Any]:
    """Compute honey supply routing across bandage, taffy, and honeyham."""
    total_honey = combined_inv["honey"]
    projected_honey = total_honey + harvestable_honey
    papyrus = combined_inv["papyrus"]
    reeds = combined_inv["reeds"]
    effective_papyrus = papyrus + (reeds // _PAPYRUS_REEDS_COST)
    healing_count = sum(combined_inv[p] for p in _HEALING_ITEM_PREFABS)

    filler_count = sum(combined_inv[p] for p in _TAFFY_FILLER_PREFABS)
    # Taffy uses 3 honey + 1 filler (4th honey itself is also valid filler in DST).
    taffy_craftable = 0
    if total_honey >= TAFFY_HONEY_COST:
        # Each taffy needs 3 honey and 1 extra item from filler_count (which includes honey).
        other_filler = max(0, filler_count - total_honey)
        rem_h = total_honey
        rem_f = other_filler
        while rem_h >= TAFFY_HONEY_COST:
            if rem_f >= 1:
                rem_h -= TAFFY_HONEY_COST
                rem_f -= 1
                taffy_craftable += 1
            elif rem_h >= TAFFY_HONEY_COST + 1:
                rem_h -= TAFFY_HONEY_COST + 1
                taffy_craftable += 1
            else:
                break

    bandage_craftable = min(effective_papyrus, total_honey // BANDAGE_RECIPE["honey"])
    meat_value, honeyham_craftable = _compute_honeyham_capacity(combined_inv, total_honey)

    health_low = min_health_ratio is not None and min_health_ratio < 0.65
    sanity_low = min_sanity_ratio is not None and min_sanity_ratio < 0.50
    health_items_scarce = healing_count < 2 or (health_low and healing_count < 4)
    winter_sustain = norm_season == "winter" or (norm_season == "autumn" and day >= 17)

    has_papyrus = effective_papyrus >= 1
    has_honeyham_meat = meat_value > HONEYHAM_MIN_MEAT_VALUE + _EPS

    # Determine primary target and ordered priority list.
    if health_low and health_items_scarce:
        primary_target = "bandage"
        priority_order = ["bandage", "taffy", "honeyham"] if sanity_low else ["bandage", "honeyham", "taffy"]
        reason = "血量偏低且治疗品紧缺，优先用蜂蜜制作蜂蜜药膏(1莎草纸+2蜂蜜，+30血)救急。"
    elif sanity_low:
        primary_target = "taffy"
        priority_order = ["taffy", "bandage", "honeyham"] if health_items_scarce else ["taffy", "honeyham", "bandage"]
        reason = "理智值偏低，优先烹饪太妃糖(3蜂蜜+1填充物，+15理智)稳住理智。"
    elif winter_sustain and (has_honeyham_meat or not health_items_scarce or not has_papyrus):
        primary_target = "honeyham"
        priority_order = ["honeyham", "bandage", "taffy"]
        reason = "冬季/入冬续航优先烹饪蜜汁火腿(蜂蜜+>1.5肉度，+75饥饿/+30血)兼顾饱食与回血。"
    elif health_items_scarce:
        primary_target = "bandage"
        priority_order = ["bandage", "honeyham", "taffy"]
        reason = "营地治疗品储备不足(<2)，优先预留蜂蜜制作蜂蜜药膏(1莎草纸+2蜂蜜，+30血)。"
    elif winter_sustain:
        primary_target = "honeyham"
        priority_order = ["honeyham", "bandage", "taffy"]
        reason = "冬季续航优先囤积并烹饪蜜汁火腿(蜂蜜+>1.5肉度，+75饥饿/+30血)。"
    elif has_honeyham_meat:
        primary_target = "honeyham"
        priority_order = ["honeyham", "bandage", "taffy"]
        reason = "血量与理智安全且肉度充足(>1.5)，优先烹饪蜜汁火腿(+75饥饿/+30血)高效续航。"
    else:
        primary_target = "stockpile"
        priority_order = ["bandage", "honeyham", "taffy"]
        reason = "当前状态平稳，蜂蜜可先安全囤积，按需转蜂蜜药膏/蜜汁火腿/太妃糖。"

    bandage_missing: dict[str, Any] = {}
    if effective_papyrus < BANDAGE_RECIPE["papyrus"]:
        bandage_missing["papyrus"] = BANDAGE_RECIPE["papyrus"] - effective_papyrus
    if total_honey < BANDAGE_RECIPE["honey"]:
        bandage_missing["honey"] = BANDAGE_RECIPE["honey"] - total_honey

    taffy_missing: dict[str, Any] = {}
    if total_honey < TAFFY_HONEY_COST:
        taffy_missing["honey"] = TAFFY_HONEY_COST - total_honey
    elif taffy_craftable == 0:
        taffy_missing["filler"] = 1

    honeyham_missing: dict[str, Any] = {}
    if total_honey < HONEYHAM_HONEY_COST:
        honeyham_missing["honey"] = HONEYHAM_HONEY_COST - total_honey
    if not has_honeyham_meat:
        honeyham_missing["meat_value"] = round(max(0.5, 2.0 - meat_value), 2)

    return {
        "primary_target": primary_target,
        "priority_order": priority_order,
        "available_honey": total_honey,
        "harvestable_honey": harvestable_honey,
        "projected_honey": projected_honey,
        "healing_item_count": healing_count,
        "meat_value_available": meat_value,
        "triggers": {
            "health_items_scarce": health_items_scarce,
            "health_low": health_low,
            "sanity_low": sanity_low,
            "winter_sustain": winter_sustain,
        },
        "recipes": {
            "bandage": {
                "recipe": dict(BANDAGE_RECIPE),
                "effect": "+30 HP",
                "craftable_now": bandage_craftable,
                "missing": bandage_missing,
                "recommended": primary_target == "bandage",
            },
            "taffy": {
                "recipe": {"honey": TAFFY_HONEY_COST, "filler": 1},
                "effect": "+15 sanity",
                "craftable_now": taffy_craftable,
                "missing": taffy_missing,
                "recommended": primary_target == "taffy",
            },
            "honeyham": {
                "recipe": {"honey": HONEYHAM_HONEY_COST, "meat_value": ">1.5"},
                "effect": "+75 hunger / +30 HP",
                "craftable_now": honeyham_craftable,
                "missing": honeyham_missing,
                "recommended": primary_target == "honeyham",
            },
        },
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Main Public API
# ---------------------------------------------------------------------------


def evaluate_bee_farm(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    nearby_flowers: Any = 0,
    season: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Evaluate DST beebox safety, placement offset, harvesting readiness, and honey routing.

    Pure, deterministic, zero-I/O, zero-mutation planner.
    """
    obs_map = _as_mapping(obs)
    peer_map = _as_mapping(peer_obs)
    has_peer = len(peer_map) > 0

    norm_season = _normalize_season(season, obs_map, peer_map)
    norm_phase = _normalize_phase(obs_map, peer_map)
    norm_day = _normalize_day(obs_map, peer_map)

    own_inv, own_eq = _parse_inventory_from_obs(obs_map)
    peer_inv, peer_eq = _parse_inventory_from_obs(peer_map)
    combined_inv: Counter[str] = Counter(own_inv)
    combined_inv.update(peer_inv)
    combined_eq: set[str] = set(own_eq) | set(peer_eq)

    # Beehat & bugnet readiness
    own_beehat_equipped = "beehat" in own_eq
    own_has_beehat = own_beehat_equipped or own_inv["beehat"] > 0
    peer_has_beehat = ("beehat" in peer_eq) or peer_inv["beehat"] > 0
    has_beehat = own_has_beehat or peer_has_beehat

    beehat_rope_equiv = combined_inv["rope"] + (combined_inv["cutgrass"] // _ROPE_CUTGRASS_COST)
    beehat_craftable = (
        combined_inv["silk"] >= BEEHAT_RECIPE["silk"]
        and beehat_rope_equiv >= BEEHAT_RECIPE["rope"]
    )
    beehat_missing: dict[str, int] = {}
    if not has_beehat:
        if combined_inv["silk"] < BEEHAT_RECIPE["silk"]:
            beehat_missing["silk"] = BEEHAT_RECIPE["silk"] - combined_inv["silk"]
        if beehat_rope_equiv < BEEHAT_RECIPE["rope"]:
            beehat_missing["rope"] = BEEHAT_RECIPE["rope"] - beehat_rope_equiv

    has_bugnet = ("bugnet" in combined_eq) or (combined_inv["bugnet"] > 0)
    bugnet_craftable = (
        combined_inv["twigs"] >= BUGNET_RECIPE["twigs"]
        and combined_inv["silk"] >= BUGNET_RECIPE["silk"]
        and beehat_rope_equiv >= BUGNET_RECIPE["rope"]
    )

    # Parse fixtures, flowers, hazards, anchor
    raw_beeboxes, structures, detected_flowers, firepit_anchor = _parse_fixtures_and_entities(
        camp_fixtures, obs_map, peer_map
    )
    anchor = _resolve_camp_anchor(camp_anchor, obs_map, peer_map, firepit_anchor)
    hazards = _parse_hazards(hazard_zones)
    flower_count = max(_non_neg_int(nearby_flowers), detected_flowers)

    # Audit existing beeboxes
    audited_beeboxes: list[dict[str, Any]] = []
    too_close_list: list[dict[str, Any]] = []
    ready_to_harvest_list: list[dict[str, Any]] = []
    full_beebox_count = 0
    total_stored_honey = 0
    total_harvestable_honey = 0
    safe_existing_pts: list[tuple[float, float]] = []

    for idx, box in enumerate(raw_beeboxes):
        bx = box["x"]
        bz = box["z"]
        dist: float | None = None
        if bx is not None and bz is not None and anchor is not None:
            dist = _distance((bx, bz), anchor)
        elif box["explicit_distance_from_camp"] is not None:
            dist = box["explicit_distance_from_camp"]

        too_close = dist is not None and dist < BEEBOX_TOO_CLOSE_TO_CAMP_DISTANCE - _EPS
        honey_level = box["honey_level"]
        is_full = honey_level >= BEEBOX_FULL_HONEY
        is_ready = honey_level >= BEEBOX_HARVEST_READY_HONEY

        total_stored_honey += honey_level
        if is_full:
            full_beebox_count += 1

        entry = {
            "index": idx,
            "x": _round_coord(bx) if bx is not None else None,
            "z": _round_coord(bz) if bz is not None else None,
            "distance_from_camp": _round_coord(dist) if dist is not None else None,
            "too_close_to_camp": too_close,
            "honey_level": honey_level,
            "is_full": is_full,
            "ready_to_harvest": is_ready,
            "guid": box["guid"],
        }
        audited_beeboxes.append(entry)

        if too_close:
            too_close_list.append(entry)
        elif bx is not None and bz is not None and dist is not None and _in_safe_beebox_band(dist):
            safe_existing_pts.append((bx, bz))

        if is_ready:
            ready_to_harvest_list.append(entry)
            total_harvestable_honey += honey_level

    beebox_count = len(audited_beeboxes)
    too_close_count = len(too_close_list)
    ready_count = len(ready_to_harvest_list)

    # Target cap: 2..4 boxes (2 solo, 4 duo)
    target_beeboxes = BEEBOX_CAP_MAX if has_peer else BEEBOX_CAP_MIN
    target_beeboxes = max(BEEBOX_CAP_MIN, min(BEEBOX_CAP_MAX, target_beeboxes))
    carried_beeboxes = combined_inv["beebox"]
    effective_beebox_count = beebox_count + carried_beeboxes
    beebox_deficit = max(0, target_beeboxes - effective_beebox_count)
    at_cap = beebox_count >= target_beeboxes or effective_beebox_count >= BEEBOX_CAP_MAX

    # Seasonal flags
    spring_hostile_bees = norm_season == "spring"
    winter_dormant = norm_season == "winter"

    # Harvest safety rules
    beehat_required_for_harvest = False
    safe_to_harvest = False
    if ready_count > 0:
        if winter_dormant:
            # Authentic DST rule: winter bees stay dormant, safe to harvest leftover full/ready boxes!
            beehat_required_for_harvest = False
            safe_to_harvest = True
        elif spring_hostile_bees or norm_phase == "day":
            beehat_required_for_harvest = True
            safe_to_harvest = has_beehat
        else:
            # Dusk/night in autumn/summer: bees less active outside, still caution about beehat
            beehat_required_for_harvest = False
            safe_to_harvest = True

    # Wendy / Abigail guard
    wendy_info = _detect_wendy_status(obs_map, peer_map)
    wendy_abigail_soothe_required = (
        wendy_info["has_wendy"]
        and beebox_count > 0
        and not wendy_info["abigail_soothed"]
        and not wendy_info["abigail_dismissed"]
    )

    # Beebox recipe audit (boards: 2, honeycomb: 1, bee: 4)
    direct_boards = combined_inv["boards"]
    boards_from_logs = combined_inv["log"] // _BOARDS_LOG_COST
    effective_boards = direct_boards + boards_from_logs
    honeycomb_count = combined_inv["honeycomb"]
    live_bee_count = combined_inv["bee"]

    max_craftable_beeboxes = min(
        effective_boards // BEEBOX_RECIPE["boards"],
        honeycomb_count // BEEBOX_RECIPE["honeycomb"],
        live_bee_count // BEEBOX_RECIPE["bee"],
    )
    boxes_to_craft = min(beebox_deficit, max(0, target_beeboxes - beebox_count - carried_beeboxes))
    craftable_beeboxes_now = min(boxes_to_craft, max_craftable_beeboxes)

    beebox_material_deficits: dict[str, int] = {}
    if boxes_to_craft > 0:
        need_boards = boxes_to_craft * BEEBOX_RECIPE["boards"]
        need_honeycomb = boxes_to_craft * BEEBOX_RECIPE["honeycomb"]
        need_bees = boxes_to_craft * BEEBOX_RECIPE["bee"]
        if effective_boards < need_boards:
            beebox_material_deficits["boards"] = need_boards - effective_boards
        if honeycomb_count < need_honeycomb:
            beebox_material_deficits["honeycomb"] = need_honeycomb - honeycomb_count
        if live_bee_count < need_bees:
            beebox_material_deficits["bee"] = need_bees - live_bee_count

    # Propose safe offset spot(s) in 26..42 units from camp_anchor (avoiding hazard_zones)
    slots_to_propose = 0
    if not at_cap:
        slots_to_propose = max(1, target_beeboxes - beebox_count)
    elif too_close_count > 0:
        slots_to_propose = too_close_count

    proposed_positions: list[dict[str, Any]] = []
    if anchor is not None and slots_to_propose > 0:
        proposed_positions = _find_safe_beebox_positions(
            anchor,
            count_needed=slots_to_propose,
            safe_existing_pts=safe_existing_pts,
            structures=structures,
            hazards=hazards,
        )
    proposed_spot = proposed_positions[0] if proposed_positions else None

    # Flower deficit
    flowers_needed = max(0, BEEBOX_MIN_FLOWERS - flower_count) if (beebox_count > 0 or not at_cap) else 0

    # Vitals for honey routing
    health_ratios = [
        r for r in (
            _extract_vital_ratio(obs_map, "health", "max_health", ("health_pct", "health_ratio"), 150.0),
            _extract_vital_ratio(peer_map, "health", "max_health", ("health_pct", "health_ratio"), 150.0),
        )
        if r is not None
    ]
    sanity_ratios = [
        r for r in (
            _extract_vital_ratio(obs_map, "sanity", "max_sanity", ("sanity_pct", "sanity_ratio"), 200.0),
            _extract_vital_ratio(peer_map, "sanity", "max_sanity", ("sanity_pct", "sanity_ratio"), 200.0),
        )
        if r is not None
    ]
    min_health_ratio = min(health_ratios) if health_ratios else None
    min_sanity_ratio = min(sanity_ratios) if sanity_ratios else None

    honey_routing = _evaluate_honey_routing(
        combined_inv=combined_inv,
        harvestable_honey=total_harvestable_honey,
        norm_season=norm_season,
        day=norm_day,
        min_health_ratio=min_health_ratio,
        min_sanity_ratio=min_sanity_ratio,
    )

    # Determine stage:
    # harvest_ready | need_beehat | plant_flowers | build_beebox | winter_dormant | spring_caution | stable
    if ready_count > 0:
        if winter_dormant:
            stage = "harvest_ready"
        elif beehat_required_for_harvest and not has_beehat:
            stage = "need_beehat"
        else:
            stage = "harvest_ready"
    elif winter_dormant:
        stage = "winter_dormant"
    elif spring_hostile_bees and (
        too_close_count > 0
        or not has_beehat
        or (beebox_count > 0 and at_cap and flower_count >= BEEBOX_MIN_FLOWERS)
    ):
        stage = "spring_caution"
    elif beebox_count > 0 and flower_count < BEEBOX_MIN_FLOWERS:
        stage = "plant_flowers"
    elif not at_cap:
        stage = "build_beebox"
    else:
        stage = "stable"

    # Build warnings
    warnings: list[str] = []
    if too_close_count > 0:
        warnings.append(
            f"危险：有 {too_close_count} 个蜂箱(beebox)距营地 <24 格！春季所有蜜蜂会发怒变红蜂围攻营地，"
            "请拆除并外移至距营地 26-42 格安全偏置区。"
        )
    if spring_hostile_bees:
        warnings.append(
            "春季红蜂警报：春季所有蜜蜂默认敌对（红蜂），靠近蜂箱或采蜜务必佩戴养蜂帽(beehat，80%蜜蜂减伤)并远离营地核心区。"
        )
    if wendy_abigail_soothe_required:
        warnings.append(
            "温蒂注意：靠近自家蜂箱前务必先安抚阿比盖尔(soothe)，防止阿比盖尔主动屠杀自家工蜂导致断产！"
        )
    if ready_count > 0 and beehat_required_for_harvest and not has_beehat:
        warnings.append(
            "安全禁令：白天/春季采蜜强烈要求佩戴养蜂帽(beehat，减免80%蜜蜂伤害)，无蜂帽请勿硬采！"
        )
    elif ready_count > 0 and not winter_dormant and not has_beehat:
        warnings.append(
            "提示：黄昏/夜晚采蜜虽外勤蜂较少，箱内守卫蜂仍会反击，建议尽快制作并佩戴养蜂帽(beehat)。"
        )
    if beebox_count > 0 and not winter_dormant and flower_count < BEEBOX_MIN_FLOWERS:
        warnings.append(
            f"产能偏低：蜂箱附近仅有 {flower_count} 朵花（需 >=6 朵花快速产蜜），请用捕虫网(bugnet)抓蝴蝶种植补齐 {flowers_needed} 朵花。"
        )
    if anchor is not None and slots_to_propose > 0 and proposed_spot is None:
        warnings.append(
            "选址受阻：营地外围 26-42 格安全偏置带均被危险区(hazard_zones)覆盖，暂无法推荐建箱点位。"
        )
    if not at_cap and not has_bugnet and beebox_material_deficits.get("bee", 0) > 0:
        warnings.append(
            "缺捕虫工具：建造蜂箱需抓 4 只活蜜蜂(bee)，请先准备捕虫网(bugnet: 4树枝+2蜘蛛丝+1草绳)。"
        )

    # Build deterministic prioritized recommended_actions
    recommended_actions: list[dict[str, Any]] = []
    prio = 1

    if wendy_abigail_soothe_required:
        recommended_actions.append({
            "action": "soothe_abigail",
            "priority": prio,
            "reason": "靠近自家蜂箱前将阿比盖尔切换为安抚(soothe)状态，避免屠杀自家工蜂。",
        })
        prio += 1

    if too_close_count > 0:
        act: dict[str, Any] = {
            "action": "relocate_beebox",
            "priority": prio,
            "count": too_close_count,
            "reason": "将距营地 <24 格的蜂箱外移至 26-42 格安全区，规避春季红蜂围攻营地。",
        }
        if proposed_spot is not None:
            act["position"] = {"x": proposed_spot["x"], "z": proposed_spot["z"]}
            act["distance_from_camp"] = proposed_spot["distance_from_camp"]
        recommended_actions.append(act)
        prio += 1

    if stage == "need_beehat":
        recommended_actions.append({
            "action": "craft_beehat",
            "priority": prio,
            "prefab": "beehat",
            "recipe": dict(BEEHAT_RECIPE),
            "craftable_now": beehat_craftable,
            "missing": dict(beehat_missing),
            "reason": "先制作并佩戴养蜂帽(beehat，8蜘蛛丝+1草绳，80%蜜蜂减伤)后再进行白天/春季采蜜。",
        })
        prio += 1
    elif stage == "harvest_ready":
        if not winter_dormant and has_beehat and not own_beehat_equipped and own_has_beehat:
            recommended_actions.append({
                "action": "equip_beehat",
                "priority": prio,
                "prefab": "beehat",
                "reason": "先穿戴随身养蜂帽(beehat)获取80%蜜蜂减伤，再采收蜂箱。",
            })
            prio += 1
        harvest_reason = (
            f"冬季蜜蜂休眠不反击，可安全采收 {ready_count} 个残留满/熟蜂箱(约 {total_harvestable_honey} 蜂蜜)。"
            if winter_dormant
            else f"安全采收 {ready_count} 个可采蜂箱(满箱 {full_beebox_count} 个，约 {total_harvestable_honey} 蜂蜜)。"
        )
        recommended_actions.append({
            "action": "harvest_beebox",
            "priority": prio,
            "count": ready_count,
            "expected_honey": total_harvestable_honey,
            "winter_safe": winter_dormant,
            "reason": harvest_reason,
        })
        prio += 1
    elif stage == "winter_dormant":
        recommended_actions.append({
            "action": "wait_winter_dormant",
            "priority": prio,
            "reason": "冬季蜜蜂休眠停产，无需扩建或种花，优先利用已有蜂蜜制作蜜汁火腿度冬。",
        })
        prio += 1
    elif stage == "spring_caution":
        if not has_beehat:
            recommended_actions.append({
                "action": "craft_beehat",
                "priority": prio,
                "prefab": "beehat",
                "recipe": dict(BEEHAT_RECIPE),
                "craftable_now": beehat_craftable,
                "missing": dict(beehat_missing),
                "reason": "春季全员红蜂敌对，先准备养蜂帽(beehat，80%减伤)再靠近蜂场作业。",
            })
            prio += 1
        recommended_actions.append({
            "action": "caution_spring_bees",
            "priority": prio,
            "reason": "春季红蜂警戒中，非必要勿靠近蜂箱，确保蜂箱距营地保持 26-42 格。",
        })
        prio += 1

    if beebox_count > 0 and not winter_dormant and flower_count < BEEBOX_MIN_FLOWERS:
        if not has_bugnet and combined_inv["butterfly"] < flowers_needed:
            recommended_actions.append({
                "action": "craft_bugnet",
                "priority": prio,
                "prefab": "bugnet",
                "recipe": dict(BUGNET_RECIPE),
                "craftable_now": bugnet_craftable,
                "reason": "制作捕虫网(bugnet)捕捉蝴蝶种花，使蜂箱周边花朵数达到 >=6 朵。",
            })
            prio += 1
        recommended_actions.append({
            "action": "plant_flowers",
            "priority": prio,
            "flowers_needed": flowers_needed,
            "carried_butterflies": combined_inv["butterfly"],
            "reason": f"蜂箱周围补种 {flowers_needed} 朵花（当前 {flower_count}/{BEEBOX_MIN_FLOWERS}），显著提升产蜜速度。",
        })
        prio += 1

    if not at_cap and not winter_dormant:
        if carried_beeboxes > 0 or craftable_beeboxes_now > 0:
            build_act: dict[str, Any] = {
                "action": "build_beebox",
                "priority": prio,
                "count": max(carried_beeboxes, craftable_beeboxes_now),
                "recipe": dict(BEEBOX_RECIPE),
                "reason": f"在距营地 26-42 格安全偏置区建造蜂箱(目标 {beebox_count}/{target_beeboxes}，上限 2-4 箱)。",
            }
            if proposed_spot is not None:
                build_act["position"] = {"x": proposed_spot["x"], "z": proposed_spot["z"]}
                build_act["distance_from_camp"] = proposed_spot["distance_from_camp"]
            recommended_actions.append(build_act)
            prio += 1
        else:
            if not has_bugnet and beebox_material_deficits.get("bee", 0) > 0:
                recommended_actions.append({
                    "action": "craft_bugnet",
                    "priority": prio,
                    "prefab": "bugnet",
                    "recipe": dict(BUGNET_RECIPE),
                    "craftable_now": bugnet_craftable,
                    "reason": "先制作捕虫网(bugnet)以便捕捉 4 只活蜜蜂合成蜂箱。",
                })
                prio += 1
            if beebox_material_deficits.get("honeycomb", 0) > 0:
                recommended_actions.append({
                    "action": "smash_wild_beehive",
                    "priority": prio,
                    "needed_honeycomb": beebox_material_deficits["honeycomb"],
                    "reason": f"敲毁野外普通蜂窝(beehive)获取蜂巢(honeycomb)x{beebox_material_deficits['honeycomb']}（避开杀人蜂巢）。",
                })
                prio += 1
            if beebox_material_deficits.get("bee", 0) > 0:
                recommended_actions.append({
                    "action": "catch_bees",
                    "priority": prio,
                    "needed_bees": beebox_material_deficits["bee"],
                    "reason": f"用捕虫网(bugnet)捕捉活蜜蜂(bee)x{beebox_material_deficits['bee']}用于造蜂箱。",
                })
                prio += 1
            if beebox_material_deficits.get("boards", 0) > 0:
                recommended_actions.append({
                    "action": "craft_boards",
                    "priority": prio,
                    "needed_boards": beebox_material_deficits["boards"],
                    "reason": f"准备木板(boards)x{beebox_material_deficits['boards']}用于造蜂箱。",
                })
                prio += 1

    # Honey routing action
    primary_route = honey_routing["primary_target"]
    if primary_route in ("bandage", "taffy", "honeyham"):
        recommended_actions.append({
            "action": f"route_honey_{primary_route}",
            "priority": prio,
            "target": primary_route,
            "craftable_now": honey_routing["recipes"][primary_route]["craftable_now"],
            "reason": honey_routing["reason"],
        })
        prio += 1

    # Concise 1..3 Chinese summary_lines
    stage_zh = _STAGE_LABELS_ZH.get(stage, stage)
    route_zh = _ROUTING_LABELS_ZH.get(primary_route, primary_route)

    line1 = (
        f"养蜂场({norm_season}/{stage_zh})：蜂箱 {beebox_count}/{target_beeboxes}"
        f"（可采 {ready_count}，满箱 {full_beebox_count}），周边花朵 {flower_count}/{BEEBOX_MIN_FLOWERS}，"
        f"蜂帽{'就绪' if has_beehat else '缺失'}。"
    )
    summary_lines: list[str] = [line1]

    detail_parts: list[str] = [f"蜂蜜流向：{route_zh}"]
    if proposed_spot is not None and (not at_cap or too_close_count > 0):
        detail_parts.append(
            f"安全选址({proposed_spot['x']:.1f},{proposed_spot['z']:.1f}) 距营 {proposed_spot['distance_from_camp']:.1f}"
        )
    elif at_cap and beebox_count > 0:
        detail_parts.append("蜂箱已达上限(2-4箱)停止扩建")
    if beebox_material_deficits and not at_cap and not winter_dormant:
        def_str = "、".join(
            f"{_MATERIAL_LABELS_ZH.get(k, k)}x{beebox_material_deficits[k]}"
            for k in ("boards", "honeycomb", "bee")
            if k in beebox_material_deficits
        )
        if def_str:
            detail_parts.append(f"建箱缺料：{def_str}")
    summary_lines.append("；".join(detail_parts) + "。")

    alert_parts: list[str] = []
    if too_close_count > 0:
        alert_parts.append(f"{too_close_count}箱距营<24格(春季红蜂围营风险)")
    if spring_hostile_bees:
        alert_parts.append("春季全蜂敌对须戴蜂帽")
    if wendy_abigail_soothe_required:
        alert_parts.append("温蒂近箱须安抚阿比盖尔(soothe)")
    if stage == "need_beehat":
        alert_parts.append("白天/春季采蜜缺蜂帽禁止硬采")
    if alert_parts:
        summary_lines.append("警示：" + "；".join(alert_parts) + "！")

    return {
        "stage": stage,
        "season": norm_season,
        "phase": norm_phase,
        "day": norm_day,
        "camp_anchor": {"x": _round_coord(anchor[0]), "z": _round_coord(anchor[1])} if anchor is not None else None,
        "beebox_audit": {
            "count": beebox_count,
            "target_count": target_beeboxes,
            "cap_range": [BEEBOX_CAP_MIN, BEEBOX_CAP_MAX],
            "at_cap": at_cap,
            "too_close_to_camp": too_close_list,
            "too_close_to_camp_count": too_close_count,
            "has_too_close_to_camp": too_close_count > 0,
            "ready_to_harvest": ready_to_harvest_list,
            "ready_to_harvest_count": ready_count,
            "full_count": full_beebox_count,
            "total_stored_honey": total_stored_honey,
            "total_harvestable_honey": total_harvestable_honey,
            "spring_hostile_bees": spring_hostile_bees,
            "winter_dormant": winter_dormant,
            "boxes": audited_beeboxes,
        },
        "beebox_count": beebox_count,
        "target_beeboxes": target_beeboxes,
        "at_cap": at_cap,
        "too_close_to_camp_count": too_close_count,
        "ready_to_harvest_count": ready_count,
        "spring_hostile_bees": spring_hostile_bees,
        "winter_dormant": winter_dormant,
        "nearby_flowers": flower_count,
        "flowers_needed": flowers_needed,
        "has_beehat": has_beehat,
        "own_beehat_equipped": own_beehat_equipped,
        "beehat_required_for_harvest": beehat_required_for_harvest,
        "beehat_craftable": beehat_craftable,
        "beehat_missing": beehat_missing,
        "safe_to_harvest": safe_to_harvest,
        "has_bugnet": has_bugnet,
        "craftable_beeboxes_now": craftable_beeboxes_now,
        "beebox_material_deficits": beebox_material_deficits,
        "proposed_spot": proposed_spot,
        "proposed_positions": proposed_positions,
        "wendy_abigail_soothe_required": wendy_abigail_soothe_required,
        "honey_routing": honey_routing,
        "recommended_actions": recommended_actions,
        "warnings": warnings,
        "summary_lines": summary_lines,
    }


def format_bee_farm_brief(plan: Any) -> str:
    """Format a bee farm evaluation plan into a concise 1-3 line Chinese brief."""
    if not isinstance(plan, Mapping):
        return "养蜂场：规划数据无效，暂无法生成简报。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [str(line).strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    stage = str(plan.get("stage", "stable"))
    stage_zh = _STAGE_LABELS_ZH.get(stage, stage)
    count = plan.get("beebox_count", 0)
    target = plan.get("target_beeboxes", BEEBOX_CAP_MIN)
    ready = plan.get("ready_to_harvest_count", 0)
    too_close = plan.get("too_close_to_camp_count", 0)
    flowers = plan.get("nearby_flowers", 0)

    lines = [
        f"养蜂场({stage_zh})：蜂箱 {count}/{target}（可采 {ready}），周边花朵 {flowers}/{BEEBOX_MIN_FLOWERS}。"
    ]
    routing = plan.get("honey_routing")
    if isinstance(routing, Mapping):
        primary = str(routing.get("primary_target", "stockpile"))
        lines.append(f"蜂蜜流向：{_ROUTING_LABELS_ZH.get(primary, primary)}。")

    alerts: list[str] = []
    if isinstance(too_close, int) and not isinstance(too_close, bool) and too_close > 0:
        alerts.append(f"{too_close}箱距营<24格(春季红蜂风险)")
    if plan.get("wendy_abigail_soothe_required") is True:
        alerts.append("温蒂近箱须安抚阿比盖尔(soothe)")
    if alerts:
        lines.append("警示：" + "；".join(alerts) + "！")

    return "\n".join(lines[:3])
