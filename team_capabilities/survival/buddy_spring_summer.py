"""Pure Spring & Summer survival advisor for DST-Buddy (P1+).

Read-only, deterministic, zero-I/O, zero-network, zero-mutation.
Completes full 4-season survival coverage alongside ``buddy_harvest.py``
(Autumn) and ``buddy_winter.py`` (Winter) by evaluating:
- Warm-season phase classification: ``spring_active``, ``late_spring_summer_prep``,
  ``summer_survival``, ``late_summer_autumn_prep``, and ``not_warm_season``.
- Spring wetness / rain-gear gaps, camp lightning-rod coverage, frog-rain swarm
  & Moose/Goose hazard avoidance, and verified spring-viable seed stock.
- Summer overheating tiers, cooling infrastructure (``coldfirepit``,
  ``firesuppressor``) & verified supplies (``ice``, ``nitre``, ``gears``),
  character-aware cooling gear (never recommending ``siestaleanhut`` to
  insomniac characters such as Wickerbottom), dusk/night travel windows,
  wildfire/smoldering alerts, and verified summer-viable seed stock.
"""
from __future__ import annotations

from collections import Counter
import math
from typing import Any

from team_capabilities.food.buddy_fields import CROPS, SEEDS, stock as seed_stock

LATE_SPRING_PREP_DAYS: float = 5.0
LATE_SUMMER_PREP_DAYS: float = 3.0

MOISTURE_CAUTION: float = 35.0
MOISTURE_CRITICAL: float = 60.0

HEAT_CAUTION_C: float = 58.0
HEAT_CRITICAL_C: float = 65.0

FROG_SWARM_THRESHOLD: int = 3
SPRING_SEED_TARGET: int = 4
SUMMER_SEED_TARGET: int = 4

# Forage leash limits (world tiles).
LEASH_SPRING_NORMAL: int = 48
LEASH_SPRING_WET_CAUTION: int = 28
LEASH_SPRING_WET_CRITICAL: int = 16
LEASH_SPRING_HAZARD: int = 12

LEASH_SUMMER_DAY_EQUIPPED: int = 24
LEASH_SUMMER_DAY_PARTIAL: int = 18
LEASH_SUMMER_DAY_UNPREPARED: int = 12
LEASH_SUMMER_HEAT_CAUTION_CAP: int = 14
LEASH_SUMMER_HEAT_CRITICAL: int = 8
LEASH_SUMMER_DUSK_NIGHT_LIGHT: int = 36
LEASH_SUMMER_DUSK_NIGHT_NO_LIGHT: int = 14
LEASH_SUMMER_DUSK_NIGHT_CAUTION_CAP: int = 20

RAIN_GEAR_PREFABS: tuple[str, ...] = (
    "eyebrella",
    "umbrella",
    "rainhat",
    "raincoat",
    "strawhat",
    "footballhat",
)
STRONG_RAIN_GEAR_PREFABS: frozenset[str] = frozenset(
    {"eyebrella", "umbrella", "rainhat", "raincoat"}
)
COOLING_GEAR_PREFABS: tuple[str, ...] = (
    "eyebrella",
    "umbrella",
    "strawhat",
    "icehat",
    "floralshirt",
    "heatrock",
)
SHADE_GEAR_PREFABS: frozenset[str] = frozenset(
    {"eyebrella", "umbrella", "strawhat", "icehat", "floralshirt"}
)
COOLING_INFRASTRUCTURE_PREFABS: tuple[str, ...] = ("coldfirepit", "firesuppressor")
COOLING_SUPPLY_PREFABS: tuple[str, ...] = ("ice", "nitre", "gears")
LIGHT_PREFABS: frozenset[str] = frozenset(
    {"torch", "lantern", "minerhat", "lighter", "pumpkin_lantern"}
)
INSOMNIAC_PREFABS: frozenset[str] = frozenset({"wickerbottom"})
SPRING_BOSS_PREFABS: frozenset[str] = frozenset({"moose", "mossling"})

SPRING_VIABLE_NAMED_SEEDS: frozenset[str] = frozenset(
    f"{crop}_seeds" for crop, (seasons, _, _) in CROPS.items() if "s" in seasons
)
SUMMER_VIABLE_NAMED_SEEDS: frozenset[str] = frozenset(
    f"{crop}_seeds" for crop, (seasons, _, _) in CROPS.items() if "u" in seasons
)
AUTUMN_VIABLE_NAMED_SEEDS: frozenset[str] = frozenset(
    f"{crop}_seeds" for crop, (seasons, _, _) in CROPS.items() if "a" in seasons
)

PHASE_LABELS: dict[str, str] = {
    "spring_active": "春季防雨防雷",
    "late_spring_summer_prep": "春末备夏",
    "summer_survival": "夏季防暑防自燃",
    "late_summer_autumn_prep": "夏末备秋",
    "not_warm_season": "非春夏暖季",
}

DAY_PHASE_LABELS: dict[str, str] = {
    "day": "白天",
    "dusk": "黄昏",
    "night": "夜晚",
    "unknown": "未知时段",
}

MOISTURE_SEVERITY: dict[str, int] = {
    "unknown": 0,
    "dry": 1,
    "wet_caution": 2,
    "wet_critical": 3,
}

HEAT_SEVERITY: dict[str, int] = {
    "unknown": 0,
    "safe": 1,
    "heat_caution": 2,
    "heat_critical": 3,
}

SAFE_FIRE_FIXTURES: frozenset[str] = frozenset(
    {"campfire", "firepit", "coldfire", "coldfirepit", "chiminea"}
)


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _norm_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned if cleaned else None
    return None


