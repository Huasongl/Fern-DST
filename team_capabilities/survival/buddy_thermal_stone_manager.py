"""Pure DST Thermal Stone (heatrock) seasonal charging, durability repair, and Antlion synergy manager.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy helper for DST-Buddy:
- Authentic DST Thermal Stone (``heatrock``) mechanics:
  - Recipe: ``HEATROCK_RECIPE = {"rocks": 10, "pickaxe": 1, "flint": 3}`` requiring
    Alchemy Engine (``researchlab2``, tech tier 2).
  - Winter: charge beside roaring ``firepit`` to ``>= 60°C`` before leaving base;
    a carried stone ``< 15°C`` triggers ``recharge_now`` (``risk="freezing_stone"``);
    NEVER store a thermal stone in an ``icebox`` during winter.
  - Summer: chill inside a verified ``icebox`` or beside a ``coldfirepit`` to ``<= 5°C``
    before leaving base; a carried stone ``>= 45°C`` triggers ``rechill_now``
    (``risk="overheating_stone"`` — carrying a hot stone in summer cooks you faster).
  - Dual-Stone Swap Trick: when camp holds a chilled spare ``heatrock`` inside a
    verified ``icebox`` in summer (or a warmed spare beside a ``firepit`` in winter),
    recommends instant swap (``swap_with_icebox_stone`` / ``swap_with_firepit_stone``).
  - Antlion Synergy: in Summer, a chilled carried ``heatrock`` (``<= 5°C``) sets
    ``antlion_freeze_ready=True``.
  - Durability Repair: ``heatrock`` loses ``12.5%`` durability per full thermal cycle
    (``8`` cycles -> breaks). When durability ``< 0.25`` (25%), flags
    ``needs_repair=True`` and recommends ``sewing_kit`` (or ``trusty_tape``) if carried,
    else reports ``repair_gap``.
  - Strict container honesty: only containers with ``contents_known=True``,
    ``items_complete=True``, not ``busy``, no ``reason``, and neither ``player_private``
    nor ``owner_private`` are trusted for spare stones.
"""
from __future__ import annotations

import math
from typing import Any

HEATROCK_PREFAB: str = "heatrock"
HEATROCK_RECIPE: dict[str, int] = {
    "rocks": 10,
    "pickaxe": 1,
    "flint": 3,
}
HEATROCK_REQUIRED_TECH: str = "researchlab2"
HEATROCK_TECH_TIER: int = 2

# Authentic DST thermal stone durability: 8 full temp cycles (12.5% per cycle).
HEATROCK_MAX_CYCLES: int = 8
HEATROCK_DURABILITY_LOSS_PER_CYCLE: float = 0.125
HEATROCK_REPAIR_THRESHOLD: float = 0.25
REPAIR_TOOL_PREFABS: tuple[str, ...] = ("sewing_kit", "trusty_tape")

# Temperature thresholds (°C).
WINTER_READY_TEMP: float = 60.0
WINTER_COLD_DANGER_TEMP: float = 15.0
SUMMER_READY_TEMP: float = 5.0
SUMMER_HOT_DANGER_TEMP: float = 45.0

VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})

_SEASON_LABELS_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
    "unknown": "未知季节",
}

_REPAIR_TOOL_LABELS_ZH: dict[str, str] = {
    "sewing_kit": "针线包",
    "trusty_tape": "可靠胶带",
}

_INGREDIENT_LABELS_ZH: dict[str, str] = {
    "rocks": "石头",
    "pickaxe": "鹤嘴锄",
    "flint": "燧石",
}

_TEMP_FIELDS: tuple[str, ...] = ("temperature", "temp", "heat", "current_temp")
_RATIO_DURABILITY_FIELDS: tuple[str, ...] = (
    "durability",
    "percentused",
    "percent",
    "condition",
    "hp_percent",
    "wear",
)
_CYCLE_FIELDS: tuple[str, ...] = ("cycles_left", "cycles_remaining", "uses_left")
_USE_FIELDS: tuple[str, ...] = ("finiteuses", "uses")


def _valid_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _finite_float(value: Any) -> float | None:
    if _valid_number(value):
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
    if obs.get("dead") is True:
        return True
    buddy = _as_dict(obs.get("buddy"))
    return buddy.get("dead") is True


def _resolve_season(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    season_arg: Any,
) -> str:
    norm_arg = _norm_str(season_arg)
    if norm_arg in VALID_SEASONS:
        return norm_arg
    for src in (obs, peer_obs):
        if not src:
            continue
        world = _as_dict(src.get("world"))
        for candidate_raw in (world.get("season"), src.get("season")):
            candidate = _norm_str(candidate_raw)
            if candidate in VALID_SEASONS:
                return candidate
    return "unknown"


def _extract_durability(entry: dict[str, Any]) -> float | None:
    """Normalize thermal stone durability into ``0.0..1.0`` (or ``None`` if absent)."""
    for field in _RATIO_DURABILITY_FIELDS:
        raw = entry.get(field)
        if _valid_number(raw):
            val = float(raw)
            if val < 0.0:
                return 0.0
            if val > 1.0:
                val = val / 100.0
            return max(0.0, min(1.0, val))

    for field in _CYCLE_FIELDS:
        raw = entry.get(field)
        if _valid_number(raw):
            val = float(raw)
            if val <= 0.0:
                return 0.0
            return max(0.0, min(1.0, val / float(HEATROCK_MAX_CYCLES)))

    for field in _USE_FIELDS:
        raw = entry.get(field)
        if _valid_number(raw):
            val = float(raw)
            if val <= 0.0:
                return 0.0
            if val <= 1.0:
                return max(0.0, min(1.0, val))
            if val <= float(HEATROCK_MAX_CYCLES):
                return max(0.0, min(1.0, val / float(HEATROCK_MAX_CYCLES)))
            return max(0.0, min(1.0, val / 100.0))

    return None


def _cycles_from_durability(durability: float | None) -> int | None:
    if durability is None:
        return None
    cycles = int(math.floor((durability + 1e-9) / HEATROCK_DURABILITY_LOSS_PER_CYCLE))
    return max(0, min(HEATROCK_MAX_CYCLES, cycles))


