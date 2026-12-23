"""Pure + world-isolated threat-recovery & anti-thrash tracker for DST-Buddy.

Zero file I/O, zero network/model calls, zero input mutation, thread-safe.
Prevents repeated ``collect`` / ``search`` -> ``enemy_targeting`` thrash loops by:
- Tracking per-zone ``(area_x, area_z)`` hazard records aligned with
  ``buddy_household.AREA = 32`` grid cells and per-``(slot, action, area)``
  interrupt history.
- Automatically resetting all state when ``world_id`` changes.
- Escalating repeated interrupts (``>= 2`` within ``45s``) or live active
  threats into shared cross-buddy hazard cooldowns (``120s`` default, ``240s``
  for persistent nests/bosses such as ``spiderden``, ``tallbird``, ``hound``,
  ``leif``, ``beebox``, ``beehive``, ``merm``, ``walrus``).
- Computing safe retreat directions pointing away from hostile enemies or
  active hazard centers.
- Enforcing post-escape vitals rechecks before resuming interrupted tasks.
- Emitting cross-buddy proximity warnings and concise 1-3 line Chinese briefs.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any

AREA: int = 32

DEFAULT_THRASH_WINDOW_S: float = 45.0
DEFAULT_THRASH_THRESHOLD: int = 2
DEFAULT_HAZARD_COOLDOWN_S: float = 120.0
PERSISTENT_HAZARD_COOLDOWN_S: float = 240.0
POST_ESCAPE_WINDOW_S: float = 30.0
HOSTILE_CLOSE_DISTANCE: float = 10.0
PEER_WARNING_DISTANCE: float = 48.0

HEALTH_RECHECK_RATIO: float = 0.45
HUNGER_RECHECK_RATIO: float = 0.50
SANITY_RECHECK_RATIO: float = 0.35
TEMP_FREEZING_THRESHOLD_C: float = 10.0
TEMP_OVERHEATING_THRESHOLD_C: float = 65.0

# Exact names and stem prefixes treated as persistent/high-risk threats.
PERSISTENT_THREAT_PREFABS: frozenset[str] = frozenset(
    {
        "spiderden",
        "spiderden_2",
        "spiderden_3",
        "spiderqueen",
        "tallbird",
        "tallbirdnest",
        "hound",
        "firehound",
        "icehound",
        "houndmound",
        "leif",
        "leif_sparse",
        "beebox",
        "beehive",
        "killerbee",
        "wasphive",
        "merm",
        "mermhouse",
        "mermguard",
        "walrus",
        "walrus_camp",
        "tentacle",
        "bishop",
        "knight",
        "rook",
        "deerclops",
        "bearger",
        "moose",
        "dragonfly",
        "antlion",
        "klaus",
        "pigguard",
    }
)

_PERSISTENT_PREFIXES: tuple[str, ...] = (
    "spiderden",
    "spiderqueen",
    "tallbird",
    "hound",
    "leif",
    "beebox",
    "beehive",
    "wasphive",
    "killerbee",
    "merm",
    "walrus",
    "tentacle",
    "deerclops",
    "bearger",
    "dragonfly",
)

THREAT_INTERRUPT_REASONS: frozenset[str] = frozenset(
    {
        "enemy_targeting",
        "hostile",
        "combat_interrupted",
        "attacked",
        "escape",
        "combat",
        "threat",
        "enemy_nearby",
        "damaged",
        "hit",
        "aggro",
    }
)

_THREAT_REASON_KEYWORDS: tuple[str, ...] = (
    "enemy",
    "hostile",
    "combat",
    "attack",
    "threat",
    "escape",
    "aggro",
    "damage",
    "hit",
    "ambush",
    "target",
)

_STATUS_LABELS: dict[str, str] = {
    "evade_now": "立即脱险",
    "thrash_cooldown": "热区冷却切向",
    "post_escape_recheck": "脱险复查三值",
    "clear": "当前安全",
}

_DIRECTION_LABELS: dict[str, str] = {
    "north": "北",
    "south": "南",
    "east": "东",
    "west": "西",
}

_ACTION_LABELS: dict[str, str] = {
    "evade_and_switch_zone": "先拉开距离并切换区域",
    "switch_resource_direction": "更换采集方向避开热区",
    "eat_safe_food_first": "先吃安全食物补饱食",
    "heal_first": "先回血保命",
    "restore_light_first": "先恢复照明",
    "restore_warmth_first": "先回温防冻伤",
    "cool_down_first": "先降温防中暑",
    "restore_sanity_first": "先恢复理智避影怪",
    "wait_revive": "等待按世界规则复活",
    "resume_interrupted_task": "可恢复中断任务",
    "continue_normal": "可继续常规作业",
}


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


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


def _clean_prefab(prefab: Any) -> str | None:
    if isinstance(prefab, str):
        text = prefab.strip().lower()
        if text:
            return text
    return None


def _resolve_now(now: Any) -> float:
    if _valid_num(now):
        return float(now)
    return time.monotonic()


def _parse_pos(position: Any) -> tuple[float, float] | None:
    """Extract ``(x, z)`` from a dict ``{"x": ..., "z": ...}`` or 2-sequence."""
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


def is_persistent_threat(prefab: Any) -> bool:
    """Return True if *prefab* is a persistent nest, territorial mob, or boss."""
    cleaned = _clean_prefab(prefab)
    if not cleaned:
        return False
    if cleaned in PERSISTENT_THREAT_PREFABS:
        return True
    return any(cleaned.startswith(prefix) for prefix in _PERSISTENT_PREFIXES)


def _is_threat_reason(reason: Any) -> bool:
    cleaned = _clean_str(reason).lower()
    if not cleaned:
        return False
    if cleaned in THREAT_INTERRUPT_REASONS:
        return True
    return any(kw in cleaned for kw in _THREAT_REASON_KEYWORDS)


def _distance_2d(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def compute_retreat_direction(
    buddy_pos: Any,
    threat_positions: list[Any] | tuple[Any, ...] | None,
) -> tuple[str | None, tuple[float, float] | None]:
    """Compute a cardinal direction and unit vector pointing AWAY from threats.

    Uses standard ``(x, z)`` axes: ``+x = east``, ``-x = west``,
    ``+z = north``, ``-z = south``. Returns ``(None, None)`` when coordinates
    are missing or coincident.
    """
    b_xy = _parse_pos(buddy_pos)
    if b_xy is None or not threat_positions:
        return (None, None)

    valid_threats = [xy for p in threat_positions if (xy := _parse_pos(p)) is not None]
    if not valid_threats:
        return (None, None)

    avg_x = sum(p[0] for p in valid_threats) / len(valid_threats)
    avg_z = sum(p[1] for p in valid_threats) / len(valid_threats)
    dx = b_xy[0] - avg_x
    dz = b_xy[1] - avg_z
    dist = math.hypot(dx, dz)
    if dist <= 1e-6:
        return (None, None)

    ux = round(dx / dist, 4)
    uz = round(dz / dist, 4)
    if abs(dx) >= abs(dz):
        cardinal = "east" if dx > 0 else "west"
    else:
        cardinal = "north" if dz > 0 else "south"
    return (cardinal, (ux, uz))


def _extract_buddy_dict(obs: dict[str, Any]) -> dict[str, Any]:
    nested = obs.get("buddy")
    if isinstance(nested, dict):
        return nested
    return obs


def evaluate_vitals(obs: dict[str, Any] | None) -> dict[str, Any]:
    """Evaluate post-escape survival vitals without mutating *obs*."""
    obs_map = _as_dict(obs)
    buddy = _extract_buddy_dict(obs_map)
    world = _as_dict(obs_map.get("world"))

    is_dead = bool(buddy.get("dead"))

    def _ratio_below(key: str, threshold: float, fallback_abs: float) -> bool:
        val = buddy.get(key)
        max_val = buddy.get(f"{key}_max")
        if _valid_num(val) and _valid_num(max_val) and float(max_val) > 0:
            return float(val) <= threshold * float(max_val)
        if _valid_num(val) and max_val is None:
            return float(val) <= fallback_abs
        return False

    needs_heal = _ratio_below("health", HEALTH_RECHECK_RATIO, 40.0)
    needs_food = _ratio_below("hunger", HUNGER_RECHECK_RATIO, 50.0)
    needs_sanity = _ratio_below("sanity", SANITY_RECHECK_RATIO, 35.0)

    phase = _clean_str(world.get("phase")).lower()
    needs_light = phase == "night" and buddy.get("in_light") is False

    temp = buddy.get("temperature")
    needs_warmth = bool(buddy.get("freezing")) or (
        _valid_num(temp) and float(temp) <= TEMP_FREEZING_THRESHOLD_C
    )
    needs_cooling = bool(buddy.get("overheating")) or (
        _valid_num(temp) and float(temp) >= TEMP_OVERHEATING_THRESHOLD_C
    )

    vitals_ok = not (
        is_dead
        or needs_heal
        or needs_food
        or needs_light
        or needs_warmth
        or needs_cooling
        or needs_sanity
    )

    return {
        "is_dead": is_dead,
        "needs_heal": needs_heal,
        "needs_food": needs_food,
        "needs_light": needs_light,
        "needs_warmth": needs_warmth,
        "needs_cooling": needs_cooling,
        "needs_sanity": needs_sanity,
        "vitals_ok": vitals_ok,
        "can_resume_production": vitals_ok,
    }


def _infer_peer_slot(slot: str, peer_obs: dict[str, Any]) -> str:
    direct = _clean_str(peer_obs.get("slot"))
    if direct:
        return direct
    buddy = _as_dict(peer_obs.get("buddy"))
    nested = _clean_str(buddy.get("slot"))
    if nested:
        return nested
    if slot == "buddy1":
        return "buddy2"
    if slot == "buddy2":
        return "buddy1"
    return "peer"


def _recommended_vitals_action(vitals: dict[str, Any]) -> str:
    if vitals.get("is_dead"):
        return "wait_revive"
    if vitals.get("needs_light"):
        return "restore_light_first"
    if vitals.get("needs_heal"):
        return "heal_first"
    if vitals.get("needs_warmth"):
        return "restore_warmth_first"
    if vitals.get("needs_cooling"):
        return "cool_down_first"
    if vitals.get("needs_food"):
        return "eat_safe_food_first"
    if vitals.get("needs_sanity"):
        return "restore_sanity_first"
    return "continue_normal"


class ThreatTracker:
    """Thread-safe, world-isolated in-memory hazard & anti-thrash tracker."""

    def __init__(
        self,
        *,
        area_size: int = AREA,
        thrash_window_s: float = DEFAULT_THRASH_WINDOW_S,
        thrash_threshold: int = DEFAULT_THRASH_THRESHOLD,
        cooldown_s: float = DEFAULT_HAZARD_COOLDOWN_S,
        persistent_cooldown_s: float = PERSISTENT_HAZARD_COOLDOWN_S,
        post_escape_window_s: float = POST_ESCAPE_WINDOW_S,
        peer_warning_distance: float = PEER_WARNING_DISTANCE,
    ) -> None:
        self.area_size = int(area_size) if _valid_num(area_size) and area_size > 0 else AREA
        self.thrash_window_s = (
            float(thrash_window_s)
            if _valid_num(thrash_window_s) and thrash_window_s > 0
            else DEFAULT_THRASH_WINDOW_S
        )
        self.thrash_threshold = (
            int(thrash_threshold)
            if _valid_num(thrash_threshold) and thrash_threshold >= 1
            else DEFAULT_THRASH_THRESHOLD
        )
        self.cooldown_s = (
            float(cooldown_s)
            if _valid_num(cooldown_s) and cooldown_s > 0
            else DEFAULT_HAZARD_COOLDOWN_S
        )
        self.persistent_cooldown_s = (
            float(persistent_cooldown_s)
            if _valid_num(persistent_cooldown_s) and persistent_cooldown_s >= self.cooldown_s
            else max(PERSISTENT_HAZARD_COOLDOWN_S, self.cooldown_s)
        )
        self.post_escape_window_s = (
            float(post_escape_window_s)
            if _valid_num(post_escape_window_s) and post_escape_window_s > 0
            else POST_ESCAPE_WINDOW_S
        )
        self.peer_warning_distance = (
            float(peer_warning_distance)
            if _valid_num(peer_warning_distance) and peer_warning_distance > 0
            else PEER_WARNING_DISTANCE
        )

        self._lock = threading.Lock()
        self._world_id: str | None = None
        self._hazards: dict[tuple[int, int], dict[str, Any]] = {}
        self._interrupts: dict[tuple[str, tuple[int, int] | None], list[dict[str, Any]]] = {}
        self._slot_state: dict[str, dict[str, Any]] = {}

    @property
    def current_world_id(self) -> str | None:
        with self._lock:
            return self._world_id

    def reset(self, world_id: str | None = None) -> None:
        """Explicitly clear all threat state."""
        with self._lock:
            self._clear_state_locked()
            self._world_id = _clean_world_id(world_id) if world_id is not None else None

    def _clear_state_locked(self) -> None:
        self._hazards.clear()
        self._interrupts.clear()
        self._slot_state.clear()

    def _ensure_world_locked(self, world_id: Any) -> str:
        norm = _clean_world_id(world_id)
        if self._world_id is not None and norm != self._world_id:
            self._clear_state_locked()
        self._world_id = norm
        return norm

    def _prune_locked(self, ts: float) -> None:
        expired_areas = [
            area for area, h in self._hazards.items() if h["expires_at"] <= ts
        ]
        for area in expired_areas:
            del self._hazards[area]

        retention = max(self.thrash_window_s, self.persistent_cooldown_s)
        empty_keys: list[tuple[str, tuple[int, int] | None]] = []
        for key, events in self._interrupts.items():
            kept = [ev for ev in events if (ts - ev["timestamp"]) <= retention]
            if kept:
                self._interrupts[key] = kept
            else:
                empty_keys.append(key)
        for key in empty_keys:
            del self._interrupts[key]

    def _slot_record_locked(self, slot: str) -> dict[str, Any]:
        rec = self._slot_state.get(slot)
        if rec is None:
            rec = {
                "in_threat": False,
                "last_threat_at": None,
                "escaped_at": None,
                "last_threat_area": None,
                "last_threat_pos": None,
                "last_position": None,
                "last_area": None,
            }
            self._slot_state[slot] = rec
        return rec

    def _register_hazard_locked(
        self,
        area: tuple[int, int],
        *,
        ts: float,
        slot: str,
        reason: str,
        prefabs: list[str] | set[str] | tuple[str, ...] = (),
        position: tuple[float, float] | None = None,
        source: str = "live_threat",
    ) -> dict[str, Any]:
        cleaned_prefabs = {p for item in prefabs if (p := _clean_prefab(item)) is not None}
        existing = self._hazards.get(area)

        if existing is not None:
            all_prefabs = existing["enemy_prefabs"] | cleaned_prefabs
            persistent = existing["persistent"] or any(is_persistent_threat(p) for p in all_prefabs)
            duration = self.persistent_cooldown_s if persistent else self.cooldown_s
            existing["enemy_prefabs"] = all_prefabs
            existing["reported_by"].add(slot)
            existing["reason"] = reason or existing["reason"]
            existing["updated_at"] = ts
            existing["cooldown_s"] = max(existing["cooldown_s"], duration)
            existing["expires_at"] = max(existing["expires_at"], ts + duration)
            existing["persistent"] = persistent
            existing["hit_count"] += 1
            if source == "thrash":
                existing["source"] = "thrash"
            if position is not None:
                positions = existing["exact_positions"]
                positions.append(position)
                if len(positions) > 8:
                    del positions[:-8]
            return existing

        persistent = any(is_persistent_threat(p) for p in cleaned_prefabs)
        duration = self.persistent_cooldown_s if persistent else self.cooldown_s
        record: dict[str, Any] = {
            "area": area,
            "center": area_center(area, self.area_size),
            "exact_positions": [position] if position is not None else [],
            "created_at": ts,
            "updated_at": ts,
            "expires_at": ts + duration,
            "cooldown_s": duration,
            "reason": reason or "enemy_targeting",
            "enemy_prefabs": set(cleaned_prefabs),
            "reported_by": {slot},
            "source": source,
            "persistent": persistent,
            "hit_count": 1,
        }
        self._hazards[area] = record
        return record

    def _serialize_hazard_locked(self, hazard: dict[str, Any], ts: float) -> dict[str, Any]:
        remaining = max(0.0, hazard["expires_at"] - ts)
        ax, az = hazard["area"]
        cx, cz = hazard["center"]
        return {
            "area": [ax, az],
            "center": [cx, cz],
            "expires_in_s": round(remaining, 1),
            "cooldown_s": hazard["cooldown_s"],
            "reason": hazard["reason"],
            "enemy_prefabs": sorted(hazard["enemy_prefabs"]),
            "reported_by": sorted(hazard["reported_by"]),
            "persistent": bool(hazard["persistent"]),
            "source": hazard["source"],
        }

    def _active_avoid_zones_locked(self, ts: float) -> list[dict[str, Any]]:
        zones = [self._serialize_hazard_locked(h, ts) for h in self._hazards.values()]
        zones.sort(key=lambda z: (-z["expires_in_s"], z["area"][0], z["area"][1]))
        return zones

    def _recent_threat_interrupts_locked(
        self,
        slot: str,
        area: tuple[int, int] | None,
        ts: float,
    ) -> list[dict[str, Any]]:
        if area is not None:
            events = self._interrupts.get((slot, area), [])
            return [
                ev
                for ev in events
                if ev["is_threat"] and 0.0 <= (ts - ev["timestamp"]) <= self.thrash_window_s
            ]
        # When area is unknown, inspect recent threat interrupts for this slot across areas.
        out: list[dict[str, Any]] = []
        for (ev_slot, _), events in self._interrupts.items():
            if ev_slot != slot:
                continue
            for ev in events:
                if ev["is_threat"] and 0.0 <= (ts - ev["timestamp"]) <= self.thrash_window_s:
                    out.append(ev)
        return out

    def record_interrupt(
        self,
        world_id: str,
        slot: str,
        *,
        reason: str = "enemy_targeting",
        action: str = "collect",
        position: Any = None,
        enemy_prefab: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Record an action interrupt and activate a shared hazard on thrash loops."""
        ts = _resolve_now(now)
        slot_str = _clean_slot(slot)
        reason_str = _clean_str(reason, default="enemy_targeting")
        action_str = _clean_str(action, default="unknown")
        prefab_str = _clean_prefab(enemy_prefab)
        pos = _parse_pos(position)

        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            self._prune_locked(ts)
            slot_rec = self._slot_record_locked(slot_str)

            if pos is None:
                pos = slot_rec["last_position"]
            area = position_to_area(pos, self.area_size) if pos is not None else slot_rec["last_area"]

            is_threat = _is_threat_reason(reason_str)
            event = {
                "timestamp": ts,
                "slot": slot_str,
                "action": action_str,
                "reason": reason_str,
                "enemy_prefab": prefab_str,
                "position": pos,
                "area": area,
                "is_threat": is_threat,
            }
            key = (slot_str, area)
            self._interrupts.setdefault(key, []).append(event)

            recent_events = self._recent_threat_interrupts_locked(slot_str, area, ts)
            recent_count = len(recent_events)
            action_count = sum(1 for ev in recent_events if ev["action"] == action_str)
            is_thrashing = is_threat and recent_count >= self.thrash_threshold

            if is_threat:
                slot_rec["last_threat_at"] = ts
                if area is not None:
                    slot_rec["last_threat_area"] = area
                if pos is not None:
                    slot_rec["last_threat_pos"] = pos

            hazard_activated = False
            hazard_info: dict[str, Any] | None = None
            if is_thrashing and area is not None:
                prefabs = [
                    ev["enemy_prefab"]
                    for ev in recent_events
                    if ev["enemy_prefab"] is not None
                ]
                if prefab_str is not None:
                    prefabs.append(prefab_str)
                hazard = self._register_hazard_locked(
                    area,
                    ts=ts,
                    slot=slot_str,
                    reason=reason_str,
                    prefabs=prefabs,
                    position=pos,
                    source="thrash",
                )
                hazard_activated = True
                hazard_info = self._serialize_hazard_locked(hazard, ts)
            elif area is not None and area in self._hazards:
                hazard_info = self._serialize_hazard_locked(self._hazards[area], ts)

            return {
                "world_id": norm_world,
                "slot": slot_str,
                "action": action_str,
                "reason": reason_str,
                "area": list(area) if area is not None else None,
                "is_threat_interrupt": is_threat,
                "is_thrashing": is_thrashing,
                "recent_interrupt_count": recent_count,
                "action_interrupt_count": action_count,
                "hazard_activated": hazard_activated,
                "hazard": hazard_info,
            }

    def _observe_locked(
        self,
        world_id: Any,
        slot: Any,
        obs: dict[str, Any] | None,
        ts: float,
    ) -> dict[str, Any]:
        norm_world = self._ensure_world_locked(world_id)
        self._prune_locked(ts)

        slot_str = _clean_slot(slot)
        slot_rec = self._slot_record_locked(slot_str)
        obs_map = _as_dict(obs)
        buddy = _extract_buddy_dict(obs_map)

        buddy_pos = _parse_pos(buddy.get("position"))
        buddy_area = position_to_area(buddy_pos, self.area_size) if buddy_pos is not None else None
        is_dead = bool(buddy.get("dead"))

        if buddy_pos is not None:
            slot_rec["last_position"] = buddy_pos
            slot_rec["last_area"] = buddy_area

        is_escaping = bool(obs_map.get("escape"))
        raw_enemies = _as_list(obs_map.get("enemies"))

        active_enemies: list[dict[str, Any]] = []
        hostile_enemies: list[dict[str, Any]] = []
        active_enemy_positions: list[tuple[float, float]] = []
        active_prefabs: list[str] = []

        for raw in raw_enemies:
            if not isinstance(raw, dict):
                continue
            targeting = bool(raw.get("targeting_buddy"))
            hostile = bool(raw.get("hostile"))
            enemy_pos = _parse_pos(raw.get("position"))
            prefab = _clean_prefab(raw.get("prefab"))

            raw_dist = raw.get("distance")
            dist: float | None = None
            if _valid_num(raw_dist) and float(raw_dist) >= 0:
                dist = float(raw_dist)
            elif "distance" not in raw and buddy_pos is not None and enemy_pos is not None:
                dist = _distance_2d(buddy_pos, enemy_pos)

            close_hostile = hostile and (
                (dist is not None and dist < HOSTILE_CLOSE_DISTANCE)
                or ("distance" not in raw and dist is None)
            )
            if hostile or targeting:
                hostile_enemies.append(
                    {
                        "prefab": prefab,
                        "position": enemy_pos,
                        "distance": dist,
                        "targeting_buddy": targeting,
                        "hostile": hostile,
                    }
                )
            if targeting or close_hostile:
                active_enemies.append(
                    {
                        "prefab": prefab,
                        "position": enemy_pos,
                        "distance": dist,
                        "targeting_buddy": targeting,
                        "hostile": hostile,
                    }
                )
                if enemy_pos is not None:
                    active_enemy_positions.append(enemy_pos)
                if prefab is not None:
                    active_prefabs.append(prefab)

        active_threat = (not is_dead) and (is_escaping or bool(active_enemies))
        registered_areas: list[list[int]] = []

        if is_escaping or active_enemies:
            # Register/refresh hazard zones even if buddy died so peer avoids the ambush.
            threat_prefabs = list(active_prefabs)
            if not threat_prefabs:
                threat_prefabs = [
                    e["prefab"] for e in hostile_enemies if e["prefab"] is not None
                ]
            reason = (
                "enemy_targeting"
                if any(e["targeting_buddy"] for e in active_enemies)
                else ("escape" if is_escaping else "hostile")
            )

            area_targets: dict[tuple[int, int], tuple[float, float] | None] = {}
            for enemy in active_enemies or hostile_enemies:
                epos = enemy["position"]
                if epos is not None:
                    earea = position_to_area(epos, self.area_size)
                    if earea is not None:
                        area_targets[earea] = epos
            if not area_targets and buddy_area is not None:
                area_targets[buddy_area] = buddy_pos

            for h_area, h_pos in area_targets.items():
                self._register_hazard_locked(
                    h_area,
                    ts=ts,
                    slot=slot_str,
                    reason=reason,
                    prefabs=threat_prefabs,
                    position=h_pos,
                    source="live_threat",
                )
                registered_areas.append([h_area[0], h_area[1]])

        if active_threat:
            slot_rec["in_threat"] = True
            slot_rec["last_threat_at"] = ts
            slot_rec["escaped_at"] = None
            if active_enemy_positions:
                avg_x = sum(p[0] for p in active_enemy_positions) / len(active_enemy_positions)
                avg_z = sum(p[1] for p in active_enemy_positions) / len(active_enemy_positions)
                slot_rec["last_threat_pos"] = (avg_x, avg_z)
                slot_rec["last_threat_area"] = position_to_area((avg_x, avg_z), self.area_size)
            elif buddy_area is not None:
                slot_rec["last_threat_pos"] = buddy_pos
                slot_rec["last_threat_area"] = buddy_area
        else:
            if slot_rec["in_threat"]:
                slot_rec["in_threat"] = False
                slot_rec["escaped_at"] = ts

        # Compute safe retreat direction away from enemies, falling back to active hazard.
        retreat_dir: str | None = None
        retreat_vec: tuple[float, float] | None = None
        if buddy_pos is not None:
            enemy_ref_positions = active_enemy_positions or [
                e["position"] for e in hostile_enemies if e["position"] is not None
            ]
            if enemy_ref_positions:
                retreat_dir, retreat_vec = compute_retreat_direction(buddy_pos, enemy_ref_positions)
            if retreat_dir is None:
                hazard_ref = self._hazard_retreat_targets_locked(buddy_pos, buddy_area)
                if hazard_ref:
                    retreat_dir, retreat_vec = compute_retreat_direction(buddy_pos, hazard_ref)

        vitals = evaluate_vitals(obs_map)
        in_hazard = buddy_area is not None and buddy_area in self._hazards

        return {
            "world_id": norm_world,
            "slot": slot_str,
            "position": {"x": buddy_pos[0], "z": buddy_pos[1]} if buddy_pos is not None else None,
            "area": list(buddy_area) if buddy_area is not None else None,
            "active_threat": active_threat,
            "is_escaping": is_escaping,
            "active_enemy_count": len(active_enemies),
            "active_enemy_prefabs": sorted(set(active_prefabs)),
            "in_hazard_zone": in_hazard,
            "registered_hazard_areas": registered_areas,
            "retreat_direction": retreat_dir,
            "retreat_vector": retreat_vec,
            "vitals": vitals,
        }

    def _hazard_retreat_targets_locked(
        self,
        buddy_pos: tuple[float, float],
        buddy_area: tuple[int, int] | None,
    ) -> list[tuple[float, float]]:
        if buddy_area is not None and buddy_area in self._hazards:
            h = self._hazards[buddy_area]
            # Prefer exact hazard coordinates if offset from buddy; else zone center.
            if h["exact_positions"]:
                avg_x = sum(p[0] for p in h["exact_positions"]) / len(h["exact_positions"])
                avg_z = sum(p[1] for p in h["exact_positions"]) / len(h["exact_positions"])
                if _distance_2d(buddy_pos, (avg_x, avg_z)) > 1e-6:
                    return [(avg_x, avg_z)]
            if _distance_2d(buddy_pos, h["center"]) > 1e-6:
                return [h["center"]]

        # Fallback: nearest active hazard within warning distance.
        nearest_target: tuple[float, float] | None = None
        nearest_dist = float("inf")
        for h in self._hazards.values():
            target = self._hazard_anchor(h)
            d = _distance_2d(buddy_pos, target)
            if d < nearest_dist and d > 1e-6:
                nearest_dist = d
                nearest_target = target
        if nearest_target is not None and nearest_dist <= self.peer_warning_distance:
            return [nearest_target]
        return []

    @staticmethod
    def _hazard_anchor(hazard: dict[str, Any]) -> tuple[float, float]:
        if hazard["exact_positions"]:
            pts = hazard["exact_positions"]
            return (
                sum(p[0] for p in pts) / len(pts),
                sum(p[1] for p in pts) / len(pts),
            )
        return hazard["center"]

    def observe(
        self,
        world_id: str,
        slot: str,
        obs: dict[str, Any] | None,
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Inspect live *obs*, update active hazard zones, and compute retreat direction."""
        ts = _resolve_now(now)
        with self._lock:
            return self._observe_locked(world_id, slot, obs, ts)

    def _compute_peer_warning_locked(
        self,
        slot: str,
        peer_obs: dict[str, Any] | None,
        ts: float,
    ) -> dict[str, Any] | None:
        if not isinstance(peer_obs, dict) or not self._hazards:
            return None
        peer_buddy = _extract_buddy_dict(peer_obs)
        if peer_buddy.get("dead"):
            return None
        peer_pos = _parse_pos(peer_buddy.get("position"))
        if peer_pos is None:
            return None

        peer_area = position_to_area(peer_pos, self.area_size)
        best_hazard: dict[str, Any] | None = None
        best_dist = float("inf")

        for h in self._hazards.values():
            anchor = self._hazard_anchor(h)
            dist = min(_distance_2d(peer_pos, anchor), _distance_2d(peer_pos, h["center"]))
            in_same_area = peer_area is not None and peer_area == h["area"]
            if in_same_area or dist <= self.peer_warning_distance:
                if dist < best_dist:
                    best_dist = dist
                    best_hazard = h

        if best_hazard is None:
            return None

        target_slot = _infer_peer_slot(slot, peer_obs)
        ax, az = best_hazard["area"]
        remaining = max(0.0, best_hazard["expires_at"] - ts)
        anchor = self._hazard_anchor(best_hazard)
        retreat_dir, _ = compute_retreat_direction(peer_pos, [anchor])
        if retreat_dir is None:
            retreat_dir, _ = compute_retreat_direction(peer_pos, [best_hazard["center"]])
        prefabs = sorted(best_hazard["enemy_prefabs"])
        prefab_text = "、".join(prefabs) if prefabs else best_hazard["reason"]
        dir_hint = (
            f"，建议向{_DIRECTION_LABELS[retreat_dir]}绕行"
            if retreat_dir in _DIRECTION_LABELS
            else "，建议远离该区域"
        )
        return {
            "target_slot": target_slot,
            "reported_by": sorted(best_hazard["reported_by"]),
            "area": [ax, az],
            "distance": round(best_dist, 1),
            "enemy_prefabs": prefabs,
            "reason": best_hazard["reason"],
            "expires_in_s": round(remaining, 1),
            "retreat_direction": retreat_dir,
            "message": (
                f"提醒{target_slot}避开热区({ax},{az})[{prefab_text}]"
                f"{dir_hint}（冷却剩{int(round(remaining))}s）"
            ),
        }

    def _task_targets_hazard_locked(self, interrupted_task: Any) -> bool:
        if not isinstance(interrupted_task, dict):
            return False
        for key in ("position", "target_position", "pos"):
            pos = _parse_pos(interrupted_task.get(key))
            if pos is not None:
                area = position_to_area(pos, self.area_size)
                if area is not None and area in self._hazards:
                    return True
        target = interrupted_task.get("target")
        if isinstance(target, dict):
            pos = _parse_pos(target.get("position"))
            if pos is not None:
                area = position_to_area(pos, self.area_size)
                if area is not None and area in self._hazards:
                    return True
        return False

    def evaluate_threat_recovery(
        self,
        world_id: str,
        slot: str,
        obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        *,
        interrupted_task: Any = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Return structured anti-thrash & post-escape recovery guidance."""
        ts = _resolve_now(now)
        slot_str = _clean_slot(slot)

        with self._lock:
            observed = self._observe_locked(world_id, slot_str, obs, ts)
            slot_rec = self._slot_record_locked(slot_str)

            buddy_area = (
                (observed["area"][0], observed["area"][1])
                if observed["area"] is not None
                else None
            )
            recent_events = self._recent_threat_interrupts_locked(slot_str, buddy_area, ts)
            recent_count = len(recent_events)
            is_thrashing = recent_count >= self.thrash_threshold

            in_hazard = bool(observed["in_hazard_zone"])
            active_threat = bool(observed["active_threat"])
            vitals = dict(observed["vitals"])
            vitals_ok = bool(vitals["vitals_ok"])

            recently_escaped = (
                slot_rec["escaped_at"] is not None
                and 0.0 <= (ts - slot_rec["escaped_at"]) <= self.post_escape_window_s
            )
            recent_threat = (
                slot_rec["last_threat_at"] is not None
                and 0.0 <= (ts - slot_rec["last_threat_at"]) <= self.post_escape_window_s
            )
            has_interrupted_task = interrupted_task is not None and interrupted_task != ""
            task_in_hazard = self._task_targets_hazard_locked(interrupted_task)

            if active_threat:
                status = "evade_now"
                vitals["can_resume_production"] = False
                recommended_action = "evade_and_switch_zone"
            elif is_thrashing or in_hazard:
                status = "thrash_cooldown"
                vitals["can_resume_production"] = False
                recommended_action = "switch_resource_direction"
            elif vitals["is_dead"] or (
                not vitals_ok and (recently_escaped or recent_threat or has_interrupted_task)
            ):
                status = "post_escape_recheck"
                vitals["can_resume_production"] = False
                recommended_action = _recommended_vitals_action(vitals)
            else:
                status = "clear"
                if not vitals_ok:
                    vitals["can_resume_production"] = False
                    recommended_action = _recommended_vitals_action(vitals)
                elif has_interrupted_task and task_in_hazard:
                    vitals["can_resume_production"] = True
                    recommended_action = "switch_resource_direction"
                elif has_interrupted_task:
                    vitals["can_resume_production"] = True
                    recommended_action = "resume_interrupted_task"
                else:
                    vitals["can_resume_production"] = True
                    recommended_action = "continue_normal"

            avoid_zones = self._active_avoid_zones_locked(ts)
            peer_warning = self._compute_peer_warning_locked(slot_str, peer_obs, ts)

            return {
                "world_id": observed["world_id"],
                "slot": slot_str,
                "status": status,
                "is_thrashing": is_thrashing,
                "recent_interrupt_count": recent_count,
                "in_hazard_zone": in_hazard,
                "avoid_zones": avoid_zones,
                "retreat_direction": observed["retreat_direction"],
                "retreat_vector": observed["retreat_vector"],
                "vitals_recheck": vitals,
                "recommended_action": recommended_action,
                "peer_warning": peer_warning,
            }

    def is_position_hazardous(
        self,
        world_id: str,
        position: Any,
        *,
        now: float | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        """Check whether *position* falls inside an active shared hazard zone."""
        ts = _resolve_now(now)
        with self._lock:
            self._ensure_world_locked(world_id)
            self._prune_locked(ts)
            area = position_to_area(position, self.area_size)
            if area is None:
                return (False, None)
            hazard = self._hazards.get(area)
            if hazard is None:
                return (False, None)
            return (True, self._serialize_hazard_locked(hazard, ts))


def format_threat_brief(result: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese summary safe for prompt injection."""
    if not isinstance(result, dict) or not result:
        return "【威胁评估】状态未知，按保守避险原则执行。"

    status = str(result.get("status") or "clear")
    status_cn = _STATUS_LABELS.get(status, status)
    action = str(result.get("recommended_action") or "continue_normal")
    action_cn = _ACTION_LABELS.get(action, action)

    retreat_dir = result.get("retreat_direction")
    retreat_cn = _DIRECTION_LABELS.get(retreat_dir) if isinstance(retreat_dir, str) else None
    retreat_part = f"，撤退方向：向{retreat_cn}" if retreat_cn else ""

    thrash_count = result.get("recent_interrupt_count")
    thrash_part = (
        f"（本区近期遇袭中断{int(thrash_count)}次）"
        if result.get("is_thrashing") and _valid_num(thrash_count)
        else ""
    )

    lines: list[str] = [
        f"【威胁评估·{status_cn}】建议：{action_cn}{retreat_part}{thrash_part}"
    ]

    detail_parts: list[str] = []
    vitals = _as_dict(result.get("vitals_recheck"))
    if vitals and not vitals.get("can_resume_production", True):
        needs: list[str] = []
        if vitals.get("is_dead"):
            needs.append("等待复活")
        if vitals.get("needs_light"):
            needs.append("补照明")
        if vitals.get("needs_heal"):
            needs.append("回血")
        if vitals.get("needs_warmth"):
            needs.append("回温")
        if vitals.get("needs_cooling"):
            needs.append("降温")
        if vitals.get("needs_food"):
            needs.append("进食")
        if vitals.get("needs_sanity"):
            needs.append("回理智")
        if needs:
            detail_parts.append(f"三值未过关({'/'.join(needs)})")

    avoid_zones = [z for z in _as_list(result.get("avoid_zones")) if isinstance(z, dict)]
    if avoid_zones:
        zone_strs: list[str] = []
        for z in avoid_zones[:2]:
            area = z.get("area")
            if isinstance(area, list) and len(area) == 2:
                area_txt = f"({area[0]},{area[1]})"
            else:
                area_txt = "(未知)"
            rem = z.get("expires_in_s")
            rem_txt = f"{int(round(float(rem)))}s" if _valid_num(rem) else "?"
            prefabs = [p for p in _as_list(z.get("enemy_prefabs")) if isinstance(p, str)]
            tag = "/".join(prefabs[:2]) if prefabs else str(z.get("reason") or "威胁")
            zone_strs.append(f"{area_txt}[{tag},{rem_txt}]")
        extra = f"等{len(avoid_zones)}处" if len(avoid_zones) > 2 else ""
        detail_parts.append(f"避让热区：{'、'.join(zone_strs)}{extra}")

    if detail_parts:
        lines.append("；".join(detail_parts))

    peer_warning = result.get("peer_warning")
    if isinstance(peer_warning, dict):
        msg = _clean_str(peer_warning.get("message"))
        if msg:
            lines.append(f"队友预警：{msg}")

    return "\n".join(lines[:3])


__all__ = [
    "AREA",
    "DEFAULT_HAZARD_COOLDOWN_S",
    "DEFAULT_THRASH_THRESHOLD",
    "DEFAULT_THRASH_WINDOW_S",
    "HOSTILE_CLOSE_DISTANCE",
    "PEER_WARNING_DISTANCE",
    "PERSISTENT_HAZARD_COOLDOWN_S",
    "PERSISTENT_THREAT_PREFABS",
    "POST_ESCAPE_WINDOW_S",
    "THREAT_INTERRUPT_REASONS",
    "ThreatTracker",
    "area_center",
    "compute_retreat_direction",
    "evaluate_vitals",
    "format_threat_brief",
    "is_persistent_threat",
    "position_to_area",
]
