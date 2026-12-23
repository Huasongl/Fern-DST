"""Pure camp resource transplant, fertilization, and target-cap planner for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy helper:
- Tracks camp transplant target caps (``grass``, ``sapling``, ``berrybush``,
  ``camp_trees``) and stops digging once ``planted + carried >= cap``.
- Enforces authentic Don't Starve Together fertilization rules: only ``grass``
  and ``berrybush`` require fertilizer after planting; ``sapling`` and
  ``camp_trees`` never require fertilizer.
- Prioritizes fertilizing already-planted ``berrybush``/``grass`` with carried
  safe fertilizers (or reports ``fertilizer_gap`` with safe sources), then
  planting carried ``dug_*`` / tree seeds in safe camp spots validated via
  ``buddy_placement_guard``, and only then digging wild plants with a usable
  ``shovel`` / ``goldenshovel``.
- Enforces seasonal and safety guards: winter block, late-autumn (``<= 2`` days)
  ``stop_far_transplant`` cutoff, summer wildfire block when ``firesuppressor``
  is absent, and safety pauses for active danger, night/darkness, death,
  freezing/overheating, or low vitals (``hunger < 45%`` or ``health < 50%``).
"""
from __future__ import annotations

import math
from typing import Any, Iterable

from team_capabilities.execution.buddy_placement_guard import (
    FIRESUPPRESSOR_RADIUS,
    ZONE_BOUNDS,
    validate_candidate_placement,
)

# ---- Public Constants ----

TRANSPLANT_TARGETS: dict[str, int] = {
    "grass": 12,
    "sapling": 12,
    "berrybush": 8,
    "camp_trees": 6,
}

SQUAD_TRANSPLANT_TARGETS: dict[str, int] = {
    "grass": 20,
    "sapling": 20,
    "berrybush": 12,
    "camp_trees": 8,
}


def transplant_targets_for(team_size: Any = 2) -> dict[str, int]:
    """Return scaled camp transplant targets for the given alive team size."""
    if isinstance(team_size, bool):
        size = 2
    elif isinstance(team_size, int):
        size = team_size
    elif isinstance(team_size, float) and math.isfinite(team_size):
        size = int(team_size)
    else:
        size = 2
    if size >= 3:
        return dict(SQUAD_TRANSPLANT_TARGETS)
    return dict(TRANSPLANT_TARGETS)

DIG_PREFABS: dict[str, str] = {
    "dug_grass": "grass",
    "dug_sapling": "sapling",
    "dug_berrybush": "berrybush",
    "dug_berrybush2": "berrybush",
    "dug_berrybush_juicy": "berrybush",
    "pinecone": "camp_trees",
    "acorn": "camp_trees",
    "twiggy_nut": "camp_trees",
}

NEEDS_FERTILIZER_AFTER_PLANT: frozenset[str] = frozenset({"grass", "berrybush"})

SAFE_FERTILIZERS: tuple[str, ...] = (
    "spoiled_food",
    "poop",
    "guano",
    "glommerfuel",
    "compost",
    "rottenegg",
)

DUG_ITEM_PREFABS: tuple[str, ...] = (
    "dug_berrybush",
    "dug_berrybush2",
    "dug_berrybush_juicy",
    "dug_grass",
    "dug_sapling",
)

TREE_SEED_PREFABS: tuple[str, ...] = (
    "pinecone",
    "acorn",
    "twiggy_nut",
)

SHOVEL_PREFABS: tuple[str, ...] = (
    "goldenshovel",
    "shovel",
)

DIGGABLE_CATEGORIES: tuple[str, ...] = ("berrybush", "grass", "sapling")
FERTILIZE_PRIORITY_ORDER: tuple[str, ...] = ("berrybush", "grass")
PLANT_PREFAB_PRIORITY_ORDER: tuple[str, ...] = DUG_ITEM_PREFABS + TREE_SEED_PREFABS

STOP_FAR_TRANSPLANT_DAYS: float = 2.0
HUNGER_PAUSE_RATIO: float = 0.45
HEALTH_PAUSE_RATIO: float = 0.50
FREEZING_TEMP_C: float = 10.0
OVERHEATING_TEMP_C: float = 65.0
NEARBY_HOSTILE_DISTANCE: float = 16.0
FIREPIT_PLANT_CLEARANCE: float = float(ZONE_BOUNDS["core_hearth"][1])  # 6.5 units
FIREPIT_TREE_CLEARANCE: float = 8.0
THREAT_CELL_SIZE: float = 32.0

_EPS: float = 1e-9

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

_CATEGORY_ALIASES: dict[str, str] = {
    "grass": "grass",
    "grass_tuft": "grass",
    "dug_grass": "grass",
    "sapling": "sapling",
    "sapling_moon": "sapling",
    "dug_sapling": "sapling",
    "berrybush": "berrybush",
    "berrybush2": "berrybush",
    "berrybush_juicy": "berrybush",
    "dug_berrybush": "berrybush",
    "dug_berrybush2": "berrybush",
    "dug_berrybush_juicy": "berrybush",
    "berry": "berrybush",
    "camp_trees": "camp_trees",
    "trees": "camp_trees",
    "tree": "camp_trees",
    "evergreen": "camp_trees",
    "deciduoustree": "camp_trees",
    "twiggy": "camp_trees",
    "twiggytree": "camp_trees",
    "pinecone": "camp_trees",
    "acorn": "camp_trees",
    "twiggy_nut": "camp_trees",
}

_FIXTURE_ALIASES: dict[str, str] = {
    "flingomatic": "firesuppressor",
    "firesuppressor": "firesuppressor",
    "sciencemachine": "researchlab",
    "alchemyengine": "researchlab2",
    "crockpot": "cookpot",
    "chest": "treasurechest",
}

_CATEGORY_LABELS_ZH: dict[str, str] = {
    "grass": "草丛",
    "sapling": "树苗",
    "berrybush": "浆果丛",
    "camp_trees": "营地林木",
}

