"""Pure, deterministic, zero-I/O rendezvous and handoff planner for DST-Buddy.

Coordinates material delivery batching, camp-anchor role discipline, hazard-zone
avoidance and emergency starvation/night-light rescues
between a forager buddy and a camp-manager buddy.

Design guarantees:
- Zero file I/O, zero network/model calls, zero side effects.
- Never mutates any input dicts or lists.
- Never violates personal emergency reserves (cutgrass:5, twigs:2, log:2, last
  safe carried meal, last working light source).
- Integrates with ``buddy_household`` member ``available`` accounting to prevent
  double-allocating already-committed stock.
"""
from __future__ import annotations

from collections import Counter
import math
from typing import Any

EMERGENCY_RESERVE: dict[str, int] = {"cutgrass": 5, "twigs": 2, "log": 2}
HANDOFF_CLOSE_RANGE: float = 18.0
HANDOFF_MEDIUM_RANGE: float = 65.0
STARVATION_RATIO: float = 0.20
DEFAULT_HAZARD_RADIUS: float = 12.0

CRITICAL_BLOCKER_ITEMS: frozenset[str] = frozenset(
    {
        "goldnugget",
        "charcoal",
        "gears",
        "silk",
        "transistor",
        "beefalowool",
        "heatrock",
        "livinglog",
        "nitre",
        "redgem",
        "bluegem",
        "walrus_tusk",
    }
)

LIGHT_PREFABS: frozenset[str] = frozenset(
    {"torch", "lantern", "minerhat", "lighter", "molehat"}
)
TRANSFERABLE_LIGHT_PREFABS: tuple[str, ...] = ("torch", "lantern", "minerhat")
TORCH_INGREDIENTS: dict[str, int] = {"cutgrass": 2, "twigs": 2}

# Fallback safe food hunger deltas used ONLY when obs omits the "foods" key
# completely (obs.get("foods") is None). When "foods" is present (even empty),
# only observed safe carried entries from obs["foods"] are trusted.
_SAFE_FALLBACK_FOODS: dict[str, float] = {
    "berries": 9.375,
    "berries_cooked": 12.5,
    "berries_juicy": 12.5,
    "berries_juicy_cooked": 18.75,
    "carrot": 12.5,
    "carrot_cooked": 12.5,
    "cookedmeat": 25.0,
    "cookedsmallmeat": 12.5,
    "meat_dried": 25.0,
    "smallmeat_dried": 12.5,
    "meatballs": 62.5,
    "meaty_stew": 150.0,
    "ratatouille": 25.0,
    "pierogi": 37.5,
    "baconeggs": 75.0,
    "trailmix": 12.5,
    "butterflywings": 9.375,
    "honey": 9.375,
    "fish_cooked": 12.5,
    "drumstick_cooked": 12.5,
    "potato_cooked": 25.0,
    "tomato": 12.5,
    "tomato_cooked": 12.5,
    "corn": 25.0,
    "corn_cooked": 25.0,
    "pumpkin_cooked": 37.5,
    "dragonfruit_cooked": 25.0,
    "watermelon": 12.5,
}

_UNVERIFIED_STATUSES: frozenset[str] = frozenset(
    {"unverified", "guessed", "stale", "missing", "invalid"}
)


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _qty(value: Any) -> int:
    if not _valid_num(value):
        return 0
    count = int(value)
    return count if count > 0 else 0


def _clean_counts(mapping: Any) -> dict[str, int]:
    if not isinstance(mapping, dict):
        return {}
    out: dict[str, int] = {}
    for key, val in mapping.items():
        if isinstance(key, str) and key:
            qty = _qty(val)
            if qty > 0:
                out[key] = qty
    return out


def _extract_xy(point: Any) -> tuple[float, float] | None:
    if not isinstance(point, dict):
        return None
    x = point.get("x")
    z = point.get("z")
    if not (_valid_num(x) and _valid_num(z)):
        return None
    return (float(x), float(z))


def _is_verified_point(point: Any) -> bool:
    if not isinstance(point, dict):
        return False
    if point.get("verified") is False:
        return False
    status = point.get("status")
    if isinstance(status, str) and status.lower() in _UNVERIFIED_STATUSES:
        return False
    return _extract_xy(point) is not None