def _clean_inventory(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, val in raw.items():
        if isinstance(key, str) and key and _num(val) and val > 0:
            out[key] = int(val)
    return out


def _carried_prefabs(obs: dict[str, Any]) -> set[str]:
    buddy = _as_dict(obs.get("buddy"))
    inv = _clean_inventory(buddy.get("inventory"))
    eq: set[str] = set()

    raw_eq = obs.get("equipment")
    if isinstance(raw_eq, list):
        for item in raw_eq:
            if isinstance(item, dict):
                prefab = _norm_str(item.get("prefab"))
                if prefab:
                    eq.add(prefab)
            elif isinstance(item, str) and item.strip():
                eq.add(item.strip().lower())
    elif isinstance(raw_eq, dict):
        for val in raw_eq.values():
            if isinstance(val, dict):
                prefab = _norm_str(val.get("prefab"))
                if prefab:
                    eq.add(prefab)
            elif isinstance(val, str) and val.strip():
                eq.add(val.strip().lower())

    raw_buddy_eq = buddy.get("equipped")
    if isinstance(raw_buddy_eq, dict):
        for val in raw_buddy_eq.values():
            if isinstance(val, dict):
                prefab = _norm_str(val.get("prefab"))
                if prefab:
                    eq.add(prefab)
            elif isinstance(val, str) and val.strip():
                eq.add(val.strip().lower())
    elif isinstance(raw_buddy_eq, list):
        for item in raw_buddy_eq:
            if isinstance(item, dict):
                prefab = _norm_str(item.get("prefab"))
                if prefab:
                    eq.add(prefab)
            elif isinstance(item, str) and item.strip():
                eq.add(item.strip().lower())

    return {k.lower() for k in inv.keys()} | eq


def _extract_world_info(
    mgr: dict[str, Any],
    peer: dict[str, Any],
) -> tuple[str, str | None, float | None, str, bool]:
    world = _as_dict(mgr.get("world")) or _as_dict(peer.get("world"))
    season = _norm_str(world.get("season"))

    raw_left = world.get("remaining_days_in_season")
    if not (_num(raw_left) and raw_left >= 0):
        raw_left = world.get("remaining_days")
    remaining_days = float(raw_left) if _num(raw_left) and raw_left >= 0 else None

    raw_phase = _norm_str(world.get("phase"))
    day_phase = raw_phase if raw_phase in ("day", "dusk", "night") else "unknown"

    is_raining = bool(
        world.get("israining") or world.get("is_raining") or world.get("raining")
    )

    if season == "spring":
        if remaining_days is not None and remaining_days <= LATE_SPRING_PREP_DAYS:
            phase = "late_spring_summer_prep"
        else:
            phase = "spring_active"
    elif season == "summer":
        if remaining_days is not None and remaining_days <= LATE_SUMMER_PREP_DAYS:
            phase = "late_summer_autumn_prep"
        else:
            phase = "summer_survival"
    else:
        phase = "not_warm_season"

    return phase, season, remaining_days, day_phase, is_raining


def _ingest_fixture_collection(raw: Any, found: set[str], smoldering: set[str]) -> None:
    if isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            if isinstance(item, str):
                prefab = _norm_str(item)
                if prefab:
                    found.add(prefab)
            elif isinstance(item, dict):
                prefab = _norm_str(item.get("prefab") or item.get("name"))
                status = item.get("status")
                status_ok = status is None or _norm_str(status) in ("observed", "present", "built", "ready") or status is True
                if prefab and status_ok:
                    found.add(prefab)
                if _is_smoldering_record(item):
                    smoldering.add(prefab or "camp_fixture")
    elif isinstance(raw, dict):
        if "buildings" in raw or "fixtures" in raw:
            _ingest_fixture_collection(raw.get("buildings"), found, smoldering)
            _ingest_fixture_collection(raw.get("fixtures"), found, smoldering)
            return
        for key, val in raw.items():
            prefab = _norm_str(key)
            if not prefab:
                continue
            if isinstance(val, bool):
                if val:
                    found.add(prefab)
            elif _num(val):
                if val > 0:
                    found.add(prefab)
            elif isinstance(val, dict):
                status = val.get("status")
                status_ok = status is None or _norm_str(status) in ("observed", "present", "built", "ready") or status is True
                if val.get("present", True) and status_ok:
                    found.add(prefab)
                if _is_smoldering_record(val):
                    smoldering.add(prefab)


def _is_smoldering_record(record: dict[str, Any]) -> bool:
    if record.get("smoldering") is True or record.get("wildfire") is True:
        return True
    prefab = _norm_str(record.get("prefab") or record.get("kind") or record.get("type") or record.get("name"))
    state = _norm_str(record.get("state") or record.get("status"))
    if state in ("smoldering", "wildfire"):
        return True
    if record.get("burning") is True and prefab not in SAFE_FIRE_FIXTURES:
        return True
    if state == "burning" and prefab not in SAFE_FIRE_FIXTURES:
        return True
    if prefab and ("smolder" in prefab or "wildfire" in prefab):
        return True
    if prefab == "fire":
        return True
    return False


def _collect_camp_fixtures_and_wildfire(
    active_actors: list[tuple[str, dict[str, Any]]],
    *,
    household: dict[str, Any] | None,
    camp_fixtures: Any,
) -> tuple[set[str], list[str]]:
    found: set[str] = set()
    smoldering: set[str] = set()

    _ingest_fixture_collection(camp_fixtures, found, smoldering)

    for _, obs in active_actors:
        places = _as_dict(obs.get("places"))
        for row in _as_list(places.get("buildings")):
            if not isinstance(row, dict):
                continue
            prefab = _norm_str(row.get("prefab"))
            if prefab and _norm_str(row.get("status")) == "observed":
                found.add(prefab)
            if _is_smoldering_record(row):
                smoldering.add(prefab or "building")

        _ingest_fixture_collection(obs.get("camp_fixtures"), found, smoldering)
        for row in _as_list(obs.get("buildings")):
            if isinstance(row, dict):
                prefab = _norm_str(row.get("prefab"))
                status = row.get("status")
                if prefab and (status is None or _norm_str(status) == "observed"):
                    found.add(prefab)
                if _is_smoldering_record(row):
                    smoldering.add(prefab or "building")

        # Check world / obs / perception / entities for wildfire or smoldering hazards.
        world = _as_dict(obs.get("world"))
        if world.get("smoldering") is True or world.get("wildfire") is True or world.get("is_smoldering") is True:
            smoldering.add("world_smoldering")
        if obs.get("smoldering") is True or obs.get("wildfire") is True:
            smoldering.add("camp_smoldering")
        elif isinstance(obs.get("smoldering"), list):
            for entry in obs["smoldering"]:
                if isinstance(entry, str) and entry.strip():
                    smoldering.add(entry.strip().lower())
                elif isinstance(entry, dict):
                    smoldering.add(_norm_str(entry.get("prefab") or entry.get("name")) or "smoldering_target")

        perception = _as_dict(obs.get("perception"))
        for list_key in ("hazards", "entities"):
            for item in _as_list(perception.get(list_key)):
                if isinstance(item, dict) and _is_smoldering_record(item):
                    smoldering.add(_norm_str(item.get("prefab") or item.get("kind") or item.get("type")) or "smoldering_hazard")
                elif isinstance(item, str) and ("smolder" in item.lower() or "wildfire" in item.lower()):
                    smoldering.add(item.strip().lower())

        for list_key in ("hazards", "entities"):
            for item in _as_list(obs.get(list_key)):
                if isinstance(item, dict) and _is_smoldering_record(item):
                    smoldering.add(_norm_str(item.get("prefab") or item.get("kind") or item.get("type")) or "smoldering_hazard")
                elif isinstance(item, str) and ("smolder" in item.lower() or "wildfire" in item.lower()):
                    smoldering.add(item.strip().lower())

    hh = _as_dict(household)
    _ingest_fixture_collection(hh.get("buildings"), found, smoldering)
    _ingest_fixture_collection(hh.get("camp_fixtures"), found, smoldering)

    return found, sorted(smoldering)


def _collect_household_available(household: dict[str, Any] | None) -> Counter[str]:
    hh = _as_dict(household)
    if isinstance(hh.get("available"), dict):
        return Counter(_clean_inventory(hh.get("available")))
    members = hh.get("members")
    if isinstance(members, dict):
        agg: Counter[str] = Counter()
        for row in members.values():
            if not isinstance(row, dict):
                continue
            if row.get("verified") is False:
                continue
            if isinstance(row.get("available"), dict):
                agg.update(_clean_inventory(row.get("available")))
        return agg
    return Counter()


def _collect_verified_stocks(
    active_actors: list[tuple[str, dict[str, Any]]],
    household: dict[str, Any] | None,
) -> dict[str, Any]:
    """Collect verified seeds & cooling supplies from bags, verified containers, and household."""
    bag_seeds: Counter[str] = Counter()
    bag_supplies: Counter[str] = Counter()
    chest_seeds_by_key: dict[Any, Counter[str]] = {}
    container_supplies_by_key: dict[Any, Counter[str]] = {}
    unverified_chests = 0
    seen_unverified_keys: set[Any] = set()

    for actor_idx, (_, obs) in enumerate(active_actors):
        buddy = _as_dict(obs.get("buddy"))
        inv = _clean_inventory(buddy.get("inventory"))
        for prefab, qty in inv.items():
            if prefab in SEEDS and qty > 0:
                bag_seeds[prefab] += qty
            if prefab in COOLING_SUPPLY_PREFABS and qty > 0:
                bag_supplies[prefab] += qty

        # Use buddy_fields.stock for farm.seed_bin when present.
        field = _as_dict(obs.get("farm"))
        if buddy and field.get("seed_bin"):
            try:
                _, bank, chest = seed_stock(
                    {"buddy": {"inventory": inv}, "containers": _as_list(obs.get("containers"))},
                    field,
                )
                if chest is not None:
                    uid = chest.get("guid")
                    key = ("guid", uid) if uid is not None else ("seed_bin", actor_idx, id(chest))
                    if key not in chest_seeds_by_key:
                        chest_seeds_by_key[key] = Counter(bank)
            except Exception:
                pass

        for idx, container in enumerate(_as_list(obs.get("containers"))):
            if not isinstance(container, dict):
                continue
            uid = container.get("guid")
            key = ("guid", uid) if uid is not None else ("anon", actor_idx, idx, id(container))
            verified = container.get("contents_known") is True and container.get("items_complete") is True
            if verified:
                if key not in chest_seeds_by_key:
                    found_seeds: Counter[str] = Counter()
                    for item in _as_list(container.get("items")):
                        if not isinstance(item, dict):
                            continue
                        prefab = _norm_str(item.get("prefab"))
                        cnt = item.get("count")
                        if prefab and prefab in SEEDS and _num(cnt) and cnt > 0:
                            found_seeds[prefab] += int(cnt)
                    chest_seeds_by_key[key] = found_seeds
                if key not in container_supplies_by_key:
                    found_sup: Counter[str] = Counter()
                    for item in _as_list(container.get("items")):
                        if not isinstance(item, dict):
                            continue
                        prefab = _norm_str(item.get("prefab"))
                        cnt = item.get("count")
                        if prefab and prefab in COOLING_SUPPLY_PREFABS and _num(cnt) and cnt > 0:
                            found_sup[prefab] += int(cnt)
                    container_supplies_by_key[key] = found_sup
            else:
                if key not in seen_unverified_keys:
                    seen_unverified_keys.add(key)
                    unverified_chests += 1

    verified_chest_seeds: Counter[str] = Counter()
    for cnt in chest_seeds_by_key.values():
        verified_chest_seeds.update(cnt)

    # Fallback to household.seed_bank only if no verified container was observed directly.
    hh = _as_dict(household)
    if not chest_seeds_by_key and isinstance(hh.get("seed_bank"), dict):
        for k, v in hh["seed_bank"].items():
            if isinstance(k, str) and k in SEEDS and _num(v) and v > 0:
                verified_chest_seeds[k] += int(v)

    verified_container_supplies: Counter[str] = Counter()
    for cnt in container_supplies_by_key.values():
        verified_container_supplies.update(cnt)

    hh_available = _collect_household_available(hh)
    hh_available_seeds = Counter({k: v for k, v in hh_available.items() if k in SEEDS and v > 0})
    hh_available_supplies = Counter(
        {k: v for k, v in hh_available.items() if k in COOLING_SUPPLY_PREFABS and v > 0}
    )

    observed_seeds = bag_seeds + verified_chest_seeds
    effective_seeds: Counter[str] = Counter()
    for key in set(observed_seeds.keys()) | set(hh_available_seeds.keys()):
        effective_seeds[key] = max(observed_seeds.get(key, 0), hh_available_seeds.get(key, 0))

    observed_supplies = bag_supplies + verified_container_supplies
    effective_supplies = {
        k: max(observed_supplies.get(k, 0), hh_available_supplies.get(k, 0))
        for k in COOLING_SUPPLY_PREFABS
    }

    return {
        "bag_seeds": bag_seeds,
        "verified_chest_seeds": verified_chest_seeds,
        "household_available_seeds": hh_available_seeds,
        "effective_seeds": effective_seeds,
        "bag_supplies": bag_supplies,
        "verified_container_supplies": verified_container_supplies,
        "observed_supplies": {k: observed_supplies.get(k, 0) for k in COOLING_SUPPLY_PREFABS},
        "household_available_supplies": {k: hh_available_supplies.get(k, 0) for k in COOLING_SUPPLY_PREFABS},
        "effective_supplies": effective_supplies,
        "unverified_chests_ignored": unverified_chests,
    }


def _collect_spring_hazards(active_actors: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    seen_frog_guids: set[Any] = set()
    frog_count = 0
    moose_prefabs: set[str] = set()

    def inspect_entry(entry: Any) -> None:
        nonlocal frog_count
        if isinstance(entry, str):
            prefab = _norm_str(entry)
            if prefab == "frog":
                frog_count += 1
            elif prefab in SPRING_BOSS_PREFABS:
                moose_prefabs.add(prefab)
            return
        if not isinstance(entry, dict):
            return
        prefab = _norm_str(entry.get("prefab") or entry.get("kind") or entry.get("type") or entry.get("name"))
        if not prefab:
            return
        if prefab == "frog":
            guid = entry.get("guid")
            if guid is not None:
                if guid in seen_frog_guids:
                    return
                seen_frog_guids.add(guid)
            frog_count += 1
        elif prefab in SPRING_BOSS_PREFABS:
            moose_prefabs.add(prefab)

    for _, obs in active_actors:
        for enemy in _as_list(obs.get("enemies")):
            inspect_entry(enemy)
        perception = _as_dict(obs.get("perception"))
        for hazard in _as_list(perception.get("hazards")):
            inspect_entry(hazard)

    frog_rain_alert = frog_count >= FROG_SWARM_THRESHOLD
    moose_present = bool(moose_prefabs)
    warnings: list[str] = []
    if frog_rain_alert:
        warnings.append(
            f"检测到青蛙雨/蛙群威胁（附近发现 {frog_count} 只青蛙 >= {FROG_SWARM_THRESHOLD}），严禁正面纠缠，立即规避并退回营地安全区"
        )
    if moose_present:
        boss_str = "/".join(sorted(moose_prefabs))
        warnings.append(
            f"检测到春季 Boss 威胁（{boss_str}），立即停止附近作业并撤回营地/绕行规避"
        )

    return {
        "frog_count": frog_count,
        "frog_rain_alert": frog_rain_alert,
        "moose_present": moose_present,
        "moose_entities": sorted(moose_prefabs),
        "avoidance_required": frog_rain_alert or moose_present,
        "warnings": warnings,
    }


def _build_seed_summary(
    stocks: dict[str, Any],
    viable_named_set: frozenset[str],
    target_seeds: int,
) -> dict[str, Any]:
    effective: Counter[str] = stocks["effective_seeds"]
    named = {k: v for k, v in sorted(effective.items()) if k in viable_named_set and v > 0}
    generic = int(effective.get("seeds", 0))
    viable = dict(named)
    if generic > 0:
        viable["seeds"] = generic
    named_count = sum(named.values())
    viable_total = named_count + generic
    gap = max(0, target_seeds - viable_total)

    bag_viable = {
        k: v
        for k, v in sorted(stocks["bag_seeds"].items())
        if (k in viable_named_set or k == "seeds") and v > 0
    }
    chest_viable = {
        k: v
        for k, v in sorted(stocks["verified_chest_seeds"].items())
        if (k in viable_named_set or k == "seeds") and v > 0
    }
    hh_viable = {
        k: v
        for k, v in sorted(stocks["household_available_seeds"].items())
        if (k in viable_named_set or k == "seeds") and v > 0
    }

    return {
        "target_seeds": target_seeds,
        "named_seeds": named,
        "named_count": named_count,
        "generic_seeds_count": generic,
        "viable_seeds": viable,
        "viable_total": viable_total,
        "bag_seeds": bag_viable,
        "verified_chest_seeds": chest_viable,
        "household_available_seeds": hh_viable,
        "unverified_chests_ignored": stocks["unverified_chests_ignored"],
        "seed_gap": gap,
        "seed_stock_ready": gap == 0,
    }


def _evaluate_buddy_spring(obs: dict[str, Any]) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    prefab = _norm_str(buddy.get("prefab") or buddy.get("character"))
    carried = _carried_prefabs(obs)

    raw_moisture = buddy.get("moisture")
    if not _num(raw_moisture):
        raw_moisture = buddy.get("wetness")
    moisture = round(max(0.0, min(100.0, float(raw_moisture))), 2) if _num(raw_moisture) else None

    if moisture is None:
        moisture_tier = "unknown"
        risks: list[str] = []
    elif moisture >= MOISTURE_CRITICAL:
        moisture_tier = "wet_critical"
        risks = ["freezing_risk", "tool_slipping", "sanity_drain"]
    elif moisture >= MOISTURE_CAUTION:
        moisture_tier = "wet_caution"
        risks = ["wetness_rising", "sanity_drain"]
    else:
        moisture_tier = "dry"
        risks = []

    rain_gear_owned = [g for g in RAIN_GEAR_PREFABS if g in carried]
    has_rain_gear = bool(rain_gear_owned)
    has_strong_rain_gear = bool(STRONG_RAIN_GEAR_PREFABS & carried)

    return {
        "prefab": prefab,
        "moisture": moisture,
        "moisture_tier": moisture_tier,
        "rain_gear_owned": rain_gear_owned,
        "has_rain_gear": has_rain_gear,
        "has_strong_rain_gear": has_strong_rain_gear,
        "rain_gear_gap": not has_rain_gear,
        "recommended_rain_gear": [] if has_rain_gear else list(RAIN_GEAR_PREFABS),
        "risks": risks,
    }


def _is_insomniac(buddy: dict[str, Any], prefab: str | None) -> bool:
    if prefab in INSOMNIAC_PREFABS:
        return True
    if buddy.get("insomniac") is True:
        return True
    traits = buddy.get("traits") or buddy.get("tags")
    if isinstance(traits, (list, tuple, set, frozenset)):
        return any(_norm_str(t) == "insomniac" for t in traits)
    return False


def _evaluate_buddy_summer(
    obs: dict[str, Any],
    *,
    phase: str,
    day_phase: str,
    has_siestaleanhut: bool,
) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    prefab = _norm_str(buddy.get("prefab") or buddy.get("character"))
    insomniac = _is_insomniac(buddy, prefab)
    can_use_siestaleanhut = not insomniac
    carried = _carried_prefabs(obs)

    raw_temp = buddy.get("temperature")
    temperature = round(float(raw_temp), 2) if _num(raw_temp) else None
    overheating = bool(buddy.get("overheating"))

    if overheating or (temperature is not None and temperature >= HEAT_CRITICAL_C):
        heat_tier = "heat_critical"
    elif temperature is not None and temperature >= HEAT_CAUTION_C:
        heat_tier = "heat_caution"
    elif temperature is None:
        heat_tier = "unknown"
    else:
        heat_tier = "safe"

    cooling_gear_owned = [g for g in COOLING_GEAR_PREFABS if g in carried]
    has_cooling_gear = bool(cooling_gear_owned)
    has_heatrock = "heatrock" in carried
    has_shade_gear = bool(SHADE_GEAR_PREFABS & carried)
    has_light = bool(LIGHT_PREFABS & carried)

    # Siesta Lean-to is strictly daytime cooling for non-insomniacs ONLY.
    in_summer = phase in ("summer_survival", "late_summer_autumn_prep")
    siestaleanhut_recommended = bool(
        can_use_siestaleanhut
        and in_summer
        and day_phase == "day"
        and (heat_tier in ("heat_caution", "heat_critical") or has_siestaleanhut)
    )

    recommended_options: list[str] = ["coldfirepit", "heatrock"]
    for item in ("eyebrella", "umbrella", "icehat", "floralshirt", "strawhat"):
        if item not in cooling_gear_owned:
            recommended_options.append(item)
    if can_use_siestaleanhut and (siestaleanhut_recommended or phase == "late_spring_summer_prep"):
        recommended_options.append("siestaleanhut")

    # Compute midday leash (12..24 based on cooling gear, vs 8 on heat_critical).
    if heat_tier == "heat_critical":
        midday_leash = LEASH_SUMMER_HEAT_CRITICAL
        dusk_night_leash = LEASH_SUMMER_HEAT_CRITICAL
    else:
        if "eyebrella" in carried or (has_heatrock and has_shade_gear) or len(cooling_gear_owned) >= 2:
            midday_leash = LEASH_SUMMER_DAY_EQUIPPED
        elif has_cooling_gear:
            midday_leash = LEASH_SUMMER_DAY_PARTIAL
        else:
            midday_leash = LEASH_SUMMER_DAY_UNPREPARED

        if heat_tier == "heat_caution":
            midday_leash = min(midday_leash, LEASH_SUMMER_HEAT_CAUTION_CAP)

        if has_light:
            dusk_night_leash = LEASH_SUMMER_DUSK_NIGHT_LIGHT
            if heat_tier == "heat_caution":
                dusk_night_leash = min(dusk_night_leash, LEASH_SUMMER_DUSK_NIGHT_CAUTION_CAP)
        else:
            dusk_night_leash = LEASH_SUMMER_DUSK_NIGHT_NO_LIGHT

    active_leash = dusk_night_leash if day_phase in ("dusk", "night") else midday_leash

    return {
        "prefab": prefab,
        "insomniac": insomniac,
        "can_use_siestaleanhut": can_use_siestaleanhut,
        "siestaleanhut_recommended": siestaleanhut_recommended,
        "temperature": temperature,
        "overheating": overheating,
        "heat_tier": heat_tier,
        "cooling_gear_owned": cooling_gear_owned,
        "has_cooling_gear": has_cooling_gear,
        "has_heatrock": has_heatrock,
        "has_shade_gear": has_shade_gear,
        "has_light": has_light,
        "recommended_cooling_options": recommended_options,
        "midday_leash": midday_leash,
        "dusk_night_leash": dusk_night_leash,
        "recommended_leash": active_leash,
    }


def evaluate_warm_seasons(
    manager_obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    camp_fixtures: Any = None,
    manager_slot: str = "buddy2",
    peer_slot: str = "buddy1",
) -> dict[str, Any]:
    """Evaluate Spring & Summer survival strategy (pure, zero-I/O, zero-mutation)."""
    mgr = _as_dict(manager_obs)
    peer = _as_dict(peer_obs)
    hh = _as_dict(household)

    phase, season, remaining_days, day_phase, is_raining = _extract_world_info(mgr, peer)

    # Inactive clean return when not in spring or summer.
    if phase == "not_warm_season":
        season_text = season or "未知"
        summary_lines = [
            f"当前季节为 {season_text}（非春/夏暖季），春夏防雨防暑策略未激活，可跳过。"
        ]
        return {
            "active": False,
            "phase": "not_warm_season",
            "season": season,
            "remaining_days": remaining_days,
            "day_phase": day_phase,
            "forage_radius_limit": None,
            "spring_status": {"active": False},
            "summer_status": {"active": False},
            "priority_actions": [],
            "summary_lines": summary_lines,
        }

    # Collect active alive buddies (read-only).
    active_actors: list[tuple[str, dict[str, Any]]] = []
    mgr_buddy = _as_dict(mgr.get("buddy"))
    if mgr_buddy and not mgr_buddy.get("dead"):
        active_actors.append((manager_slot, mgr))
    peer_buddy = _as_dict(peer.get("buddy"))
    if peer_buddy and not peer_buddy.get("dead"):
        active_actors.append((peer_slot, peer))

    # Observed camp fixtures & wildfire/smoldering hazards.
    observed_fixtures, smoldering_entities = _collect_camp_fixtures_and_wildfire(
        active_actors,
        household=hh,
        camp_fixtures=camp_fixtures,
    )
    has_lightning_rod = "lightning_rod" in observed_fixtures
    has_coldfirepit = "coldfirepit" in observed_fixtures
    has_firesuppressor = "firesuppressor" in observed_fixtures
    has_siestaleanhut = "siestaleanhut" in observed_fixtures

    # Verified seeds and cooling supplies across bags, verified containers, and household.
    stocks = _collect_verified_stocks(active_actors, hh)
    spring_crops = _build_seed_summary(stocks, SPRING_VIABLE_NAMED_SEEDS, SPRING_SEED_TARGET)
    summer_crops = _build_seed_summary(stocks, SUMMER_VIABLE_NAMED_SEEDS, SUMMER_SEED_TARGET)

    spring_active = phase in ("spring_active", "late_spring_summer_prep")
    summer_active = phase in ("late_spring_summer_prep", "summer_survival", "late_summer_autumn_prep")
    in_summer = phase in ("summer_survival", "late_summer_autumn_prep")

    # --- Spring Status ---
    spring_buddies: dict[str, dict[str, Any]] = {}
    rain_gear_owned: dict[str, list[str]] = {}
    rain_gear_missing_slots: list[str] = []
    worst_moisture_tier = "unknown"

    if spring_active:
        for slot, obs in active_actors:
            info = _evaluate_buddy_spring(obs)
            spring_buddies[slot] = info
            rain_gear_owned[slot] = list(info["rain_gear_owned"])
            if info["rain_gear_gap"]:
                rain_gear_missing_slots.append(slot)
            if MOISTURE_SEVERITY[info["moisture_tier"]] > MOISTURE_SEVERITY[worst_moisture_tier]:
                worst_moisture_tier = info["moisture_tier"]

    spring_hazards = _collect_spring_hazards(active_actors) if spring_active else {
        "frog_count": 0,
        "frog_rain_alert": False,
        "moose_present": False,
        "moose_entities": [],
        "avoidance_required": False,
        "warnings": [],
    }

    spring_status: dict[str, Any] = {
        "active": spring_active,
        "is_raining": is_raining,
        "worst_moisture_tier": worst_moisture_tier,
        "buddies": spring_buddies,
        "rain_gear_owned": rain_gear_owned,
        "rain_gear_missing_slots": rain_gear_missing_slots,
        "has_lightning_rod": has_lightning_rod,
        "lightning_rod_missing": spring_active and (not has_lightning_rod),
        "hazards": spring_hazards,
        "spring_crops": spring_crops,
    }

    # --- Summer Status ---
    summer_buddies: dict[str, dict[str, Any]] = {}
    cooling_gear_owned: dict[str, list[str]] = {}
    cooling_gear_missing_slots: list[str] = []
    has_light_by_slot: dict[str, bool] = {}
    light_missing_slots: list[str] = []
    worst_heat_tier = "unknown"

    if summer_active:
        for slot, obs in active_actors:
            info = _evaluate_buddy_summer(
                obs,
                phase=phase,
                day_phase=day_phase,
                has_siestaleanhut=has_siestaleanhut,
            )
            summer_buddies[slot] = info
            cooling_gear_owned[slot] = list(info["cooling_gear_owned"])
            if not info["has_cooling_gear"]:
                cooling_gear_missing_slots.append(slot)
            has_light_by_slot[slot] = info["has_light"]
            if not info["has_light"]:
                light_missing_slots.append(slot)
            if HEAT_SEVERITY[info["heat_tier"]] > HEAT_SEVERITY[worst_heat_tier]:
                worst_heat_tier = info["heat_tier"]

    missing_infra: list[str] = []
    if not has_coldfirepit:
        missing_infra.append("coldfirepit")
    if not has_firesuppressor:
        missing_infra.append("firesuppressor")

    eff_sup = stocks["effective_supplies"]
    missing_supplies: list[str] = []
    if summer_active:
        if (not has_coldfirepit and eff_sup["nitre"] < 2) or (in_summer and eff_sup["nitre"] == 0):
            missing_supplies.append("nitre")
        if (not has_firesuppressor and eff_sup["ice"] < 15) or (in_summer and eff_sup["ice"] == 0):
            missing_supplies.append("ice")
        if not has_firesuppressor and eff_sup["gears"] < 2:
            missing_supplies.append("gears")

    cooling_infrastructure: dict[str, Any] = {
        "has_coldfirepit": has_coldfirepit,
        "has_firesuppressor": has_firesuppressor,
        "has_siestaleanhut": has_siestaleanhut,
        "missing_infrastructure": missing_infra,
        "ready": has_coldfirepit and has_firesuppressor,
    }

    cooling_supplies: dict[str, Any] = {
        "stock": dict(eff_sup),
        "observed_stock": dict(stocks["observed_supplies"]),
        "verified_container_stock": {
            k: stocks["verified_container_supplies"].get(k, 0) for k in COOLING_SUPPLY_PREFABS
        },
        "household_available": dict(stocks["household_available_supplies"]),
        "unverified_chests_ignored": stocks["unverified_chests_ignored"],
        "missing_supplies": missing_supplies,
    }

    # Travel window computation.
    if summer_buddies:
        midday_radius_limit = min(row["midday_leash"] for row in summer_buddies.values())
        dusk_night_radius_limit = min(row["dusk_night_leash"] for row in summer_buddies.values())
        summer_active_radius = min(row["recommended_leash"] for row in summer_buddies.values())
    else:
        midday_radius_limit = LEASH_SUMMER_DAY_UNPREPARED
        dusk_night_radius_limit = LEASH_SUMMER_DUSK_NIGHT_NO_LIGHT
        summer_active_radius = midday_radius_limit

    all_have_light = bool(summer_buddies) and not light_missing_slots
    long_range_allowed_now = bool(
        in_summer
        and day_phase in ("dusk", "night")
        and all_have_light
        and worst_heat_tier != "heat_critical"
    )

    if not summer_active:
        travel_advice = ""
    elif phase == "late_spring_summer_prep":
        travel_advice = "春末抓紧备齐冷火坑、雪球发射器与防暑装备，入夏后远行将改至黄昏/夜晚（带光源）。"
    elif worst_heat_tier == "heat_critical":
        travel_advice = (
            f"出现严重过热告警（heat_critical），外出半径立即收紧至 {LEASH_SUMMER_HEAT_CRITICAL}，"
            "严禁远行，优先就近降温。"
        )
    elif day_phase in ("dusk", "night"):
        if all_have_light:
            travel_advice = (
                f"当前为{DAY_PHASE_LABELS[day_phase]}且全员携光，可开启夏季远行采集窗口"
                f"（半径上限 {dusk_night_radius_limit}），天亮前返回营地避暑。"
            )
        else:
            travel_advice = (
                f"当前为{DAY_PHASE_LABELS[day_phase]}但缺光源（{','.join(light_missing_slots)}），"
                f"须先备齐火把/提灯再放宽采集半径（当前限制 {dusk_night_radius_limit}）。"
            )
    else:
        travel_advice = (
            f"夏季白天高温时段严控外出半径至 {midday_radius_limit} 以内，长距离采集/探索推迟至黄昏/夜晚并携带光源。"
        )

    travel_window: dict[str, Any] = {
        "current_day_phase": day_phase,
        "prefer_dusk_night_foraging": in_summer,
        "long_range_allowed_now": long_range_allowed_now,
        "midday_radius_limit": midday_radius_limit,
        "dusk_night_radius_limit": dusk_night_radius_limit,
        "active_radius_limit": summer_active_radius,
        "has_light_by_slot": has_light_by_slot,
        "light_missing_slots": light_missing_slots,
        "advice": travel_advice,
    }

    # Wildfire & smoldering alert.
    smoldering_detected = bool(smoldering_entities)
    wildfire_warnings: list[str] = []
    if smoldering_detected:
        wildfire_risk = "critical"
        wildfire_warnings.append(
            f"检测到冒烟/自燃火情（{','.join(smoldering_entities)}）！立即使用雪球/冰块/徒手扑灭并守护营地核心设施！"
        )
    elif phase == "summer_survival" and not has_firesuppressor:
        wildfire_risk = "high"
        wildfire_warnings.append(
            "夏季营地缺少雪球发射器(firesuppressor)，存在极高自燃火灾风险！白天优先留守营地附近并备好冰块/灭火手段，尽快建造雪球发射器。"
        )
    elif phase == "late_summer_autumn_prep" and not has_firesuppressor:
        wildfire_risk = "elevated"
        wildfire_warnings.append(
            "夏末仍缺少雪球发射器(firesuppressor)，残余高温仍可引发自燃，白天保持营地巡视并备好冰块灭火。"
        )
    elif phase == "late_spring_summer_prep" and not has_firesuppressor:
        wildfire_risk = "prep"
        wildfire_warnings.append(
            "春末尚未建成雪球发射器(firesuppressor)，入夏前优先凑齐冰块与齿轮部署防自燃设施。"
        )
    else:
        wildfire_risk = "managed"

    camp_stay_recommended = bool(
        smoldering_detected
        or (phase == "summer_survival" and not has_firesuppressor and day_phase == "day")
    )

    wildfire_alert: dict[str, Any] = {
        "smoldering_detected": smoldering_detected,
        "smoldering_entities": smoldering_entities,
        "firesuppressor_missing": not has_firesuppressor,
        "risk_level": wildfire_risk,
        "camp_stay_recommended": camp_stay_recommended,
        "warnings": wildfire_warnings,
    }

    summer_status: dict[str, Any] = {
        "active": summer_active,
        "prep_mode": phase == "late_spring_summer_prep",
        "worst_heat_tier": worst_heat_tier,
        "any_overheating": worst_heat_tier == "heat_critical",
        "buddies": summer_buddies,
        "cooling_infrastructure": cooling_infrastructure,
        "cooling_supplies": cooling_supplies,
        "cooling_gear_owned": cooling_gear_owned,
        "cooling_gear_missing_slots": cooling_gear_missing_slots,
        "travel_window": travel_window,
        "wildfire_alert": wildfire_alert,
        "summer_crops": summer_crops,
    }

    # --- Overall Forage Radius Limit ---
    if in_summer:
        forage_radius_limit = summer_active_radius
    else:
        forage_radius_limit = LEASH_SPRING_NORMAL
        if worst_moisture_tier == "wet_caution":
            forage_radius_limit = min(forage_radius_limit, LEASH_SPRING_WET_CAUTION)
        elif worst_moisture_tier == "wet_critical":
            forage_radius_limit = min(forage_radius_limit, LEASH_SPRING_WET_CRITICAL)
        if spring_hazards["avoidance_required"]:
            forage_radius_limit = min(forage_radius_limit, LEASH_SPRING_HAZARD)
        if phase == "late_spring_summer_prep" and worst_heat_tier == "heat_critical":
            forage_radius_limit = min(forage_radius_limit, LEASH_SUMMER_HEAT_CRITICAL)

    # --- Priority Actions ---
    actions: list[dict[str, Any]] = []

    def add_action(
        *,
        slot: str,
        priority: int,
        kind: str,
        reason: str,
        recovery: str,
        prefab: str | None = None,
        alternatives: list[str] | None = None,
    ) -> None:
        item: dict[str, Any] = {
            "slot": slot,
            "priority": priority,
            "kind": kind,
            "reason": reason,
            "recovery": recovery,
        }
        if prefab is not None:
            item["prefab"] = prefab
        if alternatives:
            item["alternatives"] = list(alternatives)
        actions.append(item)

    # P10: Active smoldering / wildfire emergency.
    if summer_active and smoldering_detected:
        add_action(
            slot=manager_slot,
            priority=10,
            kind="wildfire_extinguish",
            prefab="firesuppressor" if has_firesuppressor else "ice",
            reason=f"营地附近检测到冒烟/自燃（{','.join(smoldering_entities)}），立即灭火防止设施焚毁",
            recovery="火情彻底扑灭并确认雪球发射器燃料充足后恢复日常作业",
            alternatives=["ice", "firesuppressor"],
        )

    # P12: Summer critical overheating.
    if summer_active:
        for slot, sinfo in summer_buddies.items():
            if sinfo["heat_tier"] == "heat_critical":
                temp_desc = (
                    f"中暑过热(overheating, {sinfo['temperature']}°C)"
                    if sinfo["overheating"] and sinfo["temperature"] is not None
                    else (
                        "中暑过热(overheating)"
                        if sinfo["overheating"]
                        else f"体温过高({sinfo['temperature']}°C >= {HEAT_CRITICAL_C}°C)"
                    )
                )
                alts = ["heatrock", "eyebrella", "umbrella", "icehat", "floralshirt"]
                if sinfo["siestaleanhut_recommended"]:
                    alts.insert(1, "siestaleanhut")
                primary = "coldfirepit" if has_coldfirepit else (
                    "siestaleanhut" if (has_siestaleanhut and sinfo["siestaleanhut_recommended"]) else "coldfirepit"
                )
                extra_siesta = "或白天使用午休棚(siestaleanhut)避暑" if sinfo["siestaleanhut_recommended"] else ""
                add_action(
                    slot=slot,
                    priority=12,
                    kind="overheat_cooling",
                    prefab=primary,
                    reason=(
                        f"{temp_desc}，立即停止远行（半径收紧至{LEASH_SUMMER_HEAT_CRITICAL}），"
                        f"返回冷火坑(coldfirepit)/冰镇暖石降温{extra_siesta}"
                    ),
                    recovery=f"体温降至<{HEAT_CAUTION_C}°C且解除overheating后恢复近营地作业",
                    alternatives=alts,
                )

    # P15: Spring frog swarm / Moose/Goose avoidance.
    if spring_active and spring_hazards["avoidance_required"]:
        hazard_tags: list[str] = []
        if spring_hazards["frog_rain_alert"]:
            hazard_tags.append(f"青蛙群×{spring_hazards['frog_count']}")
        if spring_hazards["moose_present"]:
            hazard_tags.extend(spring_hazards["moose_entities"])
        add_action(
            slot=manager_slot,
            priority=15,
            kind="spring_hazard_avoid",
            reason=f"春季野外威胁告警（{'、'.join(hazard_tags)}），立即绕行避战并退回营地安全区",
            recovery="威胁离开观测范围或雨停蛙散后再恢复外围采集",
        )

    # P18: Spring critical moisture.
    if spring_active:
        for slot, spinfo in spring_buddies.items():
            if spinfo["moisture_tier"] == "wet_critical":
                add_action(
                    slot=slot,
                    priority=18,
                    kind="wetness_critical",
                    prefab="umbrella" if spinfo["rain_gear_gap"] else None,
                    reason=(
                        f"潮湿度过高({spinfo['moisture']} >= {MOISTURE_CRITICAL})，存在冻伤、工具脱手与理智持续下降风险，"
                        "立即靠近火源烘干并穿戴防雨装备"
                    ),
                    recovery=f"潮湿度降至<{MOISTURE_CAUTION}并配备有效雨具后恢复户外作业",
                    alternatives=list(RAIN_GEAR_PREFABS) if spinfo["rain_gear_gap"] else ["firepit"],
                )

    # P20: Missing lightning rod during spring.
    if spring_active and not has_lightning_rod:
        add_action(
            slot=manager_slot,
            priority=20,
            kind="build_lightning_rod",
            prefab="lightning_rod",
            reason="春季营地/农田缺少避雷针(lightning_rod)，春雷易劈毁作物与建筑，优先建造避雷针",
            recovery="建成并核实营地避雷针后解除雷击防护缺口",
        )

    # P22-24 / P32-34: Summer cooling infrastructure (coldfirepit & firesuppressor).
    if summer_active:
        if not has_coldfirepit:
            nitre_cnt = eff_sup["nitre"]
            add_action(
                slot=manager_slot,
                priority=22 if in_summer else 32,
                kind="build_coldfirepit",
                prefab="coldfirepit",
                reason=(
                    f"{'夏季' if in_summer else '春末备夏'}缺少冷火坑(coldfirepit)，"
                    f"当前已核实硝石(nitre)={nitre_cnt}，优先建成营地稳定降温点"
                ),
                recovery="建成并核实冷火坑后即可为全员与暖石稳定降温",
                alternatives=["coldfire", "heatrock"],
            )
        if not has_firesuppressor:
            ice_cnt = eff_sup["ice"]
            gears_cnt = eff_sup["gears"]
            add_action(
                slot=manager_slot,
                priority=24 if phase == "summer_survival" else 34,
                kind="build_firesuppressor",
                prefab="firesuppressor",
                reason=(
                    f"{'夏季防自燃' if in_summer else '春末备夏'}缺少雪球发射器(firesuppressor)，"
                    f"当前已核实冰块(ice)={ice_cnt}、齿轮(gears)={gears_cnt}，优先部署保护营地与农田"
                ),
                recovery="建成雪球发射器并保证燃料充足后可显著降低营地自燃风险",
                alternatives=["ice"],
            )

    # P26: Spring rain gear gaps.
    if spring_active:
        for slot in rain_gear_missing_slots:
            spinfo = spring_buddies[slot]
            prio = 20 if spinfo["moisture_tier"] in ("wet_critical", "wet_caution") else 26
            add_action(
                slot=slot,
                priority=prio,
                kind="rain_gear",
                prefab="umbrella",
                reason="春季缺少防雨装备（眼球伞/雨伞/雨帽/雨衣/草帽/橄榄球头盔），易快速淋湿掉理智",
                recovery="装备任意有效雨具后可安全开展春季日常采集与耕作",
                alternatives=list(RAIN_GEAR_PREFABS),
            )

    # P28: Summer cooling gear gaps (respecting Wickerbottom insomniac rule!).
    if summer_active:
        for slot in cooling_gear_missing_slots:
            sinfo = summer_buddies[slot]
            alts = ["eyebrella", "umbrella", "icehat", "floralshirt", "strawhat", "heatrock"]
            if sinfo["can_use_siestaleanhut"] and (in_summer and day_phase == "day"):
                alts.append("siestaleanhut")
            add_action(
                slot=slot,
                priority=28 if in_summer else 36,
                kind="cooling_gear",
                prefab="heatrock",
                reason=(
                    f"{'夏季' if in_summer else '春末备夏'}缺少随身防暑装备"
                    "（眼球伞/雨伞/草帽/冰帽/花衬衫/冰镇暖石）"
                ),
                recovery="配备至少1件防暑装备与冰镇暖石后可放宽白天近营地活动半径",
                alternatives=alts,
            )

    # P30: Summer heat caution & daytime siesta option for non-insomniacs.
    if summer_active:
        for slot, sinfo in summer_buddies.items():
            if sinfo["heat_tier"] == "heat_caution":
                alts = ["coldfirepit", "heatrock", "eyebrella", "umbrella"]
                extra_siesta = ""
                if sinfo["siestaleanhut_recommended"]:
                    alts.append("siestaleanhut")
                    extra_siesta = "，白天也可使用午休棚(siestaleanhut)避暑"
                add_action(
                    slot=slot,
                    priority=30,
                    kind="heat_caution_leash",
                    prefab="coldfirepit" if has_coldfirepit else "heatrock",
                    reason=(
                        f"体温偏高({sinfo['temperature']}°C >= {HEAT_CAUTION_C}°C)，"
                        f"活动半径收紧至 {sinfo['recommended_leash']} 内并提前降温{extra_siesta}"
                    ),
                    recovery=f"体温回落至<{HEAT_CAUTION_C}°C后恢复常规近营地安排",
                    alternatives=alts,
                )

    # P35: Summer wildfire watch when missing firesuppressor (without active smoldering yet).
    if phase == "summer_survival" and not has_firesuppressor and not smoldering_detected:
        add_action(
            slot=manager_slot,
            priority=35,
            kind="wildfire_watch",
            prefab="firesuppressor",
            reason="夏季缺少雪球发射器(firesuppressor)，白天存在营地自燃风险，建议留守营地附近并备好冰块及时扑灭冒烟",
            recovery="建成雪球发射器并开启覆盖后解除高自燃戒备",
            alternatives=["ice"],
        )

    # P36: Spring moisture caution.
    if spring_active:
        for slot, spinfo in spring_buddies.items():
            if spinfo["moisture_tier"] == "wet_caution":
                add_action(
                    slot=slot,
                    priority=36,
                    kind="wetness_caution",
                    reason=f"潮湿度上升({spinfo['moisture']} >= {MOISTURE_CAUTION})，注意保持雨具装备并缩短雨中远行半径",
                    recovery=f"潮湿度回落至<{MOISTURE_CAUTION}后恢复正常半径",
                )

    # P40: Summer travel window guidance.
    if in_summer and worst_heat_tier != "heat_critical":
        if day_phase in ("dusk", "night") and light_missing_slots:
            for slot in light_missing_slots:
                add_action(
                    slot=slot,
                    priority=40,
                    kind="summer_night_light",
                    prefab="lantern",
                    reason=f"夏季{DAY_PHASE_LABELS[day_phase]}适合远行采集，但缺少照明工具，先补齐火把/提灯再出发",
                    recovery="携带火把或提灯后即可利用黄昏/夜晚凉爽窗口外出采集",
                    alternatives=["torch", "lantern", "minerhat"],
                )
        elif day_phase in ("day", "unknown"):
            add_action(
                slot=manager_slot,
                priority=40,
                kind="summer_travel_window",
                reason=travel_advice,
                recovery="待黄昏/夜晚降温且全员携光后再执行长距离外出采集",
            )

    # P45: Missing summer cooling supplies (ice / nitre / gears).
    if summer_active and missing_supplies:
        add_action(
            slot=peer_slot if peer_buddy and not peer_buddy.get("dead") else manager_slot,
            priority=45,
            kind="cooling_supplies",
            reason=(
                f"降温与防自燃物资不足：缺 {'、'.join(missing_supplies)}"
                f"（当前已核实 ice={eff_sup['ice']}、nitre={eff_sup['nitre']}、gears={eff_sup['gears']}）"
            ),
            recovery="补足冰块、硝石与齿轮后建成并持续维护冷火坑与雪球发射器",
            alternatives=list(missing_supplies),
        )

    # P55: Seasonal viable seed stock gaps.
    if spring_active and spring_crops["seed_gap"] > 0:
        add_action(
            slot=manager_slot,
            priority=55,
            kind="spring_seeds",
            reason=(
                f"已核实春季适种种子仅 {spring_crops['viable_total']}/{SPRING_SEED_TARGET} 粒"
                f"（缺口 {spring_crops['seed_gap']} 粒），优先保留西瓜/火龙果/芦笋/土豆/番茄/大蒜等春种"
            ),
            recovery=f"补足已核实春播适种种子至 >= {SPRING_SEED_TARGET} 粒后推进春季稳产",
        )
    if in_summer and summer_crops["seed_gap"] > 0:
        add_action(
            slot=manager_slot,
            priority=55,
            kind="summer_seeds",
            reason=(
                f"已核实夏季适种种子仅 {summer_crops['viable_total']}/{SUMMER_SEED_TARGET} 粒"
                f"（缺口 {summer_crops['seed_gap']} 粒），优先保留番茄/西瓜/火龙果/玉米/大蒜/洋葱/辣椒/石榴等夏种"
            ),
            recovery=f"补足已核实夏播适种种子至 >= {SUMMER_SEED_TARGET} 粒后维持夏季农田产出",
        )

    # P60: Late summer autumn transition.
    if phase == "late_summer_autumn_prep":
        add_action(
            slot=manager_slot,
            priority=60,
            kind="autumn_transition",
            reason="夏末临近入秋，保持防暑防自燃收尾同时预留秋季作物种子与过冬基础物资",
            recovery="平稳过渡至秋季后切换常规丰收与备冬节奏",
        )

    actions.sort(key=lambda row: (row["priority"], row["kind"], row["slot"]))

    # --- Concise Chinese Summary Lines ---
    phase_cn = PHASE_LABELS.get(phase, phase)
    rem_str = f"剩余{remaining_days:g}天" if remaining_days is not None else "剩余天数未知"
    day_cn = DAY_PHASE_LABELS.get(day_phase, day_phase)

    summary_lines: list[str] = [
        f"阶段：{phase_cn}（季节={season}，{rem_str}，时段={day_cn}，外出半径上限={forage_radius_limit}）"
    ]

    if spring_active:
        sp_parts: list[str] = []
        if worst_moisture_tier in ("wet_critical", "wet_caution"):
            sp_parts.append(f"潮湿告警={worst_moisture_tier}")
        if rain_gear_missing_slots:
            sp_parts.append(f"缺雨具({','.join(rain_gear_missing_slots)})")
        if not has_lightning_rod:
            sp_parts.append("缺避雷针(lightning_rod)")
        if spring_hazards["frog_rain_alert"]:
            sp_parts.append(f"蛙群威胁×{spring_hazards['frog_count']}")
        if spring_hazards["moose_present"]:
            sp_parts.append(f"Boss威胁({'/'.join(spring_hazards['moose_entities'])})")
        sp_parts.append(f"春种={spring_crops['viable_total']}/{SPRING_SEED_TARGET}")
        summary_lines.append("春季状态：" + "；".join(sp_parts))

    if summer_active:
        su_parts: list[str] = []
        if worst_heat_tier in ("heat_critical", "heat_caution"):
            su_parts.append(f"高温告警={worst_heat_tier}")
        if missing_infra:
            su_parts.append(f"缺降温设施({','.join(missing_infra)})")
        if cooling_gear_missing_slots:
            su_parts.append(f"缺防暑装({','.join(cooling_gear_missing_slots)})")
        if wildfire_risk in ("critical", "high"):
            su_parts.append(f"自燃风险={wildfire_risk}")
        if in_summer:
            su_parts.append(
                f"出行窗口={'黄昏/夜晚可远行' if long_range_allowed_now else f'白天限距{midday_radius_limit}/改黄昏夜晚带光远行'}"
            )
            su_parts.append(f"夏种={summer_crops['viable_total']}/{SUMMER_SEED_TARGET}")
        summary_lines.append(("春末备夏：" if phase == "late_spring_summer_prep" else "夏季状态：") + "；".join(su_parts))

    return {
        "active": True,
        "phase": phase,
        "season": season,
        "remaining_days": remaining_days,
        "day_phase": day_phase,
        "forage_radius_limit": forage_radius_limit,
        "spring_status": spring_status,
        "summer_status": summer_status,
        "priority_actions": actions,
        "summary_lines": summary_lines,
    }


def format_warm_season_brief(plan: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese brief from ``evaluate_warm_seasons``."""
    if not isinstance(plan, dict) or not plan:
        return "【春夏生存策略】状态未知，按保守安全原则执行。"

    phase = str(plan.get("phase") or "not_warm_season")
    phase_cn = PHASE_LABELS.get(phase, phase)

    if phase == "not_warm_season" or plan.get("active") is False:
        season = plan.get("season") or "未知"
        return f"【春夏生存策略 · {phase_cn}】当前季节={season}，春夏防雨防暑策略未激活，可跳过。"

    summary_lines = [s.strip() for s in _as_list(plan.get("summary_lines")) if isinstance(s, str) and s.strip()]
    header = summary_lines[0] if summary_lines else f"阶段：{phase_cn}"
    lines: list[str] = [f"【春夏生存策略 · {phase_cn}】{header}"]

    if len(summary_lines) >= 2:
        lines.append(" | ".join(summary_lines[1:3]))

    actions = [a for a in _as_list(plan.get("priority_actions")) if isinstance(a, dict)]
    if actions:
        top_items = [
            f"[{a.get('slot', 'team')}/{a.get('kind', 'action')}]{a.get('prefab') or ''}".rstrip()
            if a.get("prefab")
            else f"[{a.get('slot', 'team')}/{a.get('kind', 'action')}]"
            for a in actions[:3]
        ]
        top_reason = str(actions[0].get("reason") or "").strip()
        lines.append(f"优先动作：{'、'.join(top_items)} — {top_reason}")

    return "\n".join(lines[:3])