_FERTILIZER_LABELS_ZH: dict[str, str] = {
    "spoiled_food": "腐烂物",
    "poop": "粪肥",
    "guano": "蝙蝠粪",
    "glommerfuel": "格罗姆黏液",
    "compost": "堆肥",
    "rottenegg": "臭鸡蛋",
}

_SAFE_FERTILIZER_SOURCE_HINTS_ZH: tuple[str, ...] = (
    "腐烂物(spoiled_food)：留存过期浆果/花瓣/采摘蔬果自然腐烂",
    "粪肥(poop)：草原拾取牛粪，或喂猪人花瓣/浆果换取粪肥",
    "堆肥(compost)：使用堆肥桶投入腐烂/植物料制作",
    "其他安全肥：洞穴蝙蝠粪(guano)、格罗姆黏液(glommerfuel)、臭鸡蛋(rottenegg)",
)

_STAGE_LABELS_ZH: dict[str, str] = {
    "paused_for_safety": "安全暂停",
    "season_blocked": "季节受阻",
    "fertilize_planted": "优先施肥复产",
    "plant_carried": "优先营地定植",
    "dig_wild": "外出挖掘移栽",
    "need_shovel": "缺少可用铲子",
    "complete": "移栽目标达成",
}

_SAFETY_REASON_LABELS_ZH: dict[str, str] = {
    "buddy_dead": "伙伴已阵亡",
    "active_danger": "存在敌对威胁/逃生中",
    "night_or_darkness": "夜晚或无照明黑暗环境",
    "freezing": "失温过冷",
    "overheating": "过热中暑风险",
    "low_hunger": "饱食度低于45%",
    "low_health": "生命值低于50%",
}


# ---- Pure Normalization Helpers ----


