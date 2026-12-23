"""Pure fuel economy, authentic DST compatibility, and refuel safety manager for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy helper:
- Enforces authentic DST fuel compatibility across burnable camp fixtures
  (``firepit``, ``campfire``, ``firesuppressor``), endothermic fire fixtures
  (``coldfirepit``, ``coldfire``), and cave light gear (``lantern``, ``minerhat``).
- Ranks fuels by economic cost while protecting emergency survival reserves
  (``cutgrass:5``, ``twigs:2``, ``log:2``), camp progression ``charcoal``
  (before ``cookpot``/``meatrack`` are built), refined ``boards``, and
  strictly forbidden high-value / non-fuel items (``gears``, ``goldnugget``,
  ``seeds``, ``*_seeds``, ``abigail_flower``, ``heatrock``, ``footballhat``,
  ``spear``, ``livinglog``).
- Emits fixture refuel targets aligned with upstream
  ``Fern-DST/python/common/refueling.py`` and ``common/camp_work.py``.
"""
from __future__ import annotations

import math
import re
from typing import Any

# Emergency survival reserves (aligned with buddy_household.KEEP).
EMERGENCY_RESERVES: dict[str, int] = {
    "cutgrass": 5,
    "twigs": 2,
    "log": 2,
}

# Most economical first for firepit / campfire / firesuppressor.
# Tier 1: pinecone / twiggy_nut / acorn / spoiled_food (low-value waste)
# Tier 2: cutgrass / twigs (surplus above reserve)
# Tier 3: log (surplus above reserve)
# Tier 4: poop / guano (lower priority than logs/twigs; skipped if farm manure needed)
# Tier 5: charcoal (PROTECTED while camp lacks cookpot or meatrack unless critical)
# Tier 6: boards (PROTECTED unless critical and zero other burnable fuel exists)
BURNABLE_FUEL_RANK: tuple[str, ...] = (
    "pinecone",
    "twiggy_nut",
    "acorn",
    "spoiled_food",
    "cutgrass",
    "twigs",
    "log",
    "poop",
    "guano",
    "charcoal",
    "boards",
)

# Endothermic fire (coldfirepit / coldfire): chemical nitre first, then burnables.
CHEMICAL_COLDFIRE_FUEL_RANK: tuple[str, ...] = (
    "nitre",
    "log",
    "twigs",
    "cutgrass",
)

# Cave / portable light equipment (lantern / minerhat): strictly light fuels only.
LIGHT_FUEL_RANK: tuple[str, ...] = (
    "lightbulb",
    "slurtleslime",
    "fireflies",
)

# High-value / progression / non-fuel items that must NEVER be burned under any urgency.
# Any "*_seeds" prefab is also strictly forbidden via is_forbidden_fuel().
FORBIDDEN_FUELS: frozenset[str] = frozenset({
    "gears",
    "goldnugget",
    "seeds",
    "abigail_flower",
    "heatrock",
    "footballhat",
    "spear",
    "livinglog",
})

# Upstream Fern-DST/python/common/refueling.py FUEL_PREFABS reference set.
UPSTREAM_REFUEL_PREFABS: frozenset[str] = frozenset({
    "log",
    "charcoal",
    "pinecone",
    "acorn",
    "twiggy_nut",
    "twigs",
    "cutgrass",
    "nitre",
})

BURNABLE_TARGETS: frozenset[str] = frozenset({"firepit", "campfire", "firesuppressor"})
COLDFIRE_TARGETS: frozenset[str] = frozenset({"coldfirepit", "coldfire"})
LIGHT_EQUIPMENT_TARGETS: frozenset[str] = frozenset({"lantern", "minerhat"})
ALL_FIXTURE_TARGETS: frozenset[str] = BURNABLE_TARGETS | COLDFIRE_TARGETS

SMALL_BURNABLES: frozenset[str] = frozenset({
    "pinecone",
    "twiggy_nut",
    "acorn",
    "spoiled_food",
    "cutgrass",
    "twigs",
})

CRITICAL_FUEL_THRESHOLD: float = 0.25
CRITICAL_FLINGO_THRESHOLD: float = 0.20
SOON_FUEL_THRESHOLD: float = 0.45
MAX_REFUEL_COUNT: int = 10