def distance_2d(pos_a: Any, pos_b: Any) -> float | None:
    """Safe Euclidean distance on {'x': ..., 'z': ...} dicts; None on invalid coords."""
    a = _extract_xy(pos_a)
    b = _extract_xy(pos_b)
    if a is None or b is None:
        return None
    return math.hypot(a[0] - b[0], a[1] - b[1])


def allocatable_inventory(
    inventory: dict[str, int] | None,
    *,
    committed: dict[str, int] | None = None,
    emergency_reserve: dict[str, int] | None = EMERGENCY_RESERVE,
) -> dict[str, int]:
    """Compute transferable stock: max(0, stock - emergency_reserve - committed)."""
    stock = Counter(_clean_counts(inventory))
    reserve = emergency_reserve or {}
    held = committed or {}
    out: dict[str, int] = {}
    for prefab, count in stock.items():
        keep_n = _qty(reserve.get(prefab, 0))
        held_n = _qty(held.get(prefab, 0))
        avail = count - keep_n - held_n
        if avail > 0:
            out[prefab] = avail
    return out


def _obs_buddy(obs: Any) -> dict[str, Any]:
    return _as_dict(_as_dict(obs).get("buddy"))


def _obs_pos(obs: Any) -> dict[str, float] | None:
    b = _obs_buddy(obs)
    xy = _extract_xy(b.get("position"))
    if xy is None:
        xy = _extract_xy(_as_dict(obs).get("position"))
    if xy is None:
        return None
    return {"x": xy[0], "z": xy[1]}


def _obs_inventory(obs: Any) -> Counter[str]:
    return Counter(_clean_counts(_obs_buddy(obs).get("inventory")))


def _obs_has_inventory_field(obs: Any) -> bool:
    b = _obs_buddy(obs)
    return "inventory" in b and isinstance(b.get("inventory"), (dict, list))


def _is_dead(obs: Any) -> bool:
    return bool(_obs_buddy(obs).get("dead"))


def _is_threat(obs: Any) -> bool:
    o = _as_dict(obs)
    if o.get("escape"):
        return True
    for enemy in _as_list(o.get("enemies")):
        if not isinstance(enemy, dict):
            continue
        if enemy.get("targeting_buddy"):
            return True
        if enemy.get("hostile"):
            dist = enemy.get("distance", 0)
            if _valid_num(dist) and float(dist) < 10.0:
                return True
    return False


def _is_thermal_danger(obs: Any) -> bool:
    b = _obs_buddy(obs)
    return bool(b.get("freezing") or b.get("overheating"))


def _hunger_ratio(obs: Any) -> tuple[float | None, float | None, float | None]:
    b = _obs_buddy(obs)
    h = b.get("hunger")
    hm = b.get("hunger_max")
    if _valid_num(h) and _valid_num(hm) and float(hm) > 0:
        return (float(h) / float(hm), float(h), float(hm))
    return (None, None, None)


def _safe_carried_foods(obs: Any, inventory: Counter[str]) -> dict[str, float]:
    """Return {prefab: hunger_delta} for safe carried non-seed foods.

    Matches buddy_household._edible when obs['foods'] is provided.
    """
    o = _as_dict(obs)
    raw_foods = o.get("foods")
    foods: dict[str, float] = {}
    if isinstance(raw_foods, list):
        for entry in raw_foods:
            if not isinstance(entry, dict):
                continue
            name = entry.get("prefab")
            if not isinstance(name, str) or not name or "seeds" in name:
                continue
            if inventory.get(name, 0) <= 0:
                continue
            hd = entry.get("hunger_delta")
            hl = entry.get("health_delta")
            sn = entry.get("sanity_delta")
            if (
                _valid_num(hd)
                and float(hd) > 0
                and _valid_num(hl)
                and float(hl) >= 0
                and _valid_num(sn)
                and float(sn) >= 0
            ):
                foods[name] = float(hd)
        return foods

    if raw_foods is None:
        for prefab, qty in inventory.items():
            if qty > 0 and prefab in _SAFE_FALLBACK_FOODS:
                foods[prefab] = _SAFE_FALLBACK_FOODS[prefab]
    return foods


def _best_snack_prefab(foods: dict[str, float], counts: dict[str, int] | Counter[str]) -> str | None:
    candidates = [p for p in foods if counts.get(p, 0) > 0]
    if not candidates:
        return None
    # Highest hunger_delta first, tie-break alphabetically for determinism.
    return max(candidates, key=lambda p: (foods[p], p))