def _is_finite_num(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _norm_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned if cleaned else None
    return None


def _non_neg_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _normalize_ratio(value: Any) -> float | None:
    if not _is_finite_num(value):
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
    if isinstance(raw, dict):
        if _is_finite_num(raw.get("x")) and _is_finite_num(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        nested = raw.get("position") if "position" in raw else raw.get("pos")
        if nested is not None and nested is not raw:
            return _parse_point(nested)
        return None
    if isinstance(raw, (tuple, list)) and len(raw) == 2:
        if _is_finite_num(raw[0]) and _is_finite_num(raw[1]):
            return (float(raw[0]), float(raw[1]))
    return None


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _normalize_season(raw: Any) -> str | None:
    key = _norm_str(raw)
    if key is None:
        return None
    return _SEASON_ALIASES.get(key, key)


def _extract_world(obs: dict[str, Any], peer_obs: dict[str, Any]) -> tuple[str | None, float | None, str]:
    w1 = _as_dict(obs.get("world"))
    w2 = _as_dict(peer_obs.get("world"))

    season = _normalize_season(w1.get("season")) or _normalize_season(w2.get("season"))

    raw_left = w1.get("remaining_days_in_season")
    if not (_is_finite_num(raw_left) and float(raw_left) >= 0.0):
        raw_left = w1.get("remaining_days")
    if not (_is_finite_num(raw_left) and float(raw_left) >= 0.0):
        raw_left = w2.get("remaining_days_in_season")
    if not (_is_finite_num(raw_left) and float(raw_left) >= 0.0):
        raw_left = w2.get("remaining_days")
    remaining_days = float(raw_left) if _is_finite_num(raw_left) and float(raw_left) >= 0.0 else None

    raw_phase = _norm_str(w1.get("phase")) or _norm_str(w2.get("phase"))
    day_phase = raw_phase if raw_phase in ("day", "dusk", "night") else "unknown"

    return season, remaining_days, day_phase


def _extract_buddy(obs: dict[str, Any]) -> dict[str, Any]:
    buddy = obs.get("buddy")
    if isinstance(buddy, dict):
        return buddy
    player = obs.get("player")
    if isinstance(player, dict):
        return player
    return {}


def _is_entry_usable(entry: dict[str, Any]) -> bool:
    if entry.get("usable") is False:
        return False
    if entry.get("broken") is True:
        return False
    for key in ("durability", "percent", "condition", "finiteuses", "uses"):
        if key in entry and _is_finite_num(entry[key]):
            if float(entry[key]) <= 0.0:
                return False
    return True


def _extract_inventory_counts(obs: dict[str, Any]) -> dict[str, int]:
    """Extract sanitized {prefab: count} from buddy inventory (skipping unusable entries)."""
    buddy = _extract_buddy(obs)
    raw_inv = buddy.get("inventory")
    counts: dict[str, int] = {}

    if isinstance(raw_inv, dict):
        if ("items" in raw_inv or "equipped" in raw_inv) and (
            isinstance(raw_inv.get("items"), list) or isinstance(raw_inv.get("equipped"), list)
        ):
            for group in ("items", "equipped"):
                for entry in _as_list(raw_inv.get(group)):
                    item = _as_dict(entry)
                    prefab = _norm_str(item.get("prefab"))
                    if not prefab or not _is_entry_usable(item):
                        continue
                    qty = _non_neg_int(item.get("count", 1))
                    if qty > 0:
                        counts[prefab] = counts.get(prefab, 0) + qty
            return counts

        for raw_key, raw_val in raw_inv.items():
            prefab = _norm_str(raw_key)
            if not prefab:
                continue
            if isinstance(raw_val, dict):
                if not _is_entry_usable(raw_val):
                    continue
                qty = _non_neg_int(raw_val.get("count", 1))
            else:
                qty = _non_neg_int(raw_val)
            if qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
        return counts

    if isinstance(raw_inv, list):
        for entry in raw_inv:
            item = _as_dict(entry)
            prefab = _norm_str(item.get("prefab"))
            if not prefab or not _is_entry_usable(item):
                continue
            qty = _non_neg_int(item.get("count", 1))
            if qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty

    return counts


def _find_usable_shovel(obs: dict[str, Any], inv_counts: dict[str, int]) -> str | None:
    """Return best usable shovel prefab ('goldenshovel' preferred over 'shovel'), or None.

    Respects durability/usable flags in ``obs['equipment']`` and ``buddy['equipped']``.
    If an equipment entry explicitly marks a prefab broken/unusable and inventory has
    no extra copy, that shovel is not considered usable.
    """
    buddy = _extract_buddy(obs)
    usable_eq: set[str] = set()
    broken_eq_counts: dict[str, int] = {}

    def _scan_collection(raw: Any) -> None:
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str):
                    p = _norm_str(entry)
                    if p in SHOVEL_PREFABS:
                        usable_eq.add(p)
                elif isinstance(entry, dict):
                    p = _norm_str(entry.get("prefab"))
                    if p in SHOVEL_PREFABS:
                        if _is_entry_usable(entry):
                            usable_eq.add(p)
                        else:
                            broken_eq_counts[p] = broken_eq_counts.get(p, 0) + 1
        elif isinstance(raw, dict):
            for val in raw.values():
                if isinstance(val, str):
                    p = _norm_str(val)
                    if p in SHOVEL_PREFABS:
                        usable_eq.add(p)
                elif isinstance(val, dict):
                    p = _norm_str(val.get("prefab"))
                    if p in SHOVEL_PREFABS:
                        if _is_entry_usable(val):
                            usable_eq.add(p)
                        else:
                            broken_eq_counts[p] = broken_eq_counts.get(p, 0) + 1

    _scan_collection(obs.get("equipment"))
    _scan_collection(buddy.get("equipped"))

    for prefab in SHOVEL_PREFABS:
        if prefab in usable_eq:
            return prefab
        inv_qty = inv_counts.get(prefab, 0)
        if inv_qty > broken_eq_counts.get(prefab, 0):
            return prefab

    return None


def _extract_vital_ratio(
    buddy: dict[str, Any],
    *,
    cur_key: str,
    max_key: str,
    pct_keys: tuple[str, ...],
) -> float | None:
    cur = buddy.get(cur_key)
    mx = buddy.get(max_key)
    if _is_finite_num(cur) and _is_finite_num(mx) and float(mx) > 0.0:
        return max(0.0, min(1.0, float(cur) / float(mx)))
    for key in pct_keys:
        if key in buddy and _is_finite_num(buddy[key]):
            return _normalize_ratio(buddy[key])
    return None


def _check_safety_pause(
    obs: dict[str, Any],
    day_phase: str,
) -> list[str]:
    """Return ordered list of safety pause reasons (empty if safe to work)."""
    buddy = _extract_buddy(obs)
    reasons: list[str] = []

    if buddy.get("dead") is True or buddy.get("is_dead") is True:
        reasons.append("buddy_dead")

    # Active danger: escape flag or nearby/targeting hostile enemy
    danger = bool(obs.get("escape")) or bool(buddy.get("escape")) or bool(buddy.get("in_combat"))
    if not danger:
        for field in ("enemies", "threats", "nearby"):
            for entry in _as_list(obs.get(field)):
                if not isinstance(entry, dict):
                    continue
                if entry.get("targeting_buddy") is True:
                    danger = True
                    break
                if entry.get("hostile") is True:
                    dist = entry.get("distance")
                    if not _is_finite_num(dist) or float(dist) <= NEARBY_HOSTILE_DISTANCE:
                        danger = True
                        break
            if danger:
                break
    if danger:
        reasons.append("active_danger")

    # Freezing / overheating
    temp = buddy.get("temperature")
    is_freezing = buddy.get("freezing") is True or (
        _is_finite_num(temp) and float(temp) <= FREEZING_TEMP_C
    )
    if is_freezing:
        reasons.append("freezing")

    is_overheating = buddy.get("overheating") is True or (
        _is_finite_num(temp) and float(temp) >= OVERHEATING_TEMP_C
    )
    if is_overheating:
        reasons.append("overheating")

    # Night / darkness
    if day_phase == "night" or buddy.get("in_light") is False:
        reasons.append("night_or_darkness")

    # Vitals thresholds: hunger < 45%, health < 50%
    hunger_ratio = _extract_vital_ratio(
        buddy,
        cur_key="hunger",
        max_key="hunger_max",
        pct_keys=("hunger_percent", "hunger_pct", "hunger_ratio"),
    )
    if hunger_ratio is not None and hunger_ratio < HUNGER_PAUSE_RATIO - _EPS:
        reasons.append("low_hunger")

    health_ratio = _extract_vital_ratio(
        buddy,
        cur_key="health",
        max_key="health_max",
        pct_keys=("health_percent", "health_pct", "health_ratio"),
    )
    if health_ratio is not None and health_ratio < HEALTH_PAUSE_RATIO - _EPS:
        reasons.append("low_health")

    return reasons


def _ingest_fixtures(
    raw: Any,
    prefabs_found: set[str],
    positioned_structures: list[dict[str, Any]],
) -> None:
    if raw is None:
        return
    if isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            if isinstance(item, str):
                p = _norm_str(item)
                if p:
                    prefabs_found.add(_FIXTURE_ALIASES.get(p, p))
            elif isinstance(item, dict):
                status = _norm_str(item.get("status"))
                if status in ("missing", "absent", "destroyed") or item.get("status") is False:
                    continue
                if item.get("present") is False:
                    continue
                raw_p = item.get("semantic_prefab") or item.get("prefab") or item.get("name")
                p = _norm_str(raw_p)
                if not p:
                    continue
                canon = _FIXTURE_ALIASES.get(p, p)
                prefabs_found.add(canon)
                pt = _parse_point(item)
                if pt is not None:
                    positioned_structures.append({"prefab": canon, "x": pt[0], "z": pt[1]})
    elif isinstance(raw, dict):
        handled_nested = False
        for key in ("buildings", "fixtures", "structures"):
            if key in raw:
                _ingest_fixtures(raw.get(key), prefabs_found, positioned_structures)
                handled_nested = True
        if handled_nested:
            return
        # Treat as {prefab: bool | int | dict}
        for raw_k, raw_v in raw.items():
            p = _norm_str(raw_k)
            if not p:
                continue
            canon = _FIXTURE_ALIASES.get(p, p)
            if isinstance(raw_v, bool):
                if raw_v:
                    prefabs_found.add(canon)
            elif _is_finite_num(raw_v):
                if float(raw_v) > 0.0:
                    prefabs_found.add(canon)
            elif isinstance(raw_v, dict):
                status = _norm_str(raw_v.get("status"))
                if status in ("missing", "absent", "destroyed") or raw_v.get("present") is False:
                    continue
                prefabs_found.add(canon)
                pt = _parse_point(raw_v)
                if pt is not None:
                    positioned_structures.append({"prefab": canon, "x": pt[0], "z": pt[1]})
            elif isinstance(raw_v, (list, tuple)):
                for sub in raw_v:
                    if isinstance(sub, dict):
                        pt = _parse_point(sub)
                        prefabs_found.add(canon)
                        if pt is not None:
                            positioned_structures.append({"prefab": canon, "x": pt[0], "z": pt[1]})


def _collect_camp_fixtures(
    camp_fixtures: Any,
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
) -> tuple[set[str], list[dict[str, Any]]]:
    prefabs_found: set[str] = set()
    structures: list[dict[str, Any]] = []

    _ingest_fixtures(camp_fixtures, prefabs_found, structures)
    for src in (obs, peer_obs):
        if not src:
            continue
        _ingest_fixtures(src.get("camp_fixtures"), prefabs_found, structures)
        _ingest_fixtures(src.get("structures"), prefabs_found, structures)
        places = _as_dict(src.get("places"))
        _ingest_fixtures(places.get("buildings"), prefabs_found, structures)
        camp_work = _as_dict(src.get("camp_work"))
        _ingest_fixtures(camp_work.get("fixtures"), prefabs_found, structures)

    # Deduplicate positioned structures deterministically
    seen: set[tuple[str, float, float]] = set()
    deduped: list[dict[str, Any]] = []
    for row in structures:
        key = (row["prefab"], round(row["x"], 3), round(row["z"], 3))
        if key not in seen:
            seen.add(key)
            deduped.append(row)

    return prefabs_found, deduped


def _resolve_camp_anchor(
    camp_anchor: Any,
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    structures: list[dict[str, Any]],
) -> tuple[float, float] | None:
    pt = _parse_point(camp_anchor)
    if pt is not None:
        return pt
    for src in (obs, peer_obs):
        if not src:
            continue
        for key in ("camp_anchor", "home", "camp"):
            pt = _parse_point(src.get(key))
            if pt is not None:
                return pt
        places = _as_dict(src.get("places"))
        for key in ("home", "camp", "camp_anchor"):
            pt = _parse_point(places.get(key))
            if pt is not None:
                return pt
    for row in structures:
        if row["prefab"] == "firepit":
            return (row["x"], row["z"])
    return None


def _sanitize_category_counts(raw: Any) -> tuple[dict[str, int], list[str]]:
    """Return normalized category counts across TRANSPLANT_TARGETS + ignored keys."""
    counts = {cat: 0 for cat in TRANSPLANT_TARGETS}
    if not isinstance(raw, dict):
        return counts, []
    for raw_k, raw_v in raw.items():
        key = _norm_str(raw_k)
        if not key:
            continue
        qty = _non_neg_int(raw_v)
        if qty <= 0:
            continue
        cat = _CATEGORY_ALIASES.get(key)
        if cat in counts:
            counts[cat] += qty
    return counts, []


def _sanitize_hazard_zones(raw: Any) -> list[dict[str, Any]]:
    """Normalize hazard_zones (circle dicts, (x,z,r) tuples, or buddy_threat area cells)."""
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, dict)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            pt = _parse_point(item)
            radius = item.get("radius", item.get("r"))
            if pt is not None and _is_finite_num(radius) and float(radius) > 0.0:
                entry: dict[str, Any] = {"x": pt[0], "z": pt[1], "radius": float(radius)}
                name = item.get("name") or item.get("kind") or item.get("reason")
                if name:
                    entry["name"] = str(name)
                out.append(entry)
                continue
            # Support buddy_threat grid cells: {"area": [ax, az], "expires_in_s": ttl}
            area = item.get("area")
            ttl = item.get("expires_in_s")
            if (
                isinstance(area, (list, tuple))
                and len(area) == 2
                and all(isinstance(i, int) and not isinstance(i, bool) for i in area)
                and (ttl is None or (_is_finite_num(ttl) and float(ttl) > 0.0))
            ):
                cx = (area[0] + 0.5) * THREAT_CELL_SIZE
                cz = (area[1] + 0.5) * THREAT_CELL_SIZE
                out.append({"x": cx, "z": cz, "radius": THREAT_CELL_SIZE / 2.0, "name": "threat_cell"})
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            if (
                _is_finite_num(item[0])
                and _is_finite_num(item[1])
                and _is_finite_num(item[2])
                and float(item[2]) > 0.0
            ):
                out.append({"x": float(item[0]), "z": float(item[1]), "radius": float(item[2])})
    return out


