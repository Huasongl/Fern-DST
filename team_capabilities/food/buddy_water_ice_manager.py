"""Pure winter ice mining, icebox preservation, and summer flingomatic/water budget manager.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy helper for DST-Buddy:
- Authentic DST ice & water economics:
  - ``FIRESUPPRESSOR_ICE_COST = 15`` (Ice Flingomatic) and ``ICEHAT_ICE_COST = 10`` (Ice Cube).
  - Winter: targets ``>= 30`` verified ice (15 for ``firesuppressor`` + 15 for summer cooling,
    recipes, and backup), requiring ``pickaxe`` or ``goldenpickaxe`` to mine ``rock_ice`` glaciers.
  - Spring: flags carried ice outside an ``icebox`` as ``melt_risk=True`` and prioritizes moving
    it into a verified ``icebox`` (where ``ice`` NEVER spoils) before glaciers melt in late spring
    (``remaining_days <= 5``).
  - Summer: enforces strict ice rationing — prioritizes building ``firesuppressor`` (15 ice) if
    unbuilt, otherwise reserves ice strictly for emergency cooling (``watermelonicle``,
    ``icecream``, ``icehat``) and NEVER wastes scarce ice as cheap crockpot filler.
- Authentic DST freshwater pond & wateringcan rules:
  - Winter: surface ponds are frozen (``pond_status = "frozen"``) -> blocks wasting time refilling
    ``wateringcan`` / ``premiumwateringcan`` or crafting extra cans.
  - Autumn / Spring / Summer: ``pond_status = "available"`` when a freshwater pond landmark or
    ``farm_fill`` option is observed, else ``"unverified"``; tracks empty vs filled cans.
- Strict container honesty:
  - ``icebox_ice`` counts ONLY verified ``icebox`` containers with ``contents_known=True`` and
    ``items_complete=True``; unverified chests/iceboxes are never assumed to contain ice.
"""
from __future__ import annotations

import math
from typing import Any

FIRESUPPRESSOR_ICE_COST: int = 15
ICEHAT_ICE_COST: int = 10
SUMMER_COOLING_ICE_RESERVE: int = 15
WINTER_ICE_TARGET: int = FIRESUPPRESSOR_ICE_COST + SUMMER_COOLING_ICE_RESERVE  # 30
LATE_SPRING_MELT_DAYS: float = 5.0

PICKAXE_PREFABS: tuple[str, ...] = ("goldenpickaxe", "pickaxe")
WATERINGCAN_PREFABS: tuple[str, ...] = ("premiumwateringcan", "wateringcan")
SUMMER_COOLING_RECIPES: tuple[str, ...] = ("watermelonicle", "icecream", "icehat")

GLACIER_PREFABS: frozenset[str] = frozenset({"rock_ice", "glacier"})
FRESHWATER_POND_PREFABS: frozenset[str] = frozenset({"pond", "pond_mos", "freshwater_pond"})
VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})

_SEASON_LABELS_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
    "unknown": "未知季节",
}

_POND_LABELS_ZH: dict[str, str] = {
    "frozen": "冬季结冰",
    "available": "淡水塘可用",
    "unverified": "淡水塘未核验",
}

_WATER_FIELDS: tuple[str, ...] = (
    "water",
    "water_percent",
    "fill_percent",
    "finiteuses",
    "uses",
    "percent",
    "durability",
)


def _valid_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _nonneg_float(value: Any) -> float | None:
    if _valid_number(value) and value >= 0:
        return float(value)
    return None


def _positive_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value > 0 and value.is_integer():
        return int(value)
    return 0


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _norm_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned if cleaned else None
    return None


def _is_dead_obs(obs: dict[str, Any]) -> bool:
    buddy = _as_dict(obs.get("buddy"))
    return buddy.get("dead") is True


def _extract_inventory_counts(obs: dict[str, Any]) -> dict[str, int]:
    """Extract sanitized ``{prefab: count}`` from an observation without mutating input."""
    if not obs or _is_dead_obs(obs):
        return {}
    buddy = _as_dict(obs.get("buddy"))
    raw_inv = buddy.get("inventory")
    if raw_inv is None:
        raw_inv = obs.get("inventory")

    counts: dict[str, int] = {}

    def _add(prefab_raw: Any, qty_raw: Any) -> None:
        prefab = _norm_str(prefab_raw)
        qty = _positive_int(qty_raw)
        if prefab and qty > 0:
            counts[prefab] = counts.get(prefab, 0) + qty

    if isinstance(raw_inv, dict):
        if ("items" in raw_inv or "equipped" in raw_inv) and (
            isinstance(raw_inv.get("items"), list) or isinstance(raw_inv.get("equipped"), list)
        ):
            for group in ("items", "equipped"):
                for entry in _as_list(raw_inv.get(group)):
                    if isinstance(entry, dict):
                        _add(entry.get("prefab"), entry.get("count", 1))
                    elif isinstance(entry, str):
                        _add(entry, 1)
            return counts
        for prefab_raw, qty_raw in raw_inv.items():
            _add(prefab_raw, qty_raw)
        return counts

    if isinstance(raw_inv, list):
        for entry in raw_inv:
            if isinstance(entry, dict):
                _add(entry.get("prefab"), entry.get("count", 1))
            elif isinstance(entry, str):
                _add(entry, 1)
    return counts