def _working_equipped_lights(obs: Any) -> set[str]:
    out: set[str] = set()
    for eq in _as_list(_as_dict(obs).get("equipment")):
        if not isinstance(eq, dict):
            continue
        prefab = eq.get("prefab")
        if not isinstance(prefab, str) or prefab not in LIGHT_PREFABS:
            continue
        if eq.get("usable") is False:
            continue
        if eq.get("equipped") or eq.get("usable"):
            out.add(prefab)
    return out


def _has_working_light(obs: Any, inventory: Counter[str]) -> bool:
    if any(inventory.get(p, 0) > 0 for p in LIGHT_PREFABS):
        return True
    return bool(_working_equipped_lights(obs))


def _torch_recipe_costs(obs: Any) -> dict[str, int]:
    recipes = _as_dict(_as_dict(obs).get("recipes"))
    torch_rec = _as_dict(recipes.get("torch"))
    ingredients = _as_list(torch_rec.get("ingredients"))
    if ingredients:
        parsed: dict[str, int] = {}
        for item in ingredients:
            if isinstance(item, dict):
                prefab = item.get("prefab")
                cnt = _qty(item.get("count"))
                if isinstance(prefab, str) and prefab and cnt > 0:
                    parsed[prefab] = parsed.get(prefab, 0) + cnt
        if parsed:
            return parsed
    return dict(TORCH_INGREDIENTS)


def _can_craft_torch(obs: Any, inventory: Counter[str]) -> bool:
    costs = _torch_recipe_costs(obs)
    return all(inventory.get(prefab, 0) >= need for prefab, need in costs.items())


def _world_phase(primary_obs: Any, fallback_obs: Any) -> str | None:
    for obs in (primary_obs, fallback_obs):
        phase = _as_dict(_as_dict(obs).get("world")).get("phase")
        if isinstance(phase, str) and phase:
            return phase.lower()
    return None


def _member_surplus(
    obs: Any,
    slot: str,
    household: Any,
) -> dict[str, int]:
    """Compute transferable stock for a buddy without violating reserves or commitments."""
    inv = _obs_inventory(obs)
    raw = allocatable_inventory(dict(inv), emergency_reserve=EMERGENCY_RESERVE)

    # Protect the buddy's own last safe emergency meal.
    foods = _safe_carried_foods(obs, inv)
    snack = _best_snack_prefab(foods, raw)
    if snack is not None:
        raw[snack] -= 1
        if raw[snack] <= 0:
            raw.pop(snack, None)

    members = _as_dict(_as_dict(household).get("members"))
    if slot in members and isinstance(members.get(slot), dict):
        member = members[slot]
        if member.get("verified") is False:
            return {}
        if isinstance(member.get("available"), dict):
            hh_avail = _clean_counts(member.get("available"))
            if _obs_has_inventory_field(obs):
                return {
                    k: min(hh_avail[k], raw[k])
                    for k in sorted(hh_avail)
                    if k in raw and min(hh_avail[k], raw[k]) > 0
                }
            return hh_avail
    return raw


def _has_pending_recheck(household: Any, slots: tuple[str, ...]) -> bool:
    transfers = _as_list(_as_dict(household).get("transfers"))
    for tr in transfers:
        if not isinstance(tr, dict) or not tr.get("recheck"):
            continue
        if tr.get("sender") in slots or tr.get("recipient") in slots:
            return True
    return False


def _parse_hazard_zones(hazard_zones: Any) -> list[tuple[float, float, float]]:
    if not isinstance(hazard_zones, (list, tuple)):
        return []
    parsed: list[tuple[float, float, float]] = []
    for zone in hazard_zones:
        if not isinstance(zone, dict):
            continue
        xy = _extract_xy(zone)
        if xy is None:
            xy = _extract_xy(zone.get("position"))
        if xy is None:
            continue
        raw_r = zone.get("radius", zone.get("r", DEFAULT_HAZARD_RADIUS))
        if not _valid_num(raw_r) or float(raw_r) <= 0:
            continue
        parsed.append((xy[0], xy[1], float(raw_r)))
    return parsed


def _point_in_hazards(point: dict[str, float], zones: list[tuple[float, float, float]]) -> bool:
    px, pz = point["x"], point["z"]
    return any(math.hypot(px - hx, pz - hz) <= hr for hx, hz, hr in zones)