_BUILDING_ID_RE = re.compile(r"building:[0-9]{1,30}")
_URGENCY_ORDER: dict[str, int] = {"ok": 0, "soon": 1, "critical": 2}
_URGENCY_LABELS_ZH: dict[str, str] = {
    "critical": "紧急",
    "soon": "需补柴",
    "ok": "充足",
}


def is_forbidden_fuel(prefab: Any) -> bool:
    """Return True if ``prefab`` is strictly forbidden from ever being burned."""
    if not isinstance(prefab, str) or not prefab:
        return True
    return prefab in FORBIDDEN_FUELS or prefab.endswith("_seeds")


def _valid_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _positive_int(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _normalize_fuel_pct(raw: Any) -> float | None:
    """Normalize a fuel reading into ``0.0..1.0`` (accepting ``0..1`` or ``0..100``)."""
    if not _valid_number(raw):
        return None
    val = float(raw)
    if val < 0.0:
        return 0.0
    if val > 1.0:
        val = val / 100.0
    return max(0.0, min(1.0, val))


def _normalize_inventory(inventory: Any) -> dict[str, int]:
    """Build a fresh, sanitized ``{prefab: positive_int}`` dict without mutating input."""
    counts: dict[str, int] = {}
    if isinstance(inventory, dict):
        # Support upstream player.inventory shape {"items": [...], "equipped": [...]}.
        if ("items" in inventory or "equipped" in inventory) and (
            isinstance(inventory.get("items"), list)
            or isinstance(inventory.get("equipped"), list)
        ):
            for group in ("items", "equipped"):
                for entry in _as_list(inventory.get(group)):
                    item = _as_dict(entry)
                    prefab = item.get("prefab")
                    qty = _positive_int(item.get("count", 1))
                    if isinstance(prefab, str) and prefab and qty > 0:
                        counts[prefab] = counts.get(prefab, 0) + qty
            return counts
        for prefab, raw_qty in inventory.items():
            qty = _positive_int(raw_qty)
            if isinstance(prefab, str) and prefab and qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
        return counts
    if isinstance(inventory, list):
        for entry in inventory:
            item = _as_dict(entry)
            prefab = item.get("prefab")
            qty = _positive_int(item.get("count", 1))
            if isinstance(prefab, str) and prefab and qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
    return counts


def _extract_household_available(household: Any, slot: Any) -> dict[str, int] | None:
    """Return sanitized ``household['members'][slot]['available']`` dict if present."""
    if not isinstance(household, dict) or not isinstance(slot, str) or not slot:
        return None
    members = _as_dict(household.get("members"))
    member = _as_dict(members.get(slot))
    raw_avail = member.get("available")
    if not isinstance(raw_avail, dict):
        return None
    avail: dict[str, int] = {}
    for prefab, raw_qty in raw_avail.items():
        qty = _positive_int(raw_qty)
        if isinstance(prefab, str) and prefab and qty > 0:
            avail[prefab] = qty
    return avail


def _rank_for_target(target_prefab: Any) -> tuple[str, ...] | None:
    if not isinstance(target_prefab, str):
        return None
    if target_prefab in BURNABLE_TARGETS:
        return BURNABLE_FUEL_RANK
    if target_prefab in COLDFIRE_TARGETS:
        return CHEMICAL_COLDFIRE_FUEL_RANK
    if target_prefab in LIGHT_EQUIPMENT_TARGETS:
        return LIGHT_FUEL_RANK
    return None


def _desired_count(prefab: str, usable: int, *, critical: bool, dipped: bool) -> int:
    """Choose a conservative refuel count in ``1..10`` bounded by ``usable``."""
    if usable <= 0:
        return 0
    if dipped:
        return 1
    if critical and prefab in SMALL_BURNABLES:
        desired = 2
    else:
        desired = 1
    return max(1, min(MAX_REFUEL_COUNT, desired, usable))


def _select_best_fuel_internal(
    inv: dict[str, int],
    target_prefab: Any,
    *,
    urgency: str = "soon",
    camp_has_cookpot: bool = True,
    camp_has_meatrack: bool = True,
    need_compost: bool = False,
    need_manure: bool = False,
    avail_cap: dict[str, int] | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    rank = _rank_for_target(target_prefab)
    if rank is None:
        return None, []

    norm_urgency = str(urgency).strip().lower() if isinstance(urgency, str) else "soon"
    critical = norm_urgency == "critical"
    charcoal_protected = (not bool(camp_has_cookpot)) or (not bool(camp_has_meatrack))

    # Track protected fuels carried in inventory that are blocked by policy.
    protected_skipped: list[str] = []

    def _record_protected(prefab: str) -> None:
        if prefab not in protected_skipped:
            protected_skipped.append(prefab)

    # Pre-scan carried items in rank order to identify policy-protected fuels.
    for prefab in rank:
        if is_forbidden_fuel(prefab):
            continue
        raw_qty = inv.get(prefab, 0)
        if raw_qty <= 0:
            continue
        if prefab == "boards" and not critical:
            _record_protected(prefab)
        elif prefab == "charcoal" and charcoal_protected and not critical:
            _record_protected(prefab)
        elif prefab == "spoiled_food" and need_compost and not critical:
            _record_protected(prefab)
        elif prefab in ("poop", "guano") and need_manure and not critical:
            _record_protected(prefab)
        elif prefab in EMERGENCY_RESERVES and not critical:
            reserve = EMERGENCY_RESERVES[prefab]
            if raw_qty <= reserve:
                _record_protected(prefab)

    def _finalize(
        prefab: str,
        usable: int,
        *,
        dipped: bool,
        reason: str,
    ) -> tuple[dict[str, Any], list[str]]:
        raw_qty = inv.get(prefab, 0)
        count = _desired_count(prefab, usable, critical=critical, dipped=dipped)
        actually_dipped = (
            prefab in EMERGENCY_RESERVES
            and (raw_qty - count) < EMERGENCY_RESERVES[prefab]
        )
        skipped = [p for p in protected_skipped if p != prefab]
        return (
            {
                "fuel_prefab": prefab,
                "count": count,
                "protected_skipped": skipped,
                "dipped_reserve": actually_dipped,
                "reason": reason,
            },
            skipped,
        )

    # Pass 1: Standard economical surplus (never dips reserve, respects household available cap,
    # never uses protected charcoal, boards, or farm-needed compost/manure).
    for prefab in rank:
        if is_forbidden_fuel(prefab):
            continue
        raw_qty = inv.get(prefab, 0)
        if raw_qty <= 0:
            continue
        if prefab == "boards":
            continue
        if prefab == "charcoal" and charcoal_protected:
            continue
        if prefab == "spoiled_food" and need_compost:
            continue
        if prefab in ("poop", "guano") and need_manure:
            continue

        reserve = EMERGENCY_RESERVES.get(prefab, 0)
        surplus = max(0, raw_qty - reserve)
        if avail_cap is not None:
            usable = min(surplus, avail_cap.get(prefab, 0))
        else:
            usable = surplus
        if usable <= 0:
            continue

        if target_prefab in COLDFIRE_TARGETS and prefab == "nitre":
            reason = "冷火坑优先使用最佳化学燃料 nitre"
        elif target_prefab in LIGHT_EQUIPMENT_TARGETS:
            reason = f"照明装备 {target_prefab} 使用专用光源燃料 {prefab}"
        elif reserve > 0:
            reason = f"使用超出应急底线({reserve})的富余燃料 {prefab}"
        else:
            reason = f"按燃料经济性优先选用低成本燃料 {prefab}"
        return _finalize(prefab, usable, dipped=False, reason=reason)

    if not critical:
        return None, protected_skipped

    # Pass 1b (critical only): If household available cap cleared surplus during an urgent
    # state (e.g., buddy_household urgent clear), still prefer non-reserve surplus from
    # actual inventory before dipping into emergency reserves or protected fuels.
    if avail_cap is not None:
        for prefab in rank:
            if is_forbidden_fuel(prefab):
                continue
            raw_qty = inv.get(prefab, 0)
            if raw_qty <= 0:
                continue
            if prefab == "boards":
                continue
            if prefab == "charcoal" and charcoal_protected:
                continue
            if prefab == "spoiled_food" and need_compost:
                continue
            if prefab in ("poop", "guano") and need_manure:
                continue
            reserve = EMERGENCY_RESERVES.get(prefab, 0)
            surplus = max(0, raw_qty - reserve)
            if surplus > 0:
                return _finalize(
                    prefab,
                    surplus,
                    dipped=False,
                    reason=f"紧急保命状态，动用背包富余燃料 {prefab}",
                )

    # Pass 2 (critical only): Allow dipping into emergency reserves (cutgrass/twigs/log).
    for prefab in rank:
        if is_forbidden_fuel(prefab):
            continue
        if prefab not in EMERGENCY_RESERVES:
            continue
        raw_qty = inv.get(prefab, 0)
        if raw_qty > 0:
            return _finalize(
                prefab,
                raw_qty,
                dipped=True,
                reason=f"紧急保命状态，允许动用应急底线燃料 {prefab}",
            )

    # Pass 3 (critical only): Last-resort burnables — farm-needed waste, then protected
    # charcoal, then boards ONLY when zero other burnable fuel exists.
    last_resort_order = ("spoiled_food", "poop", "guano", "charcoal", "boards")
    for prefab in last_resort_order:
        if prefab not in rank or is_forbidden_fuel(prefab):
            continue
        raw_qty = inv.get(prefab, 0)
        if raw_qty <= 0:
            continue
        if prefab == "boards":
            reason = "紧急保命且无其他可燃物，兜底燃烧 boards"
        elif prefab == "charcoal":
            reason = "紧急保命无常规燃料，临时动用受保护的 charcoal"
        else:
            reason = f"紧急保命无常规燃料，临时动用 {prefab}"
        return _finalize(prefab, raw_qty, dipped=False, reason=reason)

    return None, protected_skipped


def select_best_fuel(
    inventory: Any,
    target_prefab: str,
    *,
    urgency: str = "soon",
    camp_has_cookpot: bool = True,
    camp_has_meatrack: bool = True,
    need_compost: bool = False,
    need_manure: bool = False,
    household: Any = None,
    slot: str | None = None,
) -> dict[str, Any] | None:
    """Select the most economical safe fuel from ``inventory`` for ``target_prefab``.

    Returns ``{"fuel_prefab", "count", "protected_skipped", "dipped_reserve", "reason"}``
    or ``None`` if no valid fuel is carried. Never mutates inputs.
    """
    inv = _normalize_inventory(inventory)
    avail_cap = _extract_household_available(household, slot)
    choice, _ = _select_best_fuel_internal(
        inv,
        target_prefab,
        urgency=urgency,
        camp_has_cookpot=camp_has_cookpot,
        camp_has_meatrack=camp_has_meatrack,
        need_compost=need_compost,
        need_manure=need_manure,
        avail_cap=avail_cap,
    )
    return choice


def _extract_fixture_fuel_pct(fixture: dict[str, Any]) -> float | None:
    for key in ("fuel_pct", "fuel_percent", "fuel", "percent", "fuel_ratio"):
        if key in fixture:
            pct = _normalize_fuel_pct(fixture.get(key))
            if pct is not None:
                return pct
    section = fixture.get("fire_section")
    if type(section) is int and 0 <= section <= 4:
        return section / 4.0
    if fixture.get("lit") is False:
        return 0.0
    return None


def _extract_equipment_fuel_pct(entry: dict[str, Any]) -> float | None:
    for key in (
        "fuel_pct",
        "fuel_percent",
        "fuel",
        "percent",
        "durability",
        "condition",
        "fuel_ratio",
    ):
        if key in entry:
            pct = _normalize_fuel_pct(entry.get(key))
            if pct is not None:
                return pct
    if entry.get("usable") is False:
        return 0.0
    return None


def _extract_obs_inventory(obs: dict[str, Any]) -> dict[str, int]:
    buddy = _as_dict(obs.get("buddy"))
    if "inventory" in buddy:
        return _normalize_inventory(buddy.get("inventory"))
    if "inventory" in obs:
        return _normalize_inventory(obs.get("inventory"))
    if "recipe_inventory" in obs:
        return _normalize_inventory(obs.get("recipe_inventory"))
    player = _as_dict(obs.get("player"))
    if "inventory" in player:
        return _normalize_inventory(player.get("inventory"))
    return {}


def _detect_camp_structures(
    obs: dict[str, Any],
    camp_fixtures: Any,
    household: Any,
) -> set[str]:
    found: set[str] = set()

    def _add_fixture_list(items: Any) -> None:
        if isinstance(items, dict):
            seq = list(items.values())
        elif isinstance(items, list):
            seq = items
        else:
            return
        for raw in seq:
            row = _as_dict(raw)
            prefab = row.get("prefab")
            if (
                isinstance(prefab, str)
                and prefab
                and row.get("phase") != "burnt"
                and row.get("status") != "missing"
            ):
                found.add(prefab)

    _add_fixture_list(camp_fixtures)
    _add_fixture_list(_as_dict(obs.get("camp_work")).get("fixtures"))
    _add_fixture_list(_as_dict(obs.get("places")).get("buildings"))

    structures = obs.get("structures")
    if isinstance(structures, dict):
        for k, v in structures.items():
            if isinstance(k, str) and k and (v is True or _positive_int(v) > 0):
                found.add(k)
    elif isinstance(structures, list):
        for entry in structures:
            if isinstance(entry, str) and entry:
                found.add(entry)
            elif isinstance(entry, dict):
                prefab = entry.get("prefab")
                if isinstance(prefab, str) and prefab and entry.get("status") != "missing":
                    found.add(prefab)

    hh_structures = _as_dict(household).get("structures")
    if isinstance(hh_structures, (list, set, tuple)):
        for s in hh_structures:
            if isinstance(s, str) and s:
                found.add(s)

    return found


def _collect_fixtures(obs: dict[str, Any], camp_fixtures: Any) -> list[dict[str, Any]]:
    """Collect normalized camp fuelable fixture snapshots without mutating inputs."""
    building_prefabs: dict[str, str] = {}
    building_status: dict[str, str] = {}
    for raw_b in _as_list(_as_dict(obs.get("places")).get("buildings")):
        b = _as_dict(raw_b)
        bid = b.get("id") or b.get("building_id")
        prefab = b.get("prefab")
        if isinstance(bid, str) and bid:
            if isinstance(prefab, str) and prefab:
                building_prefabs[bid] = prefab
            if isinstance(b.get("status"), str):
                building_status[bid] = b["status"]

    raw_rows: list[dict[str, Any]] = []
    if camp_fixtures is not None:
        if isinstance(camp_fixtures, dict):
            for k, v in camp_fixtures.items():
                row = dict(_as_dict(v))
                if "building_id" not in row and "id" not in row and isinstance(k, str):
                    row["building_id"] = k
                raw_rows.append(row)
        elif isinstance(camp_fixtures, list):
            for v in camp_fixtures:
                if isinstance(v, dict):
                    raw_rows.append(dict(v))
    else:
        for v in _as_list(_as_dict(obs.get("camp_work")).get("fixtures")):
            if isinstance(v, dict):
                raw_rows.append(dict(v))
        seen_ids = {
            (r.get("building_id") or r.get("id"))
            for r in raw_rows
            if isinstance(r.get("building_id") or r.get("id"), str)
        }
        for v in _as_list(_as_dict(obs.get("refueling")).get("targets")):
            if not isinstance(v, dict):
                continue
            bid = v.get("building_id") or v.get("id")
            if isinstance(bid, str) and bid in seen_ids:
                # Merge fuel telemetry into existing row if missing.
                for existing in raw_rows:
                    if (existing.get("building_id") or existing.get("id")) == bid:
                        if _extract_fixture_fuel_pct(existing) is None:
                            for fk in ("fuel_pct", "fuel_percent", "fuel", "fire_section", "lit"):
                                if fk in v and fk not in existing:
                                    existing[fk] = v[fk]
                        break
                continue
            row = dict(v)
            if isinstance(bid, str) and not row.get("prefab") and bid in building_prefabs:
                row["prefab"] = building_prefabs[bid]
            raw_rows.append(row)

    normalized: list[dict[str, Any]] = []
    for row in raw_rows:
        bid = row.get("building_id") or row.get("id")
        prefab = row.get("prefab")
        if not prefab and isinstance(bid, str):
            prefab = building_prefabs.get(bid)
        if not isinstance(prefab, str) or prefab not in ALL_FIXTURE_TARGETS:
            continue
        if row.get("phase") == "burnt" or row.get("status") == "missing":
            continue
        if isinstance(bid, str) and building_status.get(bid) == "missing":
            continue
        fuel_pct = _extract_fixture_fuel_pct(row)
        if fuel_pct is None:
            continue
        active_flag = None
        for key in ("active", "on", "enabled", "lit"):
            if key in row and isinstance(row[key], bool):
                active_flag = row[key]
                break
        normalized.append({
            "building_id": bid if isinstance(bid, str) else None,
            "prefab": prefab,
            "fuel_pct": fuel_pct,
            "active": active_flag,
        })
    return normalized


def _collect_light_equipment(obs: dict[str, Any]) -> list[dict[str, Any]]:
    raw_eq = _as_list(obs.get("equipment"))
    if not raw_eq:
        raw_eq = _as_list(_as_dict(obs.get("buddy")).get("equipment"))
    result: list[dict[str, Any]] = []
    for entry in raw_eq:
        row = _as_dict(entry)
        prefab = row.get("prefab")
        if not isinstance(prefab, str) or prefab not in LIGHT_EQUIPMENT_TARGETS:
            continue
        fuel_pct = _extract_equipment_fuel_pct(row)
        if fuel_pct is None:
            continue
        result.append({
            "prefab": prefab,
            "fuel_pct": fuel_pct,
            "equipped": bool(row.get("equipped")),
        })
    return result


def _fixture_urgency(
    prefab: str,
    fuel_pct: float,
    *,
    phase: str,
    season: str,
    freezing: bool,
    overheating: bool,
    active: bool | None,
) -> str:
    if fuel_pct > SOON_FUEL_THRESHOLD:
        return "ok"

    if prefab in ("firepit", "campfire"):
        if overheating and not freezing:
            return "ok"
        if freezing:
            return "critical"
        if season == "summer" and phase == "day":
            return "ok"
        if phase in ("dusk", "night") and fuel_pct <= CRITICAL_FUEL_THRESHOLD:
            return "critical"
        return "soon"

    if prefab in COLDFIRE_TARGETS:
        if season == "winter" or freezing:
            return "ok"
        if overheating:
            return "critical"
        if season == "summer":
            if phase in ("dusk", "night") and fuel_pct <= CRITICAL_FUEL_THRESHOLD:
                return "critical"
            return "soon"
        return "ok"

    if prefab == "firesuppressor":
        if active is False:
            return "ok"
        if season == "summer":
            if fuel_pct <= CRITICAL_FLINGO_THRESHOLD:
                return "critical"
            return "soon"
        if active is True:
            return "soon"
        return "ok"

    return "ok"


def _equipment_urgency(prefab: str, fuel_pct: float, *, phase: str) -> str:
    if prefab not in LIGHT_EQUIPMENT_TARGETS:
        return "ok"
    if fuel_pct > SOON_FUEL_THRESHOLD:
        return "ok"
    if phase in ("dusk", "night") and fuel_pct <= CRITICAL_FUEL_THRESHOLD:
        return "critical"
    return "soon"


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    urgency = plan.get("urgency", "ok")
    label = _URGENCY_LABELS_ZH.get(urgency, "充足")
    refuel_actions = _as_list(plan.get("refuel_actions"))
    equipment_refuels = _as_list(plan.get("equipment_refuels"))
    fuel_gaps = _as_list(plan.get("fuel_gaps"))
    protected_skipped = [
        p for p in _as_list(plan.get("protected_skipped")) if isinstance(p, str) and p
    ]

    lines: list[str] = []

    action_parts: list[str] = []
    for act in refuel_actions:
        if isinstance(act, dict) and act.get("building_id") and act.get("fuel_prefab"):
            action_parts.append(
                f"{act['building_id']}←{act['fuel_prefab']}×{act.get('count', 1)}"
            )
    for eq in equipment_refuels:
        if isinstance(eq, dict) and eq.get("target_prefab") and eq.get("fuel_prefab"):
            action_parts.append(
                f"{eq['target_prefab']}←{eq['fuel_prefab']}×{eq.get('count', 1)}"
            )

    if action_parts:
        lines.append(f"火源燃料【{label}】：建议补充 " + "；".join(action_parts[:4]) + "。")
    elif fuel_gaps:
        lines.append(f"火源燃料【{label}】：当前背包无可用燃料，需尽快补料。")
    else:
        lines.append(f"火源燃料【{label}】：营地火源与照明燃料充足，暂无需添柴。")

    if fuel_gaps:
        gap_parts: list[str] = []
        for gap in fuel_gaps[:3]:
            if not isinstance(gap, dict):
                continue
            target = gap.get("target_prefab") or "火源"
            bid = gap.get("building_id")
            tag = f"{target}({bid})" if bid else str(target)
            gap_parts.append(tag)
        if gap_parts:
            lines.append("燃料缺口：" + "、".join(gap_parts) + " 缺合规燃料，请采集或交接。")

    if protected_skipped:
        lines.append(
            "高价值守卫：已保留 " + "、".join(protected_skipped[:5]) + "，非紧急不烧毁。"
        )

    return lines[:3]


def evaluate_refueling(
    obs: Any,
    camp_fixtures: Any = None,
    *,
    household: Any = None,
    slot: str | None = None,
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate camp fire fixtures and light equipment refueling needs.

    Pure, deterministic, zero-mutation evaluation returning:
    ``urgency``, ``refuel_actions``, ``equipment_refuels``, ``fuel_gaps``,
    ``protected_skipped``, and ``summary_lines``.
    """
    obs_map = _as_dict(obs)
    world = _as_dict(obs_map.get("world"))
    buddy = _as_dict(obs_map.get("buddy"))

    raw_season = season if isinstance(season, str) and season.strip() else (
        world.get("season") or obs_map.get("season") or ""
    )
    norm_season = str(raw_season).strip().lower() if isinstance(raw_season, str) else ""

    raw_phase = world.get("phase") or obs_map.get("phase") or ""
    norm_phase = str(raw_phase).strip().lower() if isinstance(raw_phase, str) else ""

    temp = buddy.get("temperature")
    if not _valid_number(temp):
        temp = obs_map.get("temperature")
    temp_val = float(temp) if _valid_number(temp) else None

    freezing = bool(buddy.get("freezing") is True or obs_map.get("freezing") is True)
    if temp_val is not None and temp_val <= 10.0:
        freezing = True

    overheating = bool(
        buddy.get("overheating") is True or obs_map.get("overheating") is True
    )
    if temp_val is not None and temp_val >= 65.0:
        overheating = True

    structures = _detect_camp_structures(obs_map, camp_fixtures, household)
    camp_has_cookpot = "cookpot" in structures
    camp_has_meatrack = "meatrack" in structures

    farm = _as_dict(obs_map.get("farm"))
    need_compost = bool(farm.get("needs_compost") is True or obs_map.get("need_compost") is True)
    need_manure = bool(farm.get("needs_manure") is True or obs_map.get("need_manure") is True)

    working_inv = _extract_obs_inventory(obs_map)
    avail_cap = _extract_household_available(household, slot)
    working_avail = dict(avail_cap) if avail_cap is not None else None

    fixtures = _collect_fixtures(obs_map, camp_fixtures)
    light_equipment = _collect_light_equipment(obs_map)

    evaluated_fixtures: list[dict[str, Any]] = []
    for fx in fixtures:
        u = _fixture_urgency(
            fx["prefab"],
            fx["fuel_pct"],
            phase=norm_phase,
            season=norm_season,
            freezing=freezing,
            overheating=overheating,
            active=fx["active"],
        )
        if u != "ok":
            evaluated_fixtures.append({**fx, "urgency": u})

    # Order: critical before soon, lowest fuel_pct first, deterministic building_id tie-break.
    evaluated_fixtures.sort(
        key=lambda item: (
            -_URGENCY_ORDER[item["urgency"]],
            item["fuel_pct"],
            item["building_id"] or "",
            item["prefab"],
        )
    )

    evaluated_equipment: list[dict[str, Any]] = []
    for eq in light_equipment:
        u = _equipment_urgency(eq["prefab"], eq["fuel_pct"], phase=norm_phase)
        if u != "ok":
            evaluated_equipment.append({**eq, "urgency": u})

    evaluated_equipment.sort(
        key=lambda item: (
            -_URGENCY_ORDER[item["urgency"]],
            not item["equipped"],
            item["fuel_pct"],
            item["prefab"],
        )
    )

    overall_urgency = "ok"
    refuel_actions: list[dict[str, Any]] = []
    equipment_refuels: list[dict[str, Any]] = []
    fuel_gaps: list[dict[str, Any]] = []
    all_protected_skipped: list[str] = []

    def _bump_urgency(level: str) -> None:
        nonlocal overall_urgency
        if _URGENCY_ORDER.get(level, 0) > _URGENCY_ORDER.get(overall_urgency, 0):
            overall_urgency = level

    def _merge_protected(items: list[str]) -> None:
        for p in items:
            if p not in all_protected_skipped:
                all_protected_skipped.append(p)

    def _consume_working(prefab: str, count: int) -> None:
        if prefab in working_inv:
            working_inv[prefab] = max(0, working_inv[prefab] - count)
            if working_inv[prefab] == 0:
                del working_inv[prefab]
        if working_avail is not None and prefab in working_avail:
            working_avail[prefab] = max(0, working_avail[prefab] - count)
            if working_avail[prefab] == 0:
                del working_avail[prefab]

    for fx in evaluated_fixtures:
        u = fx["urgency"]
        _bump_urgency(u)
        bid = fx["building_id"]
        prefab = fx["prefab"]
        choice, skipped = _select_best_fuel_internal(
            working_inv,
            prefab,
            urgency=u,
            camp_has_cookpot=camp_has_cookpot,
            camp_has_meatrack=camp_has_meatrack,
            need_compost=need_compost,
            need_manure=need_manure,
            avail_cap=working_avail,
        )
        _merge_protected(skipped)
        valid_bid = isinstance(bid, str) and bool(_BUILDING_ID_RE.fullmatch(bid))
        if choice is not None and valid_bid:
            refuel_actions.append({
                "type": "refuel",
                "building_id": bid,
                "fuel_prefab": choice["fuel_prefab"],
                "count": choice["count"],
            })
            _consume_working(choice["fuel_prefab"], choice["count"])
        else:
            rank = _rank_for_target(prefab) or ()
            reason = (
                "建筑 ID 无效，无法生成添柴动作"
                if (choice is not None and not valid_bid)
                else f"背包缺少可用于 {prefab} 的合规燃料"
            )
            fuel_gaps.append({
                "target_prefab": prefab,
                "building_id": bid,
                "urgency": u,
                "fuel_pct": round(fx["fuel_pct"], 4),
                "accepted_fuels": list(rank),
                "protected_skipped": list(skipped),
                "reason": reason,
            })

    for eq in evaluated_equipment:
        u = eq["urgency"]
        _bump_urgency(u)
        prefab = eq["prefab"]
        choice, skipped = _select_best_fuel_internal(
            working_inv,
            prefab,
            urgency=u,
            camp_has_cookpot=camp_has_cookpot,
            camp_has_meatrack=camp_has_meatrack,
            need_compost=need_compost,
            need_manure=need_manure,
            avail_cap=working_avail,
        )
        _merge_protected(skipped)
        if choice is not None:
            equipment_refuels.append({
                "type": "refuel_equipment",
                "target_prefab": prefab,
                "fuel_prefab": choice["fuel_prefab"],
                "count": choice["count"],
                "fuel_pct": round(eq["fuel_pct"], 4),
                "urgency": u,
                "equipped": eq["equipped"],
                "reason": choice["reason"],
            })
            _consume_working(choice["fuel_prefab"], choice["count"])
        else:
            fuel_gaps.append({
                "target_prefab": prefab,
                "building_id": None,
                "urgency": u,
                "fuel_pct": round(eq["fuel_pct"], 4),
                "accepted_fuels": list(LIGHT_FUEL_RANK),
                "protected_skipped": list(skipped),
                "reason": f"背包缺少可用于 {prefab} 的专用光源燃料(lightbulb/slurtleslime/fireflies)",
            })

    plan: dict[str, Any] = {
        "urgency": overall_urgency,
        "refuel_actions": refuel_actions,
        "equipment_refuels": equipment_refuels,
        "fuel_gaps": fuel_gaps,
        "protected_skipped": all_protected_skipped,
        "summary_lines": [],
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_fuel_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese fuel management brief from ``evaluate_refueling``."""
    if not isinstance(plan, dict):
        return "火源燃料【充足】：无有效燃料计划。"
    existing = plan.get("summary_lines")
    if isinstance(existing, list):
        clean = [s.strip() for s in existing if isinstance(s, str) and s.strip()]
        if clean:
            return "\n".join(clean[:3])
    return "\n".join(_build_summary_lines(plan))
