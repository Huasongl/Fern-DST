"""Pure dusk return-to-camp countdown, light budget, and Charlie darkness guard for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation survival helper:
- Computes exact remaining portable light seconds from carried/equipped ``torch``,
  ``lantern``, and ``minerhat`` (using conservative 0.5 estimate when durability is
  unknown so remaining light is never overestimated) plus craftable ``torch``
  reserves from carried ``cutgrass`` and ``twigs``.
- Enforces surface full-moon exemption (``moon_phase == "full"`` or days
  11/31/51/71 when ``moon_phase`` is absent) while strictly disabling full-moon
  exemption inside caves (``is_cave=True``).
- Evaluates dusk return-to-camp deadlines against verified ``firepit`` /
  ``camp_anchor`` distance and walk speed (``BUDDY_WALK_SPEED = 6.0`` u/s).
- Raises ``charlie_imminent=True`` critical guards in unlit night or cave
  darkness with prioritized actions: equip carried light -> craft torch ->
  request peer light/materials or sprint to firepit.
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Light Duration & Movement Constants
# ---------------------------------------------------------------------------

TORCH_FULL_SECONDS: float = 75.0
LANTERN_FULL_SECONDS: float = 468.0
MINERHAT_FULL_SECONDS: float = 468.0
BUDDY_WALK_SPEED: float = 6.0  # units/sec
SAFE_PORTABLE_LIGHT_SECONDS: float = 90.0  # enough to survive a full night segment
TORCH_RECIPE: dict[str, int] = {"cutgrass": 2, "twigs": 2}

LIGHT_DURATIONS: dict[str, float] = {
    "torch": TORCH_FULL_SECONDS,
    "lantern": LANTERN_FULL_SECONDS,
    "minerhat": MINERHAT_FULL_SECONDS,
}
CAVE_GRADE_LIGHTS: frozenset[str] = frozenset({"lantern", "minerhat"})
EXTRA_ACTIVE_LIGHTS: frozenset[str] = frozenset({"lighter", "molehat"})
LIGHT_FUEL_PREFABS: tuple[str, ...] = ("lightbulb", "slurtleslime", "fireflies")

UNKNOWN_DURABILITY_ESTIMATE: float = 0.5
FULL_MOON_DAYS: tuple[int, ...] = (11, 31, 51, 71)
DUSK_FAR_FIREPIT_DISTANCE: float = 15.0
RETURN_SAFETY_BUFFER_SECONDS: float = 15.0
FIREPIT_LIGHT_RADIUS: float = 6.0
LOW_ACTIVE_LIGHT_SECONDS: float = 20.0
CAVE_MIN_LIGHTBULB_RESERVE: int = 2

_VALID_PHASES: frozenset[str] = frozenset({"day", "dusk", "night"})
_FIRE_FIXTURE_PREFABS: frozenset[str] = frozenset({"firepit", "campfire", "coldfirepit", "coldfire"})
_INVALID_FIXTURE_STATUSES: frozenset[str] = frozenset({"destroyed", "missing", "unverified", "removed"})

_RISK_LABELS_ZH: dict[str, str] = {
    "safe": "安全",
    "caution": "警戒",
    "urgent": "紧急",
    "critical": "危急",
}

_PHASE_LABELS_ZH: dict[str, str] = {
    "day": "白天",
    "dusk": "黄昏",
    "night": "夜晚",
    "unknown": "未知时段",
}

_ACTION_LABELS_ZH: dict[str, str] = {
    "none": "无需额外照明操作",
    "equip_light_now": "立即装备随身照明",
    "craft_torch_now": "立即制作并装备火把",
    "request_peer_light_or_run_to_firepit": "立即向队友求援照明或冲回石火坑",
    "return_to_firepit_now": "立即返回石火坑",
    "return_to_firepit_before_night": "入夜前返回石火坑",
    "craft_torch_before_night": "入夜前先制作火把备用",
    "craft_backup_torch": "制作备用火把防断光",
    "stay_in_light": "留在火坑光源内等待天亮",
    "stay_near_firepit": "保持在石火坑附近活动",
    "stay_near_firepit_and_gather_torch_mats": "留在石火坑附近并补充草/树枝",
    "gather_torch_materials": "白天补充草与树枝以备火把",
    "gather_torch_materials_now": "尽快收集草与树枝制作火把",
    "maintain_light": "保持当前照明并关注耐久",
    "maintain_cave_light_and_lightbulbs": "洞穴需备提灯/矿工帽及荧光果储备",
    "gather_lightbulb_or_return_to_surface": "洞穴照明续航不足，速采荧光果或返回地表",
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


def _clean_prefab(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned:
            return cleaned
    return None


def _normalize_ratio(raw: Any) -> float | None:
    """Normalize a durability/fuel reading into 0.0..1.0 (accepting 0..1 or 0..100)."""
    if not _valid_num(raw):
        return None
    val = float(raw)
    if val <= 0.0:
        return 0.0
    if val <= 1.0:
        return val
    if val <= 100.0:
        return val / 100.0
    return 1.0


def _extract_light_durability(entry: dict[str, Any]) -> tuple[float | None, bool]:
    """Extract normalized durability ratio (0..1 or None) and usable flag."""
    usable = False if entry.get("usable") is False else True
    if entry.get("lit") is False and entry.get("equipped") is True:
        # An explicitly unlit equipped lantern/minerhat cannot emit light until turned on/refueled.
        pass

    dur: float | None = None
    for key in ("durability", "fuel_percent", "percent", "durability_percent", "condition", "finiteuses"):
        if key in entry:
            parsed = _normalize_ratio(entry.get(key))
            if parsed is not None:
                dur = parsed
                break

    if dur is None and "uses" in entry and _valid_num(entry.get("uses")):
        uses = float(entry["uses"])
        max_uses = entry.get("max_uses")
        if _valid_num(max_uses) and float(max_uses) > 0.0:
            dur = max(0.0, min(1.0, uses / float(max_uses)))
        elif uses <= 0.0:
            dur = 0.0
        else:
            dur = _normalize_ratio(uses)

    if dur is not None and dur <= 0.0:
        usable = False
    return dur, usable


def _extract_point(raw: Any) -> tuple[float, float] | None:
    """Extract (x, z) ground coordinates from dict or 2/3-element sequence."""
    if isinstance(raw, dict):
        if _valid_num(raw.get("x")) and _valid_num(raw.get("z")):
            return float(raw["x"]), float(raw["z"])
        if isinstance(raw.get("position"), (dict, list, tuple)):
            return _extract_point(raw.get("position"))
        if isinstance(raw.get("pos"), (dict, list, tuple)):
            return _extract_point(raw.get("pos"))
        if _valid_num(raw.get("x")) and _valid_num(raw.get("y")):
            return float(raw["x"]), float(raw["y"])
        return None
    if isinstance(raw, (list, tuple)):
        if len(raw) == 2 and _valid_num(raw[0]) and _valid_num(raw[1]):
            return float(raw[0]), float(raw[1])
        if len(raw) == 3 and _valid_num(raw[0]) and _valid_num(raw[2]):
            # DST 3D vectors use (x, y_height, z)
            return float(raw[0]), float(raw[2])
    return None


def _extract_buddy_position(obs: dict[str, Any]) -> tuple[float, float] | None:
    buddy = _as_dict(obs.get("buddy"))
    player = _as_dict(obs.get("player"))
    for candidate in (
        buddy.get("position"),
        buddy.get("pos"),
        obs.get("position"),
        obs.get("pos"),
        player.get("position"),
        player.get("pos"),
    ):
        pt = _extract_point(candidate)
        if pt is not None:
            return pt
    return None


def _extract_world_id(obs: dict[str, Any]) -> str:
    world = _as_dict(obs.get("world"))
    raw = world.get("world_id")
    if isinstance(raw, str):
        return raw.strip()
    if type(raw) is int:
        return str(raw)
    return ""


def _extract_phase(obs: dict[str, Any]) -> str:
    world = _as_dict(obs.get("world"))
    for raw in (world.get("phase"), obs.get("phase")):
        if isinstance(raw, str):
            val = raw.strip().lower()
            if val in _VALID_PHASES:
                return val
    return "unknown"


def _extract_day(obs: dict[str, Any]) -> int | None:
    world = _as_dict(obs.get("world"))
    for raw in (world.get("day"), world.get("cycles"), obs.get("day")):
        if type(raw) is int and raw > 0:
            return raw
    return None


def _extract_moon_phase(obs: dict[str, Any]) -> str | None:
    world = _as_dict(obs.get("world"))
    for raw in (world.get("moon_phase"), world.get("moonphase"), obs.get("moon_phase")):
        if isinstance(raw, str):
            val = raw.strip().lower()
            if val:
                return val
    return None


def _extract_time_left_in_phase(obs: dict[str, Any]) -> float | None:
    world = _as_dict(obs.get("world"))
    for key in (
        "time_left_in_phase",
        "seconds_until_next_phase",
        "phase_time_left",
        "remaining_phase_seconds",
    ):
        raw = world.get(key)
        if _valid_num(raw) and float(raw) >= 0.0:
            return round(float(raw), 2)
    raw_top = obs.get("time_left_in_phase")
    if _valid_num(raw_top) and float(raw_top) >= 0.0:
        return round(float(raw_top), 2)
    return None


def _resolve_is_cave(obs: dict[str, Any], is_cave: bool) -> bool:
    if bool(is_cave):
        return True
    world = _as_dict(obs.get("world"))
    if world.get("is_cave") is True or world.get("cave") is True or obs.get("is_cave") is True:
        return True
    shard = world.get("shard")
    if isinstance(shard, str) and shard.strip().lower() in ("cave", "caves"):
        return True
    return False


# ---------------------------------------------------------------------------
# 1. Core API: Light Budget Computation
# ---------------------------------------------------------------------------


def compute_light_budget(obs: Any) -> dict[str, Any]:
    """Compute exact remaining portable light seconds and craftable torch reserves.

    Inspects carried & equipped ``torch``, ``lantern``, and ``minerhat`` across
    all standard DST-Buddy and upstream Fern-DST observation layouts without
    double-counting or mutating ``obs``. When an equipped/carried light lacks a
    durability/fuel reading, applies a conservative ``0.5`` estimate so light
    remaining is never overestimated.
    """
    obs_map = _as_dict(obs)
    buddy = _as_dict(obs_map.get("buddy"))
    player = _as_dict(obs_map.get("player"))

    inv_counts: dict[str, int] = {}
    light_instances: list[dict[str, Any]] = []
    extra_active_equipped = False
    extra_any_portable = False
    seen_guids: set[int] = set()
    counted_by_prefab: dict[str, int] = {}

    def _add_material_count(prefab: str, qty: int) -> None:
        if qty > 0:
            inv_counts[prefab] = inv_counts.get(prefab, 0) + qty

    def _register_light_record(
        prefab: str,
        *,
        equipped: bool,
        dur: float | None,
        usable: bool,
        guid: int | None = None,
        lit: Any = None,
        count_against_inv: bool = True,
    ) -> None:
        nonlocal extra_active_equipped, extra_any_portable
        if guid is not None:
            if guid in seen_guids:
                return
            seen_guids.add(guid)

        if prefab in EXTRA_ACTIVE_LIGHTS:
            if usable and (dur is None or dur > 0.0):
                extra_any_portable = True
                if equipped and lit is not False:
                    extra_active_equipped = True
            return

        if prefab not in LIGHT_DURATIONS:
            return

        full_s = LIGHT_DURATIONS[prefab]
        if not usable:
            eff_ratio = 0.0
            estimated = False
            rem_s = 0.0
        elif dur is None:
            eff_ratio = UNKNOWN_DURABILITY_ESTIMATE
            estimated = True
            rem_s = round(full_s * eff_ratio, 2)
        else:
            eff_ratio = dur
            estimated = False
            rem_s = round(full_s * eff_ratio, 2)

        active = bool(equipped and usable and rem_s > 0.0 and lit is not False)
        light_instances.append(
            {
                "prefab": prefab,
                "equipped": bool(equipped),
                "active": active,
                "usable": bool(usable and rem_s > 0.0),
                "durability": round(eff_ratio, 4),
                "estimated": estimated,
                "remaining_s": rem_s,
            }
        )
        if count_against_inv:
            counted_by_prefab[prefab] = counted_by_prefab.get(prefab, 0) + 1

    def _valid_guid(raw_guid: Any) -> int | None:
        return raw_guid if type(raw_guid) is int and raw_guid > 0 else None

    def _ingest_equipment_collection(raw: Any, *, default_equipped: bool) -> None:
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _clean_prefab(entry)
                    if prefab:
                        _register_light_record(
                            prefab,
                            equipped=default_equipped,
                            dur=None,
                            usable=True,
                        )
                    continue
                row = _as_dict(entry)
                prefab = _clean_prefab(row.get("prefab"))
                if not prefab:
                    continue
                eq_flag = row.get("equipped")
                equipped = bool(eq_flag is True) if eq_flag is not None else default_equipped
                dur, usable = _extract_light_durability(row)
                qty = _pos_int(row.get("count")) or 1
                guid = _valid_guid(row.get("guid"))
                for idx in range(qty):
                    _register_light_record(
                        prefab,
                        equipped=equipped,
                        dur=dur,
                        usable=usable,
                        guid=guid if idx == 0 else None,
                        lit=row.get("lit"),
                    )
        elif isinstance(raw, dict):
            # Slot-keyed dict: {"hands": "torch"} or {"hands": {"prefab": "lantern", "fuel_percent": 0.6}}
            for _, val in raw.items():
                if isinstance(val, str):
                    prefab = _clean_prefab(val)
                    if prefab:
                        _register_light_record(
                            prefab,
                            equipped=True,
                            dur=None,
                            usable=True,
                        )
                elif isinstance(val, dict):
                    prefab = _clean_prefab(val.get("prefab"))
                    if not prefab:
                        continue
                    eq_flag = val.get("equipped")
                    equipped = False if eq_flag is False else True
                    dur, usable = _extract_light_durability(val)
                    _register_light_record(
                        prefab,
                        equipped=equipped,
                        dur=dur,
                        usable=usable,
                        guid=_valid_guid(val.get("guid")),
                        lit=val.get("lit"),
                    )

    # 1. Ingest explicit equipment containers first (richest durability & equipped info).
    raw_equipment = obs_map.get("equipment")
    if raw_equipment is None:
        raw_equipment = buddy.get("equipment")
    if raw_equipment is not None:
        _ingest_equipment_collection(raw_equipment, default_equipped=False)

    for eq_source in (obs_map.get("equipped"), buddy.get("equipped")):
        if eq_source is not None:
            _ingest_equipment_collection(eq_source, default_equipped=True)

    # 2. Parse inventory (supports dict{prefab: count}, upstream {items, equipped}, or list[dict|str]).
    raw_inv = buddy.get("inventory")
    if raw_inv is None:
        raw_inv = obs_map.get("inventory")
    if raw_inv is None:
        raw_inv = player.get("inventory")

    upstream_split_inv = False
    if isinstance(raw_inv, dict):
        if ("items" in raw_inv or "equipped" in raw_inv) and (
            isinstance(raw_inv.get("items"), list) or isinstance(raw_inv.get("equipped"), list)
        ):
            upstream_split_inv = True
            _ingest_equipment_collection(raw_inv.get("equipped"), default_equipped=True)
            for entry in _as_list(raw_inv.get("items")):
                if isinstance(entry, str):
                    prefab = _clean_prefab(entry)
                    if prefab:
                        _add_material_count(prefab, 1)
                        _register_light_record(prefab, equipped=False, dur=None, usable=True, count_against_inv=False)
                elif isinstance(entry, dict):
                    prefab = _clean_prefab(entry.get("prefab"))
                    if not prefab:
                        continue
                    qty = _pos_int(entry.get("count")) or 1
                    _add_material_count(prefab, qty)
                    dur, usable = _extract_light_durability(entry)
                    guid = _valid_guid(entry.get("guid"))
                    for idx in range(qty):
                        _register_light_record(
                            prefab,
                            equipped=bool(entry.get("equipped") is True),
                            dur=dur,
                            usable=usable,
                            guid=guid if idx == 0 else None,
                            lit=entry.get("lit"),
                            count_against_inv=False,
                        )
        else:
            for raw_key, raw_qty in raw_inv.items():
                prefab = _clean_prefab(raw_key)
                qty = _pos_int(raw_qty)
                if prefab and qty > 0:
                    _add_material_count(prefab, qty)
    elif isinstance(raw_inv, list):
        upstream_split_inv = True
        for entry in raw_inv:
            if isinstance(entry, str):
                prefab = _clean_prefab(entry)
                if prefab:
                    _add_material_count(prefab, 1)
                    _register_light_record(prefab, equipped=False, dur=None, usable=True, count_against_inv=False)
            elif isinstance(entry, dict):
                prefab = _clean_prefab(entry.get("prefab"))
                if not prefab:
                    continue
                qty = _pos_int(entry.get("count")) or 1
                _add_material_count(prefab, qty)
                dur, usable = _extract_light_durability(entry)
                guid = _valid_guid(entry.get("guid"))
                for idx in range(qty):
                    _register_light_record(
                        prefab,
                        equipped=bool(entry.get("equipped") is True),
                        dur=dur,
                        usable=usable,
                        guid=guid if idx == 0 else None,
                        lit=entry.get("lit"),
                        count_against_inv=False,
                    )

    # 3. Enrich with buddy["items"] metadata if provided separately alongside dict inventory.
    if not upstream_split_inv:
        for entry in _as_list(buddy.get("items")):
            row = _as_dict(entry)
            prefab = _clean_prefab(row.get("prefab"))
            if not prefab or prefab not in LIGHT_DURATIONS:
                continue
            guid = _valid_guid(row.get("guid"))
            if guid is not None and guid in seen_guids:
                continue
            dur, usable = _extract_light_durability(row)
            if dur is not None or not usable or guid is not None or row.get("equipped") is True:
                _register_light_record(
                    prefab,
                    equipped=bool(row.get("equipped") is True),
                    dur=dur,
                    usable=usable,
                    guid=guid,
                    lit=row.get("lit"),
                )

        # 4. Reconcile remaining inventory counts for light prefabs not detailed in equipment.
        for prefab in LIGHT_DURATIONS:
            inv_qty = inv_counts.get(prefab, 0)
            already = counted_by_prefab.get(prefab, 0)
            missing = max(0, inv_qty - already)
            for _ in range(missing):
                _register_light_record(
                    prefab,
                    equipped=False,
                    dur=None,
                    usable=True,
                )
        for prefab in EXTRA_ACTIVE_LIGHTS:
            if inv_counts.get(prefab, 0) > 0:
                extra_any_portable = True

    carried_light_s = round(sum(item["remaining_s"] for item in light_instances), 2)
    cutgrass = inv_counts.get("cutgrass", 0)
    twigs = inv_counts.get("twigs", 0)
    craftable_torch_count = min(
        cutgrass // TORCH_RECIPE["cutgrass"],
        twigs // TORCH_RECIPE["twigs"],
    )
    craftable_light_s = round(float(craftable_torch_count) * TORCH_FULL_SECONDS, 2)
    total_light_s = round(carried_light_s + craftable_light_s, 2)

    active_lights = [item for item in light_instances if item["active"]]
    usable_unequipped = [item for item in light_instances if (not item["equipped"]) and item["usable"]]
    has_active_light = bool(active_lights or extra_active_equipped)
    has_any_portable_light = bool(carried_light_s > 0.0 or extra_any_portable)
    has_unequipped_light = bool(usable_unequipped)
    has_cave_grade_light = any(
        item["prefab"] in CAVE_GRADE_LIGHTS and item["usable"] for item in light_instances
    )

    best_unequipped_light: str | None = None
    if usable_unequipped:
        # Prefer highest remaining light duration, breaking ties minerhat > lantern > torch.
        priority = {"minerhat": 3, "lantern": 2, "torch": 1}
        best = max(
            usable_unequipped,
            key=lambda it: (it["remaining_s"], priority.get(it["prefab"], 0)),
        )
        best_unequipped_light = best["prefab"]

    light_fuel_counts = {p: inv_counts.get(p, 0) for p in LIGHT_FUEL_PREFABS}
    unknown_durability_count = sum(1 for item in light_instances if item["estimated"])

    return {
        "carried_light_s": carried_light_s,
        "craftable_torch_count": craftable_torch_count,
        "craftable_light_s": craftable_light_s,
        "total_light_s": total_light_s,
        "has_active_light": has_active_light,
        "has_any_portable_light": has_any_portable_light,
        "has_unequipped_light": has_unequipped_light,
        "best_unequipped_light": best_unequipped_light,
        "active_light_prefabs": [item["prefab"] for item in active_lights],
        "has_cave_grade_light": has_cave_grade_light,
        "lightbulb_count": light_fuel_counts["lightbulb"],
        "light_fuel_counts": light_fuel_counts,
        "materials": {"cutgrass": cutgrass, "twigs": twigs},
        "unknown_durability_count": unknown_durability_count,
        "carried_lights": light_instances,
    }


# ---------------------------------------------------------------------------
# Firepit / Anchor / In-Light / Peer Assist Helpers
# ---------------------------------------------------------------------------


def _collect_fire_fixtures(obs: dict[str, Any], camp_fixtures: Any) -> list[dict[str, Any]]:
    """Collect normalized fire fixtures from explicit camp_fixtures and observation."""
    found: list[dict[str, Any]] = []

    def _ingest_entry(entry: Any) -> None:
        if not isinstance(entry, dict):
            return
        prefab = _clean_prefab(entry.get("prefab"))
        if prefab not in _FIRE_FIXTURE_PREFABS:
            return
        status = entry.get("status")
        if isinstance(status, str) and status.strip().lower() in _INVALID_FIXTURE_STATUSES:
            return
        pt = _extract_point(entry)
        dist = entry.get("distance")
        valid_dist = float(dist) if _valid_num(dist) and float(dist) >= 0.0 else None
        if pt is None and valid_dist is None:
            return
        lit = entry.get("lit")
        fuel_pct = _normalize_ratio(entry.get("fuel_percent"))
        is_lit = (lit is True) or (lit is None and fuel_pct is not None and fuel_pct > 0.0)
        found.append(
            {
                "prefab": prefab,
                "point": pt,
                "distance": valid_dist,
                "lit": is_lit,
                "arrived": bool(entry.get("arrived") is True),
            }
        )

    def _ingest_container(container: Any) -> None:
        if isinstance(container, (list, tuple)):
            for item in container:
                _ingest_entry(item)
        elif isinstance(container, dict):
            if _clean_prefab(container.get("prefab")) in _FIRE_FIXTURE_PREFABS:
                _ingest_entry(container)
                return
            for list_key in ("buildings", "fixtures", "structures"):
                if isinstance(container.get(list_key), (list, tuple)):
                    for item in container[list_key]:
                        _ingest_entry(item)
            for key, val in container.items():
                if isinstance(val, dict):
                    if _clean_prefab(val.get("prefab")) in _FIRE_FIXTURE_PREFABS:
                        _ingest_entry(val)
                    elif _clean_prefab(key) in _FIRE_FIXTURE_PREFABS:
                        merged = dict(val)
                        merged["prefab"] = key
                        _ingest_entry(merged)

    _ingest_container(camp_fixtures)
    _ingest_container(obs.get("camp_fixtures"))
    places = _as_dict(obs.get("places"))
    _ingest_container(places.get("buildings"))
    _ingest_container(obs.get("structures"))
    _ingest_container(obs.get("nearby_entities"))
    _ingest_container(obs.get("nearby"))
    return found


def _compute_distance_to_firepit(
    obs: dict[str, Any],
    *,
    buddy_pos: tuple[float, float] | None,
    camp_anchor: Any,
    fixtures: list[dict[str, Any]],
) -> tuple[float | None, str | None]:
    """Return (distance_to_nearest_firepit_or_anchor, source_kind)."""
    def _fixture_dist(fix: dict[str, Any]) -> float | None:
        if buddy_pos is not None and fix["point"] is not None:
            return math.hypot(buddy_pos[0] - fix["point"][0], buddy_pos[1] - fix["point"][1])
        if fix["distance"] is not None:
            return fix["distance"]
        return None

    # 1. Prefer verified permanent firepit.
    firepit_dists = [
        d for fix in fixtures if fix["prefab"] == "firepit" and (d := _fixture_dist(fix)) is not None
    ]
    if firepit_dists:
        return round(min(firepit_dists), 2), "firepit"

    # 2. Fallback to camp_anchor if provided.
    anchor_pt = _extract_point(camp_anchor)
    if buddy_pos is not None and anchor_pt is not None:
        return round(math.hypot(buddy_pos[0] - anchor_pt[0], buddy_pos[1] - anchor_pt[1]), 2), "camp_anchor"

    # 3. Fallback to other verified fire fixtures (campfire/coldfirepit).
    other_fire_dists = [d for fix in fixtures if (d := _fixture_dist(fix)) is not None]
    if other_fire_dists:
        return round(min(other_fire_dists), 2), "campfire"

    # 4. Fallback to observed places.home.
    places = _as_dict(obs.get("places"))
    home_pt = _extract_point(places.get("home"))
    if buddy_pos is not None and home_pt is not None:
        return round(math.hypot(buddy_pos[0] - home_pt[0], buddy_pos[1] - home_pt[1]), 2), "home"

    return None, None


def _resolve_in_light(
    obs: dict[str, Any],
    *,
    buddy_pos: tuple[float, float] | None,
    fixtures: list[dict[str, Any]],
) -> bool:
    buddy = _as_dict(obs.get("buddy"))
    if buddy.get("in_light") is True or obs.get("in_light") is True:
        return True
    if buddy.get("in_light") is False or obs.get("in_light") is False:
        return False

    # Infer from proximity to an explicitly lit firepit/campfire.
    for fix in fixtures:
        if not fix["lit"]:
            continue
        if fix["arrived"]:
            return True
        if buddy_pos is not None and fix["point"] is not None:
            if math.hypot(buddy_pos[0] - fix["point"][0], buddy_pos[1] - fix["point"][1]) <= FIREPIT_LIGHT_RADIUS:
                return True
        elif fix["distance"] is not None and fix["distance"] <= FIREPIT_LIGHT_RADIUS:
            return True
    return False


def _evaluate_peer_light_assist(
    obs: dict[str, Any],
    peer_obs: Any,
    self_budget: dict[str, Any],
    *,
    is_cave: bool,
    need_rescue: bool,
) -> dict[str, Any] | None:
    """Check if peer has spare portable light, torch materials, or cave lightbulbs."""
    if not need_rescue or not isinstance(peer_obs, dict):
        return None

    peer_buddy = _as_dict(peer_obs.get("buddy"))
    if peer_buddy.get("dead") is True:
        return None

    # Enforce world isolation when both world_ids are reported.
    self_wid = _extract_world_id(obs)
    peer_wid = _extract_world_id(peer_obs)
    if self_wid and peer_wid and self_wid != peer_wid:
        return None

    peer_budget = compute_light_budget(peer_obs)
    peer_slot = peer_obs.get("slot") or peer_buddy.get("slot") or "peer"
    if not isinstance(peer_slot, str) or not peer_slot.strip():
        peer_slot = "peer"
    peer_name = peer_buddy.get("name") or peer_buddy.get("character") or peer_buddy.get("prefab") or peer_slot
    if not isinstance(peer_name, str) or not peer_name.strip():
        peer_name = peer_slot

    self_pos = _extract_buddy_position(obs)
    peer_pos = _extract_buddy_position(peer_obs)
    peer_distance = (
        round(math.hypot(self_pos[0] - peer_pos[0], self_pos[1] - peer_pos[1]), 2)
        if self_pos is not None and peer_pos is not None
        else None
    )

    peer_in_light = bool(peer_buddy.get("in_light") is True or peer_obs.get("in_light") is True)
    peer_usable_lights = [it for it in peer_budget["carried_lights"] if it["usable"]]
    peer_unequipped_lights = [it for it in peer_usable_lights if not it["equipped"]]

    # 1. Spare portable light (only when peer remains safe after sharing 1 light).
    if peer_unequipped_lights and (
        len(peer_usable_lights) >= 2
        or peer_in_light
        or peer_budget["craftable_torch_count"] >= 1
    ):
        # Prefer sharing a torch before lantern/minerhat, picking highest remaining_s within tier.
        share_rank = {"torch": 3, "lantern": 2, "minerhat": 1}
        spare = max(
            peer_unequipped_lights,
            key=lambda it: (share_rank.get(it["prefab"], 0), it["remaining_s"]),
        )
        return {
            "available": True,
            "peer_slot": peer_slot,
            "peer_name": peer_name,
            "peer_distance": peer_distance,
            "assist_type": "spare_light",
            "items": [{"prefab": spare["prefab"], "count": 1}],
            "reason": f"队友({peer_name})有富余照明 {spare['prefab']}（约 {spare['remaining_s']:.0f}s）可立即转交。",
        }

    # 2. Cave lightbulb refuel assist when buddy already carries a lantern/minerhat.
    if is_cave and self_budget["has_cave_grade_light"] and peer_budget["lightbulb_count"] >= 2:
        share_bulbs = min(2, peer_budget["lightbulb_count"] - 1)
        return {
            "available": True,
            "peer_slot": peer_slot,
            "peer_name": peer_name,
            "peer_distance": peer_distance,
            "assist_type": "light_fuel",
            "items": [{"prefab": "lightbulb", "count": share_bulbs}],
            "reason": f"队友({peer_name})有富余荧光果，可支援 {share_bulbs} 个用于洞穴提灯/矿工帽续能。",
        }

    # 3. Spare torch crafting materials (never strip peer's own last torch materials if peer has no light).
    self_grass = self_budget["materials"]["cutgrass"]
    self_twigs = self_budget["materials"]["twigs"]
    need_grass = max(0, TORCH_RECIPE["cutgrass"] - self_grass)
    need_twigs = max(0, TORCH_RECIPE["twigs"] - self_twigs)

    peer_has_own_light = peer_budget["carried_light_s"] >= TORCH_FULL_SECONDS * 0.5 or peer_in_light
    keep_grass = 0 if peer_has_own_light else TORCH_RECIPE["cutgrass"]
    keep_twigs = 0 if peer_has_own_light else TORCH_RECIPE["twigs"]

    spare_grass = max(0, peer_budget["materials"]["cutgrass"] - keep_grass)
    spare_twigs = max(0, peer_budget["materials"]["twigs"] - keep_twigs)

    if (need_grass > 0 or need_twigs > 0) and spare_grass >= need_grass and spare_twigs >= need_twigs:
        items: list[dict[str, Any]] = []
        if need_grass > 0:
            items.append({"prefab": "cutgrass", "count": need_grass})
        if need_twigs > 0:
            items.append({"prefab": "twigs", "count": need_twigs})
        item_desc = "、".join(f"{it['prefab']}×{it['count']}" for it in items)
        return {
            "available": True,
            "peer_slot": peer_slot,
            "peer_name": peer_name,
            "peer_distance": peer_distance,
            "assist_type": "torch_materials",
            "items": items,
            "reason": f"队友({peer_name})有富余火把材料（{item_desc}），可交接后立即搓火把。",
        }

    # 4. If peer has craftable torches to spare (even if buddy has 0/0 and peer can craft one for buddy).
    if peer_budget["craftable_torch_count"] >= (1 if peer_has_own_light else 2):
        items = [{"prefab": "cutgrass", "count": 2}, {"prefab": "twigs", "count": 2}]
        return {
            "available": True,
            "peer_slot": peer_slot,
            "peer_name": peer_name,
            "peer_distance": peer_distance,
            "assist_type": "torch_materials",
            "items": items,
            "reason": f"队友({peer_name})材料充足，可提供火把原料或代搓火把支援。",
        }

    return None


# ---------------------------------------------------------------------------
# 2. Core API: Night Safety & Charlie Guard Evaluation
# ---------------------------------------------------------------------------


def evaluate_night_safety(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    is_cave: bool = False,
) -> dict[str, Any]:
    """Evaluate darkness risk, dusk return deadline, cave light policy, and Charlie guard.

    Pure, deterministic, zero-I/O, zero-mutation.
    """
    obs_map = _as_dict(obs)
    buddy = _as_dict(obs_map.get("buddy"))

    light_budget = compute_light_budget(obs_map)
    phase = _extract_phase(obs_map)
    day = _extract_day(obs_map)
    moon_phase = _extract_moon_phase(obs_map)
    time_left_in_phase = _extract_time_left_in_phase(obs_map)
    cave_mode = _resolve_is_cave(obs_map, is_cave)

    buddy_pos = _extract_buddy_position(obs_map)
    fixtures = _collect_fire_fixtures(obs_map, camp_fixtures)
    distance_to_firepit, firepit_source = _compute_distance_to_firepit(
        obs_map,
        buddy_pos=buddy_pos,
        camp_anchor=camp_anchor,
        fixtures=fixtures,
    )
    return_travel_time_s = (
        round(distance_to_firepit / BUDDY_WALK_SPEED, 2)
        if distance_to_firepit is not None
        else None
    )
    in_light = _resolve_in_light(obs_map, buddy_pos=buddy_pos, fixtures=fixtures)

    # Full Moon Exemption (surface ONLY; NEVER in caves).
    if cave_mode:
        full_moon_lit = False
    elif moon_phase is not None:
        full_moon_lit = moon_phase in ("full", "full_moon", "fullmoon")
    else:
        full_moon_lit = day in FULL_MOON_DAYS

    # Dead buddy early return (ghosts cannot be attacked by Charlie).
    if buddy.get("dead") is True:
        return {
            "risk_level": "safe",
            "charlie_imminent": False,
            "full_moon_lit": full_moon_lit,
            "light_budget": light_budget,
            "distance_to_firepit": distance_to_firepit,
            "return_travel_time_s": return_travel_time_s,
            "firepit_source": firepit_source,
            "must_return_to_firepit": False,
            "craft_torch_before_night": False,
            "recommended_action": "none",
            "peer_light_assist": None,
            "phase": phase,
            "is_cave": cave_mode,
            "in_light": in_light,
            "time_left_in_phase": time_left_in_phase,
            "summary_lines": ["角色已阵亡，暂不触发防查理照明调度。"],
        }

    risk_level = "safe"
    charlie_imminent = False
    must_return_to_firepit = False
    craft_torch_before_night = False
    recommended_action = "none"
    summary_lines: list[str] = []

    carried_s = light_budget["carried_light_s"]
    total_s = light_budget["total_light_s"]
    craftable_cnt = light_budget["craftable_torch_count"]
    has_active = light_budget["has_active_light"]
    has_unequipped = light_budget["has_unequipped_light"]
    has_cave_light = light_budget["has_cave_grade_light"]
    lightbulbs = light_budget["lightbulb_count"]

    need_peer_check = False

    # ------------------------------------------------------------------
    # Branch A: Cave Mode (perpetual darkness, no full moon exemption)
    # ------------------------------------------------------------------
    if cave_mode:
        if not in_light and not has_active:
            charlie_imminent = True
            risk_level = "critical"
            if has_unequipped:
                recommended_action = "equip_light_now"
                summary_lines.append(
                    f"洞穴常驻黑暗且当前无光源，查理即将袭击！立即装备 {light_budget['best_unequipped_light']}。"
                )
            elif craftable_cnt > 0:
                recommended_action = "craft_torch_now"
                summary_lines.append(
                    f"洞穴常驻黑暗且无可用照明，查理即将袭击！立即制作火把（可做 {craftable_cnt} 支）。"
                )
            else:
                recommended_action = "request_peer_light_or_run_to_firepit"
                must_return_to_firepit = distance_to_firepit is not None
                need_peer_check = True
                summary_lines.append(
                    "洞穴常驻黑暗且无照明、无火把材料，查理即将袭击！速向队友求援或冲向光源。"
                )
        else:
            # Currently illuminated in cave (active light or in_light); audit cave sustainability.
            if total_s < SAFE_PORTABLE_LIGHT_SECONDS:
                risk_level = "urgent"
                need_peer_check = True
                if has_cave_light and lightbulbs == 0:
                    recommended_action = "gather_lightbulb_or_return_to_surface"
                    summary_lines.append(
                        f"洞穴照明剩余仅 {total_s:.0f}s 且缺少荧光果，需立即补充荧光果或返回地表。"
                    )
                elif craftable_cnt > 0:
                    craft_torch_before_night = True
                    recommended_action = "craft_torch_now"
                    summary_lines.append(
                        f"洞穴照明剩余仅 {carried_s:.0f}s（总计 {total_s:.0f}s < {SAFE_PORTABLE_LIGHT_SECONDS:.0f}s），先补做火把并尽快撤离或补荧光果。"
                    )
                else:
                    recommended_action = "gather_lightbulb_or_return_to_surface"
                    must_return_to_firepit = bool(distance_to_firepit is not None and distance_to_firepit > FIREPIT_LIGHT_RADIUS)
                    summary_lines.append(
                        f"洞穴便携照明总续航仅 {total_s:.0f}s，缺少荧光果与火把储备，建议尽快返回地表或火坑。"
                    )
            elif not has_cave_light or lightbulbs < CAVE_MIN_LIGHTBULB_RESERVE:
                risk_level = "caution"
                recommended_action = "maintain_cave_light_and_lightbulbs"
                need_peer_check = lightbulbs == 0
                if not has_cave_light:
                    summary_lines.append(
                        f"洞穴仅靠火把维持（总续航 {total_s:.0f}s），建议配备提灯/矿工帽并保留荧光果。"
                    )
                else:
                    summary_lines.append(
                        f"洞穴持有提灯/矿工帽（续航 {carried_s:.0f}s），但荧光果仅 {lightbulbs} 个，需补充荧光果储备。"
                    )
            else:
                risk_level = "safe"
                recommended_action = "maintain_light" if has_active else "stay_in_light"
                summary_lines.append(
                    f"洞穴照明稳定（便携续航 {carried_s:.0f}s，荧光果 {lightbulbs} 个）。"
                )

    # ------------------------------------------------------------------
    # Branch B: Surface Full Moon Exemption
    # ------------------------------------------------------------------
    elif full_moon_lit and phase in ("dusk", "night"):
        risk_level = "safe"
        charlie_imminent = False
        must_return_to_firepit = False
        craft_torch_before_night = False
        recommended_action = "none"
        summary_lines.append(
            f"地表满月照耀（{_PHASE_LABELS_ZH.get(phase, phase)}），无查理威胁，无需强制回营或消耗照明。"
        )

    # ------------------------------------------------------------------
    # Branch C: Surface Night (non-full-moon)
    # ------------------------------------------------------------------
    elif phase == "night":
        if not in_light and not has_active:
            charlie_imminent = True
            risk_level = "critical"
            if has_unequipped:
                recommended_action = "equip_light_now"
                summary_lines.append(
                    f"夜晚处于黑暗中，查理即将袭击！立即装备 {light_budget['best_unequipped_light']}。"
                )
            elif craftable_cnt > 0:
                recommended_action = "craft_torch_now"
                summary_lines.append(
                    f"夜晚处于黑暗中且无现成照明，查理即将袭击！立即搓火把（可做 {craftable_cnt} 支）。"
                )
            else:
                recommended_action = "request_peer_light_or_run_to_firepit"
                must_return_to_firepit = distance_to_firepit is not None
                need_peer_check = True
                summary_lines.append(
                    "夜晚无照明且无草/树枝搓火把，查理即将袭击！立即向队友求援或冲回石火坑。"
                )
        elif in_light:
            risk_level = "safe"
            recommended_action = "stay_in_light"
            summary_lines.append(
                f"当前位于光源保护内（便携照明续航 {carried_s:.0f}s，可搓火把 {craftable_cnt} 支），安全度夜。"
            )
        else:
            # Active portable light in night outside stationary firepit.
            needed_s = time_left_in_phase if time_left_in_phase is not None else SAFE_PORTABLE_LIGHT_SECONDS
            if carried_s < LOW_ACTIVE_LIGHT_SECONDS:
                if craftable_cnt > 0:
                    risk_level = "urgent" if total_s < needed_s else "caution"
                    craft_torch_before_night = True
                    recommended_action = "craft_torch_now" if carried_s < 10.0 else "craft_backup_torch"
                    summary_lines.append(
                        f"手持照明即将耗尽（仅剩 {carried_s:.0f}s），立即准备备用火把（可做 {craftable_cnt} 支）。"
                    )
                else:
                    risk_level = "urgent"
                    need_peer_check = True
                    must_return_to_firepit = bool(distance_to_firepit is not None and distance_to_firepit > FIREPIT_LIGHT_RADIUS)
                    recommended_action = "return_to_firepit_now" if must_return_to_firepit else "request_peer_light_or_run_to_firepit"
                    summary_lines.append(
                        f"手持照明仅剩 {carried_s:.0f}s 且无可搓火把材料，需立即回石火坑或向队友求援。"
                    )
            elif total_s < needed_s:
                risk_level = "urgent"
                need_peer_check = True
                must_return_to_firepit = bool(distance_to_firepit is not None and distance_to_firepit > FIREPIT_LIGHT_RADIUS)
                recommended_action = "return_to_firepit_now"
                summary_lines.append(
                    f"便携总照明 {total_s:.0f}s 不足覆盖剩余夜晚（约 {needed_s:.0f}s），需尽快返回石火坑。"
                )
            elif carried_s < needed_s and craftable_cnt > 0:
                risk_level = "caution"
                craft_torch_before_night = True
                recommended_action = "craft_backup_torch"
                summary_lines.append(
                    f"随身照明 {carried_s:.0f}s 偏紧，建议补搓备用火把（可做 {craftable_cnt} 支）。"
                )
            else:
                risk_level = "safe"
                recommended_action = "maintain_light"
                summary_lines.append(
                    f"夜晚便携照明充足（手持/随身 {carried_s:.0f}s，总续航 {total_s:.0f}s）。"
                )

    # ------------------------------------------------------------------
    # Branch D: Surface Dusk Return-to-Camp Countdown
    # ------------------------------------------------------------------
    elif phase == "dusk":
        if carried_s >= SAFE_PORTABLE_LIGHT_SECONDS:
            risk_level = "safe"
            recommended_action = "none"
            summary_lines.append(
                f"黄昏便携照明充足（{carried_s:.0f}s >= {SAFE_PORTABLE_LIGHT_SECONDS:.0f}s），无需提前中断外出。"
            )
        elif distance_to_firepit is not None and distance_to_firepit > DUSK_FAR_FIREPIT_DISTANCE:
            travel_s = return_travel_time_s if return_travel_time_s is not None else 0.0
            deadline_tight = (
                time_left_in_phase is not None
                and (travel_s + RETURN_SAFETY_BUFFER_SECONDS) >= time_left_in_phase
            )
            if total_s < SAFE_PORTABLE_LIGHT_SECONDS:
                must_return_to_firepit = True
                if craftable_cnt > 0 and carried_s <= 0.0:
                    craft_torch_before_night = True
                need_peer_check = carried_s <= 0.0 and craftable_cnt == 0
                if deadline_tight or carried_s <= 0.0 or (time_left_in_phase is not None and time_left_in_phase <= 35.0):
                    risk_level = "urgent"
                    recommended_action = "return_to_firepit_now"
                else:
                    risk_level = "caution"
                    recommended_action = "return_to_firepit_before_night"
                time_hint = (
                    f"，黄昏仅余 {time_left_in_phase:.0f}s"
                    if time_left_in_phase is not None
                    else ""
                )
                summary_lines.append(
                    f"黄昏远离石火坑 {distance_to_firepit:.1f}m（返程约 {travel_s:.1f}s{time_hint}），"
                    f"便携总照明仅 {total_s:.0f}s < {SAFE_PORTABLE_LIGHT_SECONDS:.0f}s，必须立即归营。"
                )
            else:
                # Carried light < 90s, but craftable torches raise total_light_s >= 90s.
                craft_torch_before_night = True
                if deadline_tight:
                    risk_level = "urgent"
                    recommended_action = "craft_torch_before_night"
                    summary_lines.append(
                        f"黄昏距火坑 {distance_to_firepit:.1f}m（返程 {travel_s:.1f}s 逼近入夜），"
                        f"随身光仅 {carried_s:.0f}s，须立即搓火把（可做 {craftable_cnt} 支，总续航 {total_s:.0f}s）。"
                    )
                else:
                    risk_level = "caution"
                    recommended_action = "craft_torch_before_night"
                    summary_lines.append(
                        f"黄昏距火坑 {distance_to_firepit:.1f}m 且随身照明仅 {carried_s:.0f}s，入夜前需先制作火把（可做 {craftable_cnt} 支）。"
                    )
        elif distance_to_firepit is not None:
            # Close to firepit (<= 15m) during dusk.
            if carried_s <= 0.0 and craftable_cnt > 0:
                craft_torch_before_night = True
                risk_level = "caution"
                recommended_action = "craft_torch_before_night"
                summary_lines.append(
                    f"黄昏位于石火坑附近（{distance_to_firepit:.1f}m），建议入夜前备 1 支火把防熄火。"
                )
            elif total_s <= 0.0 and not in_light:
                risk_level = "caution"
                need_peer_check = True
                recommended_action = "stay_near_firepit_and_gather_torch_mats"
                summary_lines.append(
                    f"黄昏距石火坑 {distance_to_firepit:.1f}m 但无便携火源，请留在火坑旁并补充草/树枝。"
                )
            else:
                risk_level = "safe"
                recommended_action = "stay_near_firepit"
                summary_lines.append(
                    f"黄昏位于石火坑安全半径内（{distance_to_firepit:.1f}m），照明续航 {total_s:.0f}s。"
                )
        else:
            # Dusk, low carried light, and firepit distance unknown.
            if craftable_cnt > 0:
                craft_torch_before_night = True
                risk_level = "caution" if total_s >= SAFE_PORTABLE_LIGHT_SECONDS else "urgent"
                recommended_action = "craft_torch_before_night"
                summary_lines.append(
                    f"黄昏未确认石火坑位置且随身照明仅 {carried_s:.0f}s，入夜前先搓火把（可做 {craftable_cnt} 支）。"
                )
            else:
                risk_level = "urgent"
                need_peer_check = True
                recommended_action = "gather_torch_materials_now"
                summary_lines.append(
                    f"黄昏未确认石火坑且便携照明仅 {carried_s:.0f}s、无火把材料，速采草/树枝或靠拢队友。"
                )

    # ------------------------------------------------------------------
    # Branch E: Surface Day / Unknown Phase
    # ------------------------------------------------------------------
    elif phase == "day":
        if full_moon_lit:
            risk_level = "safe"
            recommended_action = "none"
            summary_lines.append("白天安全，且今晚为地表满月无查理威胁。")
        elif total_s <= 0.0:
            risk_level = "caution"
            recommended_action = "gather_torch_materials"
            summary_lines.append("白天暂无便携照明与火把原料，顺路备齐草×2、树枝×2 以防入夜。")
        else:
            risk_level = "safe"
            recommended_action = "none"
            summary_lines.append(f"白天安全，当前照明总储备约 {total_s:.0f}s。")
    else:
        # Unknown phase: defensive check.
        if not in_light and not has_active and total_s <= 0.0:
            risk_level = "caution"
            recommended_action = "gather_torch_materials"
            summary_lines.append("时段未知且缺少便携照明储备，建议优先备齐火把材料。")
        else:
            risk_level = "safe"
            recommended_action = "none"
            summary_lines.append(f"时段未知，当前照明总储备约 {total_s:.0f}s。")

    # Evaluate peer rescue / assist when needed.
    peer_light_assist = _evaluate_peer_light_assist(
        obs_map,
        peer_obs,
        light_budget,
        is_cave=cave_mode,
        need_rescue=need_peer_check,
    )
    if peer_light_assist:
        summary_lines.append(peer_light_assist["reason"])

    if light_budget["unknown_durability_count"] > 0 and risk_level != "safe":
        summary_lines.append(
            f"注：有 {light_budget['unknown_durability_count']} 件照明耐久未知，已按保守值 50% 折算。"
        )

    return {
        "risk_level": risk_level,
        "charlie_imminent": charlie_imminent,
        "full_moon_lit": full_moon_lit,
        "light_budget": light_budget,
        "distance_to_firepit": distance_to_firepit,
        "return_travel_time_s": return_travel_time_s,
        "firepit_source": firepit_source,
        "must_return_to_firepit": must_return_to_firepit,
        "craft_torch_before_night": craft_torch_before_night,
        "recommended_action": recommended_action,
        "peer_light_assist": peer_light_assist,
        "phase": phase,
        "is_cave": cave_mode,
        "in_light": in_light,
        "time_left_in_phase": time_left_in_phase,
        "summary_lines": summary_lines,
    }


# ---------------------------------------------------------------------------
# 3. Core API: Concise Chinese Brief Formatter (1-3 lines)
# ---------------------------------------------------------------------------


def format_night_brief(plan: Any) -> str:
    """Format a night-safety plan into a concise 1-3 line Chinese brief."""
    if not isinstance(plan, dict) or not plan:
        return "[防查理-未知] 暂无有效夜间照明评估数据。"

    risk = str(plan.get("risk_level") or "safe").strip().lower()
    risk_zh = _RISK_LABELS_ZH.get(risk, risk)
    is_cave = bool(plan.get("is_cave"))
    phase = str(plan.get("phase") or "unknown").strip().lower()
    env_zh = "洞穴" if is_cave else _PHASE_LABELS_ZH.get(phase, "地表")

    budget = _as_dict(plan.get("light_budget"))
    carried_s = float(budget.get("carried_light_s", 0.0)) if _valid_num(budget.get("carried_light_s")) else 0.0
    craftable_cnt = _pos_int(budget.get("craftable_torch_count"))
    total_s = float(budget.get("total_light_s", carried_s)) if _valid_num(budget.get("total_light_s")) else carried_s

    action = str(plan.get("recommended_action") or "none")
    action_zh = _ACTION_LABELS_ZH.get(action, action)

    lines: list[str] = []

    if plan.get("charlie_imminent") is True:
        lines.append(
            f"[防查理-{risk_zh}] {env_zh}无光源，查理即将袭击！建议：{action_zh}（随身光 {carried_s:.0f}s，可搓火把 {craftable_cnt} 支）。"
        )
    elif plan.get("full_moon_lit") is True and not is_cave:
        lines.append(
            f"[防查理-{risk_zh}] {env_zh}满月照耀无需火源，建议：{action_zh}（照明储备 {total_s:.0f}s）。"
        )
    else:
        lines.append(
            f"[防查理-{risk_zh}] {env_zh}照明随身 {carried_s:.0f}s / 总计 {total_s:.0f}s（可搓火把 {craftable_cnt} 支），建议：{action_zh}。"
        )

    # Line 2: Return countdown or cave fuel note (when applicable).
    dist = plan.get("distance_to_firepit")
    travel = plan.get("return_travel_time_s")
    time_left = plan.get("time_left_in_phase")
    if plan.get("must_return_to_firepit") is True and _valid_num(dist):
        travel_txt = f"返程约 {float(travel):.1f}s" if _valid_num(travel) else ""
        left_txt = f"，时段剩余 {float(time_left):.0f}s" if _valid_num(time_left) else ""
        detail = f"（{travel_txt}{left_txt}）" if (travel_txt or left_txt) else ""
        lines.append(f"归营倒计时：距石火坑 {float(dist):.1f}m{detail}，请尽快回火坑。")
    elif plan.get("craft_torch_before_night") is True:
        lines.append(f"备光提醒：入夜前优先制作火把（当前可做 {craftable_cnt} 支），防途中天黑。")
    elif is_cave:
        bulbs = _pos_int(budget.get("lightbulb_count"))
        cave_gear = "已持提灯/矿工帽" if budget.get("has_cave_grade_light") else "缺少提灯/矿工帽"
        lines.append(f"洞穴续航：{cave_gear}，荧光果 {bulbs} 个。")

    # Line 3: Peer assist if available.
    assist = plan.get("peer_light_assist")
    if isinstance(assist, dict) and assist.get("available"):
        reason = assist.get("reason")
        if isinstance(reason, str) and reason.strip():
            lines.append(f"队友支援：{reason.strip()}")

    return "\n".join(lines[:3])