def _compute_safe_offset(
    forager_pos: dict[str, float] | None,
    manager_pos: dict[str, float] | None,
    fallback_point: dict[str, float],
    zones: list[tuple[float, float, float]],
) -> dict[str, Any]:
    """Compute a deterministic safe offset point outside all hazard zones."""
    if forager_pos and manager_pos:
        base_x = 0.5 * (forager_pos["x"] + manager_pos["x"])
        base_z = 0.5 * (forager_pos["z"] + manager_pos["z"])
    else:
        base_x = fallback_point["x"]
        base_z = fallback_point["z"]

    if not _point_in_hazards({"x": base_x, "z": base_z}, zones):
        return {"kind": "safe_offset", "x": round(base_x, 2), "z": round(base_z, 2)}

    # Push outward from the nearest hazard zone along 8 deterministic headings.
    nearest = min(zones, key=lambda z: math.hypot(base_x - z[0], base_z - z[1]))
    hx, hz, hr = nearest
    dx = base_x - hx
    dz = base_z - hz
    norm = math.hypot(dx, dz)
    base_angle = math.atan2(dz, dx) if norm > 1e-6 else 0.0

    max_r = max((z[2] for z in zones), default=hr)
    for extra in (6.0, 12.0, 20.0, 32.0, 48.0):
        step_dist = hr + extra
        for idx in range(8):
            angle = base_angle + idx * (math.pi / 4.0)
            cx = hx + math.cos(angle) * step_dist
            cz = hz + math.sin(angle) * step_dist
            if not _point_in_hazards({"x": cx, "z": cz}, zones):
                return {"kind": "safe_offset", "x": round(cx, 2), "z": round(cz, 2)}

    # Guaranteed escape past outer bounding circle of all hazard zones.
    far_dist = max_r + 64.0
    cx = hx + math.cos(base_angle) * far_dist
    cz = hz + math.sin(base_angle) * far_dist
    return {"kind": "safe_offset", "x": round(cx, 2), "z": round(cz, 2)}


def _extract_anchor_from_obs(obs_list: tuple[Any, ...], key: str) -> dict[str, Any] | None:
    for obs in obs_list:
        places = _as_dict(_as_dict(obs).get("places"))
        candidate = places.get(key)
        if _is_verified_point(candidate):
            xy = _extract_xy(candidate)
            if xy is not None:
                return {"x": xy[0], "z": xy[1]}
    return None