def _ring_points(
    center: tuple[float, float],
    radii: Iterable[float],
    angle_count: int = 24,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    cx, cz = center
    for r in radii:
        for idx in range(angle_count):
            theta = (2.0 * math.pi * idx) / angle_count
            pts.append((round(cx + r * math.cos(theta), 2), round(cz + r * math.sin(theta), 2)))
    return pts


def _propose_transplant_spot(
    category: str,
    *,
    anchor_pt: tuple[float, float] | None,
    structures: list[dict[str, Any]],
    buddy_pos: tuple[float, float] | None,
    hazards: list[dict[str, Any]],
    local_only: bool = False,
) -> dict[str, Any] | None:
    """Deterministically pick a safe camp planting spot via buddy_placement_guard.

    - Respects ``buddy_placement_guard`` spacing, outer_camp radii, and hazard avoidance.
    - Stays outside ``firepit`` core hearth clearance (>=6.5 for tufts/bushes, >=8.0 for trees).
    - Strongly prefers spots inside ``firesuppressor`` 15-unit radius when one is present.
    """
    if anchor_pt is None:
        return None

    firepits = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firepit"]
    firesuppressors = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firesuppressor"]

    min_fp_clearance = FIREPIT_TREE_CLEARANCE if category == "camp_trees" else FIREPIT_PLANT_CLEARANCE

    candidates_raw: list[tuple[float, float]] = []
    if local_only:
        # The live dispatcher never asks for a trip. Leave the core clear
        # for the science machine, pot and permanent hearth.
        candidates_raw.extend(_ring_points(anchor_pt, (9.5, 11.5)))
    elif firesuppressors:
        for fs in firesuppressors:
            candidates_raw.extend(_ring_points(fs, (4.0, 6.5, 9.0, 11.5, 13.5, 14.5), angle_count=24))
    if not local_only:
        candidates_raw.extend(_ring_points(anchor_pt, (9.5, 11.5, 13.5, 15.5, 17.5, 7.5, 19.5), angle_count=24))

    seen: set[tuple[float, float]] = set()
    candidates: list[tuple[float, float]] = []
    for pt in candidates_raw:
        if pt not in seen:
            seen.add(pt)
            candidates.append(pt)

    best_key: tuple[float, float, float, float] | None = None
    best_spot: dict[str, Any] | None = None

    for pt in candidates:
        if local_only and (not buddy_pos or _distance(pt, buddy_pos) > 17.9):
            continue
        # Keep flammable camp plants outside the firepit core hearth zone.
        if firepits:
            nearest_fp = min(_distance(pt, fp) for fp in firepits)
            if nearest_fp < min_fp_clearance - _EPS:
                continue

        res = validate_candidate_placement(
            category,
            {"x": pt[0], "z": pt[1]},
            camp_anchor=anchor_pt,
            existing_structures=structures,
            buddy_pos=buddy_pos,
            hazard_zones=hazards,
        )
        if not res["ok"]:
            continue

        anchor_dist = _distance(pt, anchor_pt)
        covered_by_fs = False
        score = 100.0

        if firesuppressors:
            nearest_fs = min(_distance(pt, fs) for fs in firesuppressors)
            if nearest_fs <= FIRESUPPRESSOR_RADIUS - 0.25:
                covered_by_fs = True
                score += 140.0 - abs(nearest_fs - 8.5) * 1.2
            elif nearest_fs <= FIRESUPPRESSOR_RADIUS + _EPS:
                covered_by_fs = True
                score += 110.0
            else:
                score -= 120.0

        warnings = list(res.get("warnings") or [])
        if "outside_zone_bounds" in warnings:
            score -= 20.0 if firesuppressors else 50.0
        if "outside_firesuppressor_coverage" in warnings:
            score -= 40.0
        if "buddy_too_far_walk_closer" in warnings:
            score -= 3.0

        clearance = res.get("min_clearance")
        if clearance is not None:
            score += min(float(clearance), 6.0) * 1.5

        target_r = 14.0 if category == "camp_trees" else 12.0
        score -= abs(anchor_dist - target_r) * 1.8

        rank_key = (
            round(score, 6),
            -round(anchor_dist, 6),
            -pt[0],
            -pt[1],
        )
        if best_key is None or rank_key > best_key:
            best_key = rank_key
            best_spot = {
                "x": pt[0],
                "z": pt[1],
                "zone": res["zone"],
                "anchor_distance": res["anchor_distance"],
                "min_clearance": res["min_clearance"],
                "needs_walk_closer": bool(res["needs_walk_closer"]),
                "covered_by_firesuppressor": covered_by_fs,
                "outside_firepit_zone": True,
                "warnings": warnings,
            }

    return best_spot


def _build_summary_lines(
    *,
    stage: str,
    stop_far_transplant: bool,
    wildfire_risk: bool,
    safety_reasons: list[str],
    season_block_reason: str | None,
    deficits: dict[str, int],
    carried_dug: dict[str, int],
    fertilizer_available: dict[str, int],
    fertilizer_gap: dict[str, Any],
    shovel_prefab: str | None,
    recommended_actions: list[dict[str, Any]],
) -> list[str]:
    stage_zh = _STAGE_LABELS_ZH.get(stage, stage)
    deficit_parts = [
        f"{_CATEGORY_LABELS_ZH[c]}缺{deficits[c]}"
        for c in ("berrybush", "grass", "sapling", "camp_trees")
        if deficits.get(c, 0) > 0
    ]
    deficit_text = "、".join(deficit_parts) if deficit_parts else "全部达标"

    flags: list[str] = []
    if stop_far_transplant:
        flags.append("停止远距离移栽")
    if wildfire_risk:
        flags.append("夏季无雪球机自燃高危")
    flag_suffix = f"（{'；'.join(flags)}）" if flags else ""

    lines: list[str] = [f"移栽规划[{stage_zh}]{flag_suffix}：{deficit_text}。"]

    if stage == "paused_for_safety":
        reason_text = "、".join(_SAFETY_REASON_LABELS_ZH.get(r, r) for r in safety_reasons)
        lines.append(f"暂停原因：{reason_text}，优先保命恢复后再继续移栽。")
    elif stage == "season_blocked":
        if season_block_reason == "summer_missing_firesuppressor":
            lines.append("夏季缺少雪球发射器(firesuppressor)，禁止种植或扩建易燃浆果丛/草丛以防自燃毁家。")
        elif season_block_reason == "winter_dormant":
            lines.append("冬季植物停长且寒冷高危，暂停外出挖掘与移栽，专注保暖与储备。")
        else:
            lines.append("秋末最后2天强制停止远距离移栽，优先返营备冬。")
    elif stage == "fertilize_planted":
        fert_names = "、".join(
            f"{_FERTILIZER_LABELS_ZH.get(k, k)}x{v}" for k, v in fertilizer_available.items()
        )
        lines.append(
            f"优先使用随身肥料（{fert_names}）给已种浆果丛/草丛施肥复产，树苗与林木无需施肥。"
        )
    elif stage == "plant_carried":
        carried_text = "、".join(f"{k}x{v}" for k, v in carried_dug.items())
        lines.append(f"先在营地安全区定植随身携带物（{carried_text}），避开火坑与危险区后再考虑外挖。")
    elif stage == "dig_wild":
        dig_targets = [
            f"{_CATEGORY_LABELS_ZH[a['category']]}x{a['count']}"
            for a in recommended_actions
            if a.get("kind") == "dig_wild"
        ]
        lines.append(
            f"携带可用铲子({shovel_prefab})，可外出补挖{'、'.join(dig_targets)}，达上限即停。"
        )
    elif stage == "need_shovel":
        lines.append("缺少可用铲子(shovel/goldenshovel)，请先在科技旁制作或取用铲子后再外出挖掘。")
    else:
        if deficits.get("camp_trees", 0) > 0:
            lines.append(
                f"草/树苗/浆果丛移栽已达上限，营地林木仍缺{deficits['camp_trees']}棵（砍树获松果/桦栗果后补种）。"
            )
        else:
            lines.append("营地草丛、树苗、浆果丛与林木均已达规划上限，无需继续外挖。")

    shortage = fertilizer_gap.get("shortage", 0)
    if isinstance(shortage, int) and shortage > 0:
        lines.append(
            f"肥料缺口：尚缺{shortage}份（仅草丛/浆果丛需肥），建议收集腐烂物、牛粪/猪粪或堆肥。"
        )

    return lines[:3]


# ---- Public API ----


def evaluate_transplant_plan(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    planted_counts: Any = None,
    unfertilized_counts: Any = None,
    hazard_zones: Any = None,
    team_size: int = 2,
    local_only: bool = False,
) -> dict[str, Any]:
    """Evaluate deterministic camp transplant, fertilization, and cap plan.

    Pure, zero-I/O, zero-mutation function.
    """
    targets = transplant_targets_for(team_size)
    obs_map = _as_dict(obs)
    peer_map = _as_dict(peer_obs)
    buddy = _extract_buddy(obs_map)
    buddy_pos = _parse_point(buddy)

    season, remaining_days, day_phase = _extract_world(obs_map, peer_map)
    stop_far_transplant = (
        season == "winter"
        or (
            season == "autumn"
            and remaining_days is not None
            and remaining_days <= STOP_FAR_TRANSPLANT_DAYS + _EPS
        )
    )

    # Fixtures & camp geometry
    fixture_prefabs, structures = _collect_camp_fixtures(camp_fixtures, obs_map, peer_map)
    has_firesuppressor = "firesuppressor" in fixture_prefabs
    anchor_pt = _resolve_camp_anchor(camp_anchor, obs_map, peer_map, structures)
    sanitized_hazards = _sanitize_hazard_zones(hazard_zones)

    warnings: list[str] = []

    # Check if an existing firesuppressor covers a firepit (DST extinguish hazard)
    firepits = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firepit"]
    firesuppressors = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firesuppressor"]
    if firepits and firesuppressors:
        if any(
            _distance(fp, fs) <= FIRESUPPRESSOR_RADIUS + _EPS
            for fp in firepits
            for fs in firesuppressors
        ):
            warnings.append("firesuppressor_covers_firepit")

    # Inventory, dug items, tree seeds, fertilizers, usable shovel
    self_inv = _extract_inventory_counts(obs_map)
    peer_inv = _extract_inventory_counts(peer_map) if peer_map else {}

    carried_dug: dict[str, int] = {}
    carried_by_cat: dict[str, int] = {cat: 0 for cat in targets}
    for prefab in PLANT_PREFAB_PRIORITY_ORDER:
        qty = self_inv.get(prefab, 0)
        if qty > 0:
            carried_dug[prefab] = qty
            cat = DIG_PREFABS[prefab]
            carried_by_cat[cat] += qty

    peer_carried_dug: dict[str, int] = {}
    peer_carried_by_cat: dict[str, int] = {cat: 0 for cat in targets}
    for prefab in PLANT_PREFAB_PRIORITY_ORDER:
        qty = peer_inv.get(prefab, 0)
        if qty > 0:
            peer_carried_dug[prefab] = qty
            cat = DIG_PREFABS[prefab]
            peer_carried_by_cat[cat] += qty

    fertilizer_available: dict[str, int] = {}
    for prefab in SAFE_FERTILIZERS:
        qty = self_inv.get(prefab, 0)
        if qty > 0:
            fertilizer_available[prefab] = qty
    fertilizer_total = sum(fertilizer_available.values())
    preferred_fertilizer = next(iter(fertilizer_available), None)

    peer_fertilizer_total = sum(peer_inv.get(p, 0) for p in SAFE_FERTILIZERS)

    shovel_prefab = _find_usable_shovel(obs_map, self_inv)
    has_usable_shovel = shovel_prefab is not None

    # Planted counts & deficits (never mutating input dicts)
    raw_planted = planted_counts if planted_counts is not None else obs_map.get("planted_counts")
    clean_planted, _ = _sanitize_category_counts(raw_planted)

    deficits: dict[str, int] = {}
    for cat, cap in targets.items():
        effective = clean_planted[cat] + carried_by_cat[cat] + peer_carried_by_cat[cat]
        deficits[cat] = max(0, cap - effective)

    # Unfertilized counts — STRICTLY enforce NEEDS_FERTILIZER_AFTER_PLANT (grass & berrybush only!)
    raw_unfert = (
        unfertilized_counts
        if unfertilized_counts is not None
        else obs_map.get("unfertilized_counts")
    )
    clean_unfert_all, _ = _sanitize_category_counts(raw_unfert)
    ignored_no_fert = sorted(
        cat
        for cat, qty in clean_unfert_all.items()
        if qty > 0 and cat not in NEEDS_FERTILIZER_AFTER_PLANT
    )
    unfert_needing_fert: dict[str, int] = {
        cat: clean_unfert_all[cat] for cat in FERTILIZE_PRIORITY_ORDER
    }
    needed_fert_total = sum(unfert_needing_fert.values())
    fert_shortage = max(0, needed_fert_total - fertilizer_total)

    fertilizer_gap: dict[str, Any] = {
        "needed_total": needed_fert_total,
        "available_total": fertilizer_total,
        "shortage": fert_shortage,
        "by_category": dict(unfert_needing_fert),
        "ignored_no_fertilizer_needed": ignored_no_fert,
        "safe_sources": list(SAFE_FERTILIZERS) if fert_shortage > 0 else [],
        "source_hints": list(_SAFE_FERTILIZER_SOURCE_HINTS_ZH) if fert_shortage > 0 else [],
        "peer_available_total": peer_fertilizer_total,
    }

    # Determine plantable carried items:
    # - All dug_* items in inventory should be planted to clear slots & establish plants.
    # - Tree seeds (pinecone/acorn/twiggy_nut) are planted up to camp_trees remaining cap.
    plantable_items: list[tuple[str, str, int]] = []
    for prefab in DUG_ITEM_PREFABS:
        qty = carried_dug.get(prefab, 0)
        if qty > 0:
            plantable_items.append((prefab, DIG_PREFABS[prefab], qty))

    tree_room = max(0, targets["camp_trees"] - clean_planted["camp_trees"])
    for prefab in TREE_SEED_PREFABS:
        if tree_room <= 0:
            break
        qty = carried_dug.get(prefab, 0)
        if qty > 0:
            to_plant = min(qty, tree_room)
            plantable_items.append((prefab, "camp_trees", to_plant))
            tree_room -= to_plant

    diggable_deficits = {cat: deficits[cat] for cat in DIGGABLE_CATEGORIES if deficits[cat] > 0}
    wildfire_risk = season == "summer" and not has_firesuppressor
    if wildfire_risk:
        warnings.append("summer_wildfire_risk_no_firesuppressor")

    # ---- Stage Resolution ----

    safety_reasons = _check_safety_pause(obs_map, day_phase)
    recommended_actions: list[dict[str, Any]] = []
    season_block_reason: str | None = None
    placement_spot: dict[str, Any] | None = None

    if safety_reasons:
        stage = "paused_for_safety"
    elif season == "winter" and (
        needed_fert_total > 0 or bool(plantable_items) or bool(diggable_deficits)
    ):
        stage = "season_blocked"
        season_block_reason = "winter_dormant"
        recommended_actions.append({
            "priority": 1,
            "kind": "defer_far_transplant",
            "reason": "冬季严寒且移栽作物休眠停长，暂停挖掘与移栽，专注保暖与过冬储备",
        })
    elif wildfire_risk and (bool(plantable_items) or bool(diggable_deficits)):
        stage = "season_blocked"
        season_block_reason = "summer_missing_firesuppressor"
        recommended_actions.append({
            "priority": 1,
            "kind": "build_firesuppressor_first",
            "prefab": "firesuppressor",
            "reason": "夏季缺少雪球发射器(firesuppressor)，存在自燃毁家风险，禁止种植或扩建易燃浆果丛/草丛",
        })
    elif needed_fert_total > 0 and fertilizer_total > 0:
        stage = "fertilize_planted"
        rem_ferts = dict(fertilizer_available)
        for cat in FERTILIZE_PRIORITY_ORDER:
            need = unfert_needing_fert[cat]
            if need <= 0:
                continue
            for fert_prefab in SAFE_FERTILIZERS:
                if need <= 0:
                    break
                avail = rem_ferts.get(fert_prefab, 0)
                if avail <= 0:
                    continue
                use = min(need, avail)
                rem_ferts[fert_prefab] = avail - use
                need -= use
                recommended_actions.append({
                    "priority": 1,
                    "kind": "fertilize",
                    "category": cat,
                    "fertilizer": fert_prefab,
                    "count": use,
                    "reason": f"优先用{_FERTILIZER_LABELS_ZH.get(fert_prefab, fert_prefab)}给已种{_CATEGORY_LABELS_ZH[cat]}施肥复产",
                })
        if fert_shortage > 0:
            recommended_actions.append({
                "priority": 2,
                "kind": "acquire_fertilizer",
                "shortage": fert_shortage,
                "safe_sources": list(SAFE_FERTILIZERS),
                "peer_has_fertilizer": peer_fertilizer_total > 0,
                "reason": (
                    f"随身肥料尚缺{fert_shortage}份，可向队友交接或收集腐烂物/牛粪/堆肥"
                    if peer_fertilizer_total > 0
                    else f"随身肥料尚缺{fert_shortage}份，建议收集腐烂物(spoiled_food)、粪肥(poop)或堆肥(compost)"
                ),
            })
    elif plantable_items:
        stage = "plant_carried"
        primary_cat = plantable_items[0][1]
        placement_spot = _propose_transplant_spot(
            primary_cat,
            anchor_pt=anchor_pt,
            structures=structures,
            buddy_pos=buddy_pos,
            hazards=sanitized_hazards,
            local_only=local_only,
        )
        if anchor_pt is not None and placement_spot is None:
            warnings.append("no_safe_planting_spot")
        for prefab, cat, qty in plantable_items:
            spot = (
                placement_spot
                if cat == primary_cat
                else _propose_transplant_spot(
                    cat,
                    anchor_pt=anchor_pt,
                    structures=structures,
                    buddy_pos=buddy_pos,
                    hazards=sanitized_hazards,
                    local_only=local_only,
                )
            )
            recommended_actions.append({
                "priority": 2,
                "kind": "plant",
                "prefab": prefab,
                "category": cat,
                "count": qty,
                "position": {"x": spot["x"], "z": spot["z"]} if spot else None,
                "covered_by_firesuppressor": bool(spot["covered_by_firesuppressor"]) if spot else False,
                "needs_walk_closer": bool(spot["needs_walk_closer"]) if spot else False,
                "needs_fertilizer_after_plant": cat in NEEDS_FERTILIZER_AFTER_PLANT,
                "reason": (
                    f"优先在营地安全区种下随身{prefab}x{qty}"
                    + ("（种后需施肥复产）" if cat in NEEDS_FERTILIZER_AFTER_PLANT else "（种后无需施肥）")
                ),
            })
        if fert_shortage > 0:
            recommended_actions.append({
                "priority": 3,
                "kind": "acquire_fertilizer",
                "shortage": fert_shortage,
                "safe_sources": list(SAFE_FERTILIZERS),
                "peer_has_fertilizer": peer_fertilizer_total > 0,
                "reason": f"已种草丛/浆果丛尚缺{fert_shortage}份安全肥料，请补充腐烂物/粪肥/堆肥",
            })
    elif diggable_deficits:
        if stop_far_transplant:
            stage = "season_blocked"
            season_block_reason = (
                "winter_dormant" if season == "winter" else "autumn_pre_winter_cutoff"
            )
            recommended_actions.append({
                "priority": 1,
                "kind": "defer_far_transplant",
                "reason": "入冬前最后2天停止远距离移栽，优先返营核对燃料与防寒物资",
            })
        elif not has_usable_shovel:
            stage = "need_shovel"
            recommended_actions.append({
                "priority": 3,
                "kind": "craft_or_fetch_shovel",
                "prefab": "shovel",
                "alternatives": list(SHOVEL_PREFABS),
                "reason": "缺少可用铲子(shovel/goldenshovel)，需先在科学机器旁制作或取用后再外出挖掘",
            })
        else:
            stage = "dig_wild"
            for cat in DIGGABLE_CATEGORIES:
                qty = diggable_deficits.get(cat, 0)
                if qty <= 0:
                    continue
                recommended_actions.append({
                    "priority": 3,
                    "kind": "dig_wild",
                    "category": cat,
                    "count": qty,
                    "tool": shovel_prefab,
                    "reason": (
                        f"用{shovel_prefab}外出补挖{_CATEGORY_LABELS_ZH[cat]}最多{qty}株"
                        f"（达上限{targets[cat]}即停）"
                    ),
                })
        if fert_shortage > 0:
            recommended_actions.append({
                "priority": 2,
                "kind": "acquire_fertilizer",
                "shortage": fert_shortage,
                "safe_sources": list(SAFE_FERTILIZERS),
                "peer_has_fertilizer": peer_fertilizer_total > 0,
                "reason": f"已有{needed_fert_total}株草丛/浆果丛待施肥且缺少肥料，顺路收集安全肥源",
            })
    else:
        stage = "complete"
        if fert_shortage > 0:
            recommended_actions.append({
                "priority": 2,
                "kind": "acquire_fertilizer",
                "shortage": fert_shortage,
                "safe_sources": list(SAFE_FERTILIZERS),
                "peer_has_fertilizer": peer_fertilizer_total > 0,
                "reason": f"移栽数量已达上限，但仍有{needed_fert_total}株草丛/浆果丛缺肥复产",
            })

    summary_lines = _build_summary_lines(
        stage=stage,
        stop_far_transplant=stop_far_transplant,
        wildfire_risk=wildfire_risk,
        safety_reasons=safety_reasons,
        season_block_reason=season_block_reason,
        deficits=deficits,
        carried_dug=carried_dug,
        fertilizer_available=fertilizer_available,
        fertilizer_gap=fertilizer_gap,
        shovel_prefab=shovel_prefab,
        recommended_actions=recommended_actions,
    )

    return {
        "stage": stage,
        "stop_far_transplant": stop_far_transplant,
        "season": season,
        "remaining_days_in_season": remaining_days,
        "day_phase": day_phase,
        "safety_reasons": safety_reasons,
        "season_block_reason": season_block_reason,
        "wildfire_risk": wildfire_risk,
        "has_firesuppressor": has_firesuppressor,
        "has_usable_shovel": has_usable_shovel,
        "shovel_prefab": shovel_prefab,
        "targets": dict(targets),
        "planted_counts": dict(clean_planted),
        "deficits": deficits,
        "carried_dug": carried_dug,
        "peer_carried_dug": peer_carried_dug,
        "fertilizer_available": fertilizer_available,
        "fertilizer_total": fertilizer_total,
        "preferred_fertilizer": preferred_fertilizer,
        "fertilizer_gap": fertilizer_gap,
        "placement_spot": placement_spot,
        "warnings": warnings,
        "recommended_actions": recommended_actions,
        "summary_lines": summary_lines,
    }


def format_transplant_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese summary of an evaluate_transplant_plan result."""
    if not isinstance(plan, dict):
        return "移栽规划结果无效，无法生成摘要。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [str(line).strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    stage = str(plan.get("stage") or "unknown")
    stop_far = bool(plan.get("stop_far_transplant"))
    wildfire = bool(plan.get("wildfire_risk"))
    safety = [str(x) for x in _as_list(plan.get("safety_reasons")) if x]
    raw_def = _as_dict(plan.get("deficits"))
    deficits = {c: _non_neg_int(raw_def.get(c, 0)) for c in TRANSPLANT_TARGETS}
    carried = {
        str(k): _non_neg_int(v)
        for k, v in _as_dict(plan.get("carried_dug")).items()
        if _non_neg_int(v) > 0
    }
    ferts = {
        str(k): _non_neg_int(v)
        for k, v in _as_dict(plan.get("fertilizer_available")).items()
        if _non_neg_int(v) > 0
    }
    fert_gap = _as_dict(plan.get("fertilizer_gap"))
    actions = [a for a in _as_list(plan.get("recommended_actions")) if isinstance(a, dict)]

    lines = _build_summary_lines(
        stage=stage,
        stop_far_transplant=stop_far,
        wildfire_risk=wildfire,
        safety_reasons=safety,
        season_block_reason=plan.get("season_block_reason"),
        deficits=deficits,
        carried_dug=carried,
        fertilizer_available=ferts,
        fertilizer_gap=fert_gap,
        shovel_prefab=plan.get("shovel_prefab"),
        recommended_actions=actions,
    )
    return "\n".join(lines[:3])


__all__ = [
    "TRANSPLANT_TARGETS",
    "SQUAD_TRANSPLANT_TARGETS",
    "DIG_PREFABS",
    "NEEDS_FERTILIZER_AFTER_PLANT",
    "SAFE_FERTILIZERS",
    "DUG_ITEM_PREFABS",
    "TREE_SEED_PREFABS",
    "SHOVEL_PREFABS",
    "DIGGABLE_CATEGORIES",
    "transplant_targets_for",
    "evaluate_transplant_plan",
    "format_transplant_brief",
]
