"""Pure, deterministic hound tooth-trap arena layout & supply planner for DST-Buddy.

Zero-I/O, zero-network, zero-mutation strategy helper:
- Places and audits a camp-offset Tooth Trap arena in the safe ``22..34`` unit
  annulus away from ``camp_anchor`` (close enough to sprint to during hound
  barking warnings, far enough that Fire Hound death flames never ignite camp
  chests, crockpots, or farms).
- Flags existing traps placed ``< 18`` units from camp as Fire Hound base-burn
  risks.
- Scales target trap counts by survival day (``<20 -> 6``, ``20..44 -> 12``,
  ``45..69 -> 18``, ``>=70 -> 24``).
- Computes exact ``trap_teeth`` craftability and net raw material deficits
  (``log:1, rope:1 (3 cutgrass), houndstooth:1``) across own and optional peer
  inventories while protecting per-player emergency survival reserves
  (``cutgrass:5, log:2``).
- Generates deterministic, non-overlapping concentric grid placement coordinates
  spaced at ``TRAP_GRID_SPACING = 2.4`` units around ``arena_center``.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import math
from typing import Any

# ---------------------------------------------------------------------------
# Public Constants
# ---------------------------------------------------------------------------

ARENA_MIN_CAMP_OFFSET: float = 22.0
ARENA_MAX_CAMP_OFFSET: float = 34.0
ARENA_DEFAULT_CAMP_OFFSET: float = 26.0
TRAP_TOO_CLOSE_TO_CAMP_DISTANCE: float = 18.0
TRAP_GRID_SPACING: float = 2.4

TRAP_TEETH_RECIPE: dict[str, int] = {
    "log": 1,
    "rope": 1,
    "houndstooth": 1,
}
ROPE_CUTGRASS_COST: int = 3

EMERGENCY_RESERVE: dict[str, int] = {
    "cutgrass": 5,
    "log": 2,
}

MAX_NEXT_TRAP_POSITIONS: int = 6

# Clearance radii (DST world units)
_ARENA_HAZARD_BUFFER: float = 4.0
_ARENA_STRUCTURE_CLEARANCE: float = 8.0
_ARENA_RELAXED_HAZARD_BUFFER: float = 0.5
_ARENA_RELAXED_STRUCTURE_CLEARANCE: float = 3.5
_TRAP_HAZARD_BUFFER: float = 0.5
_TRAP_STRUCTURE_CLEARANCE: float = 3.0
_CLUSTER_RADIUS: float = 12.0
_CLEARANCE_SCORE_CAP: float = 24.0
_EPS: float = 1e-6

_CANDIDATE_RADII: tuple[float, ...] = (
    ARENA_DEFAULT_CAMP_OFFSET,
    28.0,
    24.0,
    30.0,
    22.5,
    32.0,
    33.5,
)
_CANDIDATE_ANGLE_STEPS: int = 36  # Every 10 degrees, starting at 0 deg (+x)

_TRAP_PREFABS: frozenset[str] = frozenset(
    {
        "trap_teeth",
        "trap_teeth_maxwell",
        "tooth_trap",
        "teeth_trap",
        "hound_trap",
        "trap",
    }
)

_SPRUNG_STATES: frozenset[str] = frozenset(
    {
        "sprung",
        "inactive",
        "triggered",
        "disarmed",
        "needs_reset",
        "unarmed",
    }
)

_ITEM_ALIASES: dict[str, str] = {
    "trap_teeth": "trap_teeth",
    "tooth_trap": "trap_teeth",
    "teeth_trap": "trap_teeth",
    "houndstooth": "houndstooth",
    "hound_tooth": "houndstooth",
    "log": "log",
    "logs": "log",
    "rope": "rope",
    "cutgrass": "cutgrass",
    "grass": "cutgrass",
}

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

_ACTION_LABELS_ZH: dict[str, str] = {
    "reset_sprung_traps": "重置已触发陷阱",
    "deploy_carried_traps": "部署随身犬牙陷阱",
    "craft_trap_teeth": "制作犬牙陷阱",
    "collect_houndstooth": "收集狗牙",
    "gather_trap_materials": "补充原木/草料",
}

_MATERIAL_LABELS_ZH: dict[str, str] = {
    "houndstooth": "狗牙",
    "log": "原木",
    "cutgrass": "草",
    "rope": "草绳",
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


def _parse_point(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, Mapping):
        if _is_finite_number(raw.get("x")) and _is_finite_number(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        nested = raw.get("position") if "position" in raw else raw.get("pos")
        if nested is not None and nested is not raw:
            return _parse_point(nested)
        return None
    if isinstance(raw, (tuple, list)) and len(raw) == 2:
        if _is_finite_number(raw[0]) and _is_finite_number(raw[1]):
            return (float(raw[0]), float(raw[1]))
    return None


def _normalize_day(day: Any) -> int:
    if isinstance(day, bool) or day is None:
        return 1
    if isinstance(day, (int, float)):
        if not math.isfinite(float(day)):
            return 1
        return max(1, int(day))
    if isinstance(day, str):
        cleaned = day.strip()
        if not cleaned:
            return 1
        try:
            val = float(cleaned)
        except ValueError:
            return 1
        if not math.isfinite(val):
            return 1
        return max(1, int(val))
    return 1


def _normalize_season(season: Any) -> str:
    if not isinstance(season, str):
        return "autumn"
    cleaned = season.strip().lower()
    return _SEASON_ALIASES.get(cleaned, "autumn")


def _normalize_item_key(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip().lower()
    return _ITEM_ALIASES.get(cleaned, cleaned)


def _positive_qty(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float):
        if math.isfinite(value) and value > 0 and value == int(value):
            return int(value)
    return 0


def _parse_inventory(raw: Any) -> Counter[str]:
    counts: Counter[str] = Counter()
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            key = _normalize_item_key(k)
            qty = _positive_qty(v)
            if key and qty > 0:
                counts[key] += qty
        return counts
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            raw_key = entry.get("prefab") or entry.get("item") or entry.get("name")
            key = _normalize_item_key(raw_key)
            if not key:
                continue
            raw_qty = entry.get("count", entry.get("qty", entry.get("amount", 1)))
            qty = _positive_qty(raw_qty)
            if qty > 0:
                counts[key] += qty
    return counts


def _apply_reserve(stock: Counter[str], reserve: Mapping[str, int]) -> Counter[str]:
    avail: Counter[str] = Counter()
    for key, qty in stock.items():
        rem = qty - reserve.get(key, 0)
        if rem > 0:
            avail[key] = rem
    return avail


def _parse_structures(existing_structures: Any) -> list[dict[str, Any]]:
    if not isinstance(existing_structures, Iterable) or isinstance(
        existing_structures, (str, bytes, Mapping)
    ):
        return []
    parsed: list[dict[str, Any]] = []
    for item in existing_structures:
        if isinstance(item, Mapping):
            status = item.get("status")
            if isinstance(status, str) and status.strip().lower() == "missing":
                continue
            if item.get("missing") is True or item.get("destroyed") is True:
                continue
            point = _parse_point(item)
            if point is None:
                continue
            raw_prefab = item.get("semantic_prefab") or item.get("prefab") or item.get("name")
            prefab = raw_prefab.strip().lower() if isinstance(raw_prefab, str) and raw_prefab.strip() else "unknown"
            parsed.append({"prefab": prefab, "x": point[0], "z": point[1]})
        else:
            point = _parse_point(item)
            if point is not None:
                parsed.append({"prefab": "unknown", "x": point[0], "z": point[1]})
    return parsed


def _parse_hazards(hazard_zones: Any) -> list[dict[str, Any]]:
    if not isinstance(hazard_zones, Iterable) or isinstance(
        hazard_zones, (str, bytes, Mapping)
    ):
        return []
    parsed: list[dict[str, Any]] = []
    for item in hazard_zones:
        if isinstance(item, Mapping):
            point = _parse_point(item)
            radius = item.get("radius", item.get("r"))
            if point is None or not _is_finite_number(radius) or float(radius) <= 0.0:
                continue
            name = item.get("name") or item.get("kind") or item.get("reason")
            parsed.append(
                {
                    "x": point[0],
                    "z": point[1],
                    "radius": float(radius),
                    "name": str(name) if name else None,
                }
            )
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            if (
                _is_finite_number(item[0])
                and _is_finite_number(item[1])
                and _is_finite_number(item[2])
                and float(item[2]) > 0.0
            ):
                parsed.append(
                    {
                        "x": float(item[0]),
                        "z": float(item[1]),
                        "radius": float(item[2]),
                        "name": None,
                    }
                )
    return parsed


def _is_trap_sprung(item: Mapping[str, Any]) -> bool:
    for flag in ("sprung", "is_sprung", "needs_reset", "triggered", "mine_inactive"):
        if item.get(flag) is True:
            return True
    for armed_flag in ("armed", "is_armed"):
        if item.get(armed_flag) is False:
            return True
    for state_key in ("state", "status"):
        val = item.get(state_key)
        if isinstance(val, str) and val.strip().lower() in _SPRUNG_STATES:
            return True
    return False


def _parse_traps(existing_traps: Any) -> list[dict[str, Any]]:
    if not isinstance(existing_traps, Iterable) or isinstance(
        existing_traps, (str, bytes, Mapping)
    ):
        return []
    parsed: list[dict[str, Any]] = []
    for item in existing_traps:
        if isinstance(item, Mapping):
            status = item.get("status")
            if isinstance(status, str) and status.strip().lower() in {"missing", "broken", "destroyed"}:
                continue
            if item.get("missing") is True or item.get("destroyed") is True:
                continue
            raw_prefab = item.get("semantic_prefab") or item.get("prefab") or item.get("name")
            if isinstance(raw_prefab, str) and raw_prefab.strip():
                norm_prefab = raw_prefab.strip().lower()
                if norm_prefab not in _TRAP_PREFABS and "trap" not in norm_prefab:
                    continue
            point = _parse_point(item)
            if point is None:
                continue
            parsed.append(
                {
                    "x": point[0],
                    "z": point[1],
                    "sprung": _is_trap_sprung(item),
                }
            )
        else:
            point = _parse_point(item)
            if point is not None:
                parsed.append({"x": point[0], "z": point[1], "sprung": False})
    return parsed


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


def _point_clear_of_structures(
    point: tuple[float, float],
    structures: list[dict[str, Any]],
    min_clearance: float,
) -> tuple[bool, float]:
    min_dist = math.inf
    for s in structures:
        dist = _distance(point, (s["x"], s["z"]))
        if dist < min_clearance - _EPS:
            return False, dist
        if dist < min_dist:
            min_dist = dist
    return True, min_dist


def _in_safe_arena_band(dist: float) -> bool:
    return (ARENA_MIN_CAMP_OFFSET - _EPS) <= dist <= (ARENA_MAX_CAMP_OFFSET + _EPS)


def _format_arena_center(
    point: tuple[float, float],
    anchor: tuple[float, float],
    *,
    source: str,
) -> dict[str, Any]:
    dist = _distance(point, anchor)
    return {
        "x": _round_coord(point[0]),
        "z": _round_coord(point[1]),
        "distance_from_camp": _round_coord(dist),
        "source": source,
    }


def _select_existing_trap_centroid(
    anchor: tuple[float, float],
    traps: list[dict[str, Any]],
    structures: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
) -> tuple[float, float] | None:
    """Return centroid of >= 2 valid traps in [22..34] if that centroid is safe."""
    in_band: list[tuple[float, float]] = []
    for t in traps:
        pt = (t["x"], t["z"])
        if not _in_safe_arena_band(_distance(pt, anchor)):
            continue
        clear_h, _ = _point_clear_of_hazards(pt, hazards, buffer=0.0)
        if not clear_h:
            continue
        in_band.append(pt)

    if len(in_band) < 2:
        return None

    def _is_valid_centroid(pts: list[tuple[float, float]]) -> tuple[float, float] | None:
        if len(pts) < 2:
            return None
        cx = sum(p[0] for p in pts) / len(pts)
        cz = sum(p[1] for p in pts) / len(pts)
        cand = (cx, cz)
        if not _in_safe_arena_band(_distance(cand, anchor)):
            return None
        ok_h, _ = _point_clear_of_hazards(cand, hazards, buffer=_ARENA_RELAXED_HAZARD_BUFFER)
        if not ok_h:
            return None
        ok_s, _ = _point_clear_of_structures(cand, structures, min_clearance=_ARENA_RELAXED_STRUCTURE_CLEARANCE)
        if not ok_s:
            return None
        return cand

    global_centroid = _is_valid_centroid(in_band)
    if global_centroid is not None:
        return global_centroid

    # Fallback if traps are split on opposite sides of camp so global mean lands inside camp:
    # pick the largest deterministic spatial cluster of >= 2 traps with a valid centroid.
    sorted_pts = sorted(in_band, key=lambda p: (round(p[0], 3), round(p[1], 3)))
    best_cluster: list[tuple[float, float]] = []
    best_centroid: tuple[float, float] | None = None
    for seed in sorted_pts:
        cluster = [p for p in sorted_pts if _distance(seed, p) <= _CLUSTER_RADIUS + _EPS]
        if len(cluster) < 2:
            continue
        cand = _is_valid_centroid(cluster)
        if cand is None:
            continue
        if len(cluster) > len(best_cluster):
            best_cluster = cluster
            best_centroid = cand
    return best_centroid


def _search_clean_offset_center(
    anchor: tuple[float, float],
    structures: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
) -> tuple[float, float] | None:
    """Deterministically pick a clean arena center, preferring 26.0 units from camp."""
    passes = (
        (_ARENA_HAZARD_BUFFER, _ARENA_STRUCTURE_CLEARANCE),
        (_ARENA_RELAXED_HAZARD_BUFFER, _ARENA_RELAXED_STRUCTURE_CLEARANCE),
        (0.0, 2.0),
    )
    for hazard_buf, struct_clr in passes:
        for radius in _CANDIDATE_RADII:
            best_pt: tuple[float, float] | None = None
            best_score: float = -1.0
            for idx in range(_CANDIDATE_ANGLE_STEPS):
                angle = (2.0 * math.pi * idx) / _CANDIDATE_ANGLE_STEPS
                cand = (
                    anchor[0] + radius * math.cos(angle),
                    anchor[1] + radius * math.sin(angle),
                )
                ok_h, margin_h = _point_clear_of_hazards(cand, hazards, buffer=hazard_buf)
                if not ok_h:
                    continue
                ok_s, dist_s = _point_clear_of_structures(cand, structures, min_clearance=struct_clr)
                if not ok_s:
                    continue
                clearance = min(margin_h, dist_s, _CLEARANCE_SCORE_CAP)
                if best_pt is None or clearance > best_score + _EPS:
                    best_pt = cand
                    best_score = clearance
            if best_pt is not None:
                return best_pt
    return None


def _generate_next_trap_positions(
    anchor: tuple[float, float],
    arena_center: tuple[float, float],
    *,
    limit: int,
    existing_traps: list[dict[str, Any]],
    structures: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate up to ``limit`` deterministic non-overlapping grid slots around ``arena_center``."""
    if limit <= 0:
        return []

    max_ring = 5
    offsets: list[tuple[int, int]] = []
    for gx in range(-max_ring, max_ring + 1):
        for gz in range(-max_ring, max_ring + 1):
            offsets.append((gx, gz))

    def _offset_sort_key(pair: tuple[int, int]) -> tuple[int, int, float, int, int]:
        gx, gz = pair
        dist_sq = gx * gx + gz * gz
        ring = max(abs(gx), abs(gz))
        angle = math.atan2(gz, gx)
        if angle < 0.0:
            angle += 2.0 * math.pi
        return (dist_sq, ring, round(angle, 6), gx, gz)

    offsets.sort(key=_offset_sort_key)

    occupied: list[tuple[float, float]] = [(t["x"], t["z"]) for t in existing_traps]
    selected: list[dict[str, Any]] = []
    selected_offsets: set[tuple[int, int]] = set()

    # Pass 1: strictly inside [22..34] safe band; Pass 2: anywhere >= 18.0 from camp
    # (for edge cases where an existing centroid sits right on the 22 or 34 boundary).
    band_modes = (True, False)
    for strict_band in band_modes:
        if len(selected) >= limit:
            break
        for gx, gz in offsets:
            if len(selected) >= limit:
                break
            if (gx, gz) in selected_offsets:
                continue
            px = arena_center[0] + gx * TRAP_GRID_SPACING
            pz = arena_center[1] + gz * TRAP_GRID_SPACING
            cand = (px, pz)
            camp_dist = _distance(cand, anchor)
            if strict_band:
                if not _in_safe_arena_band(camp_dist):
                    continue
            else:
                if camp_dist < TRAP_TOO_CLOSE_TO_CAMP_DISTANCE - _EPS:
                    continue

            ok_h, _ = _point_clear_of_hazards(cand, hazards, buffer=_TRAP_HAZARD_BUFFER)
            if not ok_h:
                continue
            ok_s, _ = _point_clear_of_structures(cand, structures, min_clearance=_TRAP_STRUCTURE_CLEARANCE)
            if not ok_s:
                continue
            if any(_distance(cand, pt) < TRAP_GRID_SPACING - _EPS for pt in occupied):
                continue

            occupied.append(cand)
            selected_offsets.add((gx, gz))
            selected.append(
                {
                    "x": _round_coord(px),
                    "z": _round_coord(pz),
                    "grid_offset": [gx, gz],
                    "distance_from_camp": _round_coord(camp_dist),
                }
            )
    return selected