def _select_meeting_point(
    *,
    camp_anchor: Any,
    portal: Any,
    forager_obs: Any,
    manager_obs: Any,
    zones: list[tuple[float, float, float]],
    prefer_receiver_pos: dict[str, float] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Select safest valid meeting point.

    Returns ``(meeting_point, all_primary_hazardous)``.
    """
    candidates: list[tuple[str, dict[str, float]]] = []

    if prefer_receiver_pos is not None:
        candidates.append(("receiver_position", prefer_receiver_pos))

    if camp_anchor is not None:
        if _is_verified_point(camp_anchor):
            xy = _extract_xy(camp_anchor)
            if xy is not None:
                candidates.append(("camp_anchor", {"x": xy[0], "z": xy[1]}))
    else:
        obs_home = _extract_anchor_from_obs((manager_obs, forager_obs), "home")
        if obs_home is not None:
            candidates.append(("camp_anchor", obs_home))

    manager_pos = _obs_pos(manager_obs)
    if manager_pos is not None:
        candidates.append(("manager_position", manager_pos))

    if portal is not None:
        if _is_verified_point(portal):
            xy = _extract_xy(portal)
            if xy is not None:
                candidates.append(("portal", {"x": xy[0], "z": xy[1]}))
    else:
        obs_portal = _extract_anchor_from_obs((manager_obs, forager_obs), "portal")
        if obs_portal is not None:
            candidates.append(("portal", obs_portal))

    if not candidates:
        return (None, False)

    for kind, pos in candidates:
        if not _point_in_hazards(pos, zones):
            return ({"kind": kind, "x": pos["x"], "z": pos["z"]}, False)

    # All primary candidates are currently inside hazard zones.
    safe_offset = _compute_safe_offset(
        _obs_pos(forager_obs),
        manager_pos,
        candidates[0][1],
        zones,
    )
    return (safe_offset, True)


def _plan_starvation_rescue(
    receiver_obs: Any,
    rescuer_obs: Any,
    *,
    receiver_slot: str,
    rescuer_slot: str,
    household: Any,
) -> dict[str, int] | None:
    """Return food deliverables if receiver is starving and rescuer has spare safe food."""
    ratio, hunger, hunger_max = _hunger_ratio(receiver_obs)
    if ratio is None or ratio > STARVATION_RATIO:
        return None
    recv_inv = _obs_inventory(receiver_obs)
    if _safe_carried_foods(receiver_obs, recv_inv):
        return None

    # Do not drain a rescuer who is also near starvation.
    rescuer_ratio, _, _ = _hunger_ratio(rescuer_obs)
    if rescuer_ratio is not None and rescuer_ratio <= STARVATION_RATIO:
        return None

    rescuer_inv = _obs_inventory(rescuer_obs)
    rescuer_foods = _safe_carried_foods(rescuer_obs, rescuer_inv)
    if not rescuer_foods:
        return None

    surplus = _member_surplus(rescuer_obs, rescuer_slot, household)
    spare_foods = {
        prefab: surplus[prefab]
        for prefab in rescuer_foods
        if surplus.get(prefab, 0) > 0
    }
    if not spare_foods:
        return None

    assert hunger is not None and hunger_max is not None
    target_hunger = max(40.0, 0.60 * hunger_max - hunger)
    deliverables: dict[str, int] = {}
    remaining = target_hunger

    ordered = sorted(
        spare_foods.keys(),
        key=lambda p: (-rescuer_foods[p], p),
    )
    for prefab in ordered:
        if remaining <= 0 and deliverables:
            break
        delta = rescuer_foods[prefab]
        avail = spare_foods[prefab]
        need_qty = max(1, int(math.ceil(remaining / delta)))
        take = min(avail, need_qty)
        if take > 0:
            deliverables[prefab] = take
            remaining -= take * delta

    return deliverables if deliverables else None


def _plan_night_light_rescue(
    receiver_obs: Any,
    rescuer_obs: Any,
    *,
    receiver_slot: str,
    rescuer_slot: str,
    household: Any,
) -> dict[str, int] | None:
    """Return light/torch-material deliverables if receiver lacks night light and rescuer can help."""
    phase = _world_phase(receiver_obs, rescuer_obs)
    if phase not in ("dusk", "night"):
        return None

    recv_inv = _obs_inventory(receiver_obs)
    if _has_working_light(receiver_obs, recv_inv) or _can_craft_torch(receiver_obs, recv_inv):
        return None

    rescuer_inv = _obs_inventory(rescuer_obs)
    if not _has_working_light(rescuer_obs, rescuer_inv) and not _can_craft_torch(rescuer_obs, rescuer_inv):
        return None

    surplus = _member_surplus(rescuer_obs, rescuer_slot, household)
    equipped_lights = _working_equipped_lights(rescuer_obs)

    # Prefer transferring a spare finished light (torch > lantern > minerhat),
    # while ALWAYS keeping at least 1 working light for the rescuer.
    total_inv_lights = sum(rescuer_inv.get(p, 0) for p in LIGHT_PREFABS)
    total_lights = total_inv_lights + len(equipped_lights)
    if total_lights >= 2:
        for prefab in TRANSFERABLE_LIGHT_PREFABS:
            if surplus.get(prefab, 0) >= 1 and rescuer_inv.get(prefab, 0) >= 1:
                return {prefab: 1}

    # Otherwise check if rescuer can supply missing torch ingredients above reserve.
    torch_costs = _torch_recipe_costs(receiver_obs)
    missing: dict[str, int] = {}
    for prefab, req in torch_costs.items():
        gap = max(0, req - recv_inv.get(prefab, 0))
        if gap > 0:
            missing[prefab] = gap

    if missing and all(surplus.get(k, 0) >= v for k, v in missing.items()):
        return {k: missing[k] for k in sorted(missing)}

    return None


def _format_items_zh(items: dict[str, int]) -> str:
    if not items:
        return "无"
    return "、".join(f"{k}×{v}" for k, v in sorted(items.items()))


def _build_summary_lines(
    *,
    mode: str,
    mover_slot: str | None,
    receiver_slot: str | None,
    separation: float | None,
    meeting_point: dict[str, Any] | None,
    deliverables: dict[str, int],
    emergency_type: str | None,
    reason: str,
    recovery: str,
) -> list[str]:
    dist_txt = f"{separation:.1f}" if separation is not None else "未知"
    point_txt = (
        f"{meeting_point['kind']}({meeting_point['x']:.1f}, {meeting_point['z']:.1f})"
        if isinstance(meeting_point, dict)
        and _valid_num(meeting_point.get("x"))
        and _valid_num(meeting_point.get("z"))
        else "无安全会合点"
    )
    lines: list[str] = []
    if mode == "emergency_rescue":
        em_label = "断粮急救" if emergency_type == "starvation" else "夜间照明急救"
        lines.append(
            f"【{em_label}】{mover_slot} 立即向 {receiver_slot} 递送 {_format_items_zh(deliverables)}（间距 {dist_txt}，会合点 {point_txt}）。"
        )
    elif mode == "material_handoff":
        lines.append(
            f"【物资交接】{mover_slot} 携 {_format_items_zh(deliverables)} 返回 {point_txt} 交付 {receiver_slot}（间距 {dist_txt}）。"
        )
    elif mode == "keep_gathering":
        lines.append(
            f"【继续采集】暂不长途往返（间距 {dist_txt}，原因：{reason}），{recovery}"
        )
    elif mode == "defer_hazardous_handoff":
        lines.append(
            f"【危险暂缓交接】主会合点位于危险区内（间距 {dist_txt}，备选安全点 {point_txt}），{recovery}"
        )
    else:
        lines.append(
            f"【暂缓交接】当前不发起交接（间距 {dist_txt}，原因：{reason}），{recovery}"
        )

    return lines[:3]


def _make_plan(
    *,
    mode: str,
    mover_slot: str | None,
    receiver_slot: str | None,
    separation: float | None,
    meeting_point: dict[str, Any] | None,
    deliverables: dict[str, int],
    emergency_type: str | None,
    reason: str,
    recovery: str,
) -> dict[str, Any]:
    clean_deliv = {k: int(v) for k, v in sorted(deliverables.items()) if int(v) > 0}
    summary_lines = _build_summary_lines(
        mode=mode,
        mover_slot=mover_slot,
        receiver_slot=receiver_slot,
        separation=separation,
        meeting_point=meeting_point,
        deliverables=clean_deliv,
        emergency_type=emergency_type,
        reason=reason,
        recovery=recovery,
    )
    return {
        "mode": mode,
        "mover_slot": mover_slot,
        "receiver_slot": receiver_slot,
        "separation": separation,
        "drift_warning": False,  # Compatibility field. Distance alone never requests recall.
        "meeting_point": meeting_point,
        "deliverables": clean_deliv,
        "emergency_type": emergency_type,
        "reason": reason,
        "recovery": recovery,
        "summary_lines": summary_lines,
    }


def plan_rendezvous(
    forager_obs: Any,
    manager_obs: Any,
    *,
    household: Any = None,
    camp_anchor: Any = None,
    portal: Any = None,
    needed_items: Any = None,
    hazard_zones: Any = None,
    peer_disconnected: bool = False,
    forager_slot: str = "buddy1",
    manager_slot: str = "buddy2",
) -> dict[str, Any]:
    """Plan whether and how the two buddies should rendezvous and hand off items."""
    forager_pos = _obs_pos(forager_obs)
    manager_pos = _obs_pos(manager_obs)
    separation = distance_2d(forager_pos, manager_pos)
    zones = _parse_hazard_zones(hazard_zones)

    # 1. Hard Abort / Defer Guards (never dispatch a doomed handoff).
    if peer_disconnected:
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="peer_disconnected",
            recovery="等待队友重新连接并刷新观测后再安排交接。",
        )

    if _is_dead(forager_obs) or _is_dead(manager_obs):
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="buddy_dead",
            recovery="有伙伴阵亡，先按世界规则复活并恢复基础生存状态。",
        )

    if _is_threat(forager_obs) or _is_threat(manager_obs):
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="active_combat_or_escape",
            recovery="存在敌对威胁或撤离状态，先脱离危险后再复查交接。",
        )

    if _is_thermal_danger(forager_obs) or _is_thermal_danger(manager_obs):
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="thermal_emergency",
            recovery="有伙伴处于过冷或过热状态，先恢复安全体温后再交接。",
        )

    # 2. Emergency Rescue Detection (Highest Priority, bypasses batching threshold).
    rescue_checks = (
        ("starvation", _plan_starvation_rescue, forager_obs, manager_obs, forager_slot, manager_slot),
        ("starvation", _plan_starvation_rescue, manager_obs, forager_obs, manager_slot, forager_slot),
        ("night_light", _plan_night_light_rescue, forager_obs, manager_obs, forager_slot, manager_slot),
        ("night_light", _plan_night_light_rescue, manager_obs, forager_obs, manager_slot, forager_slot),
    )
    for em_type, checker, recv_obs, resc_obs, recv_slot, resc_slot in rescue_checks:
        rescue_items = checker(
            recv_obs,
            resc_obs,
            receiver_slot=recv_slot,
            rescuer_slot=resc_slot,
            household=household,
        )
        if not rescue_items:
            continue

        prefer_pos = forager_pos if recv_slot == forager_slot else None
        meeting_point, all_hazardous = _select_meeting_point(
            camp_anchor=camp_anchor,
            portal=portal,
            forager_obs=forager_obs,
            manager_obs=manager_obs,
            zones=zones,
            prefer_receiver_pos=prefer_pos,
        )
        if all_hazardous:
            return _make_plan(
                mode="defer_hazardous_handoff",
                mover_slot=None,
                receiver_slot=None,
                separation=separation,
                meeting_point=meeting_point,
                deliverables={},
                emergency_type=em_type,
                reason="meeting_point_hazardous",
                recovery="所有主会合点均在危险区内，先向安全偏移点靠拢待危险消除后立即急救交接。",
            )
        if meeting_point is None:
            return _make_plan(
                mode="defer",
                mover_slot=None,
                receiver_slot=None,
                separation=separation,
                meeting_point=None,
                deliverables={},
                emergency_type=em_type,
                reason="missing_coordinates",
                recovery="缺少有效坐标，等待位置观测更新后立即执行急救交接。",
            )

        reason = "starvation_rescue" if em_type == "starvation" else "night_light_rescue"
        recovery = (
            "救援方直接送达口粮并保留自身最后一份应急食物。"
            if em_type == "starvation"
            else "救援方直接送达备用照明或火把材料并保留自身照明。"
        )
        return _make_plan(
            mode="emergency_rescue",
            mover_slot=resc_slot,
            receiver_slot=recv_slot,
            separation=separation,
            meeting_point=meeting_point,
            deliverables=rescue_items,
            emergency_type=em_type,
            reason=reason,
            recovery=recovery,
        )

    # 3. Secondary Sync / Night Darkness Guards for normal handoff.
    if _has_pending_recheck(household, (forager_slot, manager_slot)):
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="pending_transfer_recheck",
            recovery="已有待核实交接，先复查双方背包再发起新交接。",
        )

    phase = _world_phase(forager_obs, manager_obs)
    if phase == "night" and (
        _obs_buddy(forager_obs).get("in_light") is False
        or _obs_buddy(manager_obs).get("in_light") is False
    ):
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="darkness_danger",
            recovery="夜间有伙伴处于黑暗中，先恢复照明再安排物资交接。",
        )

    # 4. Material Delivery Batching (Role discipline: forager returns to camp/manager).
    clean_needed = _clean_counts(needed_items)
    meeting_point, all_hazardous = _select_meeting_point(
        camp_anchor=camp_anchor,
        portal=portal,
        forager_obs=forager_obs,
        manager_obs=manager_obs,
        zones=zones,
        prefer_receiver_pos=None,
    )

    if not clean_needed:
        return _make_plan(
            mode="keep_gathering",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None if all_hazardous else meeting_point,
            deliverables={},
            emergency_type=None,
            reason="no_needed_items",
            recovery="当前无明确营地缺料清单，按分工继续就地采集或营地建设。",
        )

    forager_surplus = _member_surplus(forager_obs, forager_slot, household)
    deliverables = {
        prefab: min(forager_surplus[prefab], need)
        for prefab, need in sorted(clean_needed.items())
        if forager_surplus.get(prefab, 0) > 0
    }
    if not deliverables:
        return _make_plan(
            mode="keep_gathering",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None if all_hazardous else meeting_point,
            deliverables={},
            emergency_type=None,
            reason="no_transferable_surplus",
            recovery="扣除个人应急自留与已占用库存后暂无可交接余量，继续就近采集。",
        )

    if all_hazardous:
        return _make_plan(
            mode="defer_hazardous_handoff",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=meeting_point,
            deliverables={},
            emergency_type=None,
            reason="meeting_point_hazardous",
            recovery="营地锚点、营地管家位置及出生门均在危险区内，暂缓交接并避开危险区。",
        )

    if meeting_point is None:
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=None,
            deliverables={},
            emergency_type=None,
            reason="missing_coordinates",
            recovery="缺少有效会合点坐标，等待位置观测刷新后再安排交接。",
        )

    travel_dist = distance_2d(forager_pos, meeting_point)
    if travel_dist is None:
        return _make_plan(
            mode="defer",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=meeting_point,
            deliverables={},
            emergency_type=None,
            reason="missing_coordinates",
            recovery="缺少采集员有效坐标，等待观测刷新后再判断是否返营交接。",
        )

    total_needed = sum(clean_needed.values())
    deliverable_units = sum(deliverables.values())
    coverage_ratio = deliverable_units / float(total_needed)
    completes_full_need = all(
        deliverables.get(k, 0) >= n for k, n in clean_needed.items()
    )
    completes_critical_blocker = any(
        k in CRITICAL_BLOCKER_ITEMS and deliverables.get(k, 0) >= clean_needed[k]
        for k in deliverables
    )

    should_handoff = False
    handoff_reason = "batch_threshold_not_met"
    if travel_dist <= HANDOFF_CLOSE_RANGE:
        if deliverable_units >= 1:
            should_handoff = True
            handoff_reason = "close_range_handoff"
    elif travel_dist <= HANDOFF_MEDIUM_RANGE:
        if coverage_ratio >= 0.5 or deliverable_units >= 3 or completes_critical_blocker:
            should_handoff = True
            handoff_reason = (
                "critical_blocker_ready"
                if completes_critical_blocker and coverage_ratio < 0.5 and deliverable_units < 3
                else "medium_batch_ready"
            )
    else:
        if (
            coverage_ratio >= 0.75
            or deliverable_units >= 5
            or completes_full_need
            or completes_critical_blocker
        ):
            should_handoff = True
            if completes_full_need:
                handoff_reason = "full_batch_ready"
            elif completes_critical_blocker:
                handoff_reason = "critical_blocker_ready"
            else:
                handoff_reason = "far_batch_ready"

    if not should_handoff:
        return _make_plan(
            mode="keep_gathering",
            mover_slot=None,
            receiver_slot=None,
            separation=separation,
            meeting_point=meeting_point,
            deliverables={},
            emergency_type=None,
            reason="batch_threshold_not_met",
            recovery=f"当前可交接仅 {deliverable_units}/{total_needed} 件，先就近补齐整批物资再返营，避免空跑。",
        )

    return _make_plan(
        mode="material_handoff",
        mover_slot=forager_slot,
        receiver_slot=manager_slot,
        separation=separation,
        meeting_point=meeting_point,
        deliverables=deliverables,
        emergency_type=None,
        reason=handoff_reason,
        recovery="由采集员返回营地锚点或管家附近完成交接，不拉走营地管家。",
    )


def format_rendezvous_brief(plan: Any) -> str:
    """Format a rendezvous plan dict into a concise 1-3 line Chinese prompt brief."""
    if not isinstance(plan, dict):
        return "【会合规划】当前无有效交接计划。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [line.strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    mode = str(plan.get("mode") or "unknown")
    reason = str(plan.get("reason") or "unspecified")
    sep = plan.get("separation")
    dist_txt = f"{float(sep):.1f}" if _valid_num(sep) else "未知"
    mover = plan.get("mover_slot")
    receiver = plan.get("receiver_slot")
    deliverables = _clean_counts(plan.get("deliverables"))
    recovery = str(plan.get("recovery") or "").strip()

    lines: list[str] = []
    if mode in ("material_handoff", "emergency_rescue") and mover and receiver:
        tag = "紧急救援" if mode == "emergency_rescue" else "物资交接"
        lines.append(
            f"【{tag}】{mover} -> {receiver} 交付 {_format_items_zh(deliverables)}（间距 {dist_txt}）。"
        )
    else:
        lines.append(f"【会合状态:{mode}】原因：{reason}（间距 {dist_txt}）。")

    if recovery:
        lines.append(f"建议：{recovery}")

    return "\n".join(lines[:3])
