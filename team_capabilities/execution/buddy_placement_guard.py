"""Pure, deterministic camp layout planner & placement safety guard for DST-Buddy.

Zero I/O and zero input mutation. Plans concentric functional zones around a
camp anchor, enforces anti-wedging spacing, avoids hazard zones, checks buddy
placement reach, and respects Don't Starve Together protection rules
(Flingomatic 15-unit firepit-extinguish exclusion, Lightning Rod 40-unit
coverage, Firepit 10-unit light ring).
"""

from __future__ import annotations

import math
from typing import Any, Iterable

# Protection & operational radii (DST world units)
FIRESUPPRESSOR_RADIUS: float = 15.0
LIGHTNING_ROD_RADIUS: float = 40.0
FIREPIT_LIGHT_RADIUS: float = 10.0
MAX_REMOTE_PLACE_DISTANCE: float = 12.0

# Offset window for cold firepit relative to regular firepit
COLDFIREPIT_OFFSET_RANGE: tuple[float, float] = (5.0, 7.5)

PROTECTION_RADII: dict[str, float] = {
    "firesuppressor": FIRESUPPRESSOR_RADIUS,
    "lightning_rod": LIGHTNING_ROD_RADIUS,
    "firepit": FIREPIT_LIGHT_RADIUS,
    "coldfirepit": FIREPIT_LIGHT_RADIUS,
}

# Concentric functional zone distance bounds relative to camp_anchor
ZONE_BOUNDS: dict[str, tuple[float, float]] = {
    "core_hearth": (0.0, 6.5),
    "kitchen": (3.5, 7.5),
    "tech_storage": (5.0, 11.5),
    "outer_camp": (9.0, 18.0),
}

# Mapping from canonical structure prefab to functional zone
STRUCTURE_ZONES: dict[str, str] = {
    "firepit": "core_hearth",
    "coldfirepit": "core_hearth",
    "cookpot": "kitchen",
    "icebox": "kitchen",
    "zx_granary_veggie": "kitchen",
    "zx_granary_meat": "kitchen",
    "researchlab": "tech_storage",
    "researchlab2": "tech_storage",
    "treasurechest": "tech_storage",
    "lightning_rod": "tech_storage",
    "firesuppressor": "tech_storage",
    "meatrack": "outer_camp",
    "tent": "outer_camp",
    "siestaleanhut": "outer_camp",
    "farm_plot": "outer_camp",
}

# Minimum pairwise spacing (2.6..4.0 units) to prevent pathfinding wedging
STRUCTURE_MIN_SPACING: dict[str, float] = {
    "firepit": 3.2,
    "coldfirepit": 3.2,
    "cookpot": 2.8,
    "icebox": 2.6,
    "zx_granary_veggie": 3.0,
    "zx_granary_meat": 3.0,
    "treasurechest": 2.6,
    "researchlab": 3.2,
    "researchlab2": 3.6,
    "lightning_rod": 2.8,
    "firesuppressor": 3.4,
    "meatrack": 3.0,
    "tent": 4.0,
    "siestaleanhut": 4.0,
    "farm_plot": 4.0,
}

DEFAULT_MIN_SPACING: float = 3.0
DEFAULT_ZONE: str = "outer_camp"

FLAMMABLE_STRUCTURES: frozenset[str] = frozenset({
    "researchlab",
    "researchlab2",
    "treasurechest",
    "zx_granary_veggie",
    "zx_granary_meat",
    "cookpot",
    "meatrack",
    "tent",
    "siestaleanhut",
    "farm_plot",
})

NON_FLAMMABLE_STRUCTURES: frozenset[str] = frozenset({
    "firepit",
    "coldfirepit",
    "lightning_rod",
    "firesuppressor",
    "icebox",
})

_PREFAB_ALIASES: dict[str, str] = {
    "sciencemachine": "researchlab",
    "alchemyengine": "researchlab2",
    "flingomatic": "firesuppressor",
    "crockpot": "cookpot",
    "chest": "treasurechest",
    "slow_farmplot": "farm_plot",
    "fast_farmplot": "farm_plot",
}

_SEASON_ALIASES: dict[str, str] = {
    "spring": "spring",
    "春": "spring",
    "春季": "spring",
    "summer": "summer",
    "夏": "summer",
    "夏季": "summer",
    "autumn": "autumn",
    "fall": "autumn",
    "秋": "autumn",
    "秋季": "autumn",
    "winter": "winter",
    "冬": "winter",
    "冬季": "winter",
}