# ---------------------------------------------------------------------------
# Public Core API
# ---------------------------------------------------------------------------


def target_trap_count(day: Any) -> int:
    """Return day-scaled Tooth Trap arena target count.

    - Day < 20  -> 6
    - Day 20..44 -> 12
    - Day 45..69 -> 18
    - Day >= 70 -> 24
    """
    d = _normalize_day(day)
    if d < 20:
        return 6
    if d <= 44:
        return 12
    if d <= 69:
        return 18
    return 24


def select_arena_center(
    camp_anchor: Any,
    *,
    existing_traps: Any = None,
    existing_structures: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any] | None:
    """Deterministically select a safe Hound Trap Arena center in [22..34] from camp.

    If ``>= 2`` valid existing traps already sit in the safe ``[22..34]`` band
    away from ``camp_anchor``, reuses their centroid (when safe); otherwise picks
    a clean spot preferring ``26.0`` units from ``camp_anchor`` while avoiding
    ``hazard_zones`` and ``existing_structures``.

    Returns ``None`` if ``camp_anchor`` is invalid or no safe spot exists.
    Never mutates any input.
    """
    anchor = _parse_point(camp_anchor)
    if anchor is None:
        return None

    traps = _parse_traps(existing_traps)
    structures = _parse_structures(existing_structures)
    hazards = _parse_hazards(hazard_zones)

    centroid = _select_existing_trap_centroid(anchor, traps, structures, hazards)
    if centroid is not None:
        return _format_arena_center(centroid, anchor, source="existing_traps_centroid")

    chosen = _search_clean_offset_center(anchor, structures, hazards)
    if chosen is None:
        return None
    return _format_arena_center(chosen, anchor, source="offset_candidate")


