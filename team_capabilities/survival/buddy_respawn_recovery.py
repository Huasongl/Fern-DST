"""Pure, thread-safe, world-isolated post-death / post-revive recovery tracker.

Zero file I/O, zero network/model calls, zero input mutation, guarded by
``threading.Lock``.

Aligned with DST-Buddy recovery validation requirements:
- Tracks per-world / per-slot death counts, revive counts, and permanent
  ``is_recovery_run`` flags (automatically resetting all state when
  ``world_id`` changes).
- Never emits movement or production actions while dead
  (``stage == "dead_waiting_revive"``) and captures ``last_death_pos`` and
  nearby hostile context on the ``False -> True`` death transition without
  double-counting repeated dead ticks.
- Immediately enforces naked-revive stabilization
  (``stage == "post_revive_stabilize"``) upon ``True -> False`` revival:
  invalidates assumed pre-death inventory (trusting only live
  ``obs["buddy"]["inventory"]``), checks immediate darkness / thermal /
  critical vitals traps, notes max-health penalty (``lifeinjector`` hint
  without blocking survival), and requests ``peer_rescue`` from a living,
  healthy peer when revived naked in winter, night, or danger.
- Evaluates corpse-run safety once stabilized: defers
  (``stage == "corpse_run_deferred"``) if ``last_death_pos`` falls inside
  active ``hazard_zones``, or during night without portable light, or in
  winter cold without warm gear; otherwise emits ``stage == "corpse_run_ready"``
  with target position, distance, and direction toward ``last_death_pos``,
  auto-marking ``corpse_retrieved = True`` once within ``<= 8.0`` units.
- Transitions to ``stage == "recovered"`` once stabilized and pack retrieved
  (or no corpse location to retrieve), resuming normal production while
  keeping ``is_recovery_run = True`` permanently for that world.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any

AREA: int = 32
DEFAULT_RETRIEVAL_RADIUS: float = 8.0

WINTER_THERMAL_THRESHOLD_C: float = 12.0
EXTREME_COLD_THRESHOLD_C: float = 5.0
SUMMER_THERMAL_THRESHOLD_C: float = 62.0
EXTREME_HEAT_THRESHOLD_C: float = 65.0
WINTER_CORPSE_RUN_SAFE_TEMP_C: float = 25.0
SUMMER_CORPSE_RUN_SAFE_TEMP_C: float = 58.0

CRITICAL_HUNGER_RATIO: float = 0.35
CRITICAL_HEALTH_RATIO: float = 0.45
FALLBACK_CRITICAL_HUNGER_ABS: float = 52.5
FALLBACK_CRITICAL_HEALTH_ABS: float = 67.5

PEER_HEALTHY_HEALTH_RATIO: float = 0.45
PEER_HEALTHY_HUNGER_RATIO: float = 0.35
LIVE_ENEMY_CORPSE_RADIUS: float = 16.0

PORTABLE_LIGHT_PREFABS: frozenset[str] = frozenset(
    {
        "torch",
        "lantern",
        "minerhat",
        "lighter",
        "molehat",
        "pumpkin_lantern",
        "yellowamulet",
        "redlantern",
        "bottlelantern",
    }
)

WARM_GEAR_PREFABS: frozenset[str] = frozenset(
    {
        "heatrock",
        "thermalstone",
        "winterhat",
        "beefalohat",
        "walrushat",
        "earmuffshat",
        "catcoonhat",
        "beargervest",
        "trunkvest_winter",
        "trunkvest_summer",
        "sweatervest",
        "puffyvest",
        "hibearnation_vest",
    }
)

COOL_GEAR_PREFABS: frozenset[str] = frozenset(
    {
        "eyebrellahat",
        "strawhat",
        "umbrella",
        "grass_umbrella",
        "icehat",
        "watermelonhat",
        "hawaiianshirt",
        "reflectivevest",
        "minifan",
        "featherfan",
    }
)

FOOD_PREFABS: frozenset[str] = frozenset(
    {
        "carrot",
        "carrot_cooked",
        "berries",
        "berries_cooked",
        "berries_juicy",
        "berries_juicy_cooked",
        "meatballs",
        "cookedmeat",
        "cookedsmallmeat",
        "meat_dried",
        "smallmeat_dried",
        "jerky",
        "smalljerky",
        "honey",
        "pierogi",
        "baconeggs",
        "dragonpie",
        "trailmix",
        "ratatouille",
        "butterflywings",
        "seeds",
        "seeds_cooked",
        "kabobs",
        "bonestew",
        "fishsticks",
        "frogglebunwich",
        "turkeydinner",
        "taffy",
        "pumpkincookie",
        "waffles",
        "butter",
        "corn",
        "corn_cooked",
        "pumpkin",
        "pumpkin_cooked",
        "eggplant",
        "eggplant_cooked",
        "pomegranate",
        "pomegranate_cooked",
        "dragonfruit",
        "dragonfruit_cooked",
        "watermelon",
        "cactus_meat_cooked",
        "cactus_flower",
        "honeyham",
        "honeynuggets",
        "perogies",
    }
)

HEAL_PREFABS: frozenset[str] = frozenset(
    {
        "healingsalve",
        "bandage",
        "pierogi",
        "fishsticks",
        "trailmix",
        "butterflywings",
        "lifeinjector",
        "tillweedsalve",
    }
)

FUEL_PREFABS: frozenset[str] = frozenset(
    {
        "log",
        "twigs",
        "cutgrass",
        "charcoal",
        "boards",
        "pinecone",
        "nitre",
    }
)

STAGES: tuple[str, ...] = (
    "alive_normal",
    "dead_waiting_revive",
    "post_revive_stabilize",
    "corpse_run_ready",
    "corpse_run_deferred",
    "recovered",
)

_STAGE_LABELS: dict[str, str] = {
    "alive_normal": "正常存活",
    "dead_waiting_revive": "阵亡待复活",
    "post_revive_stabilize": "复活裸装止损",
    "corpse_run_ready": "可安全捡包",
    "corpse_run_deferred": "暂缓捡包",
    "recovered": "恢复完成",
}

_DIRECTION_LABELS: dict[str, str] = {
    "north": "北",
    "south": "南",
    "east": "东",
    "west": "西",
}

_DEFER_REASON_LABELS: dict[str, str] = {
    "hazard_zone": "死亡点仍处于活跃威胁热区",
    "live_enemy_at_corpse": "死亡点附近仍有敌对目标",
    "night_without_light": "夜晚缺少火把/提灯等便携照明",
    "winter_without_warm_gear": "冬季缺少暖石或保暖装备且偏冷",
    "summer_without_cool_gear": "夏季缺少降温装备且偏热",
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


def _pos_to_dict(pos: tuple[float, float] | None) -> dict[str, float] | None:
    if pos is None:
        return None
    return {"x": round(pos[0], 2), "z": round(pos[1], 2)}


def _distance_2d(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def position_to_area(position: Any, area_size: int = AREA) -> tuple[int, int] | None:
    """Convert a world ``(x, z)`` position into a ``buddy_household`` grid cell."""
    xy = _parse_pos(position)
    if xy is None or not _valid_num(area_size) or area_size <= 0:
        return None
    size = float(area_size)
    return (math.floor(xy[0] / size + 0.5), math.floor(xy[1] / size + 0.5))


def compute_direction(
    from_pos: Any,
    to_pos: Any,
) -> tuple[str | None, tuple[float, float] | None, float | None]:
    """Compute cardinal direction, unit vector, and distance toward ``to_pos``.

    Uses standard ``(x, z)`` axes aligned with ``buddy_threat``:
    ``+x = east``, ``-x = west``, ``+z = north``, ``-z = south``.
    """
    src = _parse_pos(from_pos)
    dst = _parse_pos(to_pos)
    if src is None or dst is None:
        return (None, None, None)

    dx = dst[0] - src[0]
    dz = dst[1] - src[1]
    dist = math.hypot(dx, dz)
    if dist <= 1e-6:
        return (None, None, 0.0)

    ux = round(dx / dist, 4)
    uz = round(dz / dist, 4)
    if abs(dx) >= abs(dz):
        cardinal = "east" if dx > 0 else "west"
    else:
        cardinal = "north" if dz > 0 else "south"
    return (cardinal, (ux, uz), round(dist, 2))


def _extract_buddy_dict(obs: dict[str, Any]) -> dict[str, Any]:
    nested = obs.get("buddy")
    if isinstance(nested, dict):
        return nested
    return obs


def _extract_inventory_counts(obs: dict[str, Any]) -> dict[str, int]:
    """Read live inventory and equipped items strictly from *obs* without mutating it."""
    buddy = _extract_buddy_dict(obs)
    counts: dict[str, int] = {}

    def _add_item(prefab: Any, count: Any = 1) -> None:
        key = _clean_prefab(prefab)
        if not key:
            return
        if _valid_num(count):
            qty = int(count)
            if qty <= 0:
                return
        else:
            qty = 1
        counts[key] = counts.get(key, 0) + qty

    raw_inv = buddy.get("inventory")
    if isinstance(raw_inv, dict):
        for k, v in raw_inv.items():
            if _valid_num(v) and float(v) > 0:
                _add_item(k, int(v))
    elif isinstance(raw_inv, list):
        for entry in raw_inv:
            if isinstance(entry, str):
                _add_item(entry, 1)
            elif isinstance(entry, dict):
                _add_item(
                    entry.get("prefab") or entry.get("name") or entry.get("item"),
                    entry.get("count", 1),
                )

    for eq_source in (obs.get("equipment"), buddy.get("equipment"), buddy.get("equipped")):
        if isinstance(eq_source, dict):
            for val in eq_source.values():
                if isinstance(val, str):
                    _add_item(val, 1)
                elif isinstance(val, dict):
                    _add_item(val.get("prefab") or val.get("name"), 1)
        elif isinstance(eq_source, list):
            for entry in eq_source:
                if isinstance(entry, str):
                    _add_item(entry, 1)
                elif isinstance(entry, dict):
                    _add_item(entry.get("prefab") or entry.get("name") or entry.get("item"), 1)

    return counts


def _extract_food_prefabs(obs: dict[str, Any], inv_counts: dict[str, int]) -> list[str]:
    found: set[str] = {k for k in inv_counts if k in FOOD_PREFABS}
    for entry in _as_list(obs.get("foods")):
        if isinstance(entry, dict):
            prefab = _clean_prefab(entry.get("prefab") or entry.get("name"))
            cnt = entry.get("count", 1)
            if prefab and (not _valid_num(cnt) or float(cnt) > 0):
                found.add(prefab)
        elif isinstance(entry, str):
            prefab = _clean_prefab(entry)
            if prefab:
                found.add(prefab)
    return sorted(found)


def _compute_ratio(
    buddy: dict[str, Any],
    key: str,
) -> tuple[float | None, float | None, float | None]:
    val = buddy.get(key)
    max_val = buddy.get(f"{key}_max")
    v_num = float(val) if _valid_num(val) else None
    m_num = float(max_val) if _valid_num(max_val) and float(max_val) > 0 else None
    if v_num is not None and m_num is not None:
        return (v_num / m_num, v_num, m_num)
    return (None, v_num, m_num)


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


def _extract_nearby_enemies(
    obs: dict[str, Any],
    ref_pos: tuple[float, float] | None,
) -> list[dict[str, Any]]:
    enemies: list[dict[str, Any]] = []
    for raw in _as_list(obs.get("enemies")):
        if not isinstance(raw, dict):
            continue
        prefab = _clean_prefab(raw.get("prefab"))
        epos = _parse_pos(raw.get("position"))
        if epos is None:
            epos = _parse_pos({"x": raw.get("x"), "z": raw.get("z")})
        raw_dist = raw.get("distance")
        dist: float | None = None
        if _valid_num(raw_dist) and float(raw_dist) >= 0:
            dist = float(raw_dist)
        elif ref_pos is not None and epos is not None:
            dist = _distance_2d(ref_pos, epos)
        targeting = bool(raw.get("targeting_buddy"))
        hostile = bool(raw.get("hostile"))
        enemies.append(
            {
                "prefab": prefab,
                "position": epos,
                "distance": dist,
                "targeting_buddy": targeting,
                "hostile": hostile,
            }
        )
    return enemies


def _infer_death_reason(
    obs: dict[str, Any],
    buddy: dict[str, Any],
    world: dict[str, Any],
    enemies: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    explicit = (
        _clean_str(buddy.get("death_reason"))
        or _clean_str(buddy.get("cause_of_death"))
        or _clean_str(obs.get("death_reason"))
    )

    enemy_prefabs: list[str] = []
    # Prioritize targeting / hostile / close enemies.
    ranked = sorted(
        enemies,
        key=lambda e: (
            0 if e["targeting_buddy"] else (1 if e["hostile"] else 2),
            e["distance"] if e["distance"] is not None else 9999.0,
        ),
    )
    for e in ranked:
        p = e["prefab"]
        if p and p not in enemy_prefabs:
            if e["targeting_buddy"] or e["hostile"] or (e["distance"] is not None and e["distance"] <= 20.0):
                enemy_prefabs.append(p)
    if not enemy_prefabs:
        for e in ranked:
            if e["prefab"] and e["prefab"] not in enemy_prefabs:
                enemy_prefabs.append(e["prefab"])

    if explicit:
        return (explicit, enemy_prefabs)

    if enemy_prefabs:
        return (f"enemy:{','.join(enemy_prefabs[:2])}", enemy_prefabs)

    temp = buddy.get("temperature")
    if bool(buddy.get("freezing")) or (_valid_num(temp) and float(temp) <= EXTREME_COLD_THRESHOLD_C):
        return ("freezing", enemy_prefabs)
    if bool(buddy.get("overheating")) or (_valid_num(temp) and float(temp) >= EXTREME_HEAT_THRESHOLD_C):
        return ("overheating", enemy_prefabs)

    hunger = buddy.get("hunger")
    if _valid_num(hunger) and float(hunger) <= 0.0:
        return ("starvation", enemy_prefabs)

    phase = _clean_str(world.get("phase")).lower()
    if phase == "night" and buddy.get("in_light") is False:
        return ("darkness", enemy_prefabs)

    return ("unknown", enemy_prefabs)


def _is_position_in_hazard_zones(
    world_id: str,
    position: tuple[float, float],
    hazard_zones: Any,
    *,
    area_size: int = AREA,
    now: float | None = None,
) -> tuple[bool, str | None]:
    """Check whether *position* lies inside any active hazard zone."""
    if hazard_zones is None:
        return (False, None)

    # Support ThreatTracker-like objects directly via duck typing.
    checker = getattr(hazard_zones, "is_position_hazardous", None)
    if callable(checker):
        try:
            res = checker(world_id, {"x": position[0], "z": position[1]}, now=now)
        except TypeError:
            try:
                res = checker(world_id, {"x": position[0], "z": position[1]})
            except Exception:
                res = False
        except Exception:
            res = False

        if isinstance(res, tuple) and len(res) >= 1:
            is_haz = bool(res[0])
            detail = res[1] if len(res) >= 2 else None
            if is_haz:
                if isinstance(detail, dict):
                    prefabs = [p for p in _as_list(detail.get("enemy_prefabs")) if isinstance(p, str)]
                    if prefabs:
                        return (True, "/".join(prefabs[:2]))
                    return (True, _clean_str(detail.get("reason"), default="active_hazard"))
                return (True, "active_hazard")
            return (False, None)
        if bool(res):
            return (True, "active_hazard")
        return (False, None)

    if isinstance(hazard_zones, (str, bytes, dict)):
        zones_iter: list[Any] = [hazard_zones] if isinstance(hazard_zones, dict) else []
    elif isinstance(hazard_zones, (list, tuple, set)):
        zones_iter = list(hazard_zones)
    else:
        return (False, None)

    pos_area = position_to_area(position, area_size)

    for zone in zones_iter:
        if isinstance(zone, dict):
            if zone.get("active") is False:
                continue
            expires_in = zone.get("expires_in_s")
            if _valid_num(expires_in) and float(expires_in) <= 0.0:
                continue

            prefabs = [p for p in _as_list(zone.get("enemy_prefabs")) if isinstance(p, str)]
            tag = "/".join(prefabs[:2]) if prefabs else _clean_str(zone.get("reason"), default="hazard_zone")

            # 1) Grid area match (buddy_threat / buddy_household convention).
            raw_area = zone.get("area")
            area_checked = False
            if (
                isinstance(raw_area, (list, tuple))
                and len(raw_area) == 2
                and _valid_num(raw_area[0])
                and _valid_num(raw_area[1])
            ):
                area_checked = True
                z_area = (int(raw_area[0]), int(raw_area[1]))
                if pos_area is not None and pos_area == z_area:
                    return (True, tag)

            # 2) Explicit center/position + radius match.
            center = (
                _parse_pos(zone.get("position"))
                or _parse_pos(zone.get("pos"))
                or _parse_pos(zone.get("center"))
                or _parse_pos(zone)
            )
            radius = zone.get("radius")
            if center is not None and _valid_num(radius) and float(radius) >= 0:
                if _distance_2d(position, center) <= float(radius):
                    return (True, tag)
            elif center is not None and not area_checked:
                # Fallback when a position/center dict has neither area nor explicit radius.
                c_area = position_to_area(center, area_size)
                if (
                    _distance_2d(position, center) <= float(area_size) * 0.5
                    or (pos_area is not None and c_area is not None and pos_area == c_area)
                ):
                    return (True, tag)

        elif isinstance(zone, (tuple, list)) and len(zone) == 2:
            if _valid_num(zone[0]) and _valid_num(zone[1]):
                if pos_area is not None and pos_area == (int(zone[0]), int(zone[1])):
                    return (True, "hazard_zone")

    return (False, None)


def _evaluate_peer_rescue(
    slot: str,
    buddy_pos: tuple[float, float] | None,
    peer_obs: dict[str, Any] | None,
    *,
    need_light: bool,
    need_thermal: bool,
    thermal_issue: str | None,
    need_food: bool,
    need_heal: bool,
    season: str,
    phase: str,
    is_naked: bool,
    in_danger: bool,
) -> dict[str, Any] | None:
    """Build a peer rescue request if buddy revived naked in winter/night/danger and peer is healthy."""
    if not isinstance(peer_obs, dict) or not peer_obs:
        return None

    # Only request rescue when buddy is genuinely vulnerable (naked/needs help in winter/night/danger).
    vulnerable_context = (
        need_light
        or need_thermal
        or need_food
        or need_heal
        or (is_naked and (season == "winter" or phase in ("dusk", "night") or in_danger))
    )
    if not vulnerable_context:
        return None

    peer_buddy = _extract_buddy_dict(peer_obs)
    if bool(peer_buddy.get("dead")):
        return None
    if bool(peer_obs.get("escape")):
        return None

    # Ensure peer is healthy and not in immediate crisis themselves.
    p_health_ratio, p_health, p_health_max = _compute_ratio(peer_buddy, "health")
    p_hunger_ratio, p_hunger, p_hunger_max = _compute_ratio(peer_buddy, "hunger")
    if p_health_ratio is not None and p_health_ratio <= PEER_HEALTHY_HEALTH_RATIO:
        return None
    if p_health_ratio is None and p_health is not None and p_health_max is None and p_health <= FALLBACK_CRITICAL_HEALTH_ABS:
        return None
    if p_hunger_ratio is not None and p_hunger_ratio <= PEER_HEALTHY_HUNGER_RATIO:
        return None
    if p_hunger_ratio is None and p_hunger is not None and p_hunger_max is None and p_hunger <= FALLBACK_CRITICAL_HUNGER_ABS:
        return None
    if bool(peer_buddy.get("freezing")) or bool(peer_buddy.get("overheating")):
        return None

    peer_pos = _parse_pos(peer_buddy.get("position"))
    peer_enemies = _extract_nearby_enemies(peer_obs, peer_pos)
    if any(
        e["targeting_buddy"] or (e["hostile"] and e["distance"] is not None and e["distance"] < 10.0)
        for e in peer_enemies
    ):
        return None

    peer_inv = _extract_inventory_counts(peer_obs)
    peer_foods = _extract_food_prefabs(peer_obs, peer_inv)

    requested_categories: list[str] = []
    available_items: list[str] = []

    def _collect_available(candidates: frozenset[str] | list[str]) -> None:
        for item in sorted(candidates):
            if item in peer_inv and item not in available_items:
                available_items.append(item)

    if need_light or phase in ("dusk", "night"):
        requested_categories.append("light")
        _collect_available(PORTABLE_LIGHT_PREFABS)
    if need_thermal or (is_naked and season == "winter"):
        if thermal_issue == "overheating":
            requested_categories.append("cooling")
            _collect_available(COOL_GEAR_PREFABS)
        else:
            requested_categories.append("warmth")
            _collect_available(WARM_GEAR_PREFABS)
            _collect_available(FUEL_PREFABS)
    if need_food or is_naked:
        requested_categories.append("food")
        for f in peer_foods:
            if f not in available_items:
                available_items.append(f)
    if need_heal:
        requested_categories.append("heal")
        _collect_available(HEAL_PREFABS)

    if not requested_categories:
        requested_categories.append("escort")

    reason_parts: list[str] = []
    if season == "winter" and (need_thermal or is_naked):
        reason_parts.append("winter")
    if phase in ("dusk", "night") and (need_light or is_naked):
        reason_parts.append(phase)
    if is_naked:
        reason_parts.append("naked_revive")
    if in_danger:
        reason_parts.append("danger")
    if need_food or need_heal:
        reason_parts.append("low_vitals")
    reason = "_".join(reason_parts) if reason_parts else "post_revive_support"

    peer_slot = _infer_peer_slot(slot, peer_obs)
    dist_to_peer: float | None = None
    if buddy_pos is not None and peer_pos is not None:
        dist_to_peer = round(_distance_2d(buddy_pos, peer_pos), 2)

    cat_cn = {
        "light": "照明",
        "warmth": "保暖/燃料",
        "cooling": "降温物",
        "food": "口粮",
        "heal": "回血物",
        "escort": "护航",
    }
    need_text = "、".join(cat_cn.get(c, c) for c in requested_categories)
    avail_text = f"（队友可带：{', '.join(available_items[:4])}）" if available_items else ""
    pos_text = f"位置({buddy_pos[0]:.0f},{buddy_pos[1]:.0f})" if buddy_pos is not None else "复活点"

    return {
        "needed": True,
        "requester_slot": slot,
        "target_slot": peer_slot,
        "reason": reason,
        "requested_needs": requested_categories,
        "peer_available_items": available_items,
        "buddy_position": _pos_to_dict(buddy_pos),
        "distance_to_peer": dist_to_peer,
        "message": f"请求{peer_slot}驰援{slot}({pos_text})：急需{need_text}{avail_text}",
    }


class RespawnRecoveryTracker:
    """Thread-safe, world-isolated post-death / post-revive recovery state machine."""

    def __init__(
        self,
        *,
        area_size: int = AREA,
        retrieval_radius: float = DEFAULT_RETRIEVAL_RADIUS,
    ) -> None:
        self.area_size = int(area_size) if _valid_num(area_size) and area_size > 0 else AREA
        self.retrieval_radius = (
            float(retrieval_radius)
            if _valid_num(retrieval_radius) and retrieval_radius > 0
            else DEFAULT_RETRIEVAL_RADIUS
        )
        self._lock = threading.Lock()
        self._world_id: str | None = None
        self._slots: dict[str, dict[str, Any]] = {}

    @property
    def current_world_id(self) -> str | None:
        with self._lock:
            return self._world_id

    def reset(self, world_id: str | None = None) -> None:
        """Explicitly clear all tracked slot records and counters."""
        with self._lock:
            self._slots.clear()
            self._world_id = _clean_world_id(world_id) if world_id is not None else None

    def _ensure_world_locked(self, world_id: Any) -> str:
        norm = _clean_world_id(world_id)
        if self._world_id is not None and norm != self._world_id:
            self._slots.clear()
        self._world_id = norm
        return norm

    def _slot_record_locked(self, slot: str) -> dict[str, Any]:
        rec = self._slots.get(slot)
        if rec is None:
            rec = {
                "was_dead": False,
                "death_count": 0,
                "revive_count": 0,
                "last_death_pos": None,
                "last_death_reason": None,
                "last_death_enemies": [],
                "last_death_ts": None,
                "revived_ts": None,
                "corpse_retrieved": False,
                "stage": "alive_normal",
                "last_known_pos": None,
                "baseline_health_max": None,
            }
            self._slots[slot] = rec
        return rec

    def mark_corpse_retrieved(self, world_id: str, slot: str) -> None:
        """Explicitly mark the corpse/pack as retrieved for *slot* in *world_id*."""
        slot_str = _clean_slot(slot)
        with self._lock:
            self._ensure_world_locked(world_id)
            rec = self._slot_record_locked(slot_str)
            rec["corpse_retrieved"] = True
            if rec["stage"] in ("corpse_run_ready", "corpse_run_deferred") and not rec["was_dead"]:
                rec["stage"] = "recovered"

    def world_summary(self, world_id: str) -> dict[str, Any]:
        """Return world-level recovery totals and per-slot stage breakdown."""
        norm = _clean_world_id(world_id)
        with self._lock:
            if self._world_id is not None and norm != self._world_id:
                return {
                    "world_id": norm,
                    "deaths": 0,
                    "revives": 0,
                    "is_recovery_run": False,
                    "stages": {},
                    "slots": {},
                }

            total_deaths = 0
            total_revives = 0
            stages: dict[str, str] = {}
            slots_out: dict[str, dict[str, Any]] = {}

            for slot_name in sorted(self._slots.keys()):
                rec = self._slots[slot_name]
                d_cnt = int(rec["death_count"])
                r_cnt = int(rec["revive_count"])
                total_deaths += d_cnt
                total_revives += r_cnt
                stages[slot_name] = rec["stage"]
                slots_out[slot_name] = {
                    "stage": rec["stage"],
                    "was_dead": bool(rec["was_dead"]),
                    "death_count": d_cnt,
                    "revive_count": r_cnt,
                    "is_recovery_run": d_cnt > 0 or r_cnt > 0,
                    "corpse_retrieved": bool(rec["corpse_retrieved"]),
                    "last_death_pos": _pos_to_dict(rec["last_death_pos"]),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                }

            return {
                "world_id": norm,
                "deaths": total_deaths,
                "revives": total_revives,
                "is_recovery_run": total_deaths > 0 or total_revives > 0,
                "stages": stages,
                "slots": slots_out,
            }

    def update(
        self,
        world_id: str,
        slot: str,
        obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        *,
        camp_anchor: Any = None,
        hazard_zones: Any = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Advance recovery state machine for *slot* and return structured guidance."""
        ts = _resolve_now(now)
        slot_str = _clean_slot(slot)
        obs_map = _as_dict(obs)
        buddy = _extract_buddy_dict(obs_map)
        world = _as_dict(obs_map.get("world"))
        places = _as_dict(obs_map.get("places"))

        is_dead = bool(buddy.get("dead"))
        buddy_pos = _parse_pos(buddy.get("position"))
        resolved_camp = _parse_pos(camp_anchor)
        if resolved_camp is None:
            resolved_camp = _parse_pos(places.get("home"))

        phase = _clean_str(world.get("phase")).lower()
        season = _clean_str(world.get("season")).lower()

        live_inv = _extract_inventory_counts(obs_map)
        live_foods = _extract_food_prefabs(obs_map, live_inv)
        has_light_item = any(k in PORTABLE_LIGHT_PREFABS for k in live_inv)
        has_warm_gear = any(k in WARM_GEAR_PREFABS for k in live_inv)
        has_cool_gear = any(k in COOL_GEAR_PREFABS for k in live_inv)
        is_naked = len(live_inv) == 0 or (not has_light_item and not has_warm_gear and not live_foods)

        in_light = bool(buddy.get("in_light"))
        temp_raw = buddy.get("temperature")
        temp = float(temp_raw) if _valid_num(temp_raw) else None
        is_freezing = bool(buddy.get("freezing"))
        is_overheating = bool(buddy.get("overheating"))

        health_ratio, health_val, health_max = _compute_ratio(buddy, "health")
        hunger_ratio, hunger_val, hunger_max = _compute_ratio(buddy, "hunger")

        enemies = _extract_nearby_enemies(obs_map, buddy_pos)

        with self._lock:
            norm_world = self._ensure_world_locked(world_id)
            rec = self._slot_record_locked(slot_str)

            if buddy_pos is not None:
                rec["last_known_pos"] = buddy_pos

            # Track healthy baseline health_max before penalty drops occur.
            raw_penalty = buddy.get("health_penalty")
            raw_max_penalty = buddy.get("max_health_penalty")
            explicit_penalty = (
                (isinstance(raw_penalty, bool) and raw_penalty)
                or (_valid_num(raw_penalty) and float(raw_penalty) > 0.0)
                or (isinstance(raw_max_penalty, bool) and raw_max_penalty)
                or (_valid_num(raw_max_penalty) and float(raw_max_penalty) > 0.0)
            )
            if (
                not is_dead
                and health_max is not None
                and not explicit_penalty
                and (rec["baseline_health_max"] is None or health_max > rec["baseline_health_max"])
            ):
                rec["baseline_health_max"] = health_max

            dropped_health_max = (
                rec["baseline_health_max"] is not None
                and health_max is not None
                and health_max < rec["baseline_health_max"] - 1e-6
            )
            has_health_penalty = bool(explicit_penalty or dropped_health_max)
            health_penalty_hint = (
                "生命上限受损，稳定后可使用强心针(lifeinjector)恢复上限，不阻塞当前止损"
                if has_health_penalty
                else None
            )

            # ------------------------------------------------------------------
            # 1) Dead state handling (False -> True transition & repeated ticks)
            # ------------------------------------------------------------------
            if is_dead:
                if not rec["was_dead"]:
                    rec["was_dead"] = True
                    rec["death_count"] += 1
                    rec["corpse_retrieved"] = False
                    rec["last_death_ts"] = ts
                    death_pos = buddy_pos if buddy_pos is not None else rec["last_known_pos"]
                    rec["last_death_pos"] = death_pos
                    reason, enemy_prefabs = _infer_death_reason(obs_map, buddy, world, enemies)
                    rec["last_death_reason"] = reason
                    rec["last_death_enemies"] = enemy_prefabs
                elif rec["last_death_pos"] is None and buddy_pos is not None:
                    rec["last_death_pos"] = buddy_pos

                rec["stage"] = "dead_waiting_revive"
                is_recovery_run = rec["death_count"] > 0 or rec["revive_count"] > 0

                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "dead_waiting_revive",
                    "was_dead": True,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": is_recovery_run,
                    "last_death_pos": _pos_to_dict(rec["last_death_pos"]),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": False,
                    "inventory_rechecked": False,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": {
                        "need_immediate_light": False,
                        "need_immediate_thermal": False,
                        "thermal_issue": None,
                        "need_immediate_food_or_heal": False,
                        "need_immediate_hunger": False,
                        "need_immediate_heal": False,
                        "has_health_penalty": has_health_penalty,
                        "health_penalty_hint": health_penalty_hint,
                        "has_light_item": has_light_item,
                        "has_warm_gear": has_warm_gear,
                        "has_cool_gear": has_cool_gear,
                    },
                    "can_move": False,
                    "can_resume_production": False,
                    "allow_corpse_run": False,
                    "recommended_action": "wait_revive",
                    "target_position": None,
                    "distance": None,
                    "direction": None,
                    "direction_vector": None,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": None,
                }

            # ------------------------------------------------------------------
            # 2) Revive transition (True -> False)
            # ------------------------------------------------------------------
            if rec["was_dead"]:
                rec["was_dead"] = False
                rec["revive_count"] += 1
                rec["revived_ts"] = ts
                rec["corpse_retrieved"] = False
                rec["stage"] = "post_revive_stabilize"

            is_recovery_run = rec["death_count"] > 0 or rec["revive_count"] > 0

            # ------------------------------------------------------------------
            # 3) Never died in this world -> alive_normal
            # ------------------------------------------------------------------
            if not is_recovery_run:
                rec["stage"] = "alive_normal"
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "alive_normal",
                    "was_dead": False,
                    "death_count": 0,
                    "revive_count": 0,
                    "is_recovery_run": False,
                    "last_death_pos": None,
                    "last_death_reason": None,
                    "last_death_enemies": [],
                    "last_death_ts": None,
                    "revived_ts": None,
                    "corpse_retrieved": False,
                    "inventory_rechecked": False,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": {
                        "need_immediate_light": False,
                        "need_immediate_thermal": False,
                        "thermal_issue": None,
                        "need_immediate_food_or_heal": False,
                        "need_immediate_hunger": False,
                        "need_immediate_heal": False,
                        "has_health_penalty": has_health_penalty,
                        "health_penalty_hint": health_penalty_hint,
                        "has_light_item": has_light_item,
                        "has_warm_gear": has_warm_gear,
                        "has_cool_gear": has_cool_gear,
                    },
                    "can_move": True,
                    "can_resume_production": True,
                    "allow_corpse_run": False,
                    "recommended_action": "continue_normal",
                    "target_position": None,
                    "distance": None,
                    "direction": None,
                    "direction_vector": None,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": None,
                }

            # ------------------------------------------------------------------
            # 4) Already recovered in this world -> stay recovered
            # ------------------------------------------------------------------
            if rec["stage"] == "recovered":
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "recovered",
                    "was_dead": False,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": True,
                    "last_death_pos": _pos_to_dict(rec["last_death_pos"]),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": bool(rec["corpse_retrieved"]),
                    "inventory_rechecked": True,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": {
                        "need_immediate_light": False,
                        "need_immediate_thermal": False,
                        "thermal_issue": None,
                        "need_immediate_food_or_heal": False,
                        "need_immediate_hunger": False,
                        "need_immediate_heal": False,
                        "has_health_penalty": has_health_penalty,
                        "health_penalty_hint": health_penalty_hint,
                        "has_light_item": has_light_item,
                        "has_warm_gear": has_warm_gear,
                        "has_cool_gear": has_cool_gear,
                    },
                    "can_move": True,
                    "can_resume_production": True,
                    "allow_corpse_run": False,
                    "recommended_action": "resume_normal_production",
                    "target_position": None,
                    "distance": None,
                    "direction": None,
                    "direction_vector": None,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": None,
                }

            # ------------------------------------------------------------------
            # 5) Active post-revive recovery: recheck live inventory & traps
            # ------------------------------------------------------------------
            need_immediate_light = (
                phase in ("dusk", "night") and (not has_light_item) and (not in_light)
            )

            need_cold = is_freezing or (
                temp is not None
                and (
                    (season == "winter" and temp <= WINTER_THERMAL_THRESHOLD_C)
                    or temp <= EXTREME_COLD_THRESHOLD_C
                )
            )
            need_heat = is_overheating or (
                temp is not None
                and (
                    (season == "summer" and temp >= SUMMER_THERMAL_THRESHOLD_C)
                    or temp >= EXTREME_HEAT_THRESHOLD_C
                )
            )
            need_immediate_thermal = bool(need_cold or need_heat)
            thermal_issue = "freezing" if need_cold else ("overheating" if need_heat else None)

            need_immediate_hunger = (
                (hunger_ratio is not None and hunger_ratio <= CRITICAL_HUNGER_RATIO)
                or (
                    hunger_ratio is None
                    and hunger_val is not None
                    and hunger_max is None
                    and hunger_val <= FALLBACK_CRITICAL_HUNGER_ABS
                )
            )
            need_immediate_heal = (
                (health_ratio is not None and health_ratio <= CRITICAL_HEALTH_RATIO)
                or (
                    health_ratio is None
                    and health_val is not None
                    and health_max is None
                    and health_val <= FALLBACK_CRITICAL_HEALTH_ABS
                )
            )
            need_immediate_food_or_heal = bool(need_immediate_hunger or need_immediate_heal)

            local_danger = bool(obs_map.get("escape")) or any(
                e["targeting_buddy"]
                or (e["hostile"] and e["distance"] is not None and e["distance"] <= 12.0)
                for e in enemies
            )

            checks = {
                "need_immediate_light": need_immediate_light,
                "need_immediate_thermal": need_immediate_thermal,
                "thermal_issue": thermal_issue,
                "need_immediate_food_or_heal": need_immediate_food_or_heal,
                "need_immediate_hunger": need_immediate_hunger,
                "need_immediate_heal": need_immediate_heal,
                "has_health_penalty": has_health_penalty,
                "health_penalty_hint": health_penalty_hint,
                "has_light_item": has_light_item,
                "has_warm_gear": has_warm_gear,
                "has_cool_gear": has_cool_gear,
            }

            # If any immediate death trap exists, stay in post_revive_stabilize.
            if need_immediate_light or need_immediate_thermal or need_immediate_food_or_heal:
                rec["stage"] = "post_revive_stabilize"
                if need_immediate_light:
                    recommended_action = "secure_immediate_light"
                elif need_immediate_thermal:
                    recommended_action = (
                        "restore_warmth_first" if thermal_issue == "freezing" else "cool_down_first"
                    )
                elif need_immediate_heal:
                    recommended_action = "heal_first"
                else:
                    recommended_action = "eat_safe_food_first"

                peer_rescue = _evaluate_peer_rescue(
                    slot_str,
                    buddy_pos,
                    peer_obs,
                    need_light=need_immediate_light,
                    need_thermal=need_immediate_thermal,
                    thermal_issue=thermal_issue,
                    need_food=need_immediate_hunger,
                    need_heal=need_immediate_heal,
                    season=season,
                    phase=phase,
                    is_naked=is_naked,
                    in_danger=local_danger,
                )

                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "post_revive_stabilize",
                    "was_dead": False,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": True,
                    "last_death_pos": _pos_to_dict(rec["last_death_pos"]),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": bool(rec["corpse_retrieved"]),
                    "inventory_rechecked": True,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": need_immediate_light,
                    "need_immediate_thermal": need_immediate_thermal,
                    "need_immediate_food_or_heal": need_immediate_food_or_heal,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": checks,
                    "can_move": True,
                    "can_resume_production": False,
                    "allow_corpse_run": False,
                    "recommended_action": recommended_action,
                    "target_position": _pos_to_dict(rec["last_death_pos"]),
                    "distance": None,
                    "direction": None,
                    "direction_vector": None,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": peer_rescue,
                }

            # ------------------------------------------------------------------
            # 6) Stabilized: evaluate corpse run vs recovered
            # ------------------------------------------------------------------
            death_pos: tuple[float, float] | None = rec["last_death_pos"]
            if death_pos is None or rec["corpse_retrieved"]:
                rec["stage"] = "recovered"
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "recovered",
                    "was_dead": False,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": True,
                    "last_death_pos": _pos_to_dict(death_pos),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": bool(rec["corpse_retrieved"]),
                    "inventory_rechecked": True,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": checks,
                    "can_move": True,
                    "can_resume_production": True,
                    "allow_corpse_run": False,
                    "recommended_action": "resume_normal_production",
                    "target_position": None,
                    "distance": None,
                    "direction": None,
                    "direction_vector": None,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": None,
                }

            direction, dir_vec, dist = compute_direction(buddy_pos, death_pos)

            # Auto-mark corpse retrieved once buddy reaches within <= 8.0 units.
            if dist is not None and dist <= self.retrieval_radius + 1e-9:
                rec["corpse_retrieved"] = True
                rec["stage"] = "recovered"
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "recovered",
                    "was_dead": False,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": True,
                    "last_death_pos": _pos_to_dict(death_pos),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": True,
                    "inventory_rechecked": True,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": checks,
                    "can_move": True,
                    "can_resume_production": True,
                    "allow_corpse_run": False,
                    "recommended_action": "resume_normal_production",
                    "target_position": _pos_to_dict(death_pos),
                    "distance": dist,
                    "direction": direction,
                    "direction_vector": dir_vec,
                    "defer_reason": None,
                    "defer_reasons": [],
                    "recovery_condition": None,
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": None,
                }

            # Evaluate corpse-run deferral guards.
            defer_reasons: list[str] = []
            recovery_conditions: list[str] = []

            in_hazard, hazard_tag = _is_position_in_hazard_zones(
                norm_world,
                death_pos,
                hazard_zones,
                area_size=self.area_size,
                now=ts,
            )
            if in_hazard:
                defer_reasons.append("hazard_zone")
                tag_text = f"({hazard_tag})" if hazard_tag and hazard_tag != "hazard_zone" else ""
                recovery_conditions.append(f"等待死亡点热区{tag_text}冷却或威胁清除后再捡包")

            live_enemy_at_corpse = any(
                (e["hostile"] or e["targeting_buddy"])
                and e["position"] is not None
                and _distance_2d(e["position"], death_pos) <= LIVE_ENEMY_CORPSE_RADIUS
                for e in enemies
            )
            if live_enemy_at_corpse and not in_hazard:
                defer_reasons.append("live_enemy_at_corpse")
                recovery_conditions.append("等待死亡点附近敌对目标离开或清理后再捡包")

            if phase == "night" and not has_light_item:
                defer_reasons.append("night_without_light")
                recovery_conditions.append("等待天亮(day)或备妥火把/提灯等便携照明后再捡包")

            if season == "winter" and not has_warm_gear and (
                is_freezing or temp is None or temp <= WINTER_CORPSE_RUN_SAFE_TEMP_C
            ):
                defer_reasons.append("winter_without_warm_gear")
                recovery_conditions.append("准备暖石或保暖装备并充分回温后再出发捡包")

            if season == "summer" and not has_cool_gear and (
                is_overheating or (temp is not None and temp >= SUMMER_CORPSE_RUN_SAFE_TEMP_C)
            ):
                defer_reasons.append("summer_without_cool_gear")
                recovery_conditions.append("准备降温装备并降温后再出发捡包")

            if defer_reasons:
                rec["stage"] = "corpse_run_deferred"
                peer_rescue = _evaluate_peer_rescue(
                    slot_str,
                    buddy_pos,
                    peer_obs,
                    need_light=(phase == "night" and not has_light_item),
                    need_thermal=("winter_without_warm_gear" in defer_reasons or "summer_without_cool_gear" in defer_reasons),
                    thermal_issue=(
                        "overheating"
                        if "summer_without_cool_gear" in defer_reasons
                        else ("freezing" if "winter_without_warm_gear" in defer_reasons else None)
                    ),
                    need_food=False,
                    need_heal=False,
                    season=season,
                    phase=phase,
                    is_naked=is_naked,
                    in_danger=(in_hazard or live_enemy_at_corpse or local_danger),
                )
                return {
                    "world_id": norm_world,
                    "slot": slot_str,
                    "stage": "corpse_run_deferred",
                    "was_dead": False,
                    "death_count": rec["death_count"],
                    "revive_count": rec["revive_count"],
                    "is_recovery_run": True,
                    "last_death_pos": _pos_to_dict(death_pos),
                    "last_death_reason": rec["last_death_reason"],
                    "last_death_enemies": list(rec["last_death_enemies"]),
                    "last_death_ts": rec["last_death_ts"],
                    "revived_ts": rec["revived_ts"],
                    "corpse_retrieved": False,
                    "inventory_rechecked": True,
                    "live_inventory_items": sorted(live_inv.keys()),
                    "need_immediate_light": False,
                    "need_immediate_thermal": False,
                    "need_immediate_food_or_heal": False,
                    "has_health_penalty": has_health_penalty,
                    "health_penalty_hint": health_penalty_hint,
                    "checks": checks,
                    "can_move": True,
                    "can_resume_production": False,
                    "allow_corpse_run": False,
                    "recommended_action": "defer_corpse_run_stay_safe",
                    "target_position": _pos_to_dict(death_pos),
                    "distance": dist,
                    "direction": direction,
                    "direction_vector": dir_vec,
                    "defer_reason": defer_reasons[0],
                    "defer_reasons": defer_reasons,
                    "recovery_condition": "；".join(recovery_conditions),
                    "camp_anchor": _pos_to_dict(resolved_camp),
                    "peer_rescue": peer_rescue,
                }

            # Safe to perform corpse run!
            rec["stage"] = "corpse_run_ready"
            return {
                "world_id": norm_world,
                "slot": slot_str,
                "stage": "corpse_run_ready",
                "was_dead": False,
                "death_count": rec["death_count"],
                "revive_count": rec["revive_count"],
                "is_recovery_run": True,
                "last_death_pos": _pos_to_dict(death_pos),
                "last_death_reason": rec["last_death_reason"],
                "last_death_enemies": list(rec["last_death_enemies"]),
                "last_death_ts": rec["last_death_ts"],
                "revived_ts": rec["revived_ts"],
                "corpse_retrieved": False,
                "inventory_rechecked": True,
                "live_inventory_items": sorted(live_inv.keys()),
                "need_immediate_light": False,
                "need_immediate_thermal": False,
                "need_immediate_food_or_heal": False,
                "has_health_penalty": has_health_penalty,
                "health_penalty_hint": health_penalty_hint,
                "checks": checks,
                "can_move": True,
                "can_resume_production": False,
                "allow_corpse_run": True,
                "recommended_action": "retrieve_corpse_pack",
                "target_position": _pos_to_dict(death_pos),
                "distance": dist,
                "direction": direction,
                "direction_vector": dir_vec,
                "defer_reason": None,
                "defer_reasons": [],
                "recovery_condition": None,
                "camp_anchor": _pos_to_dict(resolved_camp),
                "peer_rescue": None,
            }


