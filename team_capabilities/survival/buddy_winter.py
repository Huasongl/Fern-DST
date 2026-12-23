"""Pure winter & spring-transition survival planner for DST-Buddy (P1).

Read-only, deterministic, zero-I/O, zero-network, zero-mutation.
Extends ``production_rules.evaluate_winter_readiness`` and ``buddy_fields``
crop/seed metadata to plan:
- Seasonal phase transitions (autumn normal -> pre-winter -> winter -> late
  winter spring prep -> spring recovery) with far-transplant cutoff.
- Honest food runway accounting (keeps runway unknown when burn rate is unknown;
  never counts unharvested crops, dishes in pots, or unverified chests).
- Thermal alert tiers, prerequisite-aware gear gaps (``researchlab2`` before
  ``heatrock`` / ``winterhat``), and dynamic foraging leash limits.
- Emergency seed starvation redline (generic ``seeds`` only at <=15% hunger
  with zero other safe carried food, 1 at a time; named ``*_seeds`` protected).
- Cross-season spring seed reserves and wet-season gear readiness.
- Solo survival fallback when peer disconnects, is missing, or is dead.
"""
from __future__ import annotations

from collections import Counter
import math
from typing import Any

from team_capabilities.food.buddy_fields import CROPS, SEEDS, stock as seed_stock
from team_capabilities.camp.production_rules import (
    WINTER_FUEL_PER_BUDDY,
    WINTER_GEAR_PREFABS,
    evaluate_winter_readiness,
)

DEFAULT_TARGET_FOOD_DAYS: float = 3.0
PRE_WINTER_REMAINING_DAYS: float = 6.0
PRE_WINTER_DAY_THRESHOLD: int = 15
STOP_FAR_TRANSPLANT_DAYS: float = 2.0
LATE_WINTER_REMAINING_DAYS: float = 3.0
SPRING_RECOVERY_EARLY_DAYS: int = 5
SPRING_SEED_TARGET: int = 4

TEMP_CRITICAL_C: float = 10.0
TEMP_CAUTION_C: float = 18.0
STARVATION_HUNGER_RATIO: float = 0.15

LEASH_NORMAL: int = 64
LEASH_PRE_WINTER: int = 48
LEASH_PRE_WINTER_CUTOFF: int = 32
LEASH_WINTER_EQUIPPED: int = 28
LEASH_WINTER_PARTIAL: int = 20
LEASH_WINTER_UNPREPARED: int = 12
LEASH_WINTER_CAUTION_CAP: int = 16
LEASH_WINTER_CRITICAL: int = 8
LEASH_SOLO_NON_WINTER_CAP: int = 36

LIGHT_PREFABS: frozenset[str] = frozenset({"torch", "lantern"})
RAIN_GEAR_PREFABS: tuple[str, ...] = ("eyebrella", "umbrella", "strawhat", "raincoat", "rainhat")
SPRING_VIABLE_NAMED_SEEDS: frozenset[str] = frozenset(
    f"{crop}_seeds" for crop, (seasons, _, _) in CROPS.items() if "s" in seasons
)

# Conservative fallback list of safe non-seed foods used ONLY when obs["foods"]
# does not report nutrition metadata for a carried item (e.g. minimal snapshots).
KNOWN_SAFE_FOOD_PREFABS: frozenset[str] = frozenset(
    {
        "berries",
        "berries_cooked",
        "berries_juicy",
        "berries_juicy_cooked",
        "carrot",
        "carrot_cooked",
        "potato",
        "potato_cooked",
        "corn",
        "corn_cooked",
        "tomato",
        "tomato_cooked",
        "pumpkin",
        "pumpkin_cooked",
        "eggplant",
        "eggplant_cooked",
        "watermelon",
        "dragonfruit",
        "dragonfruit_cooked",
        "pomegranate",
        "pomegranate_cooked",
        "asparagus",
        "asparagus_cooked",
        "onion_cooked",
        "garlic_cooked",
        "pepper_cooked",
        "honey",
        "butterflywings",
        "acorn_cooked",
        "cactus_meat_cooked",
        "cookedmeat",
        "cookedsmallmeat",
        "meat_dried",
        "smallmeat_dried",
        "bird_egg_cooked",
        "tallbirdegg_cooked",
        "meatballs",
        "bonestew",
        "baconeggs",
        "perogies",
        "honeyham",
        "honeynuggets",
        "dragonpie",
        "trailmix",
        "ratatouille",
        "fistfullofjam",
        "kabobs",
        "frogglebunwich",
        "turkeydinner",
        "stuffedeggplant",
        "pumpkincookie",
        "waffles",
        "fishsticks",
        "fishtacos",
    }
)

PHASE_LABELS: dict[str, str] = {
    "autumn_normal": "秋季常规",
    "pre_winter_prep": "入冬备战",
    "winter_survival": "冬季保命与补给",
    "late_winter_spring_prep": "冬末备春",
    "spring_recovery": "入春复工",
    "other_season": "其他季节",
}

ALERT_SEVERITY: dict[str, int] = {
    "unknown": 0,
    "safe": 1,
    "caution": 2,
    "overheating": 3,
    "critical": 4,
}


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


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
    eq = {
        str(e.get("prefab"))
        for e in _as_list(obs.get("equipment"))
        if isinstance(e, dict) and e.get("prefab")
    }
    return set(inv.keys()) | eq


def _observed_buildings(
    *observations: dict[str, Any] | None,
    household: dict[str, Any] | None = None,
) -> set[str]:
    found: set[str] = set()
    for obs in observations:
        if not isinstance(obs, dict):
            continue
        places = _as_dict(obs.get("places"))
        for row in _as_list(places.get("buildings")):
            if isinstance(row, dict) and row.get("status") == "observed" and row.get("prefab"):
                found.add(str(row["prefab"]))
    hh = _as_dict(household)
    for prefab in _as_list(hh.get("buildings")):
        if isinstance(prefab, str) and prefab:
            found.add(prefab)
    return found