def _parse_heatrock_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Build a sanitized thermal-stone snapshot dict from a raw item entry."""
    temp: float | None = None
    for field in _TEMP_FIELDS:
        t_val = _finite_float(entry.get(field))
        if t_val is not None:
            temp = t_val
            break

    durability = _extract_durability(entry)
    cycles_remaining = _cycles_from_durability(durability)
    needs_repair = durability is not None and durability < HEATROCK_REPAIR_THRESHOLD

    state_str = _norm_str(entry.get("state") or entry.get("thermal_state"))
    explicit_chilled = (
        entry.get("chilled") is True
        or entry.get("frozen") is True
        or state_str in ("cold", "freezing", "chilled", "frozen", "ice")
    )
    explicit_hot = (
        entry.get("hot") is True
        or entry.get("overheated") is True
        or state_str in ("hot", "scorching", "overheated", "burning")
    )
    explicit_warm = (
        entry.get("warm") is True
        or entry.get("charged") is True
        or state_str in ("warm", "charged")
    )

    if temp is not None:
        if temp <= SUMMER_READY_TEMP:
            temp_band = "chilled"
        elif temp < WINTER_COLD_DANGER_TEMP:
            temp_band = "cold"
        elif temp >= WINTER_READY_TEMP:
            temp_band = "charged_hot"
        elif temp >= SUMMER_HOT_DANGER_TEMP:
            temp_band = "hot"
        else:
            temp_band = "ambient"
    elif explicit_chilled:
        temp_band = "chilled"
    elif explicit_hot:
        temp_band = "hot"
    elif explicit_warm:
        temp_band = "charged_hot"
    else:
        temp_band = "unknown"

    is_winter_ready = (temp is not None and temp >= WINTER_READY_TEMP) or (
        temp is None and explicit_warm
    )
    is_winter_freezing = (temp is not None and temp < WINTER_COLD_DANGER_TEMP) or (
        temp is None and explicit_chilled
    )
    is_summer_ready = (temp is not None and temp <= SUMMER_READY_TEMP) or (
        temp is None and explicit_chilled
    )
    is_summer_overheating = (temp is not None and temp >= SUMMER_HOT_DANGER_TEMP) or (
        temp is None and explicit_hot
    )

    return {
        "prefab": HEATROCK_PREFAB,
        "temperature": temp,
        "durability": durability,
        "cycles_remaining": cycles_remaining,
        "needs_repair": needs_repair,
        "temp_band": temp_band,
        "is_winter_ready": is_winter_ready,
        "is_winter_freezing": is_winter_freezing,
        "is_summer_ready": is_summer_ready,
        "is_summer_overheating": is_summer_overheating,
        "explicit_hot": explicit_hot,
        "explicit_warm": explicit_warm,
    }


def _extract_inventory_and_stones(obs: dict[str, Any]) -> tuple[dict[str, int], list[dict[str, Any]], set[str]]:
    """Extract ``(inventory_counts, heatrock_stones, equipped_prefabs)`` without mutating ``obs``."""
    if not obs or _is_dead_obs(obs):
        return {}, [], set()

    counts: dict[str, int] = {}
    detailed_stones: list[dict[str, Any]] = []
    equipped_prefabs: set[str] = set()
    seen_stone_ids: set[int] = set()

    def _add_count(prefab_raw: Any, qty_raw: Any) -> None:
        prefab = _norm_str(prefab_raw)
        qty = _positive_int(qty_raw)
        if prefab and qty > 0:
            counts[prefab] = counts.get(prefab, 0) + qty

    def _record_stone_dict(entry: dict[str, Any], *, repeat: int = 1) -> None:
        obj_id = id(entry)
        if obj_id in seen_stone_ids:
            return
        seen_stone_ids.add(obj_id)
        snap = _parse_heatrock_entry(entry)
        for _ in range(max(1, repeat)):
            detailed_stones.append(dict(snap))

    def _ingest_item_list(raw: Any, *, mark_equipped: bool = False, count_items: bool = True) -> None:
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict):
                    prefab = _norm_str(entry.get("prefab"))
                    if not prefab:
                        continue
                    qty = _positive_int(entry.get("count", 1))
                    if qty <= 0:
                        continue
                    if count_items:
                        _add_count(prefab, qty)
                    if mark_equipped or entry.get("equipped") is True:
                        equipped_prefabs.add(prefab)
                    if prefab == HEATROCK_PREFAB:
                        _record_stone_dict(entry, repeat=qty)
                elif isinstance(entry, str):
                    prefab = _norm_str(entry)
                    if prefab:
                        if count_items:
                            _add_count(prefab, 1)
                        if mark_equipped:
                            equipped_prefabs.add(prefab)
        elif isinstance(raw, dict):
            for val in raw.values():
                if isinstance(val, dict):
                    prefab = _norm_str(val.get("prefab"))
                    if not prefab:
                        continue
                    qty = _positive_int(val.get("count", 1))
                    if qty <= 0:
                        continue
                    if count_items:
                        _add_count(prefab, qty)
                    if mark_equipped or val.get("equipped") is True:
                        equipped_prefabs.add(prefab)
                    if prefab == HEATROCK_PREFAB:
                        _record_stone_dict(val, repeat=qty)
                elif isinstance(val, str):
                    prefab = _norm_str(val)
                    if prefab:
                        if count_items:
                            _add_count(prefab, 1)
                        if mark_equipped:
                            equipped_prefabs.add(prefab)

    buddy = _as_dict(obs.get("buddy"))
    raw_inv = buddy.get("inventory")
    if raw_inv is None:
        raw_inv = obs.get("inventory")

    if isinstance(raw_inv, dict):
        if ("items" in raw_inv or "equipped" in raw_inv) and (
            isinstance(raw_inv.get("items"), list) or isinstance(raw_inv.get("equipped"), list)
        ):
            _ingest_item_list(raw_inv.get("items"), mark_equipped=False, count_items=True)
            _ingest_item_list(raw_inv.get("equipped"), mark_equipped=True, count_items=True)
        else:
            for prefab_raw, val in raw_inv.items():
                prefab = _norm_str(prefab_raw)
                if not prefab:
                    continue
                if isinstance(val, dict):
                    qty = _positive_int(val.get("count", 1))
                    if qty > 0:
                        _add_count(prefab, qty)
                        if val.get("equipped") is True:
                            equipped_prefabs.add(prefab)
                        if prefab == HEATROCK_PREFAB:
                            _record_stone_dict(val, repeat=qty)
                else:
                    _add_count(prefab, val)
    elif isinstance(raw_inv, list):
        _ingest_item_list(raw_inv, mark_equipped=False, count_items=True)

    # Scan equipment / item-detail lists without double-counting inventory totals when already counted.
    # For equipment items not listed in inventory, add to counts so pickaxe/sewing_kit/heatrock are found.
    eq_sources = (obs.get("equipment"), buddy.get("equipped"), obs.get("items"), buddy.get("items"))
    for src in eq_sources:
        if src is None or src is raw_inv:
            continue
        is_eq_source = src is obs.get("equipment") or src is buddy.get("equipped")
        if isinstance(src, list):
            for entry in src:
                if isinstance(entry, dict):
                    prefab = _norm_str(entry.get("prefab"))
                    if not prefab:
                        continue
                    qty = _positive_int(entry.get("count", 1))
                    if qty <= 0:
                        continue
                    if is_eq_source or entry.get("equipped") is True:
                        equipped_prefabs.add(prefab)
                    if prefab not in counts:
                        _add_count(prefab, qty)
                    if prefab == HEATROCK_PREFAB:
                        _record_stone_dict(entry, repeat=qty)
                elif isinstance(entry, str):
                    prefab = _norm_str(entry)
                    if prefab:
                        if is_eq_source:
                            equipped_prefabs.add(prefab)
                        if prefab not in counts:
                            _add_count(prefab, 1)
        elif isinstance(src, dict):
            for val in src.values():
                if isinstance(val, dict):
                    prefab = _norm_str(val.get("prefab"))
                    if not prefab:
                        continue
                    qty = _positive_int(val.get("count", 1))
                    if qty <= 0:
                        continue
                    if is_eq_source or val.get("equipped") is True:
                        equipped_prefabs.add(prefab)
                    if prefab not in counts:
                        _add_count(prefab, qty)
                    if prefab == HEATROCK_PREFAB:
                        _record_stone_dict(val, repeat=qty)
                elif isinstance(val, str):
                    prefab = _norm_str(val)
                    if prefab:
                        if is_eq_source:
                            equipped_prefabs.add(prefab)
                        if prefab not in counts:
                            _add_count(prefab, 1)

    # Optional direct heatrock metadata shortcut (obs["heatrock"] or obs["buddy"]["heatrock"]).
    for direct in (buddy.get(HEATROCK_PREFAB), obs.get(HEATROCK_PREFAB)):
        if isinstance(direct, dict):
            if direct.get("present") is False:
                continue
            qty = _positive_int(direct.get("count", 1))
            if qty > 0:
                if HEATROCK_PREFAB not in counts:
                    _add_count(HEATROCK_PREFAB, qty)
                _record_stone_dict(direct, repeat=qty)

    # Reconcile count-only heatrocks with detailed entries.
    inv_stone_count = counts.get(HEATROCK_PREFAB, 0)
    total_stones = max(inv_stone_count, len(detailed_stones))
    if total_stones > 0:
        counts[HEATROCK_PREFAB] = total_stones
    while len(detailed_stones) < total_stones:
        detailed_stones.append(_parse_heatrock_entry({}))

    return counts, detailed_stones, equipped_prefabs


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


def _extract_heatrocks_from_container(container: dict[str, Any]) -> list[dict[str, Any]]:
    raw_items = container.get("items")
    guid = container.get("guid")
    prefab_container = _norm_str(container.get("prefab") or container.get("type") or container.get("name")) or "container"
    stones: list[dict[str, Any]] = []

    if isinstance(raw_items, list):
        for entry in raw_items:
            if isinstance(entry, dict):
                if _norm_str(entry.get("prefab")) != HEATROCK_PREFAB:
                    continue
                qty = _positive_int(entry.get("count", 1))
                if qty <= 0:
                    continue
                snap = _parse_heatrock_entry(entry)
                snap["container_prefab"] = prefab_container
                snap["container_guid"] = guid
                for _ in range(qty):
                    stones.append(dict(snap))
            elif isinstance(entry, str) and _norm_str(entry) == HEATROCK_PREFAB:
                snap = _parse_heatrock_entry({})
                snap["container_prefab"] = prefab_container
                snap["container_guid"] = guid
                stones.append(snap)
    elif isinstance(raw_items, dict):
        for prefab_raw, val in raw_items.items():
            if _norm_str(prefab_raw) != HEATROCK_PREFAB:
                continue
            if isinstance(val, dict):
                qty = _positive_int(val.get("count", 1))
                if qty <= 0:
                    continue
                snap = _parse_heatrock_entry(val)
                snap["container_prefab"] = prefab_container
                snap["container_guid"] = guid
                for _ in range(qty):
                    stones.append(dict(snap))
            else:
                qty = _positive_int(val)
                for _ in range(qty):
                    snap = _parse_heatrock_entry({})
                    snap["container_prefab"] = prefab_container
                    snap["container_guid"] = guid
                    stones.append(snap)
    return stones


def _extract_repair_tools_from_container(container: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    raw_items = container.get("items")
    if isinstance(raw_items, list):
        for entry in raw_items:
            if isinstance(entry, dict):
                prefab = _norm_str(entry.get("prefab"))
                if prefab in REPAIR_TOOL_PREFABS and _positive_int(entry.get("count", 1)) > 0:
                    found.add(prefab)
            elif isinstance(entry, str):
                prefab = _norm_str(entry)
                if prefab in REPAIR_TOOL_PREFABS:
                    found.add(prefab)
    elif isinstance(raw_items, dict):
        for prefab_raw, val in raw_items.items():
            prefab = _norm_str(prefab_raw)
            if prefab not in REPAIR_TOOL_PREFABS:
                continue
            if isinstance(val, dict):
                if _positive_int(val.get("count", 1)) > 0:
                    found.add(prefab)
            elif _positive_int(val) > 0:
                found.add(prefab)
    return found


def _inspect_containers(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    containers_arg: Any,
) -> dict[str, Any]:
    """Inspect containers strictly requiring verification before trusting spare heatrocks."""
    verified_icebox_count = 0
    observed_icebox_count = 0
    unverified_iceboxes_ignored = 0
    unverified_containers_ignored = 0

    icebox_heatrocks: list[dict[str, Any]] = []
    other_container_heatrocks: list[dict[str, Any]] = []
    container_repair_tools: set[str] = set()

    seen_verified_keys: set[Any] = set()
    seen_unverified_keys: set[Any] = set()
    seen_icebox_keys: set[Any] = set()

    verified_rows: list[tuple[Any, bool, dict[str, Any]]] = []
    unverified_rows: list[tuple[Any, bool]] = []

    for source_name, idx, container in _iter_container_dicts(obs, peer_obs, containers_arg):
        prefab = _norm_str(container.get("prefab") or container.get("type") or container.get("name"))
        guid = container.get("guid")
        has_valid_guid = (type(guid) is int and guid > 0) or (
            isinstance(guid, str) and bool(guid.strip())
        )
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
            and container.get("player_private") is not True
            and container.get("owner_private") is not True
        )
        if verified:
            verified_rows.append((key, is_icebox, container))
        else:
            unverified_rows.append((key, is_icebox))

    for key, is_icebox, container in verified_rows:
        if key in seen_verified_keys:
            continue
        seen_verified_keys.add(key)
        stones = _extract_heatrocks_from_container(container)
        container_repair_tools |= _extract_repair_tools_from_container(container)
        if is_icebox:
            verified_icebox_count += 1
            icebox_heatrocks.extend(stones)
        else:
            other_container_heatrocks.extend(stones)

    for key, is_icebox in unverified_rows:
        if key in seen_verified_keys or key in seen_unverified_keys:
            continue
        seen_unverified_keys.add(key)
        unverified_containers_ignored += 1
        if is_icebox:
            unverified_iceboxes_ignored += 1

    return {
        "verified_icebox_count": verified_icebox_count,
        "observed_icebox_count": observed_icebox_count,
        "unverified_iceboxes_ignored": unverified_iceboxes_ignored,
        "unverified_containers_ignored": unverified_containers_ignored,
        "icebox_heatrocks": icebox_heatrocks,
        "other_container_heatrocks": other_container_heatrocks,
        "container_repair_tools": [p for p in REPAIR_TOOL_PREFABS if p in container_repair_tools],
    }


def _detect_firepit_spare_heatrocks(
    obs: dict[str, Any],
    peer_obs: dict[str, Any],
    camp_fixtures: Any,
    has_firepit: bool,
) -> list[dict[str, Any]]:
    """Detect spare heatrocks warming beside a camp ``firepit`` (for winter dual-stone swap)."""
    spares: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    def _add_candidate(entry: Any, *, force_near_firepit: bool = False) -> None:
        if not isinstance(entry, dict):
            return
        if id(entry) in seen_ids:
            return
        prefab = _norm_str(entry.get("prefab"))
        if prefab is not None and prefab != HEATROCK_PREFAB:
            return
        if prefab is None and not force_near_firepit:
            return
        near_fp = (
            force_near_firepit
            or entry.get("near_firepit") is True
            or entry.get("warming_by_firepit") is True
            or _norm_str(entry.get("location") or entry.get("near")) in ("firepit", "camp_firepit")
        )
        if not near_fp:
            return
        seen_ids.add(id(entry))
        snap = _parse_heatrock_entry(entry)
        snap["source"] = "firepit"
        spares.append(snap)

    # Check camp_fixtures dict metadata (e.g., camp_fixtures={"firepit": {"spare_heatrock": {...}}}).
    if isinstance(camp_fixtures, dict):
        fp_meta = camp_fixtures.get("firepit")
        if isinstance(fp_meta, dict):
            for key in ("spare_heatrock", "warming_heatrock", "nearby_heatrock", "heatrock"):
                val = fp_meta.get(key)
                if isinstance(val, dict):
                    _add_candidate(val, force_near_firepit=True)
                elif isinstance(val, list):
                    for item in val:
                        _add_candidate(item, force_near_firepit=True)
        for key in ("firepit_heatrocks", "firepit_spare_heatrocks"):
            val = camp_fixtures.get(key)
            if isinstance(val, list):
                for item in val:
                    _add_candidate(item, force_near_firepit=True)
            elif isinstance(val, dict):
                _add_candidate(val, force_near_firepit=True)

    # Check nearby / ground_items / entities on obs & peer_obs when camp has a firepit.
    if has_firepit:
        for src in (obs, peer_obs):
            if not src:
                continue
            for key in ("ground_items", "nearby", "entities", "camp_items"):
                raw = src.get(key)
                if isinstance(raw, list):
                    for entry in raw:
                        if isinstance(entry, dict) and _norm_str(entry.get("prefab")) == HEATROCK_PREFAB:
                            temp: float | None = None
                            for t_field in _TEMP_FIELDS:
                                temp = _finite_float(entry.get(t_field))
                                if temp is not None:
                                    break
                            near_fp = (
                                entry.get("near_firepit") is True
                                or entry.get("warming_by_firepit") is True
                                or _norm_str(entry.get("location") or entry.get("near")) in ("firepit", "camp_firepit")
                                or (temp is not None and temp >= WINTER_READY_TEMP)
                            )
                            if near_fp:
                                _add_candidate(entry, force_near_firepit=True)
    return spares


def _select_primary_stone(stones: list[dict[str, Any]], season: str) -> dict[str, Any] | None:
    if not stones:
        return None
    if season == "winter":
        with_temp = [s for s in stones if s["temperature"] is not None]
        if with_temp:
            return max(with_temp, key=lambda s: float(s["temperature"]))
    elif season == "summer":
        with_temp = [s for s in stones if s["temperature"] is not None]
        if with_temp:
            return min(with_temp, key=lambda s: float(s["temperature"]))
    return stones[0]


def _lowest_durability(stones: list[dict[str, Any]]) -> tuple[float | None, int | None]:
    known = [s["durability"] for s in stones if s["durability"] is not None]
    if not known:
        return None, None
    low = min(known)
    return low, _cycles_from_durability(low)


def _audit_peer_heatrock(
    peer_obs: dict[str, Any],
    season: str,
    self_repair_tools: list[str],
) -> dict[str, Any]:
    """Audit teammate's carried thermal stone temperature, durability, and Antlion readiness."""
    if not peer_obs:
        return {
            "present": False,
            "dead": False,
            "name": None,
            "has_heatrock": False,
            "heatrock_count": 0,
            "temperature": None,
            "durability": None,
            "cycles_remaining": None,
            "status": "absent",
            "risk": None,
            "ready_to_leave": True,
            "needs_repair": False,
            "carried_repair_tools": [],
            "repair_gap": False,
            "can_self_assist_repair": False,
            "antlion_freeze_ready": False,
            "alerts": [],
        }

    buddy = _as_dict(peer_obs.get("buddy"))
    peer_name = (
        buddy.get("name")
        or buddy.get("prefab")
        or peer_obs.get("name")
        or peer_obs.get("slot")
        or "peer"
    )
    if not isinstance(peer_name, str) or not peer_name.strip():
        peer_name = "peer"

    if _is_dead_obs(peer_obs):
        return {
            "present": True,
            "dead": True,
            "name": peer_name,
            "has_heatrock": False,
            "heatrock_count": 0,
            "temperature": None,
            "durability": None,
            "cycles_remaining": None,
            "status": "peer_dead",
            "risk": None,
            "ready_to_leave": False,
            "needs_repair": False,
            "carried_repair_tools": [],
            "repair_gap": False,
            "can_self_assist_repair": False,
            "antlion_freeze_ready": False,
            "alerts": [],
        }

    inv, stones, eq = _extract_inventory_and_stones(peer_obs)
    count = len(stones)
    has_stone = count > 0
    primary = _select_primary_stone(stones, season)
    temp = primary["temperature"] if primary is not None else None
    low_dur, low_cycles = _lowest_durability(stones)
    needs_repair = any(s["needs_repair"] for s in stones)
    peer_repair_tools = [p for p in REPAIR_TOOL_PREFABS if inv.get(p, 0) > 0 or p in eq]
    repair_gap = needs_repair and not peer_repair_tools
    can_self_assist_repair = repair_gap and bool(self_repair_tools)

    any_winter_ready = any(s["is_winter_ready"] for s in stones)
    any_winter_freezing = any(s["is_winter_freezing"] for s in stones)
    any_summer_ready = any(s["is_summer_ready"] for s in stones)
    any_summer_overheating = any(s["is_summer_overheating"] for s in stones)

    antlion_freeze_ready = season == "summer" and any_summer_ready
    alerts: list[str] = []
    risk: str | None = None
    ready_to_leave = True

    if season in ("autumn", "spring"):
        status = "off_season_idle"
    elif not has_stone:
        status = "missing_heatrock"
        if season in ("winter", "summer"):
            risk = "missing_heatrock"
            ready_to_leave = False
            alerts.append(f"队友({peer_name})在{_SEASON_LABELS_ZH[season]}缺少暖石(heatrock)")
    elif season == "winter":
        if any_winter_freezing:
            status = "recharge_now"
            risk = "freezing_stone"
            ready_to_leave = False
            temp_txt = f"{temp:g}°C" if temp is not None else "低温"
            alerts.append(f"队友({peer_name})暖石{temp_txt}(<15°C)过冷，需立刻回火坑充能至>=60°C")
        elif any_winter_ready:
            status = "ready"
            ready_to_leave = True
        else:
            status = "needs_charge"
            ready_to_leave = False
            temp_txt = f"{temp:g}°C" if temp is not None else "温度未知"
            alerts.append(f"队友({peer_name})暖石{temp_txt}(<60°C)，出门前需在火坑充能")
    elif season == "summer":
        if any_summer_overheating:
            status = "rechill_now"
            risk = "overheating_stone"
            ready_to_leave = False
            temp_txt = f"{temp:g}°C" if temp is not None else "高温"
            alerts.append(f"队友({peer_name})暖石{temp_txt}(>=45°C)过热反烤，需立刻冰箱/吸热火坑降温")
        elif any_summer_ready:
            status = "ready"
            ready_to_leave = True
        else:
            status = "needs_chill"
            ready_to_leave = False
            temp_txt = f"{temp:g}°C" if temp is not None else "温度未知"
            alerts.append(f"队友({peer_name})暖石{temp_txt}(>5°C)，出门前需冰镇至<=5°C")
    else:
        status = "ready"

    if needs_repair and low_dur is not None:
        pct = int(round(low_dur * 100))
        if peer_repair_tools:
            alerts.append(f"队友({peer_name})暖石耐久{pct}%，可用随身{peer_repair_tools[0]}修复")
        elif can_self_assist_repair:
            alerts.append(f"队友({peer_name})暖石耐久{pct}%且缺修补工具，我方可持{self_repair_tools[0]}协助修复")
        else:
            alerts.append(f"队友({peer_name})暖石耐久{pct}%且双方均缺针线包/胶带(repair_gap)")

    return {
        "present": True,
        "dead": False,
        "name": peer_name,
        "has_heatrock": has_stone,
        "heatrock_count": count,
        "temperature": temp,
        "durability": low_dur,
        "cycles_remaining": low_cycles,
        "status": status,
        "risk": risk,
        "ready_to_leave": ready_to_leave,
        "needs_repair": needs_repair,
        "carried_repair_tools": peer_repair_tools,
        "repair_gap": repair_gap,
        "can_self_assist_repair": can_self_assist_repair,
        "antlion_freeze_ready": antlion_freeze_ready,
        "alerts": alerts,
    }


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    season = str(plan.get("season") or "unknown")
    season_zh = _SEASON_LABELS_ZH.get(season, "未知季节")
    status = str(plan.get("status") or "unknown")
    has_stone = bool(plan.get("has_heatrock"))
    temp = plan.get("temperature")
    dur = plan.get("durability")
    cycles = plan.get("cycles_remaining")
    risk = plan.get("risk")
    antlion_ready = bool(plan.get("antlion_freeze_ready"))
    needs_repair = bool(plan.get("needs_repair"))
    repair_tool = plan.get("recommended_repair_tool")
    repair_gap = plan.get("repair_gap")
    swap_avail = bool(plan.get("dual_stone_swap_available"))
    swap_source = plan.get("swap_source")
    unverified_ib = int(plan.get("unverified_iceboxes_ignored") or 0)

    temp_str = f"{float(temp):g}°C" if _valid_number(temp) else "温度未知"
    dur_str = ""
    if _valid_number(dur):
        pct = int(round(float(dur) * 100))
        cyc_txt = f"/余{int(cycles)}次" if type(cycles) is int else ""
        dur_str = f"（耐久{pct}%{cyc_txt}）"

    if status == "dead":
        line1 = f"暖石管理【{season_zh}】：角色处于死亡状态，暂不执行暖石操作。"
    elif status == "off_season_idle":
        stone_note = f"随身暖石 {temp_str}{dur_str}" if has_stone else "未携暖石"
        line1 = f"暖石管理【{season_zh}·淡季待机】：{stone_note}，温和季节无需主动充能或冰镇。"
    elif not has_stone:
        if plan.get("requires_researchlab2"):
            line1 = f"暖石管理【{season_zh}】：缺少暖石(heatrock)，必须先建造炼金引擎(researchlab2)才能解锁合成！"
        elif plan.get("can_craft_heatrock"):
            line1 = f"暖石管理【{season_zh}】：缺少暖石(heatrock)，材料与二本已齐，立即合成暖石。"
        else:
            missing = _as_dict(plan.get("missing_ingredients"))
            miss_txt = "、".join(
                f"{_INGREDIENT_LABELS_ZH.get(k, k)}x{v}" for k, v in missing.items()
            )
            line1 = (
                f"暖石管理【{season_zh}】：缺少暖石(heatrock)，需补齐材料（{miss_txt}）后在二本合成。"
                if miss_txt
                else f"暖石管理【{season_zh}】：缺少随身暖石(heatrock)，请先获取或合成暖石。"
            )
    elif status == "recharge_now":
        line1 = (
            f"暖石管理【{season_zh}·紧急】：随身暖石 {temp_str}{dur_str} 过冷(<15°C，{risk})，"
            "严禁放冰箱，立即靠近火坑充能至>=60°C！"
        )
    elif status == "rechill_now":
        line1 = (
            f"暖石管理【{season_zh}·紧急】：随身暖石 {temp_str}{dur_str} 过热(>=45°C，{risk})会加速中暑，"
            "立即冰镇至<=5°C！"
        )
    elif status == "needs_charge":
        line1 = f"暖石管理【{season_zh}】：随身暖石 {temp_str}{dur_str} 未满热，出门前先在火坑充能至>=60°C（勿放冰箱）。"
    elif status == "needs_chill":
        line1 = f"暖石管理【{season_zh}】：随身暖石 {temp_str}{dur_str} 未冰透，出门前在冰箱或吸热火坑降温至<=5°C。"
    elif status == "ready":
        if season == "summer" and antlion_ready:
            line1 = f"暖石管理【{season_zh}·就绪】：随身暖石 {temp_str}{dur_str} 已冰镇(<=5°C)，可安全出门且蚁狮冰冻已就绪！"
        elif season == "winter":
            line1 = f"暖石管理【{season_zh}·就绪】：随身暖石 {temp_str}{dur_str} 已充热(>=60°C)，可安全出门（严禁存冰箱）。"
        else:
            line1 = f"暖石管理【{season_zh}·就绪】：随身暖石 {temp_str}{dur_str} 状态良好。"
    else:
        line1 = f"暖石管理【{season_zh}】：随身暖石 {temp_str}{dur_str}。"

    if unverified_ib > 0:
        line1 += f"（已忽略{unverified_ib}个未核验冰箱）"

    lines: list[str] = [line1]

    # Line 2: prioritize dual-stone swap or repair warning or top action.
    if swap_avail and swap_source == "icebox":
        lines.append("双石速换：已核验冰箱内有冰镇备用暖石，可直接执行 swap_with_icebox_stone 瞬间换石出门！")
    elif swap_avail and swap_source == "firepit":
        lines.append("双石速换：火坑旁有已烘热备用暖石，可直接执行 swap_with_firepit_stone 瞬间换石出门！")

    if needs_repair:
        if repair_tool:
            tool_zh = _REPAIR_TOOL_LABELS_ZH.get(str(repair_tool), str(repair_tool))
            lines.append(f"耐久修复：暖石耐久低于25%{dur_str}，立即用随身{tool_zh}({repair_tool})修补以防8次循环后碎裂。")
        elif repair_gap:
            lines.append(f"耐久缺口(repair_gap)：暖石耐久低于25%{dur_str}，随身缺少针线包(sewing_kit)或可靠胶带(trusty_tape)！")

    peer_audit = _as_dict(plan.get("peer_audit"))
    peer_alerts = _as_list(peer_audit.get("alerts"))
    if peer_alerts and len(lines) < 3:
        first_alert = str(peer_alerts[0]).strip()
        if first_alert:
            lines.append(f"队友巡检：{first_alert}")
    elif len(lines) < 2:
        actions = _as_list(plan.get("priority_actions"))
        if actions and isinstance(actions[0], dict):
            top_reason = str(actions[0].get("reason") or "").strip()
            if top_reason:
                lines.append(f"优先动作：{top_reason}")

    return lines[:3]