_EPS: float = 1e-9


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _normalize_prefab(prefab: Any) -> str | None:
    if not isinstance(prefab, str):
        return None
    cleaned = prefab.strip().lower()
    if not cleaned:
        return None
    return _PREFAB_ALIASES.get(cleaned, cleaned)


def _normalize_season(season: Any) -> str | None:
    if not isinstance(season, str):
        return None
    cleaned = season.strip().lower()
    if not cleaned:
        return None
    return _SEASON_ALIASES.get(cleaned, cleaned)


def _parse_point(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, dict):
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


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _get_zone(prefab: str) -> str:
    return STRUCTURE_ZONES.get(prefab, DEFAULT_ZONE)


def _get_min_spacing(prefab: str) -> float:
    return STRUCTURE_MIN_SPACING.get(prefab, DEFAULT_MIN_SPACING)


def _required_pairwise_spacing(prefab_a: str, prefab_b: str) -> float:
    return max(_get_min_spacing(prefab_a), _get_min_spacing(prefab_b))


def _is_flammable(prefab: str) -> bool:
    if prefab in NON_FLAMMABLE_STRUCTURES:
        return False
    return prefab in FLAMMABLE_STRUCTURES or prefab not in NON_FLAMMABLE_STRUCTURES


def _parse_structures(existing_structures: Any) -> list[dict[str, Any]]:
    if not isinstance(existing_structures, Iterable) or isinstance(
        existing_structures, (str, bytes, dict)
    ):
        return []
    parsed: list[dict[str, Any]] = []
    for item in existing_structures:
        if not isinstance(item, dict):
            continue
        if item.get("status") == "missing":
            continue
        point = _parse_point(item)
        if point is None:
            continue
        raw_prefab = item.get("semantic_prefab") or item.get("prefab") or item.get("name")
        prefab = _normalize_prefab(raw_prefab) or "unknown"
        parsed.append({"prefab": prefab, "x": point[0], "z": point[1]})
    return parsed