def _determine_phase(world: dict[str, Any]) -> tuple[str, str | None, float | None, bool]:
    raw_season = world.get("season")
    season = raw_season.strip().lower() if isinstance(raw_season, str) and raw_season.strip() else None
    raw_left = world.get("remaining_days_in_season")
    remaining_days = float(raw_left) if _num(raw_left) and raw_left >= 0 else None
    raw_day = world.get("day")
    day = int(raw_day) if _num(raw_day) and raw_day >= 0 else None

    if season == "autumn":
        if (remaining_days is not None and remaining_days <= PRE_WINTER_REMAINING_DAYS) or (
            day is not None and day >= PRE_WINTER_DAY_THRESHOLD
        ):
            phase = "pre_winter_prep"
            stop_far_transplant = remaining_days is not None and remaining_days <= STOP_FAR_TRANSPLANT_DAYS
        else:
            phase = "autumn_normal"
            stop_far_transplant = False
    elif season == "winter":
        if remaining_days is not None and remaining_days <= LATE_WINTER_REMAINING_DAYS:
            phase = "late_winter_spring_prep"
        else:
            phase = "winter_survival"
        stop_far_transplant = True
    elif season == "spring":
        phase = "spring_recovery"
        stop_far_transplant = False
    else:
        phase = "other_season"
        stop_far_transplant = False

    return phase, season, remaining_days, stop_far_transplant


def _resolve_daily_burn(
    daily_burn_per_buddy: Any,
    observed_burn_samples: Any,
) -> tuple[float | None, str, int]:
    if _num(daily_burn_per_buddy) and daily_burn_per_buddy > 0:
        return round(float(daily_burn_per_buddy), 4), "explicit", 1
    if isinstance(observed_burn_samples, (list, tuple)):
        valid = [float(x) for x in observed_burn_samples if _num(x) and x > 0]
        if valid:
            return round(sum(valid) / len(valid), 4), "observed_samples", len(valid)
    return None, "unknown", 0