def format_recovery_brief(result: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese recovery summary safe for prompt injection."""
    if not isinstance(result, dict) or not result:
        return "【复活恢复】状态未知，请先复查存活、照明、体温与真实背包。"

    stage = _clean_str(result.get("stage"), default="alive_normal")
    stage_cn = _STAGE_LABELS.get(stage, stage)
    deaths = int(result["death_count"]) if _valid_num(result.get("death_count")) else 0
    revives = int(result["revive_count"]) if _valid_num(result.get("revive_count")) else 0
    recovery_tag = f"（恢复验证：阵亡{deaths}/复活{revives}）" if result.get("is_recovery_run") else ""

    lines: list[str] = []

    if stage == "alive_normal":
        lines.append(f"【复活恢复·{stage_cn}】未触发阵亡复活，可按常规流程作业。")
    elif stage == "dead_waiting_revive":
        reason = _clean_str(result.get("last_death_reason"), default="未知原因")
        dpos = _as_dict(result.get("last_death_pos"))
        pos_txt = (
            f"，阵亡点({dpos['x']},{dpos['z']})"
            if _valid_num(dpos.get("x")) and _valid_num(dpos.get("z"))
            else ""
        )
        lines.append(
            f"【复活恢复·{stage_cn}】{recovery_tag}禁止移动与生产，等待自动复活（死因：{reason}{pos_txt}）。"
        )
    elif stage == "post_revive_stabilize":
        needs: list[str] = []
        if result.get("need_immediate_light"):
            needs.append("立即补照明")
        if result.get("need_immediate_thermal"):
            checks = _as_dict(result.get("checks"))
            needs.append("立即降温" if checks.get("thermal_issue") == "overheating" else "立即回温")
        if result.get("need_immediate_food_or_heal"):
            needs.append("立即补血/进食")
        needs_txt = "、".join(needs) if needs else "核查真实背包与三值"
        lines.append(
            f"【复活恢复·{stage_cn}】{recovery_tag}裸装止损优先：{needs_txt}，暂不捡包与生产。"
        )
    elif stage == "corpse_run_ready":
        tpos = _as_dict(result.get("target_position"))
        pos_txt = (
            f"({tpos['x']},{tpos['z']})"
            if _valid_num(tpos.get("x")) and _valid_num(tpos.get("z"))
            else "未知坐标"
        )
        dist = result.get("distance")
        dist_txt = f"约{float(dist):.1f}米" if _valid_num(dist) else "距离未知"
        direction = result.get("direction")
        dir_cn = _DIRECTION_LABELS.get(direction) if isinstance(direction, str) else None
        dir_txt = f"向{dir_cn}" if dir_cn else "前往"
        lines.append(
            f"【复活恢复·{stage_cn}】{recovery_tag}三值与照明安全，{dir_txt}死亡点{pos_txt}捡包（{dist_txt}）。"
        )
    elif stage == "corpse_run_deferred":
        reason_key = _clean_str(result.get("defer_reason"))
        reason_cn = _DEFER_REASON_LABELS.get(reason_key, reason_key or "条件不安全")
        cond = _clean_str(result.get("recovery_condition"), default="待危险解除且装备齐备后再前往")
        lines.append(f"【复活恢复·{stage_cn}】{recovery_tag}原因：{reason_cn}，严禁盲目冲回死亡点。")
        lines.append(f"放行条件：{cond}")
    elif stage == "recovered":
        pack_txt = "已取回背包" if result.get("corpse_retrieved") else "已确认可恢复常规生存"
        lines.append(
            f"【复活恢复·{stage_cn}】{recovery_tag}{pack_txt}，恢复常规生产（保留恢复验证标记）。"
        )
    else:
        lines.append(f"【复活恢复·{stage_cn}】{recovery_tag}请按实时三值与背包安全执行。")

    if result.get("has_health_penalty") and len(lines) < 3:
        lines.append("上限提示：生命上限受损，稳定后可用强心针(lifeinjector)恢复，不阻塞当前止损。")

    peer_rescue = result.get("peer_rescue")
    if isinstance(peer_rescue, dict) and len(lines) < 3:
        msg = _clean_str(peer_rescue.get("message"))
        if msg:
            lines.append(f"队友驰援：{msg}")

    return "\n".join(lines[:3])


__all__ = [
    "AREA",
    "COOL_GEAR_PREFABS",
    "CRITICAL_HEALTH_RATIO",
    "CRITICAL_HUNGER_RATIO",
    "DEFAULT_RETRIEVAL_RADIUS",
    "FOOD_PREFABS",
    "FUEL_PREFABS",
    "HEAL_PREFABS",
    "PORTABLE_LIGHT_PREFABS",
    "RespawnRecoveryTracker",
    "STAGES",
    "SUMMER_THERMAL_THRESHOLD_C",
    "WARM_GEAR_PREFABS",
    "WINTER_THERMAL_THRESHOLD_C",
    "compute_direction",
    "format_recovery_brief",
    "position_to_area",
]