def _parse_hazards(hazard_zones: Any) -> list[dict[str, Any]]:
    if not isinstance(hazard_zones, Iterable) or isinstance(
        hazard_zones, (str, bytes, dict)
    ):
        return []
    parsed: list[dict[str, Any]] = []
    for item in hazard_zones:
        if isinstance(item, dict):
            point = _parse_point(item)
            radius = item.get("radius", item.get("r"))
            if point is None or not _is_finite_number(radius) or float(radius) <= 0.0:
                continue
            name = item.get("name") or item.get("kind") or item.get("reason")
            parsed.append({
                "x": point[0],
                "z": point[1],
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
    return parsed


def _make_position_dict(point: tuple[float, float]) -> dict[str, float]:
    return {"x": float(point[0]), "z": float(point[1])}


def validate_candidate_placement(
    prefab: Any,
    candidate_pos: Any,
    *,
    camp_anchor: Any,
    existing_structures: Any = None,
    buddy_pos: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Validate a candidate camp structure placement without I/O or mutation."""
    canon_prefab = _normalize_prefab(prefab)
    if canon_prefab is None:
        return {
            "ok": False,
            "prefab": "",
            "position": None,
            "zone": DEFAULT_ZONE,
            "min_clearance": None,
            "needs_walk_closer": False,
            "firepit_extinguish_warning": False,
            "conflicting_prefab": None,
            "anchor_distance": None,
            "buddy_distance": None,
            "warnings": ["invalid_prefab"],
            "reason": "invalid_prefab",
        }

    zone = _get_zone(canon_prefab)
    cand_pt = _parse_point(candidate_pos)
    if cand_pt is None:
        return {
            "ok": False,
            "prefab": canon_prefab,
            "position": None,
            "zone": zone,
            "min_clearance": None,
            "needs_walk_closer": False,
            "firepit_extinguish_warning": False,
            "conflicting_prefab": None,
            "anchor_distance": None,
            "buddy_distance": None,
            "warnings": ["invalid_position"],
            "reason": "invalid_position",
        }

    anchor_pt = _parse_point(camp_anchor)
    if anchor_pt is None:
        return {
            "ok": False,
            "prefab": canon_prefab,
            "position": _make_position_dict(cand_pt),
            "zone": zone,
            "min_clearance": None,
            "needs_walk_closer": False,
            "firepit_extinguish_warning": False,
            "conflicting_prefab": None,
            "anchor_distance": None,
            "buddy_distance": None,
            "warnings": ["invalid_camp_anchor"],
            "reason": "invalid_camp_anchor",
        }

    structures = _parse_structures(existing_structures)
    hazards = _parse_hazards(hazard_zones)
    buddy_pt = _parse_point(buddy_pos)

    anchor_distance = _distance(cand_pt, anchor_pt)
    warnings: list[str] = []

    buddy_distance: float | None = None
    needs_walk_closer = False
    if buddy_pt is not None:
        buddy_distance = _distance(cand_pt, buddy_pt)
        if buddy_distance > MAX_REMOTE_PLACE_DISTANCE + _EPS:
            needs_walk_closer = True
            warnings.append("buddy_too_far_walk_closer")

    # Compute structure clearances and check collision violations
    min_clearance: float | None = None
    closest_violation: tuple[float, str] | None = None
    firepits: list[tuple[float, float]] = []
    firesuppressors: list[tuple[float, float]] = []
    lightning_rods: list[tuple[float, float]] = []

    for struct in structures:
        s_pt = (struct["x"], struct["z"])
        s_prefab = struct["prefab"]
        dist = _distance(cand_pt, s_pt)
        if min_clearance is None or dist < min_clearance:
            min_clearance = dist
        req = _required_pairwise_spacing(canon_prefab, s_prefab)
        if dist < req - _EPS:
            if closest_violation is None or dist < closest_violation[0]:
                closest_violation = (dist, s_prefab)
        if s_prefab == "firepit":
            firepits.append(s_pt)
        elif s_prefab == "firesuppressor":
            firesuppressors.append(s_pt)
        elif s_prefab == "lightning_rod":
            lightning_rods.append(s_pt)

    # DST special rule: Flingomatic within 15 units of firepit extinguishes it
    firepit_extinguish_warning = False
    if canon_prefab == "firesuppressor":
        if any(_distance(cand_pt, fp) <= FIRESUPPRESSOR_RADIUS + _EPS for fp in firepits):
            firepit_extinguish_warning = True
            warnings.append("firepit_extinguish_warning")
    elif canon_prefab == "firepit":
        if any(_distance(cand_pt, fs) <= FIRESUPPRESSOR_RADIUS + _EPS for fs in firesuppressors):
            firepit_extinguish_warning = True
            warnings.append("firepit_extinguish_warning")

    # Blocking check 1: collision / min-spacing clearance
    if closest_violation is not None:
        return {
            "ok": False,
            "prefab": canon_prefab,
            "position": _make_position_dict(cand_pt),
            "zone": zone,
            "min_clearance": round(min_clearance, 4) if min_clearance is not None else None,
            "needs_walk_closer": needs_walk_closer,
            "firepit_extinguish_warning": firepit_extinguish_warning,
            "conflicting_prefab": closest_violation[1],
            "anchor_distance": round(anchor_distance, 4),
            "buddy_distance": round(buddy_distance, 4) if buddy_distance is not None else None,
            "warnings": warnings,
            "reason": "too_close_to_structure",
        }

    # Blocking check 2: hazard zones
    for hz in hazards:
        if _distance(cand_pt, (hz["x"], hz["z"])) <= hz["radius"] + _EPS:
            return {
                "ok": False,
                "prefab": canon_prefab,
                "position": _make_position_dict(cand_pt),
                "zone": zone,
                "min_clearance": round(min_clearance, 4) if min_clearance is not None else None,
                "needs_walk_closer": needs_walk_closer,
                "firepit_extinguish_warning": firepit_extinguish_warning,
                "conflicting_prefab": None,
                "anchor_distance": round(anchor_distance, 4),
                "buddy_distance": round(buddy_distance, 4) if buddy_distance is not None else None,
                "warnings": warnings,
                "reason": "inside_hazard_zone",
            }

    # Soft zone & protection warnings
    z_min, z_max = ZONE_BOUNDS.get(zone, (0.0, 18.0))
    effective_z_max = z_max
    if canon_prefab == "firesuppressor" and firepits:
        # Allow outer placement outside 15-unit firepit extinguish circle
        effective_z_max = max(z_max, FIRESUPPRESSOR_RADIUS + 5.0)
    elif canon_prefab == "coldfirepit":
        effective_z_max = max(z_max, COLDFIREPIT_OFFSET_RANGE[1])
        if firepits:
            nearest_fp = min(_distance(cand_pt, fp) for fp in firepits)
            if nearest_fp < COLDFIREPIT_OFFSET_RANGE[0] - _EPS:
                warnings.append("coldfirepit_too_close_to_firepit")

    if anchor_distance < z_min - _EPS or anchor_distance > effective_z_max + _EPS:
        warnings.append("outside_zone_bounds")

    # Kitchen light-ring check
    if canon_prefab in ("cookpot", "icebox"):
        light_sources = firepits if firepits else [anchor_pt]
        nearest_light = min(_distance(cand_pt, src) for src in light_sources)
        if nearest_light > FIREPIT_LIGHT_RADIUS + _EPS:
            warnings.append("outside_firepit_light_ring")

    # Existing firesuppressor coverage warning for flammable structures
    if _is_flammable(canon_prefab) and firesuppressors:
        nearest_fs = min(_distance(cand_pt, fs) for fs in firesuppressors)
        if nearest_fs > FIRESUPPRESSOR_RADIUS + _EPS:
            warnings.append("outside_firesuppressor_coverage")

    # Existing lightning rod coverage warning
    if canon_prefab != "lightning_rod" and lightning_rods:
        nearest_lr = min(_distance(cand_pt, lr) for lr in lightning_rods)
        if nearest_lr > LIGHTNING_ROD_RADIUS + _EPS:
            warnings.append("outside_lightning_rod_coverage")

    return {
        "ok": True,
        "prefab": canon_prefab,
        "position": _make_position_dict(cand_pt),
        "zone": zone,
        "min_clearance": round(min_clearance, 4) if min_clearance is not None else None,
        "needs_walk_closer": needs_walk_closer,
        "firepit_extinguish_warning": firepit_extinguish_warning,
        "conflicting_prefab": None,
        "anchor_distance": round(anchor_distance, 4),
        "buddy_distance": round(buddy_distance, 4) if buddy_distance is not None else None,
        "warnings": warnings,
        "reason": "ok",
    }


def _ring_points(
    center: tuple[float, float],
    radii: Iterable[float],
    angle_count: int = 24,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    cx, cz = center
    for r in radii:
        if r <= 0.0:
            pts.append((round(cx, 2), round(cz, 2)))
            continue
        for idx in range(angle_count):
            theta = (2.0 * math.pi * idx) / angle_count
            x = round(cx + r * math.cos(theta), 2)
            z = round(cz + r * math.sin(theta), 2)
            pts.append((x, z))
    return pts


def _dedupe_points(points: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    seen: set[tuple[float, float]] = set()
    out: list[tuple[float, float]] = []
    for pt in points:
        if pt not in seen:
            seen.add(pt)
            out.append(pt)
    return out


def _generate_candidates(
    canon_prefab: str,
    anchor_pt: tuple[float, float],
    structures: list[dict[str, Any]],
) -> list[tuple[float, float]]:
    firepits = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firepit"]
    cookpots = [(s["x"], s["z"]) for s in structures if s["prefab"] == "cookpot"]
    iceboxes = [(s["x"], s["z"]) for s in structures if s["prefab"] == "icebox"]
    firesuppressors = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firesuppressor"]

    raw_points: list[tuple[float, float]] = []

    if canon_prefab == "firepit":
        raw_points.append((round(anchor_pt[0], 2), round(anchor_pt[1], 2)))
        raw_points.extend(_ring_points(anchor_pt, (1.5, 3.0, 4.5, 6.0), angle_count=24))

    elif canon_prefab == "coldfirepit":
        ref = firepits[0] if firepits else anchor_pt
        raw_points.extend(
            _ring_points(ref, (5.5, 6.0, 6.5, 5.0, 7.0, 7.5, 8.2), angle_count=24)
        )

    elif canon_prefab == "icebox":
        for cp in cookpots:
            raw_points.extend(_ring_points(cp, (2.9, 3.2, 3.6, 4.0), angle_count=24))
        raw_points.extend(
            _ring_points(anchor_pt, (4.0, 4.8, 5.6, 6.4, 7.2, 8.0, 9.0), angle_count=24)
        )

    elif canon_prefab == "cookpot":
        for ib in iceboxes:
            raw_points.extend(_ring_points(ib, (2.9, 3.2, 3.6, 4.0), angle_count=24))
        ref = firepits[0] if firepits else anchor_pt
        raw_points.extend(
            _ring_points(ref, (4.2, 4.8, 5.5, 6.2, 6.8, 7.3, 8.2, 9.2), angle_count=24)
        )

    elif canon_prefab == "firesuppressor":
        protectables = [
            (s["x"], s["z"])
            for s in structures
            if s["prefab"] not in ("firepit", "coldfirepit", "firesuppressor", "lightning_rod")
        ]
        if firepits:
            # Fine angular sweep just outside the 15-unit firepit extinguish circle
            for fp in firepits:
                raw_points.extend(
                    _ring_points(
                        fp,
                        (15.4, 15.8, 16.4, 17.2, 18.0, 19.0),
                        angle_count=36,
                    )
                )
            if protectables:
                cx = sum(p[0] for p in protectables) / len(protectables)
                cz = sum(p[1] for p in protectables) / len(protectables)
                raw_points.extend(
                    _ring_points((cx, cz), (0.0, 3.0, 6.0, 9.0, 12.0), angle_count=24)
                )
        # Standard tech_storage ring (primary when no firepit, fallback otherwise)
        raw_points.extend(
            _ring_points(anchor_pt, (6.0, 7.5, 9.0, 10.5, 11.4, 13.0, 14.5), angle_count=24)
        )

    else:
        zone = _get_zone(canon_prefab)
        z_min, z_max = ZONE_BOUNDS.get(zone, (9.0, 18.0))
        step = max(1.0, (z_max - z_min) / 5.0)
        radii = [round(z_min + 0.5 + i * step, 2) for i in range(6) if z_min + 0.5 + i * step <= z_max]
        if not radii:
            radii = [round((z_min + z_max) / 2.0, 2)]
        # Add mild outer fallback rings if inner zone is full or hazed
        radii.extend([round(z_max + 1.5, 2), round(z_max + 3.0, 2)])
        raw_points.extend(_ring_points(anchor_pt, radii, angle_count=24))
        if _is_flammable(canon_prefab):
            for fs in firesuppressors:
                raw_points.extend(
                    _ring_points(fs, (4.0, 7.0, 10.0, 12.5, 14.0), angle_count=24)
                )

    return _dedupe_points(raw_points)


def _score_candidate(
    canon_prefab: str,
    pt: tuple[float, float],
    result: dict[str, Any],
    anchor_pt: tuple[float, float],
    structures: list[dict[str, Any]],
) -> float:
    score = 100.0
    zone = result["zone"]
    z_min, z_max = ZONE_BOUNDS.get(zone, (0.0, 18.0))
    anchor_dist = _distance(pt, anchor_pt)

    firepits = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firepit"]
    cookpots = [(s["x"], s["z"]) for s in structures if s["prefab"] == "cookpot"]
    iceboxes = [(s["x"], s["z"]) for s in structures if s["prefab"] == "icebox"]
    chests = [(s["x"], s["z"]) for s in structures if s["prefab"] == "treasurechest"]
    firesuppressors = [(s["x"], s["z"]) for s in structures if s["prefab"] == "firesuppressor"]

    # Penalize warnings, especially firepit_extinguish_warning
    if result.get("firepit_extinguish_warning"):
        score -= 1000.0
    for warn in result.get("warnings", ()):
        if warn == "firepit_extinguish_warning":
            continue
        if warn == "outside_firepit_light_ring":
            score -= 80.0
        elif warn == "outside_firesuppressor_coverage":
            score -= 60.0
        elif warn == "coldfirepit_too_close_to_firepit":
            score -= 120.0
        elif warn == "outside_zone_bounds":
            score -= 40.0
        elif warn == "buddy_too_far_walk_closer":
            score -= 5.0
        else:
            score -= 15.0

    # Comfortable clearance bonus (capped so structures don't drift away)
    clearance = result.get("min_clearance")
    if clearance is not None:
        score += min(clearance, 6.0) * 1.5

    if canon_prefab == "firepit":
        # Anchor center is strongly preferred
        score -= anchor_dist * 25.0

    elif canon_prefab == "coldfirepit":
        ref = firepits[0] if firepits else anchor_pt
        d_ref = _distance(pt, ref)
        target = 6.0
        score -= abs(d_ref - target) * 8.0
        if COLDFIREPIT_OFFSET_RANGE[0] <= d_ref <= COLDFIREPIT_OFFSET_RANGE[1]:
            score += 30.0

    elif canon_prefab == "icebox":
        if cookpots:
            nearest_cp = min(_distance(pt, cp) for cp in cookpots)
            if 2.8 - _EPS <= nearest_cp <= 4.2 + _EPS:
                score += 65.0 - abs(nearest_cp - 3.1) * 10.0
            else:
                score -= nearest_cp * 6.0
        light_ref = firepits[0] if firepits else anchor_pt
        d_light = _distance(pt, light_ref)
        if d_light <= FIREPIT_LIGHT_RADIUS:
            score += 20.0
        target_r = 5.5
        score -= abs(anchor_dist - target_r) * 2.0

    elif canon_prefab == "cookpot":
        if iceboxes:
            nearest_ib = min(_distance(pt, ib) for ib in iceboxes)
            if 2.8 - _EPS <= nearest_ib <= 4.2 + _EPS:
                score += 45.0 - abs(nearest_ib - 3.1) * 8.0
        light_ref = firepits[0] if firepits else anchor_pt
        d_light = _distance(pt, light_ref)
        if d_light <= FIREPIT_LIGHT_RADIUS:
            score += 25.0
        target_r = 5.2
        score -= abs(anchor_dist - target_r) * 3.0

    elif canon_prefab == "firesuppressor":
        protectables = [
            s
            for s in structures
            if s["prefab"] not in ("firepit", "coldfirepit", "firesuppressor", "lightning_rod")
        ]
        covered_flammable = 0
        covered_other = 0
        for s in protectables:
            if _distance(pt, (s["x"], s["z"])) <= FIRESUPPRESSOR_RADIUS + _EPS:
                if _is_flammable(s["prefab"]):
                    covered_flammable += 1
                else:
                    covered_other += 1
        score += covered_flammable * 70.0 + covered_other * 40.0
        if protectables:
            cx = sum(s["x"] for s in protectables) / len(protectables)
            cz = sum(s["z"] for s in protectables) / len(protectables)
            score -= _distance(pt, (cx, cz)) * 1.5
        if firepits:
            min_fp_dist = min(_distance(pt, fp) for fp in firepits)
            if min_fp_dist > FIRESUPPRESSOR_RADIUS + _EPS:
                # Prefer hugging just outside the 15-unit firepit boundary to maximize reach
                score += 100.0 - max(0.0, min_fp_dist - 15.8) * 4.0
        else:
            score -= abs(anchor_dist - 8.5) * 2.0

    else:
        target_r = (z_min + z_max) / 2.0
        if canon_prefab == "lightning_rod":
            target_r = 6.5
        score -= abs(anchor_dist - target_r) * 2.5

        if canon_prefab == "treasurechest" and chests:
            nearest_ch = min(_distance(pt, ch) for ch in chests)
            if 2.6 <= nearest_ch <= 5.0:
                score += 12.0 - abs(nearest_ch - 3.2) * 2.0

        if _is_flammable(canon_prefab) and firesuppressors:
            if any(_distance(pt, fs) <= FIRESUPPRESSOR_RADIUS + _EPS for fs in firesuppressors):
                score += 35.0

    return score


def propose_structure_spot(
    prefab: Any,
    *,
    camp_anchor: Any,
    existing_structures: Any = None,
    buddy_pos: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any] | None:
    """Deterministically propose the highest-scoring valid placement for prefab."""
    canon_prefab = _normalize_prefab(prefab)
    anchor_pt = _parse_point(camp_anchor)
    if canon_prefab is None or anchor_pt is None:
        return None

    structures = _parse_structures(existing_structures)
    candidates = _generate_candidates(canon_prefab, anchor_pt, structures)

    best_key: tuple[float, float, float, float] | None = None
    best_result: dict[str, Any] | None = None

    for pt in candidates:
        res = validate_candidate_placement(
            canon_prefab,
            {"x": pt[0], "z": pt[1]},
            camp_anchor=anchor_pt,
            existing_structures=existing_structures,
            buddy_pos=buddy_pos,
            hazard_zones=hazard_zones,
        )
        if not res["ok"]:
            continue
        score = _score_candidate(canon_prefab, pt, res, anchor_pt, structures)
        # Deterministic tie-breaker: higher score, closer to anchor, stable x/z order
        rank_key = (
            round(score, 6),
            -round(_distance(pt, anchor_pt), 6),
            -pt[0],
            -pt[1],
        )
        if best_key is None or rank_key > best_key:
            best_key = rank_key
            best_result = res

    return best_result


def evaluate_camp_layout(
    camp_anchor: Any,
    existing_structures: Any,
    *,
    season: Any = None,
) -> dict[str, Any]:
    """Audit existing camp structures for protection coverage, spacing, and DST risks."""
    anchor_pt = _parse_point(camp_anchor)
    structures = _parse_structures(existing_structures)
    norm_season = _normalize_season(season)

    structure_count = len(structures)
    firepits = [s for s in structures if s["prefab"] == "firepit"]
    coldfirepits = [s for s in structures if s["prefab"] == "coldfirepit"]
    lightning_rods = [s for s in structures if s["prefab"] == "lightning_rod"]
    firesuppressors = [s for s in structures if s["prefab"] == "firesuppressor"]

    has_firepit = bool(firepits)
    has_lightning_rod = bool(lightning_rods)
    has_firesuppressor = bool(firesuppressors)

    # Lightning rod coverage (% of camp structures excluding lightning_rod within 40.0)
    lightning_targets = [s for s in structures if s["prefab"] != "lightning_rod"]
    if not lightning_targets or not lightning_rods:
        lightning_covered_pct = 0.0
    else:
        covered = sum(
            1
            for s in lightning_targets
            if any(
                _distance((s["x"], s["z"]), (lr["x"], lr["z"]))
                <= LIGHTNING_ROD_RADIUS + _EPS
                for lr in lightning_rods
            )
        )
        lightning_covered_pct = round(100.0 * covered / len(lightning_targets), 1)

    # Flingomatic coverage (% of flammable structures excluding firepit within 15.0)
    flingo_targets = [
        s
        for s in structures
        if s["prefab"] != "firepit" and _is_flammable(s["prefab"])
    ]
    if not flingo_targets or not firesuppressors:
        flingomatic_covered_pct = 0.0
    else:
        covered = sum(
            1
            for s in flingo_targets
            if any(
                _distance((s["x"], s["z"]), (fs["x"], fs["z"]))
                <= FIRESUPPRESSOR_RADIUS + _EPS
                for fs in firesuppressors
            )
        )
        flingomatic_covered_pct = round(100.0 * covered / len(flingo_targets), 1)

    # Pairwise crowding detection
    crowded_pairs: list[dict[str, Any]] = []
    for i in range(structure_count):
        a = structures[i]
        for j in range(i + 1, structure_count):
            b = structures[j]
            dist = _distance((a["x"], a["z"]), (b["x"], b["z"]))
            req = _required_pairwise_spacing(a["prefab"], b["prefab"])
            if dist < req - _EPS:
                crowded_pairs.append({
                    "prefab_a": a["prefab"],
                    "prefab_b": b["prefab"],
                    "distance": round(dist, 3),
                    "required_spacing": req,
                })

    # Firepit inside Flingomatic extinguish range
    firepit_in_flingomatic_range = any(
        _distance((fp["x"], fp["z"]), (fs["x"], fs["z"]))
        <= FIRESUPPRESSOR_RADIUS + _EPS
        for fp in firepits
        for fs in firesuppressors
    )

    # Kitchen structures outside firepit light ring
    kitchen_outside_light = False
    if firepits:
        for s in structures:
            if s["prefab"] in ("cookpot", "icebox"):
                nearest_fp = min(
                    _distance((s["x"], s["z"]), (fp["x"], fp["z"])) for fp in firepits
                )
                if nearest_fp > FIREPIT_LIGHT_RADIUS + _EPS:
                    kitchen_outside_light = True
                    break

    # Concise Chinese improvement recommendations
    recommendations: list[str] = []
    if not has_firepit:
        recommendations.append("缺少火坑(firepit)，建议在营地中心补建以建立核心照明区。")

    if firepit_in_flingomatic_range:
        recommendations.append(
            "雪球发射器覆盖了火坑15格范围，开启时会扑灭火坑，请将雪球机外移至火坑15格外。"
        )

    if norm_season == "spring" and not has_lightning_rod:
        recommendations.append(
            "春季雷雨高发且缺少避雷针(lightning_rod)，请尽快补建防止营地被雷劈失火。"
        )
    elif not has_lightning_rod and structure_count >= 2:
        recommendations.append(
            "营地尚未部署避雷针(lightning_rod)，建议补建以覆盖40格防雷保护圈。"
        )
    elif has_lightning_rod and lightning_targets and lightning_covered_pct < 100.0:
        recommendations.append(
            f"避雷针覆盖率仅{lightning_covered_pct:.0f}%，部分建筑超出40格保护范围。"
        )

    if norm_season == "summer" and not has_firesuppressor:
        recommendations.append(
            "夏季高温自燃风险高且缺少雪球发射器(firesuppressor)，请尽快在火坑15格外补建覆盖易燃设施。"
        )
    elif has_firesuppressor and flingo_targets and flingomatic_covered_pct < 100.0:
        recommendations.append(
            f"雪球机易燃物覆盖率仅{flingomatic_covered_pct:.0f}%，建议调整易燃建筑进入15格灭火圈。"
        )

    if norm_season == "summer" and not coldfirepits:
        recommendations.append(
            "夏季建议在火坑外侧5.0~7.5格补建吸热火坑(coldfirepit)用于避暑照明。"
        )

    if crowded_pairs:
        recommendations.append(
            f"存在{len(crowded_pairs)}组建筑间距过窄，容易引发寻路卡位，建议预留足够通行空隙。"
        )

    if kitchen_outside_light:
        recommendations.append(
            "烹饪锅或冰箱超出火坑10格照明圈，夜间做饭存在查理袭击风险。"
        )

    return {
        "anchor_valid": anchor_pt is not None,
        "season": norm_season,
        "structure_count": structure_count,
        "has_firepit": has_firepit,
        "has_lightning_rod": has_lightning_rod,
        "has_firesuppressor": has_firesuppressor,
        "lightning_covered_pct": lightning_covered_pct,
        "flingomatic_covered_pct": flingomatic_covered_pct,
        "crowded_pairs": crowded_pairs,
        "firepit_in_flingomatic_range": firepit_in_flingomatic_range,
        "recommendations": recommendations,
    }


def format_layout_brief(report: Any) -> str:
    """Format a concise 1-3 line Chinese summary of an evaluate_camp_layout report."""
    if not isinstance(report, dict):
        return "营地布局报告无效，无法生成摘要。"

    count = report.get("structure_count", 0)
    if not isinstance(count, int) or isinstance(count, bool):
        count = 0

    has_fp = bool(report.get("has_firepit"))
    has_lr = bool(report.get("has_lightning_rod"))
    has_fs = bool(report.get("has_firesuppressor"))

    lr_pct = report.get("lightning_covered_pct", 0.0)
    fs_pct = report.get("flingomatic_covered_pct", 0.0)
    lr_pct = float(lr_pct) if _is_finite_number(lr_pct) else 0.0
    fs_pct = float(fs_pct) if _is_finite_number(fs_pct) else 0.0

    crowded = report.get("crowded_pairs")
    crowded_count = len(crowded) if isinstance(crowded, list) else 0
    fp_in_flingo = bool(report.get("firepit_in_flingomatic_range"))

    recs = report.get("recommendations")
    rec_list = [str(r).strip() for r in recs if isinstance(r, str) and r.strip()] if isinstance(recs, list) else []

    line1 = (
        f"营地布局：共{count}座建筑 | "
        f"火坑{'有' if has_fp else '缺'} / "
        f"避雷针{'有' if has_lr else '缺'}({lr_pct:.0f}%) / "
        f"雪球机{'有' if has_fs else '缺'}({fs_pct:.0f}%)"
    )

    lines = [line1]

    alerts: list[str] = []
    if fp_in_flingo:
        alerts.append("火坑落入雪球机15格灭火圈")
    if crowded_count > 0:
        alerts.append(f"{crowded_count}组建筑过密卡位")

    if alerts:
        lines.append("风险：" + "；".join(alerts) + "。")
    elif not rec_list:
        lines.append("状态良好：功能分区、通行间距与防护覆盖正常。")

    if rec_list:
        lines.append("建议：" + "；".join(rec_list[:2]))

    return "\n".join(lines[:3])


__all__ = [
    "FIRESUPPRESSOR_RADIUS",
    "LIGHTNING_ROD_RADIUS",
    "FIREPIT_LIGHT_RADIUS",
    "MAX_REMOTE_PLACE_DISTANCE",
    "COLDFIREPIT_OFFSET_RANGE",
    "PROTECTION_RADII",
    "ZONE_BOUNDS",
    "STRUCTURE_ZONES",
    "STRUCTURE_MIN_SPACING",
    "FLAMMABLE_STRUCTURES",
    "NON_FLAMMABLE_STRUCTURES",
    "validate_candidate_placement",
    "propose_structure_spot",
    "evaluate_camp_layout",
    "format_layout_brief",
]