def evaluate_hound_trap_field(
    camp_anchor: Any,
    existing_traps: Any = None,
    *,
    inventory: Any = None,
    peer_inventory: Any = None,
    day: Any = 1,
    season: Any = "autumn",
    existing_structures: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Audit existing tooth traps, supply chain, and next arena placements.

    Pure, deterministic, zero-I/O, zero-mutation planner.
    """
    norm_day = _normalize_day(day)
    norm_season = _normalize_season(season)
    target_count = target_trap_count(norm_day)

    anchor = _parse_point(camp_anchor)
    traps = _parse_traps(existing_traps)
    structures = _parse_structures(existing_structures)
    hazards = _parse_hazards(hazard_zones)

    warnings: list[str] = []
    if anchor is None:
        warnings.append("invalid_camp_anchor")

    deployed_count = len(traps)
    sprung_count = sum(1 for t in traps if t["sprung"])
    too_close_to_camp_count = 0
    if anchor is not None:
        for t in traps:
            if _distance((t["x"], t["z"]), anchor) < TRAP_TOO_CLOSE_TO_CAMP_DISTANCE - _EPS:
                too_close_to_camp_count += 1
    safe_deployed_count = max(0, deployed_count - too_close_to_camp_count)

    if too_close_to_camp_count > 0:
        warnings.append("fire_hound_camp_burn_risk")

    arena_center: dict[str, Any] | None = None
    if anchor is not None:
        arena_center = select_arena_center(
            anchor,
            existing_traps=existing_traps,
            existing_structures=existing_structures,
            hazard_zones=hazard_zones,
        )
        if arena_center is None:
            warnings.append("no_safe_arena_center")

    trap_deficit = max(0, target_count - deployed_count)

    # Inventory parsing & emergency reserve protection (per player: cutgrass:5, log:2)
    own_stock = _parse_inventory(inventory)
    peer_stock = _parse_inventory(peer_inventory)

    own_carried_traps = own_stock["trap_teeth"]
    peer_carried_traps = peer_stock["trap_teeth"]
    carried_traps = own_carried_traps + peer_carried_traps

    own_avail = _apply_reserve(own_stock, EMERGENCY_RESERVE)
    peer_avail = _apply_reserve(peer_stock, EMERGENCY_RESERVE)

    avail_houndstooth = own_avail["houndstooth"] + peer_avail["houndstooth"]
    avail_log = own_avail["log"] + peer_avail["log"]
    avail_rope = own_avail["rope"] + peer_avail["rope"]
    avail_cutgrass = own_avail["cutgrass"] + peer_avail["cutgrass"]
    total_rope_equiv = avail_rope + (avail_cutgrass // ROPE_CUTGRASS_COST)

    traps_to_craft = max(0, trap_deficit - carried_traps)
    max_craftable_from_stock = min(
        avail_houndstooth // TRAP_TEETH_RECIPE["houndstooth"],
        avail_log // TRAP_TEETH_RECIPE["log"],
        total_rope_equiv // TRAP_TEETH_RECIPE["rope"],
    )
    craftable_now = min(traps_to_craft, max_craftable_from_stock)

    # Net raw material deficits for remaining traps_to_craft
    material_deficits: dict[str, int] = {}
    rope_to_craft_for_now = max(0, craftable_now * TRAP_TEETH_RECIPE["rope"] - avail_rope)
    if traps_to_craft > 0:
        need_tooth = traps_to_craft * TRAP_TEETH_RECIPE["houndstooth"]
        need_log = traps_to_craft * TRAP_TEETH_RECIPE["log"]
        need_rope = traps_to_craft * TRAP_TEETH_RECIPE["rope"]

        tooth_def = max(0, need_tooth - avail_houndstooth)
        log_def = max(0, need_log - avail_log)
        rope_still_needed = max(0, need_rope - avail_rope)
        cutgrass_def = max(0, rope_still_needed * ROPE_CUTGRASS_COST - avail_cutgrass)

        if cutgrass_def > 0:
            material_deficits["cutgrass"] = cutgrass_def
        if tooth_def > 0:
            material_deficits["houndstooth"] = tooth_def
        if log_def > 0:
            material_deficits["log"] = log_def

    # Track peer contributions used toward trap field readiness
    peer_contributions: dict[str, int] = {}
    if peer_carried_traps > 0 and trap_deficit > own_carried_traps:
        used_peer_traps = min(peer_carried_traps, trap_deficit - own_carried_traps)
        if used_peer_traps > 0:
            peer_contributions["trap_teeth"] = used_peer_traps
    if craftable_now > 0:
        need_tooth_now = craftable_now * TRAP_TEETH_RECIPE["houndstooth"]
        need_log_now = craftable_now * TRAP_TEETH_RECIPE["log"]
        need_rope_now = craftable_now * TRAP_TEETH_RECIPE["rope"]
        peer_tooth_used = min(peer_avail["houndstooth"], max(0, need_tooth_now - own_avail["houndstooth"]))
        peer_log_used = min(peer_avail["log"], max(0, need_log_now - own_avail["log"]))
        peer_rope_used = min(peer_avail["rope"], max(0, need_rope_now - own_avail["rope"]))
        rem_rope_for_grass = max(0, need_rope_now - own_avail["rope"] - peer_rope_used)
        need_grass_now = rem_rope_for_grass * ROPE_CUTGRASS_COST
        peer_grass_used = min(peer_avail["cutgrass"], max(0, need_grass_now - own_avail["cutgrass"]))
        for k, v in (
            ("cutgrass", peer_grass_used),
            ("houndstooth", peer_tooth_used),
            ("log", peer_log_used),
            ("rope", peer_rope_used),
        ):
            if v > 0:
                peer_contributions[k] = v

    # Deterministic non-overlapping concentric placement grid around arena_center
    next_trap_positions: list[dict[str, Any]] = []
    if anchor is not None and arena_center is not None and trap_deficit > 0:
        next_trap_positions = _generate_next_trap_positions(
            anchor,
            (float(arena_center["x"]), float(arena_center["z"])),
            limit=min(MAX_NEXT_TRAP_POSITIONS, trap_deficit),
            existing_traps=traps,
            structures=structures,
            hazards=hazards,
        )

    # Priority actions: reset_sprung_traps > deploy_carried_traps > craft_trap_teeth > collect_houndstooth
    priority_actions: list[str] = []
    if sprung_count > 0:
        priority_actions.append("reset_sprung_traps")
    if carried_traps > 0 and trap_deficit > 0 and arena_center is not None:
        priority_actions.append("deploy_carried_traps")
    if craftable_now > 0:
        priority_actions.append("craft_trap_teeth")
    if material_deficits.get("houndstooth", 0) > 0:
        priority_actions.append("collect_houndstooth")
    elif (
        material_deficits.get("log", 0) > 0 or material_deficits.get("cutgrass", 0) > 0
    ):
        priority_actions.append("gather_trap_materials")

    # Summary lines (1..3 concise Chinese lines)
    summary_lines: list[str] = []
    if arena_center is not None:
        line1 = (
            f"犬牙阵(第{norm_day}天)：已布 {deployed_count}/{target_count}"
            f"（待重置 {sprung_count}，缺口 {trap_deficit}），"
            f"阵心 ({arena_center['x']:.1f}, {arena_center['z']:.1f}) "
            f"距营 {arena_center['distance_from_camp']:.1f}。"
        )
    else:
        line1 = (
            f"犬牙阵(第{norm_day}天)：已布 {deployed_count}/{target_count}"
            f"（待重置 {sprung_count}，缺口 {trap_deficit}），暂未确定安全阵心。"
        )
    summary_lines.append(line1)

    detail_parts: list[str] = []
    if priority_actions:
        action_text = " > ".join(_ACTION_LABELS_ZH.get(a, a) for a in priority_actions)
        detail_parts.append(f"优先：{action_text}")
    else:
        detail_parts.append("犬牙阵已就绪，保持巡检重置")
    if craftable_now > 0:
        detail_parts.append(f"当前可造 {craftable_now} 个(已保护应急草5/木2)")
    if material_deficits:
        def_text = "、".join(
            f"{_MATERIAL_LABELS_ZH.get(k, k)}x{material_deficits[k]}"
            for k in sorted(material_deficits)
        )
        detail_parts.append(f"缺料：{def_text}")
    summary_lines.append("；".join(detail_parts) + "。")

    if too_close_to_camp_count > 0:
        season_note = "夏季火狗高发，" if norm_season == "summer" else ""
        summary_lines.append(
            f"警告：{season_note}有 {too_close_to_camp_count} 个犬牙陷阱距营地 <18 格，"
            "火狗自爆可能引燃营地箱子/锅灶，请外移至 22-34 格安全犬牙阵！"
        )

    return {
        "day": norm_day,
        "season": norm_season,
        "arena_center": arena_center,
        "target_count": target_count,
        "deployed_count": deployed_count,
        "safe_deployed_count": safe_deployed_count,
        "sprung_count": sprung_count,
        "too_close_to_camp_count": too_close_to_camp_count,
        "fire_hound_camp_risk": too_close_to_camp_count > 0,
        "trap_deficit": trap_deficit,
        "carried_traps": carried_traps,
        "own_carried_traps": own_carried_traps,
        "peer_carried_traps": peer_carried_traps,
        "traps_to_craft": traps_to_craft,
        "craftable_now": craftable_now,
        "max_craftable_from_stock": max_craftable_from_stock,
        "rope_to_craft": rope_to_craft_for_now,
        "material_deficits": material_deficits,
        "peer_contributions": peer_contributions,
        "next_trap_positions": next_trap_positions,
        "priority_actions": priority_actions,
        "warnings": warnings,
        "summary_lines": summary_lines,
    }


def format_hound_arena_brief(plan: Any) -> str:
    """Format a hound trap arena plan into a concise 1-3 line Chinese brief."""
    if not isinstance(plan, Mapping):
        return "犬牙阵：规划数据无效，暂无法生成简报。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [str(line).strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    deployed = plan.get("deployed_count", 0)
    target = plan.get("target_count", 0)
    sprung = plan.get("sprung_count", 0)
    deficit = plan.get("trap_deficit", 0)
    too_close = plan.get("too_close_to_camp_count", 0)
    center = plan.get("arena_center")

    if isinstance(center, Mapping) and _is_finite_number(center.get("x")) and _is_finite_number(center.get("z")):
        cx = _round_coord(float(center["x"]))
        cz = _round_coord(float(center["z"]))
        line1 = f"犬牙阵：已布 {deployed}/{target}（待重置 {sprung}，缺口 {deficit}），阵心 ({cx:.1f}, {cz:.1f})。"
    else:
        line1 = f"犬牙阵：已布 {deployed}/{target}（待重置 {sprung}，缺口 {deficit}）。"

    lines = [line1]
    actions = plan.get("priority_actions")
    if isinstance(actions, list) and actions:
        action_text = " > ".join(_ACTION_LABELS_ZH.get(str(a), str(a)) for a in actions)
        lines.append(f"优先动作：{action_text}。")
    if isinstance(too_close, int) and not isinstance(too_close, bool) and too_close > 0:
        lines.append(f"警告：{too_close} 个陷阱距营地 <18 格，存在火狗烧家风险！")

    return "\n".join(lines[:3])
