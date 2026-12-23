"""Pure, thread-safe, world-isolated shared exploration map & frontier memory for DST-Buddy.

Zero file I/O, zero network/model calls, zero input mutation, guarded by ``threading.Lock``.

Designed to eliminate empty-search loops and dual-buddy separation drift by:
- Sharing visited ``(area_x, area_z)`` grid cells (aligned with ``buddy_household.AREA = 32``
  and ``buddy_threat.AREA = 32``) across both buddies with staleness expiration.
- Indexing discovered resource landmarks (berries, gold boulders, rocks, beefalo, etc.)
  so either buddy can navigate directly to a known hotspot found by their partner.
- Tracking shared per-cell resource depletions with TTL cooldowns so neither buddy
  repeatedly re-searches a stripped zone.
- Enforcing an orbit radius around ``camp_anchor`` to pull drifting buddies back in.
- Scoring all 8 exploration directions at 1-cell and 2-cell lookahead while avoiding
  active hazard zones and depleted sectors.
- Auto-resetting all memory whenever ``world_id`` changes.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any

AREA: int = 32

DIRECTIONS_8: tuple[str, ...] = (
    "north",
    "northeast",
    "east",
    "southeast",
    "south",
    "southwest",
    "west",
    "northwest",
)

LANDMARK_CATEGORIES: tuple[str, ...] = (
    "berries",
    "rocks",
    "gold_boulders",
    "forest",
    "grass",
    "twigs",
    "pond",
    "beefalo",
    "pigvillage",
    "reeds",
    "walrus_camp",
    "portal",
    "camp_anchor",
    "charcoal",
)

DEFAULT_DEPLETION_TTL_S: float = 180.0
DEFAULT_VISIT_STALE_S: float = 300.0
DEFAULT_MAX_ORBIT_RADIUS: float = 95.0

# Grid-step offsets using standard DST (x, z) axes:
# +x = east, -x = west, +z = north, -z = south (matches buddy_threat.py).
_DIR_OFFSETS: dict[str, tuple[int, int]] = {
    "north": (0, 1),
    "northeast": (1, 1),
    "east": (1, 0),
    "southeast": (1, -1),
    "south": (0, -1),
    "southwest": (-1, -1),
    "west": (-1, 0),
    "northwest": (-1, 1),
}

_CARDINAL_DIRECTIONS: frozenset[str] = frozenset({"north", "east", "south", "west"})

_DIRECTION_LABELS: dict[str, str] = {
    "north": "北",
    "northeast": "东北",
    "east": "东",
    "southeast": "东南",
    "south": "南",
    "southwest": "西南",
    "west": "西",
    "northwest": "西北",
}

_CATEGORY_LABELS: dict[str, str] = {
    "berries": "浆果丛",
    "rocks": "矿石区",
    "gold_boulders": "金矿区",
    "forest": "森林",
    "grass": "草地",
    "twigs": "树枝丛",
    "pond": "池塘",
    "beefalo": "牛群",
    "pigvillage": "猪村",
    "reeds": "芦苇荡",
    "walrus_camp": "海象营地",
    "portal": "绚丽之门",
    "camp_anchor": "营地锚点",
    "charcoal": "木炭林",
}


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _clean_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _clean_slot(slot: Any) -> str:
    return _clean_str(slot, default="unknown")


def _clean_world_id(world_id: Any) -> str:
    if isinstance(world_id, str):
        return world_id.strip()
    if type(world_id) is int:
        return str(world_id)
    return ""


def _clean_category(category: Any) -> str | None:
    if isinstance(category, str):
        text = category.strip().lower()
        if text:
            return text
    return None


def _resolve_now(now: Any) -> float:
    if _valid_num(now):
        return float(now)
    return time.monotonic()


def _parse_pos(position: Any) -> tuple[float, float] | None:
    """Extract ``(x, z)`` from ``{"x": ..., "z": ...}`` or a 2-sequence."""
    if isinstance(position, dict):
        x = position.get("x")
        z = position.get("z")
        if _valid_num(x) and _valid_num(z):
            return (float(x), float(z))
        return None
    if isinstance(position, (tuple, list)) and len(position) == 2:
        x, z = position[0], position[1]
        if _valid_num(x) and _valid_num(z):
            return (float(x), float(z))
        return None
    return None


def position_to_area(position: Any, area_size: int = AREA) -> tuple[int, int] | None:
    """Convert a world ``(x, z)`` position into a ``buddy_household`` grid cell."""
    xy = _parse_pos(position)
    if xy is None or not _valid_num(area_size) or area_size <= 0:
        return None
    x, z = xy
    size = float(area_size)
    return (math.floor(x / size + 0.5), math.floor(z / size + 0.5))


def area_center(area: tuple[int, int], area_size: int = AREA) -> tuple[float, float]:
    """Return the world-space center ``(x, z)`` of a grid cell."""
    return (float(area[0] * area_size), float(area[1] * area_size))


def vector_to_direction_8(dx: float, dz: float) -> str | None:
    """Map a 2D displacement ``(dx, dz)`` to one of ``DIRECTIONS_8``.

    Uses ``+x = east``, ``-x = west``, ``+z = north``, ``-z = south``.
    Returns ``None`` when displacement is near zero or non-finite.
    """
    if not (_valid_num(dx) and _valid_num(dz)):
        return None
    if math.hypot(dx, dz) <= 1e-6:
        return None
    angle_deg = (math.degrees(math.atan2(dx, dz)) + 360.0) % 360.0
    idx = int((angle_deg + 22.5) // 45.0) % 8
    return DIRECTIONS_8[idx]


def direction_between(origin: Any, target: Any) -> str | None:
    """Compute the 8-way cardinal direction from *origin* to *target*."""
    p1 = _parse_pos(origin)
    p2 = _parse_pos(target)
    if p1 is None or p2 is None:
        return None
    return vector_to_direction_8(p2[0] - p1[0], p2[1] - p1[1])


def _distance_2d(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def _extract_area_from_item(item: Any, area_size: int) -> tuple[int, int] | None:
    """Extract a grid cell ``(ax, az)`` from a hazard zone entry without mutating it."""
    if isinstance(item, dict):
        raw_area = item.get("area")
        if isinstance(raw_area, (tuple, list)) and len(raw_area) == 2:
            if _valid_num(raw_area[0]) and _valid_num(raw_area[1]):
                return (int(raw_area[0]), int(raw_area[1]))
        for key in ("position", "center", "pos"):
            if key in item:
                area = position_to_area(item.get(key), area_size)
                if area is not None:
                    return area
        return position_to_area(item, area_size)
    if isinstance(item, (tuple, list)) and len(item) == 2:
        a0, a1 = item[0], item[1]
        if type(a0) is int and type(a1) is int:
            return (a0, a1)
        if _valid_num(a0) and _valid_num(a1):
            return position_to_area((float(a0), float(a1)), area_size)
    return None


def _parse_hazard_areas(hazard_zones: Any, area_size: int) -> set[tuple[int, int]]:
    """Normalize *hazard_zones* into a set of ``(ax, az)`` grid cells.

    Accepts ``None``, sets/lists/tuples of ``(ax, az)`` area pairs,
    ``ThreatTracker.evaluate_threat_recovery()["avoid_zones"]`` dicts,
    world-position dicts ``{"x": ..., "z": ...}``, or dicts keyed by area tuples.
    """
    result: set[tuple[int, int]] = set()
    if hazard_zones is None:
        return result
    if isinstance(hazard_zones, dict):
        # Single hazard/position dict vs mapping keyed by (ax, az)
        if any(k in hazard_zones for k in ("area", "position", "center", "pos", "x", "z")):
            area = _extract_area_from_item(hazard_zones, area_size)
            if area is not None:
                result.add(area)
            return result
        for k, v in hazard_zones.items():
            area = _extract_area_from_item(k, area_size)
            if area is None:
                area = _extract_area_from_item(v, area_size)
            if area is not None:
                result.add(area)
        return result
    if isinstance(hazard_zones, (set, frozenset, list, tuple)):
        for item in hazard_zones:
            area = _extract_area_from_item(item, area_size)
            if area is not None:
                result.add(area)
    return result


class ExploreMemory:
    """Thread-safe, world-isolated shared exploration map & frontier navigator."""

    def __init__(
        self,
        *,
        area_size: int = AREA,
        depletion_ttl_s: float = DEFAULT_DEPLETION_TTL_S,
        visit_stale_s: float = DEFAULT_VISIT_STALE_S,
        max_orbit_radius: float = DEFAULT_MAX_ORBIT_RADIUS,
    ) -> None:
        self.area_size = (
            int(area_size) if _valid_num(area_size) and area_size > 0 else AREA
        )
        self.depletion_ttl_s = (
            float(depletion_ttl_s)
            if _valid_num(depletion_ttl_s) and depletion_ttl_s > 0
            else DEFAULT_DEPLETION_TTL_S
        )
        self.visit_stale_s = (
            float(visit_stale_s)
            if _valid_num(visit_stale_s) and visit_stale_s > 0
            else DEFAULT_VISIT_STALE_S
        )
        self.max_orbit_radius = (
            float(max_orbit_radius)
            if _valid_num(max_orbit_radius) and max_orbit_radius > 0
            else DEFAULT_MAX_ORBIT_RADIUS
        )

        self._lock = threading.Lock()
        self._world_id: str | None = None
        self._visits: dict[tuple[int, int], dict[str, Any]] = {}
        self._landmarks: dict[tuple[str, tuple[int, int]], dict[str, Any]] = {}
        self._depletions: dict[tuple[str, tuple[int, int]], dict[str, Any]] = {}

    @property
    def current_world_id(self) -> str | None:
        with self._lock:
            return self._world_id

    def reset(self, world_id: str | None = None) -> None:
        """Explicitly clear all exploration memory."""
        with self._lock:
            self._clear_state_locked()
            self._world_id = _clean_world_id(world_id) if world_id is not None else None

    def _clear_state_locked(self) -> None:
        self._visits.clear()
        self._landmarks.clear()
        self._depletions.clear()

    def _ensure_world_locked(self, world_id: Any) -> str:
        norm = _clean_world_id(world_id)
        if self._world_id is not None and norm != self._world_id:
            self._clear_state_locked()
        self._world_id = norm
        return norm

    def _prune_depletions_locked(self, ts: float) -> None:
        expired = [
            key for key, rec in self._depletions.items() if rec["expires_at"] <= ts
        ]
        for key in expired:
            del self._depletions[key]

    def _serialize_landmark_locked(
        self,
        world_id: str,
        rec: dict[str, Any],
        *,
        origin: tuple[float, float] | None = None,
    ) -> dict[str, Any]:
        pos = rec["position"]
        out: dict[str, Any] = {
            "world_id": world_id,
            "category": rec["category"],
            "area": rec["area"],
            "position": {"x": pos[0], "z": pos[1]},
            "count": rec["count"],
            "reported_by": rec["reported_by"],
            "reporters": sorted(rec["reporters"]),
            "first_seen_at": rec["first_seen_at"],
            "last_seen_at": rec["last_seen_at"],
        }
        if origin is not None:
            dist = _distance_2d(origin, pos)
            out["distance"] = round(dist, 2)
            out["direction"] = vector_to_direction_8(pos[0] - origin[0], pos[1] - origin[1])
        return out

    def record_visit(
        self,
        world_id: str,
        slot: str,
        position: Any,
        *,
        now: float | None = None,
    ) -> tuple[int, int] | None:
        """Mark the grid cell containing *position* as visited by *slot*."""
        ts = _resolve_now(now)
        slot_str = _clean_slot(slot)
        pos = _parse_pos(position)

        with self._lock:
            self._ensure_world_locked(world_id)
            if pos is None:
                return None
            area = position_to_area(pos, self.area_size)
            if area is None:
                return None

            existing = self._visits.get(area)
            if existing is None:
                self._visits[area] = {
                    "area": area,
                    "first_visited_at": ts,
                    "last_visited_at": ts,
                    "visit_count": 1,
                    "last_visitor": slot_str,
                    "visitors": {slot_str},
                    "last_position": pos,
                }
            else:
                existing["first_visited_at"] = min(existing["first_visited_at"], ts)
                if ts >= existing["last_visited_at"]:
                    existing["last_visited_at"] = ts
                    existing["last_visitor"] = slot_str
                    existing["last_position"] = pos
                existing["visit_count"] += 1
                existing["visitors"].add(slot_str)
            return area

    def record_landmark(
        self,
        world_id: str,
        category: str,
        position: Any,
        *,
        count: int = 1,
        reported_by: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Index or update a shared resource hotspot/landmark at the cell of *position*."""
        ts = _resolve_now(now)
        cat = _clean_category(category)
        pos = _parse_pos(position)
        reporter = _clean_str(reported_by) or None
        clean_count = int(count) if _valid_num(count) and int(count) > 0 else 1

        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            if cat is None or pos is None:
                return None
            area = position_to_area(pos, self.area_size)
            if area is None:
                return None

            key = (cat, area)
            existing = self._landmarks.get(key)
            if existing is None:
                reporters: set[str] = {reporter} if reporter else set()
                rec = {
                    "category": cat,
                    "area": area,
                    "position": pos,
                    "count": clean_count,
                    "reported_by": reporter,
                    "reporters": reporters,
                    "first_seen_at": ts,
                    "last_seen_at": ts,
                }
                self._landmarks[key] = rec
            else:
                existing["first_seen_at"] = min(existing["first_seen_at"], ts)
                if ts >= existing["last_seen_at"]:
                    existing["last_seen_at"] = ts
                    existing["position"] = pos
                    existing["count"] = clean_count
                    if reporter:
                        existing["reported_by"] = reporter
                if reporter:
                    existing["reporters"].add(reporter)
                rec = existing
            return self._serialize_landmark_locked(norm_world, rec)

    def mark_depleted(
        self,
        world_id: str,
        category: str,
        position: Any,
        *,
        ttl_s: float = DEFAULT_DEPLETION_TTL_S,
        now: float | None = None,
    ) -> bool:
        """Mark the grid cell containing *position* depleted for *category* until ``now + ttl_s``."""
        ts = _resolve_now(now)
        cat = _clean_category(category)
        pos = _parse_pos(position)
        ttl = float(ttl_s) if _valid_num(ttl_s) and float(ttl_s) > 0 else self.depletion_ttl_s

        with self._lock:
            self._ensure_world_locked(world_id)
            self._prune_depletions_locked(ts)
            if cat is None or pos is None:
                return False
            area = position_to_area(pos, self.area_size)
            if area is None:
                return False

            self._depletions[(cat, area)] = {
                "category": cat,
                "area": area,
                "marked_at": ts,
                "expires_at": ts + ttl,
                "ttl_s": ttl,
            }
            return True

    def is_depleted(
        self,
        world_id: str,
        category: str,
        position: Any,
        *,
        now: float | None = None,
    ) -> bool:
        """Return True if the cell at *position* is actively depleted for *category*."""
        ts = _resolve_now(now)
        cat = _clean_category(category)
        pos = _parse_pos(position)
        with self._lock:
            self._ensure_world_locked(world_id)
            self._prune_depletions_locked(ts)
            if cat is None or pos is None:
                return False
            area = position_to_area(pos, self.area_size)
            if area is None:
                return False
            return (cat, area) in self._depletions

    def _find_nearest_landmark_locked(
        self,
        world_id: str,
        origin: tuple[float, float],
        cat: str,
        *,
        hazards: set[tuple[int, int]],
        max_distance: float | None,
        camp_pos: tuple[float, float] | None = None,
        camp_radius: float | None = None,
    ) -> dict[str, Any] | None:
        best_rec: dict[str, Any] | None = None
        best_key: tuple[float, int, float, tuple[int, int]] | None = None

        for (lm_cat, area), rec in self._landmarks.items():
            if lm_cat != cat:
                continue
            if area in hazards:
                continue
            if (cat, area) in self._depletions:
                continue
            lm_pos = rec["position"]
            dist = _distance_2d(origin, lm_pos)
            if max_distance is not None and dist > max_distance:
                continue
            if camp_pos is not None and camp_radius is not None:
                if _distance_2d(camp_pos, lm_pos) > camp_radius:
                    continue
            sort_key = (dist, -rec["count"], -rec["last_seen_at"], area)
            if best_key is None or sort_key < best_key:
                best_key = sort_key
                best_rec = rec

        if best_rec is None:
            return None
        return self._serialize_landmark_locked(world_id, best_rec, origin=origin)

    def find_nearest_landmark(
        self,
        world_id: str,
        position: Any,
        category: str,
        *,
        hazard_zones: Any = None,
        max_distance: float | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Return the nearest non-depleted, non-hazardous landmark for *category*."""
        ts = _resolve_now(now)
        pos = _parse_pos(position)
        cat = _clean_category(category)
        hazards = _parse_hazard_areas(hazard_zones, self.area_size)
        max_dist = (
            float(max_distance)
            if _valid_num(max_distance) and float(max_distance) >= 0
            else None
        )

        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            self._prune_depletions_locked(ts)
            if pos is None or cat is None:
                return None
            return self._find_nearest_landmark_locked(
                norm_world,
                pos,
                cat,
                hazards=hazards,
                max_distance=max_dist,
            )

    def _resolve_camp_anchor_locked(self, camp_anchor: Any) -> tuple[float, float] | None:
        explicit = _parse_pos(camp_anchor)
        if explicit is not None:
            return explicit
        # Fall back to the most recently recorded "camp_anchor" landmark in this world.
        best_rec: dict[str, Any] | None = None
        for (lm_cat, _area), rec in self._landmarks.items():
            if lm_cat != "camp_anchor":
                continue
            if best_rec is None or rec["last_seen_at"] > best_rec["last_seen_at"]:
                best_rec = rec
        return best_rec["position"] if best_rec is not None else None

    def _cell_freshness_locked(self, area: tuple[int, int], ts: float) -> tuple[float, str]:
        rec = self._visits.get(area)
        if rec is None:
            return (100.0, "unvisited")
        age = max(0.0, ts - rec["last_visited_at"])
        if age >= self.visit_stale_s:
            extra = min(25.0, ((age - self.visit_stale_s) / self.visit_stale_s) * 25.0)
            return (70.0 + extra, "stale")
        return (10.0 * (age / self.visit_stale_s), "recent")

    def suggest_next_explore_direction(
        self,
        world_id: str,
        slot: str,
        position: Any,
        *,
        target_resource: str | None = None,
        hazard_zones: Any = None,
        camp_anchor: Any = None,
        max_radius: float = DEFAULT_MAX_ORBIT_RADIUS,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Compute structured next-step exploration advice.

        Priority order:
        1. ``return_inside_orbit``: if ``camp_anchor`` is known and buddy drifted past ``max_radius``.
        2. ``goto_landmark``: if ``target_resource`` has a non-depleted, non-hazardous landmark
           within ``max_radius``.
        3. ``explore_frontier``: score all 8 directions at 1-cell and 2-cell lookahead,
           preferring unvisited/stale cells inside ``max_radius`` and outside hazards/depletions.
        4. ``all_nearby_blocked``: when every adjacent direction is blocked by hazards,
           depletion, or orbit boundary.
        """
        ts = _resolve_now(now)
        slot_str = _clean_slot(slot)
        pos = _parse_pos(position)
        cat = _clean_category(target_resource)
        hazards = _parse_hazard_areas(hazard_zones, self.area_size)
        radius = (
            float(max_radius)
            if _valid_num(max_radius) and float(max_radius) > 0
            else self.max_orbit_radius
        )

        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            self._prune_depletions_locked(ts)
            visited_count = len(self._visits)
            camp_pos = self._resolve_camp_anchor_locked(camp_anchor)
            camp_dict = {"x": camp_pos[0], "z": camp_pos[1]} if camp_pos is not None else None

            if pos is None:
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "mode": "position_unavailable",
                    "direction": None,
                    "distance": None,
                    "target_resource": cat,
                    "landmark": None,
                    "camp_anchor": camp_dict,
                    "distance_to_camp": None,
                    "max_radius": radius,
                    "current_area": None,
                    "target_area": None,
                    "target_position": None,
                    "candidate_directions": [],
                    "candidates": [],
                    "skipped_hazardous": [],
                    "skipped_depleted": [],
                    "skipped_out_of_orbit": [],
                    "visited_cell_count": visited_count,
                    "recovery_hint": "当前坐标缺失或无效，等待有效观测位置后再规划探索方向。",
                }

            current_area = position_to_area(pos, self.area_size)
            assert current_area is not None
            dist_to_camp = (
                _distance_2d(pos, camp_pos) if camp_pos is not None else None
            )

            # Priority 1: Orbit pullback if buddy drifted past max_radius from camp_anchor.
            if camp_pos is not None and dist_to_camp is not None and dist_to_camp > radius:
                return_dir = vector_to_direction_8(
                    camp_pos[0] - pos[0], camp_pos[1] - pos[1]
                )
                skipped_haz: list[str] = []
                for direction in DIRECTIONS_8:
                    dx_c, dz_c = _DIR_OFFSETS[direction]
                    if (current_area[0] + dx_c, current_area[1] + dz_c) in hazards:
                        skipped_haz.append(direction)
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "mode": "return_inside_orbit",
                    "direction": return_dir,
                    "distance": round(dist_to_camp, 2),
                    "target_resource": cat,
                    "landmark": None,
                    "camp_anchor": camp_dict,
                    "distance_to_camp": round(dist_to_camp, 2),
                    "max_radius": radius,
                    "current_area": current_area,
                    "target_area": position_to_area(camp_pos, self.area_size),
                    "target_position": camp_dict,
                    "candidate_directions": [return_dir] if return_dir else [],
                    "candidates": [],
                    "skipped_hazardous": skipped_haz,
                    "skipped_depleted": [],
                    "skipped_out_of_orbit": [],
                    "visited_cell_count": visited_count,
                    "recovery_hint": None,
                }

            # Priority 2: Navigate directly to nearest valid landmark for target_resource.
            if cat is not None:
                landmark = self._find_nearest_landmark_locked(
                    norm_world,
                    pos,
                    cat,
                    hazards=hazards,
                    max_distance=radius,
                    camp_pos=camp_pos,
                    camp_radius=radius if camp_pos is not None else None,
                )
                if landmark is not None:
                    lm_dir = landmark["direction"]
                    skipped_haz_lm: list[str] = []
                    for direction in DIRECTIONS_8:
                        dx_c, dz_c = _DIR_OFFSETS[direction]
                        if (current_area[0] + dx_c, current_area[1] + dz_c) in hazards:
                            skipped_haz_lm.append(direction)
                    return {
                        "world_id": norm_world,
                        "slot": slot_str,
                        "mode": "goto_landmark",
                        "direction": lm_dir,
                        "distance": landmark["distance"],
                        "target_resource": cat,
                        "landmark": landmark,
                        "camp_anchor": camp_dict,
                        "distance_to_camp": round(dist_to_camp, 2)
                        if dist_to_camp is not None
                        else None,
                        "max_radius": radius,
                        "current_area": current_area,
                        "target_area": landmark["area"],
                        "target_position": dict(landmark["position"]),
                        "candidate_directions": [lm_dir] if lm_dir else [],
                        "candidates": [],
                        "skipped_hazardous": skipped_haz_lm,
                        "skipped_depleted": [],
                        "skipped_out_of_orbit": [],
                        "visited_cell_count": visited_count,
                        "recovery_hint": None,
                    }

            # Priority 3: 8-direction frontier scoring (1-cell & 2-cell lookahead).
            skipped_hazardous: list[str] = []
            skipped_depleted: list[str] = []
            skipped_out_of_orbit: list[str] = []
            scored: list[dict[str, Any]] = []

            for idx, direction in enumerate(DIRECTIONS_8):
                dx_c, dz_c = _DIR_OFFSETS[direction]
                cell1 = (current_area[0] + dx_c, current_area[1] + dz_c)
                cell2 = (current_area[0] + 2 * dx_c, current_area[1] + 2 * dz_c)
                c1_pos = area_center(cell1, self.area_size)
                c2_pos = area_center(cell2, self.area_size)

                if cell1 in hazards:
                    skipped_hazardous.append(direction)
                    continue

                if cat is not None and (cat, cell1) in self._depletions:
                    skipped_depleted.append(direction)
                    continue

                if camp_pos is not None:
                    c1_camp_dist = _distance_2d(c1_pos, camp_pos)
                    if c1_camp_dist > radius and (
                        dist_to_camp is None or c1_camp_dist >= dist_to_camp
                    ):
                        skipped_out_of_orbit.append(direction)
                        continue
                else:
                    if _distance_2d(pos, c1_pos) > radius:
                        skipped_out_of_orbit.append(direction)
                        continue

                c1_score, c1_status = self._cell_freshness_locked(cell1, ts)

                # 2-cell lookahead scoring
                c2_haz = cell2 in hazards
                c2_dep = cat is not None and (cat, cell2) in self._depletions
                c2_in_orbit = (
                    _distance_2d(c2_pos, camp_pos) <= radius
                    if camp_pos is not None
                    else _distance_2d(pos, c2_pos) <= radius
                )
                if c2_haz:
                    c2_contrib = -25.0
                    c2_status = "hazardous"
                elif c2_dep:
                    c2_contrib = -15.0
                    c2_status = "depleted"
                elif not c2_in_orbit:
                    c2_contrib = -10.0
                    c2_status = "out_of_orbit"
                else:
                    raw_c2, c2_status = self._cell_freshness_locked(cell2, ts)
                    c2_contrib = 0.45 * raw_c2

                # Flank freshness encourages pushing into open unexplored sectors
                # rather than narrow diagonals squeezed between visited cells.
                flank_bonus = 0.0
                for offset in (-1, 1):
                    flank_dir = DIRECTIONS_8[(idx + offset) % 8]
                    fx, fz = _DIR_OFFSETS[flank_dir]
                    flank_cell = (current_area[0] + fx, current_area[1] + fz)
                    if flank_cell in hazards:
                        flank_bonus -= 4.0
                    elif cat is not None and (cat, flank_cell) in self._depletions:
                        flank_bonus -= 2.0
                    else:
                        f_score, _ = self._cell_freshness_locked(flank_cell, ts)
                        flank_bonus += 0.08 * f_score

                cardinal_bonus = 2.0 if direction in _CARDINAL_DIRECTIONS else 0.0
                total_score = round(c1_score + c2_contrib + flank_bonus + cardinal_bonus, 2)

                scored.append(
                    {
                        "direction": direction,
                        "score": total_score,
                        "cell1": cell1,
                        "cell2": cell2,
                        "cell1_status": c1_status,
                        "cell2_status": c2_status,
                        "cell1_position": {"x": c1_pos[0], "z": c1_pos[1]},
                        "distance": round(_distance_2d(pos, c1_pos), 2),
                        "_order": idx,
                    }
                )

            if not scored:
                hint_parts: list[str] = []
                if skipped_hazardous:
                    hint_parts.append("避开周边危险热区并等待威胁冷却")
                if skipped_depleted:
                    hint_parts.append("切换其他目标资源或等待枯竭区刷新")
                if skipped_out_of_orbit:
                    hint_parts.append("在营地半径内就地整备或等待队友支援")
                if camp_pos is not None:
                    hint_parts.append("可先回营地锚点附近整理补给")
                recovery_hint = (
                    "；".join(hint_parts) + "。"
                    if hint_parts
                    else "周边方向均受阻，建议原地整备或切换目标资源。"
                )
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "mode": "all_nearby_blocked",
                    "direction": None,
                    "distance": None,
                    "target_resource": cat,
                    "landmark": None,
                    "camp_anchor": camp_dict,
                    "distance_to_camp": round(dist_to_camp, 2)
                    if dist_to_camp is not None
                    else None,
                    "max_radius": radius,
                    "current_area": current_area,
                    "target_area": None,
                    "target_position": None,
                    "candidate_directions": [],
                    "candidates": [],
                    "skipped_hazardous": skipped_hazardous,
                    "skipped_depleted": skipped_depleted,
                    "skipped_out_of_orbit": skipped_out_of_orbit,
                    "visited_cell_count": visited_count,
                    "recovery_hint": recovery_hint,
                }

            scored.sort(key=lambda item: (-item["score"], item["_order"]))
            clean_candidates = [
                {k: v for k, v in item.items() if k != "_order"} for item in scored
            ]
            best = clean_candidates[0]
            return {
                "world_id": norm_world,
                "slot": slot_str,
                "mode": "explore_frontier",
                "direction": best["direction"],
                "distance": best["distance"],
                "target_resource": cat,
                "landmark": None,
                "camp_anchor": camp_dict,
                "distance_to_camp": round(dist_to_camp, 2)
                if dist_to_camp is not None
                else None,
                "max_radius": radius,
                "current_area": current_area,
                "target_area": best["cell1"],
                "target_position": dict(best["cell1_position"]),
                "candidate_directions": [c["direction"] for c in clean_candidates],
                "candidates": clean_candidates,
                "skipped_hazardous": skipped_hazardous,
                "skipped_depleted": skipped_depleted,
                "skipped_out_of_orbit": skipped_out_of_orbit,
                "visited_cell_count": visited_count,
                "recovery_hint": None,
            }

    def get_snapshot(
        self,
        world_id: str,
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Return a read-only summary snapshot of current world exploration memory."""
        ts = _resolve_now(now)
        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            self._prune_depletions_locked(ts)
            return {
                "world_id": norm_world,
                "visited_cell_count": len(self._visits),
                "landmark_count": len(self._landmarks),
                "active_depletion_count": len(self._depletions),
                "visited_areas": sorted(self._visits.keys()),
            }


def _dir_cn(direction: Any) -> str:
    if isinstance(direction, str):
        return _DIRECTION_LABELS.get(direction, direction)
    return "未知方向"


def _cat_cn(category: Any) -> str:
    if isinstance(category, str):
        return _CATEGORY_LABELS.get(category, category)
    return "目标资源"


def format_explore_brief(advice: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese exploration summary safe for prompt injection."""
    if not isinstance(advice, dict) or not advice:
        return "【探索导航】暂无探索建议，请先确认当前位置后就近探索。"

    mode = str(advice.get("mode") or "")
    direction = advice.get("direction")
    dir_txt = _dir_cn(direction) if isinstance(direction, str) else ""
    dist = advice.get("distance")
    dist_txt = f"{float(dist):.1f}格" if _valid_num(dist) else ""
    cat = advice.get("target_resource")
    cat_txt = _cat_cn(cat) if isinstance(cat, str) and cat else ""
    visited = advice.get("visited_cell_count")
    visited_num = int(visited) if _valid_num(visited) else 0

    lines: list[str] = []

    if mode == "return_inside_orbit":
        max_r = advice.get("max_radius")
        r_txt = f"（上限{int(round(float(max_r)))}格）" if _valid_num(max_r) else ""
        dist_part = f"已偏离营地{dist_txt}" if dist_txt else "已偏离营地范围"
        move_part = f"请先向{dir_txt}返回营地圈内" if dir_txt else "请尽快返回营地圈内"
        lines.append(f"【探索导航·回缩营地】{dist_part}{r_txt}，{move_part}。")
    elif mode == "goto_landmark":
        lm = advice.get("landmark") if isinstance(advice.get("landmark"), dict) else {}
        lm_cat = _cat_cn(lm.get("category") or cat)
        area = lm.get("area")
        area_txt = (
            f"区块({area[0]},{area[1]})"
            if isinstance(area, (tuple, list)) and len(area) == 2
            else ""
        )
        loc_parts = [p for p in (f"距{dist_txt}" if dist_txt else "", area_txt) if p]
        loc_suffix = f"（{'，'.join(loc_parts)}）" if loc_parts else ""
        if dir_txt:
            lines.append(
                f"【探索导航·直奔地标】已知{lm_cat}位于{dir_txt}方向{loc_suffix}，优先前往采集。"
            )
        else:
            lines.append(f"【探索导航·直奔地标】当前已在{lm_cat}所在区域{loc_suffix}，可直接采集。")
    elif mode == "explore_frontier":
        target_part = f"搜寻{cat_txt}" if cat_txt else "推进未探区"
        cands = advice.get("candidate_directions")
        alts = (
            [_dir_cn(d) for d in cands[1:3] if isinstance(d, str)]
            if isinstance(cands, list)
            else []
        )
        alt_part = f"；备选：{'、'.join(alts)}" if alts else ""
        lines.append(
            f"【探索导航·前沿探索】推荐向{dir_txt}{target_part}（已探{visited_num}区{alt_part}）。"
        )
    elif mode == "all_nearby_blocked":
        lines.append("【探索导航·周边受阻】当前四周探索方向均被危险热区、枯竭区或半径限制阻挡。")
        hint = _clean_str(advice.get("recovery_hint"))
        if hint:
            lines.append(f"恢复建议：{hint}")
    elif mode == "position_unavailable":
        hint = _clean_str(advice.get("recovery_hint"), "等待有效坐标后再规划探索方向。")
        lines.append(f"【探索导航·坐标缺失】{hint}")
    else:
        lines.append(f"【探索导航】当前模式：{mode or '未知'}，请结合周边环境稳妥探索。")

    # Optional skip summary line (kept within 3-line cap).
    skip_parts: list[str] = []
    haz_dirs = advice.get("skipped_hazardous")
    if isinstance(haz_dirs, list) and haz_dirs:
        haz_cn = "、".join(_dir_cn(d) for d in haz_dirs[:4] if isinstance(d, str))
        if haz_cn:
            skip_parts.append(f"避开危险方向：{haz_cn}")
    dep_dirs = advice.get("skipped_depleted")
    if isinstance(dep_dirs, list) and dep_dirs:
        dep_cn = "、".join(_dir_cn(d) for d in dep_dirs[:4] if isinstance(d, str))
        if dep_cn:
            skip_parts.append(f"跳过枯竭方向：{dep_cn}")
    if skip_parts and len(lines) < 3:
        lines.append("；".join(skip_parts) + "。")

    return "\n".join(lines[:3])


__all__ = [
    "AREA",
    "DEFAULT_DEPLETION_TTL_S",
    "DEFAULT_MAX_ORBIT_RADIUS",
    "DEFAULT_VISIT_STALE_S",
    "DIRECTIONS_8",
    "ExploreMemory",
    "LANDMARK_CATEGORIES",
    "area_center",
    "direction_between",
    "format_explore_brief",
    "position_to_area",
    "vector_to_direction_8",
]