def _sanitize_obs_for_readiness(obs: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(obs, dict):
        return {}
    world = _as_dict(obs.get("world"))
    buddy_raw = obs.get("buddy")
    buddy = _as_dict(buddy_raw)
    if buddy:
        buddy_clean = dict(buddy)
        buddy_clean["inventory"] = _clean_inventory(buddy.get("inventory"))
    else:
        buddy_clean = {}
    places = _as_dict(obs.get("places"))
    buildings = [b for b in _as_list(places.get("buildings")) if isinstance(b, dict)]
    foods = [f for f in _as_list(obs.get("foods")) if isinstance(f, dict)]
    equipment = [e for e in _as_list(obs.get("equipment")) if isinstance(e, dict)]
    out: dict[str, Any] = {
        "world": dict(world),
        "places": {"buildings": buildings},
        "foods": foods,
        "equipment": equipment,
    }
    if buddy_clean:
        out["buddy"] = buddy_clean
    return out


def _sanitize_household_for_readiness(
    household: Any,
    *,
    solo_mode: bool,
    manager_slot: str,
) -> dict[str, Any] | None:
    if not isinstance(household, dict):
        return None
    members_raw = household.get("members")
    members: dict[str, dict[str, Any]] = {}
    if isinstance(members_raw, dict):
        for slot, row in members_raw.items():
            if not isinstance(slot, str) or not isinstance(row, dict):
                continue
            if solo_mode and slot != manager_slot:
                continue
            members[slot] = dict(row)

    out: dict[str, Any] = {}
    if members:
        out["members"] = members

    if solo_mode:
        own = members.get(manager_slot)
        if own and isinstance(own.get("stock"), dict):
            out["stock"] = _clean_inventory(own.get("stock"))
    else:
        if isinstance(household.get("stock"), dict):
            out["stock"] = _clean_inventory(household.get("stock"))

    return out or None


def _safe_carried_foods(obs: dict[str, Any]) -> list[str]:
    buddy = _as_dict(obs.get("buddy"))
    inv = _clean_inventory(buddy.get("inventory"))
    foods_list = [f for f in _as_list(obs.get("foods")) if isinstance(f, dict) and isinstance(f.get("prefab"), str)]
    described: set[str] = set()
    safe: set[str] = set()
    for row in foods_list:
        name = row["prefab"]
        described.add(name)
        if "seeds" in name or inv.get(name, 0) <= 0:
            continue
        hd = row.get("hunger_delta")
        if _num(hd) and hd > 0 and all(_num(row.get(k)) and row[k] >= 0 for k in ("health_delta", "sanity_delta")):
            safe.add(name)
    for name, qty in inv.items():
        if qty <= 0 or "seeds" in name or name in described:
            continue
        if name in KNOWN_SAFE_FOOD_PREFABS:
            safe.add(name)
    return sorted(safe)


def _evaluate_buddy_thermal(
    obs: dict[str, Any],
    *,
    phase: str,
    solo_mode: bool,
    stop_far_transplant: bool,
) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    carried = _carried_prefabs(obs)
    raw_temp = buddy.get("temperature")
    temperature = round(float(raw_temp), 2) if _num(raw_temp) else None
    freezing = bool(buddy.get("freezing"))
    overheating = bool(buddy.get("overheating"))
    has_heatrock = "heatrock" in carried
    winter_gear = sorted(g for g in WINTER_GEAR_PREFABS if g in carried)
    has_winter_gear = bool(winter_gear)
    has_torch = bool(LIGHT_PREFABS & carried)

    if freezing or (temperature is not None and temperature <= TEMP_CRITICAL_C):
        alert_tier = "critical"
    elif overheating:
        alert_tier = "overheating"
    elif temperature is not None and temperature <= TEMP_CAUTION_C:
        alert_tier = "caution"
    elif temperature is None:
        alert_tier = "unknown"
    else:
        alert_tier = "safe"

    if phase in ("winter_survival", "late_winter_spring_prep"):
        if has_heatrock and has_winter_gear:
            leash = LEASH_WINTER_EQUIPPED
        elif has_heatrock or has_winter_gear:
            leash = LEASH_WINTER_PARTIAL
        else:
            leash = LEASH_WINTER_UNPREPARED
        if alert_tier == "caution":
            leash = min(leash, LEASH_WINTER_CAUTION_CAP)
        if alert_tier == "critical":
            leash = LEASH_WINTER_CRITICAL
        if solo_mode and leash > LEASH_WINTER_CRITICAL:
            leash = max(LEASH_WINTER_CRITICAL, int(leash * 0.75))
    elif phase == "pre_winter_prep":
        leash = LEASH_PRE_WINTER_CUTOFF if stop_far_transplant else LEASH_PRE_WINTER
        if alert_tier == "caution":
            leash = min(leash, LEASH_WINTER_CAUTION_CAP)
        if alert_tier == "critical":
            leash = LEASH_WINTER_CRITICAL
        if solo_mode and leash > LEASH_WINTER_CRITICAL:
            leash = min(leash, LEASH_SOLO_NON_WINTER_CAP, max(LEASH_WINTER_CRITICAL, int(leash * 0.75)))
    else:
        leash = LEASH_NORMAL
        if alert_tier == "caution":
            leash = min(leash, LEASH_WINTER_CAUTION_CAP)
        if alert_tier == "critical":
            leash = LEASH_WINTER_CRITICAL
        if solo_mode and leash > LEASH_WINTER_CRITICAL:
            leash = min(leash, LEASH_SOLO_NON_WINTER_CAP)

    return {
        "temperature": temperature,
        "freezing": freezing,
        "overheating": overheating,
        "has_heatrock": has_heatrock,
        "has_winter_gear": has_winter_gear,
        "winter_gear": winter_gear,
        "has_torch": has_torch,
        "alert_tier": alert_tier,
        "recommended_leash": leash,
    }


def _evaluate_seed_redline_for_buddy(obs: dict[str, Any]) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    inv = _clean_inventory(buddy.get("inventory"))
    hunger = buddy.get("hunger")
    hunger_max = buddy.get("hunger_max")
    if _num(hunger) and _num(hunger_max) and hunger_max > 0:
        hunger_ratio: float | None = round(max(0.0, float(hunger)) / float(hunger_max), 4)
    else:
        hunger_ratio = None

    generic_count = inv.get("seeds", 0)
    named_seeds = {k: v for k, v in inv.items() if k in SEEDS and k != "seeds" and v > 0}
    safe_foods = _safe_carried_foods(obs)
    has_safe_food = bool(safe_foods)

    allow_generic = bool(
        hunger_ratio is not None
        and hunger_ratio <= STARVATION_HUNGER_RATIO
        and not has_safe_food
        and generic_count > 0
    )

    if allow_generic:
        reason = "饱食<=15%且无其他安全现粮，仅允许吃1粒普通seeds救急，严禁吃具名种子"
    elif hunger_ratio is None:
        reason = "饱食度未知，禁止食用任何种子"
    elif hunger_ratio > STARVATION_HUNGER_RATIO:
        reason = "饱食>15%，禁止食用普通seeds与具名种子"
    elif has_safe_food:
        reason = "随身仍有安全现粮，优先吃现粮，禁止食用种子"
    else:
        reason = "饱食<=15%但无普通seeds，具名种子严格保留，请立即就近寻找安全食物"

    return {
        "hunger_ratio": hunger_ratio,
        "generic_seeds_count": generic_count,
        "named_seeds": named_seeds,
        "protected_named_seeds": sorted(named_seeds.keys()),
        "safe_food_prefabs": safe_foods,
        "has_safe_food": has_safe_food,
        "allow_emergency_generic_seed": allow_generic,
        "max_generic_seeds_to_eat": 1 if allow_generic else 0,
        "allow_named_seed_consumption": False,
        "reason": reason,
    }


def _collect_verified_seeds(
    active_actors: list[tuple[str, dict[str, Any]]],
    household: dict[str, Any] | None,
) -> tuple[Counter[str], Counter[str], int]:
    bag_seeds: Counter[str] = Counter()
    chest_seeds_by_guid: dict[Any, Counter[str]] = {}
    unverified_chests = 0
    seen_unverified_keys: set[Any] = set()

    for _, obs in active_actors:
        buddy = _as_dict(obs.get("buddy"))
        inv = _clean_inventory(buddy.get("inventory"))
        for k, v in inv.items():
            if k in SEEDS and v > 0:
                bag_seeds[k] += v

        # Check farm seed_bin via buddy_fields.stock first (if valid) and all verified treasurechests.
        field = _as_dict(obs.get("farm"))
        if buddy and field.get("seed_bin"):
            try:
                _, bank, chest = seed_stock({"buddy": {"inventory": inv}, "containers": _as_list(obs.get("containers"))}, field)
                if chest is not None:
                    uid = chest.get("guid", ("seed_bin", id(chest)))
                    if uid not in chest_seeds_by_guid:
                        chest_seeds_by_guid[uid] = Counter(bank)
            except Exception:
                pass

        for idx, container in enumerate(_as_list(obs.get("containers"))):
            if not isinstance(container, dict):
                continue
            if container.get("prefab") != "treasurechest":
                continue
            uid = container.get("guid")
            key = ("guid", uid) if uid is not None else ("anon", idx, id(container))
            if container.get("contents_known") is True and container.get("items_complete") is True:
                if uid is not None and uid in chest_seeds_by_guid:
                    continue
                if key in chest_seeds_by_guid:
                    continue
                found: Counter[str] = Counter()
                for item in _as_list(container.get("items")):
                    if not isinstance(item, dict):
                        continue
                    prefab = item.get("prefab")
                    cnt = item.get("count")
                    if isinstance(prefab, str) and prefab in SEEDS and _num(cnt) and cnt > 0:
                        found[prefab] += int(cnt)
                chest_seeds_by_guid[uid if uid is not None else key] = found
            else:
                if key not in seen_unverified_keys:
                    seen_unverified_keys.add(key)
                    unverified_chests += 1

    verified_chest_total: Counter[str] = Counter()
    for cnt in chest_seeds_by_guid.values():
        verified_chest_total.update(cnt)

    # Fallback to household.seed_bank only when no verified chest was directly observed.
    if not chest_seeds_by_guid and isinstance(household, dict) and isinstance(household.get("seed_bank"), dict):
        for k, v in household["seed_bank"].items():
            if isinstance(k, str) and k in SEEDS and _num(v) and v > 0:
                verified_chest_total[k] += int(v)

    return bag_seeds, verified_chest_total, unverified_chests


def evaluate_winter_plan(
    manager_obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    daily_burn_per_buddy: float | None = None,
    observed_burn_samples: list[float] | tuple[float, ...] | None = None,
    peer_disconnected: bool = False,
    manager_slot: str = "buddy2",
    peer_slot: str = "buddy1",
    target_food_days: float = DEFAULT_TARGET_FOOD_DAYS,
) -> dict[str, Any]:
    """Evaluate winter survival & spring transition strategy (pure, zero-I/O)."""
    mgr = _as_dict(manager_obs)
    peer = _as_dict(peer_obs)
    hh = _as_dict(household)
    target_days = float(target_food_days) if _num(target_food_days) and target_food_days > 0 else DEFAULT_TARGET_FOOD_DAYS

    # Determine peer availability & solo fallback.
    peer_buddy = _as_dict(peer.get("buddy"))
    peer_dead = bool(peer_buddy.get("dead"))
    peer_present = bool(peer_buddy)
    if peer_disconnected:
        solo_mode = True
        solo_reason: str | None = "peer_disconnected"
    elif not peer_present:
        solo_mode = True
        solo_reason = "peer_missing"
    elif peer_dead:
        solo_mode = True
        solo_reason = "peer_dead"
    else:
        solo_mode = False
        solo_reason = None

    effective_peer = None if solo_mode else peer

    # World & seasonal phase.
    world = _as_dict(mgr.get("world")) or _as_dict(peer.get("world"))
    phase, season, remaining_days, stop_far_transplant = _determine_phase(world)

    # Resolve burn rate honestly (NEVER fabricate).
    effective_burn, burn_source, burn_sample_count = _resolve_daily_burn(
        daily_burn_per_buddy, observed_burn_samples
    )

    # Reuse production_rules.evaluate_winter_readiness cleanly.
    clean_mgr = _sanitize_obs_for_readiness(mgr)
    clean_peer = _sanitize_obs_for_readiness(effective_peer) if effective_peer is not None else None
    clean_hh = _sanitize_household_for_readiness(hh, solo_mode=solo_mode, manager_slot=manager_slot)
    wr = evaluate_winter_readiness(
        clean_mgr,
        clean_peer,
        household=clean_hh,
        daily_burn_per_buddy=effective_burn,
        target_food_days=target_days,
    )

    alive_buddies = wr["alive_buddies"]
    food_days_remaining = wr["food_days_remaining"]
    food_deficit_points = wr["food_deficit_points"]
    food_sufficient: bool | None = (
        None if food_days_remaining is None else (food_days_remaining >= target_days)
    )
    team_daily_burn = (
        round(effective_burn * alive_buddies, 2) if effective_burn is not None else None
    )

    food_readiness: dict[str, Any] = {
        "total_hunger_points": wr["total_hunger_points"],
        "alive_buddies": alive_buddies,
        "daily_burn_per_buddy": effective_burn,
        "team_daily_burn": team_daily_burn,
        "burn_source": burn_source,
        "burn_sample_count": burn_sample_count,
        "target_food_days": target_days,
        "food_days_remaining": food_days_remaining,
        "food_deficit_points": food_deficit_points,
        "food_sufficient": food_sufficient,
        "ready_for_winter": wr["ready_for_winter"],
        "excluded_sources_note": "未成熟作物、锅中未取出食物与未核实箱子均不计入现粮",
    }

    # Observed camp fixtures / buildings.
    buildings = _observed_buildings(mgr, effective_peer, household=hh if not solo_mode else None)
    has_firepit = bool(wr["has_firepit"] or ("firepit" in buildings))
    has_researchlab2 = "researchlab2" in buildings
    has_researchlab = has_researchlab2 or ("researchlab" in buildings)
    has_lightning_rod = "lightning_rod" in buildings

    # Fuel gaps (plus household allocatable fuel if provided).
    allocatable_fuel: dict[str, int] | None = None
    if isinstance(hh.get("available"), dict):
        avail_clean = _clean_inventory(hh.get("available"))
        allocatable_fuel = {k: avail_clean.get(k, 0) for k in WINTER_FUEL_PER_BUDDY}

    fuel_gaps: dict[str, Any] = {
        "stock": dict(wr["fuel_stock"]),
        "targets": dict(wr["fuel_targets"]),
        "shortages": dict(wr["fuel_shortages"]),
        "has_shortage": bool(wr["fuel_shortages"]),
        "allocatable": allocatable_fuel,
        "firepit_ready": has_firepit,
    }

    # Active alive connected buddies.
    active_actors: list[tuple[str, dict[str, Any]]] = []
    mgr_buddy = _as_dict(mgr.get("buddy"))
    if mgr_buddy and not mgr_buddy.get("dead"):
        active_actors.append((manager_slot, mgr))
    if effective_peer is not None:
        active_actors.append((peer_slot, effective_peer))

    # Thermal safety & dynamic leash.
    buddy_thermal: dict[str, dict[str, Any]] = {}
    for slot, obs in active_actors:
        buddy_thermal[slot] = _evaluate_buddy_thermal(
            obs,
            phase=phase,
            solo_mode=solo_mode,
            stop_far_transplant=stop_far_transplant,
        )

    if buddy_thermal:
        worst_tier = max(
            (row["alert_tier"] for row in buddy_thermal.values()),
            key=lambda t: ALERT_SEVERITY.get(t, 0),
        )
        forage_radius_limit = min(row["recommended_leash"] for row in buddy_thermal.values())
        any_freezing = any(row["freezing"] for row in buddy_thermal.values())
        any_critical_temp = any(row["alert_tier"] == "critical" for row in buddy_thermal.values())
    else:
        worst_tier = "unknown"
        forage_radius_limit = LEASH_WINTER_UNPREPARED if phase in ("winter_survival", "late_winter_spring_prep") else (
            LEASH_SOLO_NON_WINTER_CAP if solo_mode else LEASH_NORMAL
        )
        any_freezing = False
        any_critical_temp = False

    needs_immediate_warmup = any_freezing or any_critical_temp

    thermal_status: dict[str, Any] = {
        "has_firepit": has_firepit,
        "has_researchlab2": has_researchlab2,
        "alert_tier": worst_tier,
        "any_freezing": any_freezing,
        "any_critical_temp": any_critical_temp,
        "needs_immediate_warmup": needs_immediate_warmup,
        "forage_radius_limit": forage_radius_limit,
        "thresholds": {
            "critical_c": TEMP_CRITICAL_C,
            "caution_c": TEMP_CAUTION_C,
        },
        "buddies": buddy_thermal,
    }

    # Gear gaps with prerequisite ordering (researchlab2 before heatrock / winterhat).
    heatrock_count = sum(1 for row in buddy_thermal.values() if row["has_heatrock"]) if buddy_thermal else wr["heatrock_count"]
    winter_hat_count = sum(1 for row in buddy_thermal.values() if row["has_winter_gear"]) if buddy_thermal else wr["winter_hat_count"]
    torch_missing_slots = [slot for slot, row in buddy_thermal.items() if not row["has_torch"]]

    heatrock_missing = max(0, alive_buddies - heatrock_count)
    winter_hat_missing = max(0, alive_buddies - winter_hat_count)
    prerequisites_missing: list[str] = []
    if (heatrock_missing > 0 or winter_hat_missing > 0) and not has_researchlab2:
        prerequisites_missing.append("researchlab2")

    gear_items: list[dict[str, Any]] = []
    if not has_firepit:
        gear_items.append(
            {
                "id": "firepit",
                "missing_count": 1,
                "blocked_by": [],
                "alternatives": ["campfire"],
                "note": "先建石头火坑作为营地常驻热源",
            }
        )
    if "researchlab2" in prerequisites_missing:
        gear_items.append(
            {
                "id": "researchlab2",
                "missing_count": 1,
                "blocked_by": [] if has_researchlab else ["researchlab"],
                "alternatives": ["firepit", "earmuffshat"],
                "note": "缺少炼金引擎(researchlab2)，需先补齐科技前置后再造暖石/冬帽",
            }
        )
    if heatrock_missing > 0:
        gear_items.append(
            {
                "id": "heatrock",
                "missing_count": heatrock_missing,
                "blocked_by": ["researchlab2"] if not has_researchlab2 else [],
                "alternatives": ["firepit", "earmuffshat"],
                "note": "暖石需炼金引擎解锁" if not has_researchlab2 else "为无暖石伙伴制作暖石",
            }
        )
    if winter_hat_missing > 0:
        gear_items.append(
            {
                "id": "winterhat",
                "missing_count": winter_hat_missing,
                "blocked_by": ["researchlab2"] if not has_researchlab2 else [],
                "alternatives": ["earmuffshat", "heatrock", "firepit"],
                "note": "缺炼金引擎时可先用兔耳罩(earmuffshat)和火坑过渡"
                if not has_researchlab2
                else "制作冬帽或牛帽补齐保暖头饰",
            }
        )

    missing_summary: list[str] = []
    if not has_firepit:
        missing_summary.append("firepit")
    if "researchlab2" in prerequisites_missing:
        missing_summary.append("researchlab2(前置)")
    if heatrock_missing > 0:
        missing_summary.append(f"heatrock×{heatrock_missing}")
    if winter_hat_missing > 0:
        missing_summary.append(f"winter_hat×{winter_hat_missing}")

    gear_gaps: dict[str, Any] = {
        "has_firepit": has_firepit,
        "has_researchlab": has_researchlab,
        "has_researchlab2": has_researchlab2,
        "heatrock_count": heatrock_count,
        "heatrock_missing": heatrock_missing,
        "winter_hat_count": winter_hat_count,
        "winter_hat_missing": winter_hat_missing,
        "torch_missing_slots": torch_missing_slots,
        "prerequisites_missing": prerequisites_missing,
        "missing": missing_summary,
        "items": gear_items,
    }
    food_readiness["ready_for_winter"] = bool(
        active_actors
        and not fuel_gaps["has_shortage"]
        and has_firepit
        and heatrock_missing == 0
        and winter_hat_missing == 0
        and food_sufficient is True
    )

    # Verified seeds & cross-season spring readiness.
    bag_seeds, chest_seeds, unverified_chests = _collect_verified_seeds(
        active_actors, hh if not solo_mode else None
    )
    total_seeds = bag_seeds + chest_seeds
    spring_named_seeds = {
        k: v for k, v in sorted(total_seeds.items()) if k in SPRING_VIABLE_NAMED_SEEDS and v > 0
    }
    non_spring_named_seeds = {
        k: v
        for k, v in sorted(total_seeds.items())
        if k != "seeds" and k in SEEDS and k not in SPRING_VIABLE_NAMED_SEEDS and v > 0
    }
    generic_seeds_total = int(total_seeds.get("seeds", 0))
    spring_viable_seeds = dict(spring_named_seeds)
    if generic_seeds_total > 0:
        spring_viable_seeds["seeds"] = generic_seeds_total
    spring_named_count = sum(spring_named_seeds.values())
    spring_viable_total = spring_named_count + generic_seeds_total
    spring_seed_gap = max(0, SPRING_SEED_TARGET - spring_viable_total)

    rain_gear_owned: dict[str, list[str]] = {}
    rain_gear_missing_slots: list[str] = []
    for slot, obs in active_actors:
        carried = _carried_prefabs(obs)
        owned = [g for g in RAIN_GEAR_PREFABS if g in carried]
        rain_gear_owned[slot] = owned
        if not owned:
            rain_gear_missing_slots.append(slot)

    wet_gear_hints: list[str] = []
    if phase in ("late_winter_spring_prep", "spring_recovery"):
        if rain_gear_missing_slots:
            wet_gear_hints.append("雨具(umbrella/strawhat/eyebrella)")
        if not has_lightning_rod:
            wet_gear_hints.append("避雷针(lightning_rod)")

    raw_day_in_season = world.get("day_in_season")
    day_in_season = int(raw_day_in_season) if _num(raw_day_in_season) and raw_day_in_season >= 0 else None
    early_spring = season == "spring" and (day_in_season is None or day_in_season <= SPRING_RECOVERY_EARLY_DAYS)

    spring_readiness: dict[str, Any] = {
        "active": phase in ("late_winter_spring_prep", "spring_recovery"),
        "early_spring": early_spring,
        "target_spring_seeds": SPRING_SEED_TARGET,
        "spring_named_seeds": spring_named_seeds,
        "spring_named_count": spring_named_count,
        "generic_seeds_count": generic_seeds_total,
        "spring_viable_seeds": spring_viable_seeds,
        "spring_viable_total": spring_viable_total,
        "non_spring_named_seeds": non_spring_named_seeds,
        "verified_chest_seeds": dict(sorted(chest_seeds.items())),
        "unverified_chests_ignored": unverified_chests,
        "spring_seed_gap": spring_seed_gap,
        "seed_stock_ready": spring_seed_gap == 0,
        "rain_gear_owned": rain_gear_owned,
        "rain_gear_missing_slots": rain_gear_missing_slots,
        "has_lightning_rod": has_lightning_rod,
        "wet_gear_hints": wet_gear_hints,
        "spring_startup_ready": (
            spring_seed_gap == 0 and not needs_immediate_warmup and bool(active_actors)
        ),
    }

    # Emergency seed starvation redline.
    seed_buddies: dict[str, dict[str, Any]] = {}
    for slot, obs in active_actors:
        seed_buddies[slot] = _evaluate_seed_redline_for_buddy(obs)

    seed_policy: dict[str, Any] = {
        "hunger_redline_ratio": STARVATION_HUNGER_RATIO,
        "max_eat_per_action": 1,
        "named_seeds_always_protected": True,
        "spring_seed_reserve": dict(spring_named_seeds),
        "any_emergency_seed_allowed": any(
            row["allow_emergency_generic_seed"] for row in seed_buddies.values()
        ),
        "buddies": seed_buddies,
    }

    # Solo / disconnect handoff fallback.
    if solo_mode:
        if solo_reason == "peer_disconnected":
            recovery_note = (
                f"{peer_slot} 已断线，切换单人保命模式：收窄采集半径至 {forage_radius_limit}，"
                "优先保障火坑燃料、自身体温与附近安全食物，暂停扩田与远行；"
                f"待 {peer_slot} 重连并重新核对双方背包后恢复双人交接"
            )
        elif solo_reason == "peer_dead":
            recovery_note = (
                f"{peer_slot} 当前阵亡，切换单人保命模式：收窄采集半径至 {forage_radius_limit}，"
                "优先保障火坑燃料、自身体温与附近安全食物，暂停扩田与远行；"
                f"待 {peer_slot} 按世界规则复活并重查状态后恢复协作"
            )
        else:
            recovery_note = (
                f"缺少 {peer_slot} 观测，按单人保命模式保守规划：收窄采集半径至 {forage_radius_limit}，"
                "优先保障火坑燃料、自身体温与附近安全食物；收到有效观测后再恢复双人分工"
            )
    else:
        recovery_note = "双人在线，按正常家庭分工与交接核对执行"

    handoff_fallback: dict[str, Any] = {
        "solo_mode": solo_mode,
        "reason": solo_reason,
        "active_slot": manager_slot,
        "unavailable_slot": peer_slot if solo_mode else None,
        "defer_expansion": solo_mode,
        "priority_focus": ["firepit_fuel", "self_warmth", "nearby_safe_food"] if solo_mode else [],
        "recovery_note": recovery_note,
    }

    # Build ordered priority actions.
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
        blocked_by: list[str] | None = None,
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
        if blocked_by:
            item["blocked_by"] = list(blocked_by)
        actions.append(item)

    # P10: Critical hypothermia / freezing.
    for slot, tinfo in buddy_thermal.items():
        if tinfo["alert_tier"] == "critical":
            temp_desc = "冻伤(freezing)" if tinfo["freezing"] else f"体温过低({tinfo['temperature']}°C <= {TEMP_CRITICAL_C}°C)"
            add_action(
                slot=slot,
                priority=10,
                kind="warmup",
                prefab="firepit" if has_firepit else "campfire",
                reason=f"{temp_desc}，立即返回火坑/生火回温",
                recovery=f"体温回升至>{TEMP_CAUTION_C}°C且解除freezing后恢复常规作业",
                alternatives=["campfire", "torch"] if not has_firepit else ["heatrock"],
            )

    # P15: Starvation seed redline / emergency food.
    for slot, sinfo in seed_buddies.items():
        if sinfo["allow_emergency_generic_seed"]:
            add_action(
                slot=slot,
                priority=15,
                kind="emergency_seed",
                prefab="seeds",
                reason=f"饱食仅{round(sinfo['hunger_ratio'] * 100, 1)}%且无安全现粮，允许吃1粒普通seeds救急（严禁吃具名种子）",
                recovery="饱食脱离15%红线或取得安全现粮后立即停止食用种子",
            )
        elif (
            sinfo["hunger_ratio"] is not None
            and sinfo["hunger_ratio"] <= STARVATION_HUNGER_RATIO
            and not sinfo["has_safe_food"]
        ):
            add_action(
                slot=slot,
                priority=15,
                kind="food_emergency",
                reason=f"饱食仅{round(sinfo['hunger_ratio'] * 100, 1)}%且无安全现粮与普通seeds，保留具名种子并就近采集安全食物",
                recovery="取得安全现粮并恢复饱食后继续生产任务",
            )

    winter_active = phase in ("pre_winter_prep", "winter_survival", "late_winter_spring_prep")

    # P20-35: Shelter, fuel, and prerequisite-ordered thermal gear.
    if winter_active:
        if not has_firepit:
            add_action(
                slot=manager_slot,
                priority=20,
                kind="structure",
                prefab="firepit",
                reason="营地缺少已核实石头火坑(firepit)，无法稳定提供过冬热源",
                recovery="建成并核实石头火坑后，结合暖石与保暖装备推进日常补给",
                alternatives=["campfire"],
            )
        if fuel_gaps["has_shortage"]:
            short_text = "、".join(f"{k}缺{v}" for k, v in fuel_gaps["shortages"].items())
            fuel_slot = manager_slot if solo_mode else peer_slot
            add_action(
                slot=fuel_slot,
                priority=25,
                kind="fuel",
                reason=f"过冬燃料不足：{short_text}",
                recovery=f"补齐双人/单人燃料基线（每人草/树枝/木头各{WINTER_FUEL_PER_BUDDY['log']}）后转为维持补给",
            )
        if "researchlab2" in prerequisites_missing:
            add_action(
                slot=manager_slot,
                priority=30,
                kind="prerequisite",
                prefab="researchlab2",
                reason="缺少炼金引擎(researchlab2)，阻塞暖石(heatrock)与冬帽(winterhat)解锁",
                recovery="建成并核实炼金引擎后，立即制作暖石与保暖帽",
                alternatives=["firepit", "earmuffshat"],
                blocked_by=[] if has_researchlab else ["researchlab"],
            )
        if heatrock_missing > 0:
            add_action(
                slot=manager_slot,
                priority=35 if has_researchlab2 else 45,
                kind="gear",
                prefab="heatrock",
                reason=(
                    f"缺少暖石×{heatrock_missing}（当前被 researchlab2 前置阻塞，先补炼金引擎，过渡用火坑/兔耳罩）"
                    if not has_researchlab2
                    else f"缺少暖石×{heatrock_missing}，优先补齐每人1块暖石"
                ),
                recovery="所有在线伙伴均携带暖石后可放宽冬季外出半径",
                alternatives=["firepit", "earmuffshat"],
                blocked_by=["researchlab2"] if not has_researchlab2 else None,
            )
        if winter_hat_missing > 0:
            rec_hat = "winterhat" if has_researchlab2 else "earmuffshat"
            add_action(
                slot=manager_slot,
                priority=38 if has_researchlab2 else 42,
                kind="gear",
                prefab=rec_hat,
                reason=(
                    f"缺少保暖头饰×{winter_hat_missing}，缺炼金引擎时先用兔耳罩(earmuffshat)过渡"
                    if not has_researchlab2
                    else f"缺少保暖头饰×{winter_hat_missing}，补齐冬帽/牛帽"
                ),
                recovery="所有在线伙伴配备保暖头饰后降低体温告警频次",
                alternatives=["earmuffshat", "heatrock", "firepit"],
                blocked_by=["researchlab2"] if (rec_hat == "winterhat" and not has_researchlab2) else None,
            )

    # P32: Thermal caution leash.
    for slot, tinfo in buddy_thermal.items():
        if tinfo["alert_tier"] == "caution":
            add_action(
                slot=slot,
                priority=32,
                kind="thermal_leash",
                reason=f"体温偏低({tinfo['temperature']}°C <= {TEMP_CAUTION_C}°C)，活动范围收紧至半径 {tinfo['recommended_leash']} 内",
                recovery=f"回火坑附近补温至>{TEMP_CAUTION_C}°C后恢复正常半径",
            )

    # P40: Food runway check / unknown burn telemetry.
    if winter_active:
        if food_days_remaining is None:
            add_action(
                slot=manager_slot,
                priority=40,
                kind="food_telemetry",
                reason="每日饱食消耗未知，无法判定口粮天数是否达标（严禁假定达标）",
                recovery="补录实测日耗样本并持续积累可核实安全现粮（不计在田作物、锅内菜与未核实箱子）",
            )
        elif food_sufficient is False:
            add_action(
                slot=manager_slot if solo_mode else peer_slot,
                priority=40,
                kind="food_stockpile",
                reason=(
                    f"安全现粮仅够 {food_days_remaining} 天（目标 {target_days} 天），"
                    f"仍缺 {food_deficit_points} 点饱食收益"
                ),
                recovery=f"将已核实安全现粮补足至 >= {target_days} 天后再扩大非紧急建设",
            )

    # P48: Stop far transplant cutoff in final 2 days of autumn.
    if phase == "pre_winter_prep" and stop_far_transplant:
        add_action(
            slot=manager_slot,
            priority=48,
            kind="schedule_cutoff",
            reason=f"距入冬仅剩 {remaining_days} 天（<=2天），立即停止远距离移栽",
            recovery="收尾营地火坑、燃料、口粮与保暖件，入春后再评估远距离移栽",
        )

    # P50: Solo fallback notice.
    if solo_mode:
        add_action(
            slot=manager_slot,
            priority=50,
            kind="handoff_fallback",
            reason=recovery_note,
            recovery=f"待 {peer_slot} 恢复在线并核对双方库存后退出单人模式",
        )

    # P60-65: Late winter spring prep & spring recovery.
    if phase in ("late_winter_spring_prep", "spring_recovery"):
        if spring_seed_gap > 0:
            add_action(
                slot=manager_slot,
                priority=60,
                kind="spring_seeds",
                reason=(
                    f"已核实春播适种种子仅 {spring_viable_total} 粒（目标 >= {SPRING_SEED_TARGET} 粒，"
                    f"缺口 {spring_seed_gap} 粒）"
                ),
                recovery="保留春播具名种子并收集掉落/收获种子，补足 >=4 粒后即可春播开工",
            )
        if wet_gear_hints:
            add_action(
                slot=manager_slot,
                priority=65,
                kind="spring_gear",
                reason=f"春雨与雷击防护缺口：{'、'.join(wet_gear_hints)}",
                recovery="补齐雨具（雨伞/草帽/眼球伞）与避雷针后恢复全天户外生产",
                alternatives=["umbrella", "strawhat", "eyebrella", "lightning_rod"],
            )
        if phase == "spring_recovery" and spring_readiness["spring_startup_ready"]:
            add_action(
                slot=manager_slot,
                priority=70,
                kind="spring_recovery",
                reason=f"入春复工条件就绪（已核实春播种子 {spring_viable_total} 粒），可恢复春播与营地生产",
                recovery="按春季作物轮作与防雨防雷节奏推进日常生产",
            )

    actions.sort(key=lambda row: (row["priority"], row["kind"], row["slot"]))

    # Concise Chinese summary lines.
    phase_cn = PHASE_LABELS.get(phase, phase)
    rem_str = f"剩余{remaining_days:g}天" if remaining_days is not None else "剩余天数未知"
    cutoff_str = "，停止远距离移栽" if stop_far_transplant else ""
    summary_lines: list[str] = [
        f"阶段：{phase_cn}（季节={season or '未知'}，{rem_str}，外出半径上限={forage_radius_limit}{cutoff_str}）"
    ]

    if food_days_remaining is None:
        summary_lines.append(
            f"口粮：现粮 {food_readiness['total_hunger_points']} 饱食点，可撑天数未知（缺实测日耗，不判达标）"
        )
    else:
        status_cn = "达标" if food_sufficient else f"不足(缺{food_deficit_points}点)"
        summary_lines.append(
            f"口粮：现粮 {food_readiness['total_hunger_points']} 饱食点，约撑 {food_days_remaining} 天（{status_cn}）"
        )

    if fuel_gaps["has_shortage"]:
        short_str = "、".join(f"{k}缺{v}" for k, v in fuel_gaps["shortages"].items())
        summary_lines.append(f"燃料缺口：{short_str}")
    else:
        summary_lines.append("燃料：草/树枝/木头已达当前人数过冬基线")

    if missing_summary:
        prereq_hint = "（先补炼金引擎researchlab2）" if "researchlab2" in prerequisites_missing else ""
        summary_lines.append(f"保暖/设施缺口：{'、'.join(missing_summary)}{prereq_hint}")
    else:
        summary_lines.append("保暖/设施：火坑、暖石与保暖头饰齐备")

    if needs_immediate_warmup:
        summary_lines.append("体温告警：存在冻伤或<=10°C低温，必须立即回火坑回温")
    elif worst_tier == "caution":
        summary_lines.append("体温提示：存在<=18°C偏低体温，控制在营地附近活动")

    if seed_policy["any_emergency_seed_allowed"]:
        summary_lines.append("种子红线：触发<=15%绝粮急救，仅允许吃1粒普通seeds，具名种子严格保留")

    if phase in ("late_winter_spring_prep", "spring_recovery"):
        wet_str = f"，防雨/防雷提示：{'、'.join(wet_gear_hints)}" if wet_gear_hints else ""
        summary_lines.append(
            f"春播准备：已核实春播适种 {spring_viable_total}/{SPRING_SEED_TARGET} 粒"
            f"（缺口 {spring_seed_gap}，具名春种 {spring_named_count} 粒）{wet_str}"
        )

    if solo_mode:
        summary_lines.append(f"单人降级：{recovery_note}")

    return {
        "phase": phase,
        "season": season,
        "remaining_days": remaining_days,
        "stop_far_transplant": stop_far_transplant,
        "forage_radius_limit": forage_radius_limit,
        "food_readiness": food_readiness,
        "fuel_gaps": fuel_gaps,
        "thermal_status": thermal_status,
        "gear_gaps": gear_gaps,
        "seed_policy": seed_policy,
        "spring_readiness": spring_readiness,
        "solo_mode": solo_mode,
        "handoff_fallback": handoff_fallback,
        "priority_actions": actions,
        "summary_lines": summary_lines,
    }


def format_winter_brief(plan: dict[str, Any] | None) -> str:
    """Format a compact Chinese prompt-injection brief from ``evaluate_winter_plan``."""
    if not isinstance(plan, dict) or not plan:
        return "【过冬与入春策略】状态未知，按保守安全原则执行。"

    phase = str(plan.get("phase") or "other_season")
    phase_cn = PHASE_LABELS.get(phase, phase)
    lines: list[str] = [f"【过冬与入春策略 · {phase_cn}】"]

    for bullet in _as_list(plan.get("summary_lines")):
        if isinstance(bullet, str) and bullet.strip():
            lines.append(f"- {bullet.strip()}")

    actions = [a for a in _as_list(plan.get("priority_actions")) if isinstance(a, dict)]
    if actions:
        lines.append("- 优先动作：")
        for act in actions[:5]:
            slot = act.get("slot") or "team"
            kind = act.get("kind") or "action"
            reason = act.get("reason") or ""
            lines.append(f"  * [{slot}/{kind}] {reason}")

    return "\n".join(lines)