def evaluate_thermal_stone(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_fixtures: Any = None,
    containers: Any = None,
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate DST Thermal Stone (``heatrock``) readiness, seasonal charge/chill, swap, durability, and Antlion synergy.

    Pure, deterministic, zero-I/O, zero-mutation function.
    """
    obs_dict = _as_dict(obs)
    peer_dict = _as_dict(peer_obs)

    resolved_season = _resolve_season(obs_dict, peer_dict, season)
    self_dead = _is_dead_obs(obs_dict)

    self_inv, carried_stones, self_eq = _extract_inventory_and_stones(obs_dict)
    carried_count = len(carried_stones)
    has_heatrock = carried_count > 0

    container_info = _inspect_containers(obs_dict, peer_dict, containers)
    verified_icebox_count: int = container_info["verified_icebox_count"]
    observed_icebox_count: int = container_info["observed_icebox_count"]
    unverified_iceboxes_ignored: int = container_info["unverified_iceboxes_ignored"]
    unverified_containers_ignored: int = container_info["unverified_containers_ignored"]
    icebox_heatrocks: list[dict[str, Any]] = container_info["icebox_heatrocks"]
    other_container_heatrocks: list[dict[str, Any]] = container_info["other_container_heatrocks"]
    container_repair_tools: list[str] = container_info["container_repair_tools"]

    fixtures = _collect_camp_fixtures(obs_dict, peer_dict, camp_fixtures)
    has_researchlab2 = HEATROCK_REQUIRED_TECH in fixtures
    has_firepit = "firepit" in fixtures
    has_campfire = "campfire" in fixtures
    has_coldfirepit = "coldfirepit" in fixtures
    has_coldfire = "coldfire" in fixtures
    has_icebox = ("icebox" in fixtures) or (observed_icebox_count > 0)

    firepit_spares = _detect_firepit_spare_heatrocks(obs_dict, peer_dict, camp_fixtures, has_firepit)
    ready_firepit_spares = [s for s in firepit_spares if s["is_winter_ready"]]
    firepit_spare_ready = bool(ready_firepit_spares)

    # Verified icebox chilled spares: inside verified icebox and either <= 5°C or not explicitly warm/hot.
    ready_icebox_spares = [
        s
        for s in icebox_heatrocks
        if s["is_summer_ready"]
        or (s["temperature"] is None and not s["explicit_hot"] and not s["explicit_warm"])
    ]

    # Carried repair tools (sewing_kit preferred over trusty_tape).
    carried_repair_tools = [
        p for p in REPAIR_TOOL_PREFABS if self_inv.get(p, 0) > 0 or p in self_eq
    ]

    # Crafting prerequisite check against HEATROCK_RECIPE (rocks:10, pickaxe:1, flint:3).
    missing_ingredients: dict[str, int] = {}
    for prefab, req_qty in HEATROCK_RECIPE.items():
        have = self_inv.get(prefab, 0)
        if prefab == "pickaxe" and have == 0 and "pickaxe" in self_eq:
            have = 1
        if have < req_qty:
            missing_ingredients[prefab] = req_qty - have

    requires_researchlab2 = (not has_heatrock) and (not has_researchlab2)
    can_craft_heatrock = has_researchlab2 and (len(missing_ingredients) == 0)

    # Peer audit.
    peer_audit = _audit_peer_heatrock(peer_dict, resolved_season, carried_repair_tools)

    # Primary carried stone stats.
    primary_stone = _select_primary_stone(carried_stones, resolved_season)
    primary_temp = primary_stone["temperature"] if primary_stone is not None else None
    lowest_durability, lowest_cycles = _lowest_durability(carried_stones)
    needs_repair = any(s["needs_repair"] for s in carried_stones)

    any_winter_ready = any(s["is_winter_ready"] for s in carried_stones)
    any_winter_freezing = any(s["is_winter_freezing"] for s in carried_stones)
    any_summer_ready = any(s["is_summer_ready"] for s in carried_stones)
    any_summer_overheating = any(s["is_summer_overheating"] for s in carried_stones)

    forbid_icebox_storage = resolved_season == "winter"
    antlion_freeze_ready = (not self_dead) and (resolved_season == "summer") and any_summer_ready
    team_antlion_freeze_ready = antlion_freeze_ready or bool(peer_audit.get("antlion_freeze_ready"))

    priority_actions: list[dict[str, Any]] = []
    blocked_actions: list[dict[str, Any]] = []

    status = "ready"
    recommended_action = "ready_to_leave"
    risk: str | None = None
    ready_to_leave = True
    dual_stone_swap_available = False
    swap_source: str | None = None
    swap_target_guid: Any = None
    recommended_repair_tool: str | None = None
    repair_gap: dict[str, Any] | None = None

    # Winter hard rule: NEVER put heatrock in icebox during winter.
    if forbid_icebox_storage:
        blocked_actions.append({
            "action": "store_heatrock_in_icebox",
            "block_reason": "winter_forbid_icebox_heatrock",
            "reason": "冬季严禁将暖石(heatrock)放入冰箱(icebox)，冰箱会迅速吸干暖石热量导致冻伤",
        })

    if self_dead:
        status = "dead"
        recommended_action = "none"
        ready_to_leave = False
    elif resolved_season in ("autumn", "spring"):
        status = "off_season_idle"
        recommended_action = "idle"
        risk = None
        ready_to_leave = True
    elif not has_heatrock:
        # Check if a verified container already holds a spare heatrock we can retrieve.
        verified_spares = (
            ready_icebox_spares + icebox_heatrocks + other_container_heatrocks
            if resolved_season == "summer"
            else other_container_heatrocks + icebox_heatrocks
        )
        if verified_spares:
            chosen_spare = verified_spares[0]
            src_prefab = chosen_spare.get("container_prefab", "container")
            src_guid = chosen_spare.get("container_guid")
            status = "missing_heatrock"
            recommended_action = "retrieve_heatrock_from_container"
            risk = "missing_heatrock" if resolved_season in ("winter", "summer") else None
            ready_to_leave = False
            priority_actions.append({
                "action": "retrieve_heatrock_from_container",
                "urgency": "high" if resolved_season in ("winter", "summer") else "medium",
                "target": src_prefab,
                "container_guid": src_guid,
                "reason": f"已核验容器({src_prefab})内有闲置暖石(heatrock)，立即取出并按当前季节调温后携行",
            })
        else:
            status = "missing_heatrock"
            risk = "missing_heatrock" if resolved_season in ("winter", "summer") else None
            ready_to_leave = False
            urgency = "critical" if resolved_season in ("winter", "summer") else "medium"
            if not has_researchlab2:
                recommended_action = "build_researchlab2_first"
                priority_actions.append({
                    "action": "build_researchlab2_first",
                    "urgency": urgency,
                    "target": HEATROCK_REQUIRED_TECH,
                    "recipe": dict(HEATROCK_RECIPE),
                    "missing_ingredients": dict(missing_ingredients),
                    "reason": (
                        "合成暖石(heatrock：石头10+鹤嘴锄1+燧石3)必须先建造炼金引擎(researchlab2)，"
                        "营地尚未检测到二本，先建炼金引擎再造暖石"
                    ),
                })
            elif can_craft_heatrock:
                recommended_action = "craft_heatrock"
                priority_actions.append({
                    "action": "craft_heatrock",
                    "urgency": urgency,
                    "target": HEATROCK_PREFAB,
                    "station": HEATROCK_REQUIRED_TECH,
                    "recipe": dict(HEATROCK_RECIPE),
                    "reason": "炼金引擎(researchlab2)与配方材料(石头10+鹤嘴锄1+燧石3)已齐，立即合成暖石(heatrock)",
                })
            else:
                recommended_action = "gather_heatrock_materials"
                miss_txt = "、".join(
                    f"{_INGREDIENT_LABELS_ZH.get(k, k)}x{v}" for k, v in missing_ingredients.items()
                )
                priority_actions.append({
                    "action": "gather_heatrock_materials",
                    "urgency": urgency,
                    "target": HEATROCK_PREFAB,
                    "station": HEATROCK_REQUIRED_TECH,
                    "recipe": dict(HEATROCK_RECIPE),
                    "missing_ingredients": dict(missing_ingredients),
                    "reason": f"二本已就绪但缺少暖石材料（{miss_txt}），先补齐材料再合成暖石",
                })
    elif resolved_season == "winter":
        # Warn if any stone is sitting in an icebox during winter.
        if icebox_heatrocks:
            priority_actions.append({
                "action": "remove_heatrock_from_icebox",
                "urgency": "medium",
                "target": "icebox",
                "container_guid": icebox_heatrocks[0].get("container_guid"),
                "reason": "冬季检测到已核验冰箱内存有暖石，立即取出放到火坑旁保温（冬季严禁将暖石放冰箱）",
            })

        charge_target = "firepit" if has_firepit else ("campfire" if has_campfire else "build_firepit")
        if any_winter_freezing:
            status = "recharge_now"
            risk = "freezing_stone"
            ready_to_leave = False
            if firepit_spare_ready:
                dual_stone_swap_available = True
                swap_source = "firepit"
                recommended_action = "swap_with_firepit_stone"
                priority_actions.insert(0, {
                    "action": "swap_with_firepit_stone",
                    "urgency": "critical",
                    "risk": "freezing_stone",
                    "target": "firepit",
                    "target_temp": WINTER_READY_TEMP,
                    "current_temp": primary_temp,
                    "spare_temp": ready_firepit_spares[0]["temperature"],
                    "reason": "随身暖石过冷(<15°C)且火坑旁已有烘热备用暖石(>=60°C)，立即双石互换并把冷石留在火坑旁充能",
                })
            else:
                recommended_action = "recharge_now"
                priority_actions.insert(0, {
                    "action": "recharge_now",
                    "urgency": "critical",
                    "risk": "freezing_stone",
                    "target": charge_target,
                    "target_temp": WINTER_READY_TEMP,
                    "current_temp": primary_temp,
                    "reason": (
                        f"冬季随身暖石温度过低({primary_temp:g}°C < 15°C，freezing_stone)，"
                        f"立即靠近{charge_target}猛火充能至 >= {WINTER_READY_TEMP:g}°C！"
                        if primary_temp is not None
                        else f"冬季随身暖石处于低温状态(freezing_stone)，立即靠近{charge_target}充能至 >= {WINTER_READY_TEMP:g}°C！"
                    ),
                })
        elif any_winter_ready:
            status = "ready"
            recommended_action = "ready_to_leave"
            risk = None
            ready_to_leave = True
        else:
            status = "needs_charge"
            risk = None
            ready_to_leave = False
            if firepit_spare_ready:
                dual_stone_swap_available = True
                swap_source = "firepit"
                recommended_action = "swap_with_firepit_stone"
                priority_actions.insert(0, {
                    "action": "swap_with_firepit_stone",
                    "urgency": "high",
                    "target": "firepit",
                    "target_temp": WINTER_READY_TEMP,
                    "current_temp": primary_temp,
                    "spare_temp": ready_firepit_spares[0]["temperature"],
                    "reason": "火坑旁已有烘热备用暖石(>=60°C)，出门前直接双石速换即可满热出发",
                })
            else:
                recommended_action = "charge_at_firepit"
                priority_actions.insert(0, {
                    "action": "charge_at_firepit",
                    "urgency": "high" if primary_temp is not None else "medium",
                    "target": charge_target,
                    "target_temp": WINTER_READY_TEMP,
                    "current_temp": primary_temp,
                    "reason": (
                        f"冬季随身暖石当前 {primary_temp:g}°C（未达 60°C），出门前先在{charge_target}猛火充能至 >= 60°C"
                        if primary_temp is not None
                        else f"冬季随身暖石温度未确认，出门前先在{charge_target}旁烘热至 >= 60°C"
                    ),
                })
    elif resolved_season == "summer":
        chill_sources: list[str] = []
        if has_icebox:
            chill_sources.append("icebox")
        if has_coldfirepit:
            chill_sources.append("coldfirepit")
        elif has_coldfire:
            chill_sources.append("coldfire")
        chill_target = chill_sources[0] if chill_sources else "build_coldfirepit_or_icebox"

        if any_summer_overheating:
            status = "rechill_now"
            risk = "overheating_stone"
            ready_to_leave = False
            if ready_icebox_spares:
                chosen_ib = ready_icebox_spares[0]
                dual_stone_swap_available = True
                swap_source = "icebox"
                swap_target_guid = chosen_ib.get("container_guid")
                recommended_action = "swap_with_icebox_stone"
                priority_actions.append({
                    "action": "swap_with_icebox_stone",
                    "urgency": "critical",
                    "risk": "overheating_stone",
                    "target": "icebox",
                    "container_guid": swap_target_guid,
                    "target_temp": SUMMER_READY_TEMP,
                    "current_temp": primary_temp,
                    "spare_temp": chosen_ib["temperature"],
                    "reason": (
                        f"夏季随身暖石过热({primary_temp:g}°C >= 45°C，overheating_stone 会加速过热)，"
                        "已核验冰箱内有冰镇备用暖石，立即执行双石速换并将热石放入冰箱降温！"
                        if primary_temp is not None
                        else "夏季随身暖石过热(overheating_stone)，已核验冰箱内有冰镇备用暖石，立即双石速换！"
                    ),
                })
            else:
                recommended_action = "rechill_now"
                priority_actions.append({
                    "action": "rechill_now",
                    "urgency": "critical",
                    "risk": "overheating_stone",
                    "target": chill_target,
                    "chill_sources": chill_sources,
                    "target_temp": SUMMER_READY_TEMP,
                    "current_temp": primary_temp,
                    "reason": (
                        f"夏季随身暖石过热({primary_temp:g}°C >= 45°C，overheating_stone 随身携带反而更快烤熟角色)，"
                        f"立即放进冰箱(icebox)或吸热火坑(coldfirepit)降温至 <= {SUMMER_READY_TEMP:g}°C！"
                        if primary_temp is not None
                        else f"夏季随身暖石过热(overheating_stone)，立即通过{chill_target}降温至 <= {SUMMER_READY_TEMP:g}°C！"
                    ),
                })
        elif any_summer_ready:
            status = "ready"
            recommended_action = "ready_to_leave"
            risk = None
            ready_to_leave = True
        else:
            status = "needs_chill"
            risk = None
            ready_to_leave = False
            if ready_icebox_spares:
                chosen_ib = ready_icebox_spares[0]
                dual_stone_swap_available = True
                swap_source = "icebox"
                swap_target_guid = chosen_ib.get("container_guid")
                recommended_action = "swap_with_icebox_stone"
                priority_actions.append({
                    "action": "swap_with_icebox_stone",
                    "urgency": "high",
                    "target": "icebox",
                    "container_guid": swap_target_guid,
                    "target_temp": SUMMER_READY_TEMP,
                    "current_temp": primary_temp,
                    "spare_temp": chosen_ib["temperature"],
                    "reason": "已核验冰箱内已有冰镇备用暖石(<=5°C)，出门前直接执行双石速换即可冰凉出发",
                })
            else:
                recommended_action = "chill_heatrock"
                priority_actions.append({
                    "action": "chill_heatrock",
                    "urgency": "high" if primary_temp is not None else "medium",
                    "target": chill_target,
                    "chill_sources": chill_sources,
                    "target_temp": SUMMER_READY_TEMP,
                    "current_temp": primary_temp,
                    "reason": (
                        f"夏季随身暖石当前 {primary_temp:g}°C（高于 5°C），出门前先在冰箱(icebox)或吸热火坑(coldfirepit)冰镇至 <= 5°C"
                        if primary_temp is not None
                        else "夏季随身暖石温度未确认，出门前先在冰箱(icebox)或吸热火坑(coldfirepit)冰镇至 <= 5°C"
                    ),
                })
    else:
        # Unknown season with carried stone.
        status = "ready"
        recommended_action = "ready_to_leave"
        ready_to_leave = True

    # Durability repair evaluation (DST heatrock loses 12.5% per cycle; 8 cycles -> breaks!).
    if (not self_dead) and has_heatrock and needs_repair and lowest_durability is not None:
        pct = int(round(lowest_durability * 100))
        repair_urgency = "high" if lowest_durability <= HEATROCK_DURABILITY_LOSS_PER_CYCLE + 1e-9 else "medium"
        if carried_repair_tools:
            recommended_repair_tool = carried_repair_tools[0]
            tool_zh = _REPAIR_TOOL_LABELS_ZH.get(recommended_repair_tool, recommended_repair_tool)
            priority_actions.append({
                "action": "repair_heatrock",
                "urgency": repair_urgency,
                "target": HEATROCK_PREFAB,
                "tool": recommended_repair_tool,
                "durability": lowest_durability,
                "cycles_remaining": lowest_cycles,
                "reason": (
                    f"暖石耐久仅剩 {pct}%（<25%，剩余约 {lowest_cycles} 次冷热循环，满8次会碎裂），"
                    f"立即使用随身{tool_zh}({recommended_repair_tool})修复"
                ),
            })
            if status == "ready":
                recommended_action = "repair_heatrock"
        else:
            repair_gap = {
                "missing_tools": list(REPAIR_TOOL_PREFABS),
                "durability": lowest_durability,
                "cycles_remaining": lowest_cycles,
                "available_in_verified_container": list(container_repair_tools),
                "reason": (
                    f"暖石耐久仅剩 {pct}%（<25%），随身未携带针线包(sewing_kit)或可靠胶带(trusty_tape)，"
                    "存在碎裂缺口(repair_gap)"
                ),
            }
            priority_actions.append({
                "action": "acquire_repair_tool",
                "urgency": repair_urgency,
                "target": "sewing_kit",
                "alternatives": list(REPAIR_TOOL_PREFABS),
                "durability": lowest_durability,
                "cycles_remaining": lowest_cycles,
                "available_in_verified_container": list(container_repair_tools),
                "reason": repair_gap["reason"],
            })

    # Cooperative peer repair assistance if self carries a repair tool and peer has a repair gap.
    if (not self_dead) and peer_audit.get("can_self_assist_repair"):
        assist_tool = carried_repair_tools[0]
        priority_actions.append({
            "action": "assist_peer_repair_heatrock",
            "urgency": "medium",
            "target": peer_audit["name"],
            "tool": assist_tool,
            "peer_durability": peer_audit["durability"],
            "reason": f"队友({peer_audit['name']})暖石耐久不足25%且缺少修补工具，可携带{assist_tool}协助修补",
        })

    plan: dict[str, Any] = {
        "season": resolved_season,
        "status": status,
        "recommended_action": recommended_action,
        "risk": risk,
        "ready_to_leave": ready_to_leave,
        "has_heatrock": has_heatrock,
        "heatrock_count": carried_count,
        "carried_stones": carried_stones,
        "temperature": primary_temp,
        "durability": lowest_durability,
        "cycles_remaining": lowest_cycles,
        "needs_repair": needs_repair,
        "carried_repair_tools": carried_repair_tools,
        "recommended_repair_tool": recommended_repair_tool,
        "repair_gap": repair_gap,
        "antlion_freeze_ready": antlion_freeze_ready,
        "team_antlion_freeze_ready": team_antlion_freeze_ready,
        "forbid_icebox_storage": forbid_icebox_storage,
        "dual_stone_swap_available": dual_stone_swap_available,
        "swap_source": swap_source,
        "swap_target_guid": swap_target_guid,
        "icebox_spare_count": len(icebox_heatrocks),
        "verified_icebox_count": verified_icebox_count,
        "unverified_iceboxes_ignored": unverified_iceboxes_ignored,
        "unverified_containers_ignored": unverified_containers_ignored,
        "firepit_spare_ready": firepit_spare_ready,
        "camp_fixtures_detected": sorted(fixtures),
        "has_researchlab2": has_researchlab2,
        "requires_researchlab2": requires_researchlab2,
        "can_craft_heatrock": can_craft_heatrock,
        "recipe": dict(HEATROCK_RECIPE),
        "missing_ingredients": missing_ingredients,
        "has_firepit": has_firepit,
        "has_coldfirepit": has_coldfirepit,
        "has_icebox": has_icebox,
        "peer_audit": peer_audit,
        "priority_actions": priority_actions,
        "blocked_actions": blocked_actions,
        "summary_lines": [],
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_thermal_stone_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese thermal stone summary from ``evaluate_thermal_stone``."""
    if not isinstance(plan, dict):
        return "暖石管理【未知季节】：暂无有效暖石状态数据。"
    existing = plan.get("summary_lines")
    if isinstance(existing, list):
        clean = [s.strip() for s in existing if isinstance(s, str) and s.strip()]
        if clean:
            return "\n".join(clean[:3])
    return "\n".join(_build_summary_lines(plan)[:3])


__all__ = [
    "HEATROCK_PREFAB",
    "HEATROCK_RECIPE",
    "HEATROCK_REQUIRED_TECH",
    "HEATROCK_TECH_TIER",
    "HEATROCK_MAX_CYCLES",
    "HEATROCK_DURABILITY_LOSS_PER_CYCLE",
    "HEATROCK_REPAIR_THRESHOLD",
    "REPAIR_TOOL_PREFABS",
    "WINTER_READY_TEMP",
    "WINTER_COLD_DANGER_TEMP",
    "SUMMER_READY_TEMP",
    "SUMMER_HOT_DANGER_TEMP",
    "VALID_SEASONS",
    "evaluate_thermal_stone",
    "format_thermal_stone_brief",
]