def _extract_equipment_entries(obs: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect equipment/item detail dicts from ``equipment``, ``buddy.equipped``, and list inventories."""
    if not obs or _is_dead_obs(obs):
        return []
    entries: list[dict[str, Any]] = []

    def _ingest(raw: Any) -> None:
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    prefab = _norm_str(item.get("prefab"))
                    if prefab:
                        entries.append(item)
                elif isinstance(item, str):
                    prefab = _norm_str(item)
                    if prefab:
                        entries.append({"prefab": prefab})
        elif isinstance(raw, dict):
            for val in raw.values():
                if isinstance(val, dict):
                    prefab = _norm_str(val.get("prefab"))
                    if prefab:
                        entries.append(val)
                elif isinstance(val, str):
                    prefab = _norm_str(val)
                    if prefab:
                        entries.append({"prefab": prefab})

    _ingest(obs.get("equipment"))
    buddy = _as_dict(obs.get("buddy"))
    _ingest(buddy.get("equipped"))

    raw_inv = buddy.get("inventory")
    if isinstance(raw_inv, dict) and (
        isinstance(raw_inv.get("items"), list) or isinstance(raw_inv.get("equipped"), list)
    ):
        _ingest(raw_inv.get("items"))
        _ingest(raw_inv.get("equipped"))
    elif isinstance(raw_inv, list):
        _ingest(raw_inv)

    return entries


def _resolve_season_and_days(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    season_arg: Any,
    remaining_days_arg: Any,
) -> tuple[str, float | None]:
    resolved_season: str | None = None
    norm_arg = _norm_str(season_arg)
    if norm_arg in VALID_SEASONS:
        resolved_season = norm_arg
    else:
        for src in (obs, peer_obs):
            world = _as_dict(src.get("world"))
            candidate = _norm_str(world.get("season"))
            if candidate in VALID_SEASONS:
                resolved_season = candidate
                break

    resolved_days = _nonneg_float(remaining_days_arg)
    if resolved_days is None:
        for src in (obs, peer_obs):
            world = _as_dict(src.get("world"))
            for key in ("remaining_days_in_season", "remaining_days"):
                val = _nonneg_float(world.get(key))
                if val is not None:
                    resolved_days = val
                    break
            if resolved_days is not None:
                break

    return resolved_season or "unknown", resolved_days


def _ingest_fixtures(raw: Any, found: set[str]) -> None:
    if isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            if isinstance(item, str):
                prefab = _norm_str(item)
                if prefab:
                    found.add(prefab)
            elif isinstance(item, dict):
                prefab = _norm_str(item.get("prefab") or item.get("name"))
                status = item.get("status")
                status_ok = (
                    status is None
                    or status is True
                    or _norm_str(status) in ("observed", "present", "built", "ready")
                )
                if prefab and item.get("present", True) is not False and status_ok:
                    found.add(prefab)
    elif isinstance(raw, dict):
        if "buildings" in raw or "fixtures" in raw:
            _ingest_fixtures(raw.get("buildings"), found)
            _ingest_fixtures(raw.get("fixtures"), found)
            return
        for key, val in raw.items():
            prefab = _norm_str(key)
            if not prefab:
                continue
            if isinstance(val, bool):
                if val:
                    found.add(prefab)
            elif _valid_number(val):
                if val > 0:
                    found.add(prefab)
            elif isinstance(val, dict):
                status = val.get("status")
                status_ok = (
                    status is None
                    or status is True
                    or _norm_str(status) in ("observed", "present", "built", "ready")
                )
                if val.get("present", True) is not False and status_ok:
                    found.add(prefab)


def _collect_camp_fixtures(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    camp_fixtures: Any,
) -> set[str]:
    found: set[str] = set()
    _ingest_fixtures(camp_fixtures, found)
    for src in (obs, peer_obs):
        if not src:
            continue
        _ingest_fixtures(src.get("camp_fixtures"), found)
        _ingest_fixtures(src.get("buildings"), found)
        places = _as_dict(src.get("places"))
        for row in _as_list(places.get("buildings")):
            if not isinstance(row, dict):
                continue
            prefab = _norm_str(row.get("prefab") or row.get("name"))
            status = row.get("status")
            if prefab and (status is None or _norm_str(status) in ("observed", "present", "built")):
                found.add(prefab)
    return found


def _iter_container_dicts(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    containers_arg: Any,
) -> list[tuple[str, int, dict[str, Any]]]:
    rows: list[tuple[str, int, dict[str, Any]]] = []

    def _add_source(source_name: str, raw: Any) -> None:
        if isinstance(raw, dict):
            if isinstance(raw.get("containers"), list):
                for idx, entry in enumerate(raw["containers"]):
                    if isinstance(entry, dict):
                        rows.append((source_name, idx, entry))
            elif any(k in raw for k in ("prefab", "guid", "items", "contents_known")):
                rows.append((source_name, 0, raw))
        elif isinstance(raw, (list, tuple)):
            for idx, entry in enumerate(raw):
                if isinstance(entry, dict):
                    rows.append((source_name, idx, entry))

    _add_source("arg", containers_arg)
    _add_source("obs", obs.get("containers"))
    _add_source("peer_obs", peer_obs.get("containers"))
    return rows


def _count_item_in_container(container: dict[str, Any], target_prefab: str) -> int:
    raw_items = container.get("items")
    total = 0
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            prefab = _norm_str(entry.get("prefab"))
            if prefab == target_prefab:
                total += _positive_int(entry.get("count", 1))
    elif isinstance(raw_items, dict):
        for prefab_raw, qty_raw in raw_items.items():
            if _norm_str(prefab_raw) == target_prefab:
                total += _positive_int(qty_raw)
    return total


def _inspect_containers(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    containers_arg: Any,
) -> dict[str, Any]:
    """Count ice strictly from verified ``icebox`` containers (``contents_known`` & ``items_complete``)."""
    icebox_ice = 0
    verified_icebox_count = 0
    observed_icebox_count = 0
    unverified_iceboxes_ignored = 0
    unverified_containers_ignored = 0

    seen_verified_keys: set[Any] = set()
    seen_unverified_keys: set[Any] = set()
    seen_icebox_keys: set[Any] = set()

    verified_rows: list[tuple[Any, bool, dict[str, Any]]] = []
    unverified_rows: list[tuple[Any, bool]] = []

    for source_name, idx, container in _iter_container_dicts(obs, peer_obs, containers_arg):
        prefab = _norm_str(container.get("prefab") or container.get("type") or container.get("name"))
        guid = container.get("guid")
        has_valid_guid = type(guid) is int and guid > 0 or (isinstance(guid, str) and bool(guid.strip()))
        key = ("guid", guid) if has_valid_guid else ("anon", source_name, idx, id(container))

        is_icebox = prefab == "icebox"
        if is_icebox and key not in seen_icebox_keys:
            seen_icebox_keys.add(key)
            observed_icebox_count += 1

        verified = (
            container.get("contents_known") is True
            and container.get("items_complete") is True
            and container.get("busy") is not True
            and not container.get("reason")
        )
        if verified:
            verified_rows.append((key, is_icebox, container))
        else:
            unverified_rows.append((key, is_icebox))

    for key, is_icebox, container in verified_rows:
        if key in seen_verified_keys:
            continue
        seen_verified_keys.add(key)
        if is_icebox:
            verified_icebox_count += 1
            icebox_ice += _count_item_in_container(container, "ice")

    for key, is_icebox in unverified_rows:
        if key in seen_verified_keys or key in seen_unverified_keys:
            continue
        seen_unverified_keys.add(key)
        unverified_containers_ignored += 1
        if is_icebox:
            unverified_iceboxes_ignored += 1

    return {
        "icebox_ice": icebox_ice,
        "verified_icebox_count": verified_icebox_count,
        "observed_icebox_count": observed_icebox_count,
        "unverified_iceboxes_ignored": unverified_iceboxes_ignored,
        "unverified_containers_ignored": unverified_containers_ignored,
    }


def _scan_landmark_entries(raw: Any, targets: frozenset[str]) -> bool:
    if isinstance(raw, str):
        return (_norm_str(raw) or "") in targets
    if isinstance(raw, (list, tuple, set, frozenset)):
        return any(_scan_landmark_entries(item, targets) for item in raw)
    if isinstance(raw, dict):
        for field in ("prefab", "type", "category", "kind", "name", "id", "resource"):
            val = _norm_str(raw.get(field))
            if val and val in targets:
                if raw.get("depleted") is True or raw.get("present") is False:
                    return False
                return True
        for sub_key in ("landmarks", "pois", "resources", "buildings", "entities", "nearby"):
            if sub_key in raw and _scan_landmark_entries(raw.get(sub_key), targets):
                return True
    return False


def _detect_glacier_known(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    has_glacier_landmark: Any,
) -> bool:
    if bool(has_glacier_landmark):
        return True
    for src in (obs, peer_obs):
        if not src:
            continue
        for key in ("places", "world_map", "landmarks", "nearby", "entities", "resources", "perception"):
            if _scan_landmark_entries(src.get(key), GLACIER_PREFABS):
                return True
    return False


def _detect_freshwater_pond(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    camp_fixtures: Any,
) -> tuple[bool, Any]:
    """Return ``(pond_observed, farm_fill_plot_id)`` from observations and fixtures."""
    farm_fill_plot_id: Any = None
    pond_observed = False

    for src in (obs, peer_obs):
        if not src:
            continue
        farm = _as_dict(src.get("farm"))
        for opt in _as_list(farm.get("options")):
            if isinstance(opt, dict) and _norm_str(opt.get("action")) == "farm_fill":
                pond_observed = True
                if farm_fill_plot_id is None and opt.get("id") is not None:
                    farm_fill_plot_id = opt.get("id")
        if farm.get("has_pond") is True or src.get("has_pond") is True:
            pond_observed = True
        for key in ("places", "world_map", "landmarks", "nearby", "entities", "resources", "perception"):
            if _scan_landmark_entries(src.get(key), FRESHWATER_POND_PREFABS):
                pond_observed = True

    if not pond_observed and _scan_landmark_entries(camp_fixtures, FRESHWATER_POND_PREFABS):
        pond_observed = True

    return pond_observed, farm_fill_plot_id


def _classify_can_entry(entry: dict[str, Any]) -> str | None:
    """Return ``'empty'``, ``'filled'``, or ``None`` (unknown) for a single wateringcan dict."""
    if entry.get("empty") is True or entry.get("is_empty") is True:
        return "empty"
    if entry.get("filled") is True or entry.get("is_filled") is True:
        return "filled"
    for field in _WATER_FIELDS:
        val = entry.get(field)
        if _valid_number(val):
            return "empty" if float(val) <= 0.0 else "filled"
    return None


def _evaluate_wateringcan_status(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    *,
    pond_status: str,
    farm_fill_available: bool,
) -> dict[str, Any]:
    filled_cans: list[str] = []
    empty_cans: list[str] = []
    farm_water_available = False
    dry_plants = 0

    for src in (obs, peer_obs):
        if not src or _is_dead_obs(src):
            continue
        farm = _as_dict(src.get("farm"))
        dry_plants += _positive_int(farm.get("dry"))
        opts = _as_list(farm.get("options"))
        src_water_opt = any(
            isinstance(opt, dict) and _norm_str(opt.get("action")) == "farm_water"
            for opt in opts
        )
        src_fill_opt = any(
            isinstance(opt, dict) and _norm_str(opt.get("action")) == "farm_fill"
            for opt in opts
        )
        src_empty_flag = farm.get("empty_can") is True
        if src_water_opt:
            farm_water_available = True

        inv_counts = _extract_inventory_counts(src)
        eq_entries = _extract_equipment_entries(src)

        detailed_by_prefab: dict[str, list[str | None]] = {p: [] for p in WATERINGCAN_PREFABS}
        for entry in eq_entries:
            prefab = _norm_str(entry.get("prefab"))
            if prefab in detailed_by_prefab:
                detailed_by_prefab[prefab].append(_classify_can_entry(entry))

        src_can_added = False
        for prefab in WATERINGCAN_PREFABS:
            inv_qty = inv_counts.get(prefab, 0)
            details = detailed_by_prefab[prefab]
            total_qty = max(inv_qty, len(details))
            if total_qty <= 0:
                continue
            src_can_added = True
            for i in range(total_qty):
                explicit_state = details[i] if i < len(details) else None
                if explicit_state == "empty":
                    empty_cans.append(prefab)
                elif explicit_state == "filled":
                    filled_cans.append(prefab)
                else:
                    if src_empty_flag and not src_water_opt:
                        empty_cans.append(prefab)
                    elif src_fill_opt and not src_water_opt:
                        empty_cans.append(prefab)
                    else:
                        filled_cans.append(prefab)

        # Fallback when farm.empty_can=True is reported without inventory/equipment detail.
        if not src_can_added and src_empty_flag:
            empty_cans.append("wateringcan")
        elif not src_can_added and src_water_opt:
            filled_cans.append("wateringcan")

    owned_cans = sorted(set(filled_cans) | set(empty_cans))
    filled_count = len(filled_cans)
    empty_count = len(empty_cans)
    can_count = filled_count + empty_count
    has_can = can_count > 0

    if can_count == 0:
        state = "none"
    elif filled_count > 0 and empty_count > 0:
        state = "mixed"
    elif empty_count > 0:
        state = "empty"
    else:
        state = "filled"

    frozen = pond_status == "frozen"
    can_refill = (not frozen) and empty_count > 0 and pond_status == "available"
    avoid_craft_extra = frozen or has_can

    refill_blocked_reason: str | None = None
    if frozen and (empty_count > 0 or dry_plants > 0 or not has_can):
        refill_blocked_reason = "pond_frozen"
    elif empty_count > 0 and pond_status == "unverified":
        refill_blocked_reason = "pond_unverified"

    return {
        "state": state,
        "has_can": has_can,
        "owned_cans": owned_cans,
        "filled_cans": filled_cans,
        "empty_cans": empty_cans,
        "can_count": can_count,
        "filled_count": filled_count,
        "empty_count": empty_count,
        "can_refill": can_refill,
        "avoid_craft_extra": avoid_craft_extra,
        "refill_blocked_reason": refill_blocked_reason,
        "farm_fill_available": bool(farm_fill_available),
        "farm_water_available": farm_water_available,
        "dry_plants": dry_plants,
    }


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    season = str(plan.get("season") or "unknown")
    season_zh = _SEASON_LABELS_ZH.get(season, "未知季节")
    total_ice = int(plan.get("total_verified_ice") or 0)
    carried_ice = int(plan.get("carried_ice") or 0)
    icebox_ice = int(plan.get("icebox_ice") or 0)
    ice_target = int(plan.get("ice_target") or 0)
    ice_deficit = int(plan.get("ice_deficit") or 0)
    melt_risk = bool(plan.get("melt_risk"))
    strict_rationing = bool(plan.get("strict_rationing"))
    flingo_built = bool(plan.get("firesuppressor_built"))
    flingo_ready = bool(plan.get("firesuppressor_ice_ready"))
    unverified_iceboxes = int(plan.get("unverified_iceboxes_ignored") or 0)

    tag = f"{season_zh}·严格配给" if strict_rationing else season_zh
    flingo_note = (
        "雪球机已建"
        if flingo_built
        else ("雪球机15冰已齐" if flingo_ready else f"雪球机缺{max(0, FIRESUPPRESSOR_ICE_COST - total_ice)}冰")
    )
    target_part = f"{total_ice}/{ice_target}" if ice_target > 0 else f"{total_ice}"
    line1 = f"冰水管理【{tag}】：已核验冰块 {target_part}（随身{carried_ice}+冰箱{icebox_ice}，{flingo_note}）"
    if melt_risk:
        line1 += f"；随身{carried_ice}冰存在融化风险，速存冰箱保冰！"
    elif ice_deficit > 0:
        line1 += f"；距目标还差{ice_deficit}冰。"
    else:
        line1 += "。"
    if unverified_iceboxes > 0:
        line1 += f"（忽略{unverified_iceboxes}个未核验冰箱）"

    pond_status = str(plan.get("pond_status") or "unverified")
    pond_zh = _POND_LABELS_ZH.get(pond_status, "淡水塘未核验")
    wc = _as_dict(plan.get("wateringcan_status"))
    wc_state = str(wc.get("state") or "none")
    if pond_status == "frozen":
        line2 = f"淡水与水壶：{pond_zh}，严禁去水塘灌水或新造额外水壶。"
    elif wc_state in ("empty", "mixed"):
        if pond_status == "available":
            line2 = f"淡水与水壶：{pond_zh}，空水壶立即补水（勿重复造壶）。"
        else:
            line2 = f"淡水与水壶：{pond_zh}，水壶已空请先定位地表淡水塘再补水（勿重复造壶）。"
    elif wc_state == "filled":
        line2 = f"淡水与水壶：{pond_zh}，已有满水水壶({int(wc.get('filled_count') or 1)}把)，无需造壶。"
    else:
        line2 = f"淡水与水壶：{pond_zh}，当前未持水壶。"

    lines = [line1, line2]
    actions = _as_list(plan.get("priority_actions"))
    if actions and isinstance(actions[0], dict):
        top_reason = str(actions[0].get("reason") or "").strip()
        if top_reason:
            lines.append(f"优先动作：{top_reason}")

    return lines[:3]


def evaluate_ice_and_water(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_fixtures: Any = None,
    containers: Any = None,
    season: str | None = None,
    remaining_days: float | int | None = None,
    has_glacier_landmark: bool = False,
) -> dict[str, Any]:
    """Evaluate seasonal ice reserves, icebox preservation, summer rationing, and freshwater/wateringcan rules.

    Pure, deterministic, zero-I/O, zero-mutation function.
    """
    obs_dict = _as_dict(obs)
    peer_dict = _as_dict(peer_obs)

    resolved_season, resolved_days = _resolve_season_and_days(
        obs_dict, peer_dict, season, remaining_days
    )

    self_inv = _extract_inventory_counts(obs_dict)
    peer_inv = _extract_inventory_counts(peer_dict)
    self_carried_ice = self_inv.get("ice", 0)
    peer_carried_ice = peer_inv.get("ice", 0)
    carried_ice = self_carried_ice + peer_carried_ice

    container_info = _inspect_containers(obs_dict, peer_dict, containers)
    icebox_ice: int = container_info["icebox_ice"]
    verified_icebox_count: int = container_info["verified_icebox_count"]
    observed_icebox_count: int = container_info["observed_icebox_count"]
    unverified_iceboxes_ignored: int = container_info["unverified_iceboxes_ignored"]
    unverified_containers_ignored: int = container_info["unverified_containers_ignored"]

    fixtures = _collect_camp_fixtures(obs_dict, peer_dict, camp_fixtures)
    firesuppressor_built = "firesuppressor" in fixtures
    icebox_built = ("icebox" in fixtures) or (observed_icebox_count > 0)

    # Pickaxe availability across self and peer (inventory + equipment).
    owned_pickaxes_set: set[str] = set()
    for inv in (self_inv, peer_inv):
        for p in PICKAXE_PREFABS:
            if inv.get(p, 0) > 0:
                owned_pickaxes_set.add(p)
    for src in (obs_dict, peer_dict):
        for entry in _extract_equipment_entries(src):
            prefab = _norm_str(entry.get("prefab"))
            if prefab in PICKAXE_PREFABS:
                owned_pickaxes_set.add(prefab)
    owned_pickaxes = [p for p in PICKAXE_PREFABS if p in owned_pickaxes_set]
    has_pickaxe = bool(owned_pickaxes)

    glacier_known = _detect_glacier_known(obs_dict, peer_dict, has_glacier_landmark)

    total_verified_ice = carried_ice + icebox_ice
    unprotected_carried_ice = carried_ice
    melt_risk = resolved_season in ("spring", "summer") and unprotected_carried_ice > 0
    late_spring_melt_window = (
        resolved_season == "spring"
        and resolved_days is not None
        and resolved_days <= LATE_SPRING_MELT_DAYS
    )

    # Seasonal ice targets.
    if resolved_season == "winter":
        ice_target = WINTER_ICE_TARGET
    elif resolved_season == "spring":
        ice_target = WINTER_ICE_TARGET if not firesuppressor_built else SUMMER_COOLING_ICE_RESERVE
    elif resolved_season == "summer":
        ice_target = WINTER_ICE_TARGET if not firesuppressor_built else SUMMER_COOLING_ICE_RESERVE
    else:
        ice_target = 0

    ice_deficit = max(0, ice_target - total_verified_ice)
    firesuppressor_ice_ready = firesuppressor_built or (total_verified_ice >= FIRESUPPRESSOR_ICE_COST)
    icehat_ice_ready = (
        total_verified_ice >= ICEHAT_ICE_COST
        if firesuppressor_built
        else total_verified_ice >= (FIRESUPPRESSOR_ICE_COST + ICEHAT_ICE_COST)
    )
    strict_rationing = resolved_season == "summer"
    forbid_filler_ice = strict_rationing or (
        resolved_season == "spring" and not firesuppressor_ice_ready
    )

    # Freshwater pond & wateringcan evaluation.
    pond_observed, farm_fill_plot_id = _detect_freshwater_pond(obs_dict, peer_dict, camp_fixtures)
    if resolved_season == "winter":
        pond_status = "frozen"
    elif pond_observed:
        pond_status = "available"
    else:
        pond_status = "unverified"

    wateringcan_status = _evaluate_wateringcan_status(
        obs_dict,
        peer_dict,
        pond_status=pond_status,
        farm_fill_available=farm_fill_plot_id is not None,
    )

    priority_actions: list[dict[str, Any]] = []
    blocked_actions: list[dict[str, Any]] = []

    # 1. Spring / Summer carried ice melt protection.
    if melt_risk:
        if icebox_built:
            priority_actions.append({
                "action": "deposit_ice_to_icebox",
                "urgency": "high",
                "target": "icebox",
                "amount": unprotected_carried_ice,
                "reason": (
                    f"春夏季随身携带 {unprotected_carried_ice} 个冰块存在融化风险，"
                    "立即存入冰箱(icebox)永久保冰（冰块在冰箱内永不腐坏）"
                ),
            })
        else:
            priority_actions.append({
                "action": "build_icebox_for_ice",
                "urgency": "high",
                "target": "icebox",
                "amount": unprotected_carried_ice,
                "reason": (
                    f"春夏季随身携带 {unprotected_carried_ice} 个冰块会持续融化且营地无冰箱，"
                    "优先建造冰箱(icebox)保存冰块"
                ),
            })

    # 2. Seasonal ice actions.
    if resolved_season == "winter":
        if ice_deficit > 0:
            if not has_pickaxe:
                priority_actions.append({
                    "action": "craft_pickaxe_for_glacier",
                    "urgency": "high",
                    "target": "pickaxe",
                    "needed_ice": ice_deficit,
                    "reason": (
                        f"冬季采冰目标 >= {ice_target}（15留雪球机+15留夏降温），当前缺 {ice_deficit} 冰，"
                        "开采冰川(rock_ice)必须先准备镐(pickaxe/goldenpickaxe)"
                    ),
                })
            elif glacier_known:
                priority_actions.append({
                    "action": "mine_glacier_ice",
                    "urgency": "high" if not firesuppressor_ice_ready else "medium",
                    "target": "rock_ice",
                    "needed_ice": ice_deficit,
                    "tool": owned_pickaxes[0],
                    "reason": (
                        f"冬季持 {owned_pickaxes[0]} 前往冰川(rock_ice)采冰，"
                        f"补足 {ice_deficit} 个冰块至目标 {ice_target}（15雪球机+15夏降温储备）"
                    ),
                })
            else:
                priority_actions.append({
                    "action": "locate_glacier_ice",
                    "urgency": "medium",
                    "target": "rock_ice",
                    "needed_ice": ice_deficit,
                    "tool": owned_pickaxes[0],
                    "reason": (
                        f"冬季冰量缺 {ice_deficit} 个（目标 {ice_target}）且未探明冰川，"
                        "持镐寻找冰川(rock_ice)并及时采冰"
                    ),
                })
        elif carried_ice > 0 and icebox_built:
            priority_actions.append({
                "action": "deposit_ice_to_icebox",
                "urgency": "low",
                "target": "icebox",
                "amount": carried_ice,
                "reason": f"冬季冰量已达标({total_verified_ice}/{ice_target})，将随身 {carried_ice} 冰存入冰箱统一保冰",
            })

    elif resolved_season == "spring":
        if ice_deficit > 0:
            if late_spring_melt_window:
                if has_pickaxe and glacier_known:
                    priority_actions.append({
                        "action": "mine_glacier_before_melt",
                        "urgency": "high",
                        "target": "rock_ice",
                        "needed_ice": ice_deficit,
                        "tool": owned_pickaxes[0],
                        "reason": (
                            f"春末(剩余{resolved_days:g}天<=5天)冰川即将融化，"
                            f"趁最后窗口抢采 {ice_deficit} 冰并立即转存冰箱"
                        ),
                    })
                elif not has_pickaxe:
                    priority_actions.append({
                        "action": "craft_pickaxe_for_glacier",
                        "urgency": "medium",
                        "target": "pickaxe",
                        "needed_ice": ice_deficit,
                        "reason": (
                            f"春末(剩余{resolved_days:g}天<=5天)冰川即将融化且缺 {ice_deficit} 冰，"
                            "若附近有冰川需先备镐抢采并存冰箱"
                        ),
                    })
                else:
                    priority_actions.append({
                        "action": "preserve_ice_for_summer",
                        "urgency": "high",
                        "target": "icebox",
                        "needed_ice": ice_deficit,
                        "reason": (
                            f"春末(剩余{resolved_days:g}天<=5天)冰川即将融化且无冰川地标，"
                            "严密保管现有冰箱存冰以备入夏"
                        ),
                    })
            else:
                if not has_pickaxe:
                    priority_actions.append({
                        "action": "craft_pickaxe_for_glacier",
                        "urgency": "medium",
                        "target": "pickaxe",
                        "needed_ice": ice_deficit,
                        "reason": f"春末前尚有采冰窗口，准备镐(pickaxe/goldenpickaxe)以补足 {ice_deficit} 冰并入冰箱",
                    })
                elif glacier_known:
                    priority_actions.append({
                        "action": "mine_glacier_ice",
                        "urgency": "medium",
                        "target": "rock_ice",
                        "needed_ice": ice_deficit,
                        "tool": owned_pickaxes[0],
                        "reason": f"趁春末(<=5天)冰川融化前补采 {ice_deficit} 个冰块并立刻存入冰箱保冰",
                    })
                else:
                    priority_actions.append({
                        "action": "locate_glacier_ice",
                        "urgency": "low",
                        "target": "rock_ice",
                        "needed_ice": ice_deficit,
                        "tool": owned_pickaxes[0],
                        "reason": f"春末前可寻找未融化的冰川(rock_ice)补足 {ice_deficit} 冰并存冰箱",
                    })

    elif resolved_season == "summer":
        blocked_actions.append({
            "action": "use_ice_as_filler",
            "block_reason": "summer_ice_rationing",
            "reason": "夏季严格配给冰块，严禁将稀缺冰块用作廉价料理填充物",
        })
        if not firesuppressor_built:
            if firesuppressor_ice_ready:
                priority_actions.append({
                    "action": "build_firesuppressor",
                    "urgency": "critical",
                    "target": "firesuppressor",
                    "ice_cost": FIRESUPPRESSOR_ICE_COST,
                    "forbid_filler": True,
                    "reason": (
                        f"夏季尚未建造雪球发射器(firesuppressor)，现有已核验冰块 {total_verified_ice} 个，"
                        f"优先投入 {FIRESUPPRESSOR_ICE_COST} 冰建造雪球机，严禁拿冰作廉价填充物"
                    ),
                })
            else:
                missing_flingo_ice = FIRESUPPRESSOR_ICE_COST - total_verified_ice
                priority_actions.append({
                    "action": "ration_ice_for_firesuppressor",
                    "urgency": "critical",
                    "target": "firesuppressor",
                    "needed_ice": missing_flingo_ice,
                    "forbid_filler": True,
                    "reason": (
                        f"夏季雪球发射器未建且缺 {missing_flingo_ice} 冰({total_verified_ice}/{FIRESUPPRESSOR_ICE_COST})，"
                        "严格配给锁死全部存冰，禁止作料理填充或非紧急消耗"
                    ),
                })
        else:
            priority_actions.append({
                "action": "ration_ice_for_summer_cooling",
                "urgency": "medium" if total_verified_ice < ICEHAT_ICE_COST else "low",
                "target": "summer_cooling",
                "cooling_recipes": list(SUMMER_COOLING_RECIPES),
                "icehat_ice_cost": ICEHAT_ICE_COST,
                "icehat_ready": icehat_ice_ready,
                "forbid_filler": True,
                "reason": (
                    "夏季雪球机已建成，严禁将稀缺冰块当廉价填充物；"
                    "仅限用于紧急降温（西瓜冰watermelonicle / 冰淇淋icecream / 冰帽icehat需10冰）"
                ),
            })

    # 3. Freshwater pond & wateringcan rules.
    if resolved_season == "winter":
        blocked_actions.append({
            "action": "refill_wateringcan",
            "block_reason": "pond_frozen",
            "reason": "冬季地表淡水塘结冰(pond_status=frozen)，禁止浪费时间前往补水",
        })
        blocked_actions.append({
            "action": "craft_wateringcan",
            "block_reason": "pond_frozen",
            "reason": "冬季地表淡水塘结冰(pond_status=frozen)，禁止制作额外水壶",
        })
    else:
        if wateringcan_status["empty_count"] > 0:
            if pond_status == "available":
                refill_action: dict[str, Any] = {
                    "action": "refill_wateringcan",
                    "urgency": "medium",
                    "target": "pond",
                    "cans": list(wateringcan_status["empty_cans"]),
                    "reason": (
                        "已观测到可用淡水塘，前往补满空水壶"
                        f"({','.join(wateringcan_status['empty_cans'])})，不要重复制作水壶"
                    ),
                }
                if farm_fill_plot_id is not None:
                    refill_action["plot_id"] = farm_fill_plot_id
                priority_actions.append(refill_action)
            else:
                priority_actions.append({
                    "action": "locate_freshwater_pond",
                    "urgency": "low",
                    "target": "pond",
                    "cans": list(wateringcan_status["empty_cans"]),
                    "reason": "水壶已空但尚未核验淡水塘位置，先定位地表淡水塘再补水（勿重复造壶）",
                })
        if wateringcan_status["has_can"]:
            blocked_actions.append({
                "action": "craft_wateringcan",
                "block_reason": "already_owns_wateringcan",
                "reason": "已持有水壶(满水或空壶)，禁止重复制作额外水壶",
            })

    plan: dict[str, Any] = {
        "season": resolved_season,
        "remaining_days": resolved_days,
        "carried_ice": carried_ice,
        "self_carried_ice": self_carried_ice,
        "peer_carried_ice": peer_carried_ice,
        "icebox_ice": icebox_ice,
        "total_verified_ice": total_verified_ice,
        "ice_target": ice_target,
        "ice_deficit": ice_deficit,
        "unprotected_carried_ice": unprotected_carried_ice,
        "melt_risk": melt_risk,
        "late_spring_melt_window": late_spring_melt_window,
        "firesuppressor_built": firesuppressor_built,
        "firesuppressor_ice_cost": FIRESUPPRESSOR_ICE_COST,
        "firesuppressor_ice_ready": firesuppressor_ice_ready,
        "icehat_ice_cost": ICEHAT_ICE_COST,
        "icehat_ice_ready": icehat_ice_ready,
        "icebox_built": icebox_built,
        "verified_icebox_count": verified_icebox_count,
        "unverified_iceboxes_ignored": unverified_iceboxes_ignored,
        "unverified_containers_ignored": unverified_containers_ignored,
        "has_pickaxe": has_pickaxe,
        "owned_pickaxes": owned_pickaxes,
        "glacier_known": glacier_known,
        "strict_rationing": strict_rationing,
        "forbid_filler_ice": forbid_filler_ice,
        "pond_status": pond_status,
        "wateringcan_status": wateringcan_status,
        "priority_actions": priority_actions,
        "blocked_actions": blocked_actions,
        "summary_lines": [],
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_ice_water_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese ice & water management summary from ``evaluate_ice_and_water``."""
    if not isinstance(plan, dict):
        return "冰水管理【未知季节】：暂无有效冰水规划数据。"
    existing = plan.get("summary_lines")
    if isinstance(existing, list):
        clean = [s.strip() for s in existing if isinstance(s, str) and s.strip()]
        if clean:
            return "\n".join(clean[:3])
    return "\n".join(_build_summary_lines(plan)[:3])


__all__ = [
    "FIRESUPPRESSOR_ICE_COST",
    "ICEHAT_ICE_COST",
    "SUMMER_COOLING_ICE_RESERVE",
    "WINTER_ICE_TARGET",
    "LATE_SPRING_MELT_DAYS",
    "PICKAXE_PREFABS",
    "WATERINGCAN_PREFABS",
    "SUMMER_COOLING_RECIPES",
    "GLACIER_PREFABS",
    "FRESHWATER_POND_PREFABS",
    "evaluate_ice_and_water",
    "format_ice_water_brief",
]
