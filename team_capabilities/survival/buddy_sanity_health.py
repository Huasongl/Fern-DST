"""Pure character-aware medical & sanity crisis recovery advisor for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation.
Incorporates authentic Don't Starve Together character mechanics:
- Wickerbottom (``insomniac=True``): NEVER uses ``tent`` or ``siestaleanhut``;
  penalized by stale/spoiled food (``stale_food_penalty=True``); 250 max sanity.
- Wendy (``insomniac=False``): reduced darkness/ghost sanity drain
  (``darkness_sanity_mult=0.75``); 200 max sanity; CAN sleep in ``tent`` when
  dusk/night, safe, and hunger >= 60%.
- Wilson / default baselines.

Strictly cross-checks recommendations against verified carried inventory,
observed ``foods``/``healers``/``equipment``, and observed ``camp_fixtures``:
never fabricates uncarried items, explicitly rejects toxic/dangerous items
(``monstermeat``, ``red_cap``, raw ``green_cap``, ``spoiled_food``, named
``*_seeds``, and raw ``blue_cap`` when sanity is already low), and surfaces
peer medical assist requests only when the peer is healthy with spare stock.
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Thresholds & Character Traits
# ---------------------------------------------------------------------------

HEALTH_CRITICAL_RATIO: float = 0.45
HEALTH_WOUNDED_RATIO: float = 0.70

SANITY_SHADOW_DANGER_RATIO: float = 0.25
SANITY_CAUTION_RATIO: float = 0.50

TENT_MIN_HUNGER_RATIO: float = 0.60
GARLAND_PETALS_COST: int = 12
ENEMY_DANGER_DISTANCE: float = 20.0

CHARACTER_TRAITS: dict[str, dict[str, Any]] = {
    "wickerbottom": {
        "label": "薇克巴顿",
        "insomniac": True,
        "stale_food_penalty": True,
        "darkness_sanity_mult": 1.0,
        "sanity_max_default": 250,
        "health_max_default": 150,
    },
    "wendy": {
        "label": "温蒂",
        "insomniac": False,
        "stale_food_penalty": False,
        "darkness_sanity_mult": 0.75,
        "sanity_max_default": 200,
        "health_max_default": 150,
    },
    "wilson": {
        "label": "威尔逊",
        "insomniac": False,
        "stale_food_penalty": False,
        "darkness_sanity_mult": 1.0,
        "sanity_max_default": 200,
        "health_max_default": 150,
    },
    "default": {
        "label": "默认角色",
        "insomniac": False,
        "stale_food_penalty": False,
        "darkness_sanity_mult": 1.0,
        "sanity_max_default": 200,
        "health_max_default": 150,
    },
}

HEALTH_TIER_LABELS: dict[str, str] = {
    "dead": "已阵亡",
    "critical": "生命危急",
    "wounded": "轻中度受伤",
    "stable": "生命稳定",
    "unknown": "生命未知",
}

SANITY_TIER_LABELS: dict[str, str] = {
    "dead": "已阵亡",
    "shadow_danger": "影怪高危",
    "caution": "理智偏低",
    "stable": "理智稳定",
    "unknown": "理智未知",
}

# ---------------------------------------------------------------------------
# Authentic DST Medical & Sanity Knowledge Tables
# ---------------------------------------------------------------------------

# Direct medical items (not eaten as food; no hunger consumption).
SAFE_HEAL_ITEMS: dict[str, dict[str, float]] = {
    "bandage": {"health": 30.0, "sanity": 0.0},
    "healingsalve": {"health": 20.0, "sanity": 0.0},
}

# Safe healing foods: default (health_delta, sanity_delta, hunger_delta).
# Observed deltas in obs["foods"] override these defaults when present.
SAFE_HEAL_FOODS: dict[str, dict[str, float]] = {
    "surfnturf": {"health": 60.0, "sanity": 33.0, "hunger": 37.5},
    "pierogi": {"health": 40.0, "sanity": 5.0, "hunger": 37.5},
    "perogies": {"health": 40.0, "sanity": 5.0, "hunger": 37.5},
    "dragonpie": {"health": 40.0, "sanity": 5.0, "hunger": 75.0},
    "fishsticks": {"health": 40.0, "sanity": 5.0, "hunger": 37.5},
    "trailmix": {"health": 30.0, "sanity": 5.0, "hunger": 12.5},
    "honeyham": {"health": 30.0, "sanity": 5.0, "hunger": 75.0},
    "jerky": {"health": 20.0, "sanity": 15.0, "hunger": 25.0},
    "meat_dried": {"health": 20.0, "sanity": 15.0, "hunger": 25.0},
    "smallmeat_dried": {"health": 8.0, "sanity": 10.0, "hunger": 12.5},
    "butterflywings": {"health": 8.0, "sanity": 0.0, "hunger": 9.375},
    "honey": {"health": 3.0, "sanity": 0.0, "hunger": 9.375},
    # Safe cooked blue cap (no -15 sanity penalty unlike raw blue_cap).
    "blue_cap_cooked": {"health": 3.0, "sanity": 10.0, "hunger": 0.0},
}

# Raw blue_cap restores +20 health but drains -15 sanity: ONLY conditionally
# allowed when sanity is stably >= 50%, NEVER in caution/shadow_danger/unknown.
CONDITIONAL_SANITY_DRAIN_HEALS: dict[str, dict[str, float]] = {
    "blue_cap": {"health": 20.0, "sanity": -15.0, "hunger": 12.5},
}

# Safe sanity foods: default (sanity_delta, health_delta, hunger_delta).
SAFE_SANITY_FOODS: dict[str, dict[str, float]] = {
    "icecream": {"sanity": 50.0, "health": 0.0, "hunger": 25.0},
    "surfnturf": {"sanity": 33.0, "health": 60.0, "hunger": 37.5},
    "watermelonicle": {"sanity": 20.0, "health": 3.0, "hunger": 12.5},
    "jerky": {"sanity": 15.0, "health": 20.0, "hunger": 25.0},
    "meat_dried": {"sanity": 15.0, "health": 20.0, "hunger": 25.0},
    "cactus_meat_cooked": {"sanity": 15.0, "health": 1.0, "hunger": 12.5},
    "green_cap_cooked": {"sanity": 15.0, "health": -1.0, "hunger": 0.0},
    "cooked_green_cap": {"sanity": 15.0, "health": -1.0, "hunger": 0.0},
    "cookedgreen_cap": {"sanity": 15.0, "health": -1.0, "hunger": 0.0},
    "taffy": {"sanity": 15.0, "health": -3.0, "hunger": 25.0},
    "pumpkincookie": {"sanity": 15.0, "health": 0.0, "hunger": 37.5},
    "smallmeat_dried": {"sanity": 10.0, "health": 8.0, "hunger": 12.5},
    "blue_cap_cooked": {"sanity": 10.0, "health": 0.0, "hunger": 0.0},
}

# Sanity-restoring head gear (sanity per minute aura).
SANITY_GEAR_AURA: dict[str, float] = {
    "walrushat": 6.7,
    "tophat": 3.3,
    "flowerhat": 1.3,
    "garland": 1.3,
}

# Explicitly forbidden consumables for medical or sanity recovery.
FORBIDDEN_RECOVERY_ITEMS: frozenset[str] = frozenset(
    {
        "monstermeat",
        "cookedmonstermeat",
        "monstermeat_dried",
        "red_cap",
        "red_cap_cooked",
        "green_cap",
        "spoiled_food",
        "rottenegg",
        "durian",
        "durian_cooked",
        "seeds",
        "seeds_cooked",
    }
)

# Priority order for requesting peer medical/sanity assistance.
PEER_HEALTH_ASSIST_PREFABS: tuple[str, ...] = (
    "bandage",
    "healingsalve",
    "pierogi",
    "perogies",
    "dragonpie",
    "fishsticks",
    "trailmix",
    "honeyham",
    "surfnturf",
    "jerky",
    "meat_dried",
    "butterflywings",
    "honey",
)

PEER_SANITY_ASSIST_PREFABS: tuple[str, ...] = (
    "icecream",
    "surfnturf",
    "watermelonicle",
    "jerky",
    "meat_dried",
    "cactus_meat_cooked",
    "green_cap_cooked",
    "cooked_green_cap",
    "taffy",
    "smallmeat_dried",
)

SLEEP_FIXTURES: frozenset[str] = frozenset({"tent", "siestaleanhut"})


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers
# ---------------------------------------------------------------------------


def _num(value: Any) -> bool:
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


def _clean_inventory(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, val in raw.items():
        if isinstance(key, str) and key.strip():
            qty = _pos_int(val)
            if qty > 0:
                name = key.strip()
                out[name] = out.get(name, 0) + qty
    return out


def _is_seed_prefab(name: str) -> bool:
    return name in ("seeds", "seeds_cooked") or name.endswith("_seeds")


def _is_forbidden_prefab(name: str) -> bool:
    return name in FORBIDDEN_RECOVERY_ITEMS or _is_seed_prefab(name)


def _resolve_character(obs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    buddy = _as_dict(obs.get("buddy"))
    raw = buddy.get("prefab") or buddy.get("character")
    if isinstance(raw, str) and raw.strip():
        char = raw.strip().lower()
    else:
        char = "default"
    traits = CHARACTER_TRAITS.get(char, CHARACTER_TRAITS["default"])
    return char, dict(traits)


def _resolve_household_member(
    obs: dict[str, Any],
    household: Any,
) -> dict[str, Any] | None:
    if not isinstance(household, dict):
        return None
    members = household.get("members")
    if not isinstance(members, dict) or not members:
        return None
    slot = obs.get("slot")
    if isinstance(slot, str) and isinstance(members.get(slot), dict):
        return members[slot]
    buddy = _as_dict(obs.get("buddy"))
    guid = buddy.get("guid")
    if guid is not None:
        for row in members.values():
            if isinstance(row, dict) and row.get("guid") == guid:
                return row
    prefab = buddy.get("prefab")
    if isinstance(prefab, str) and prefab:
        matches = [
            row
            for row in members.values()
            if isinstance(row, dict) and row.get("prefab") == prefab
        ]
        if len(matches) == 1:
            return matches[0]
    return None


def _compute_vital_ratio(
    val: Any,
    val_max: Any,
    *,
    default_max: float | None = None,
) -> tuple[float | None, bool]:
    """Return ``(ratio, is_zero_or_below)`` without mutating inputs."""
    if not _num(val):
        return None, False
    cur = float(val)
    if cur <= 0.0:
        return 0.0, True
    if val_max is None:
        if default_max is not None and default_max > 0:
            denom = float(default_max)
        else:
            return None, False
    elif _num(val_max) and float(val_max) > 0.0:
        denom = float(val_max)
    else:
        return None, False
    ratio = max(0.0, min(1.0, cur / denom))
    return round(ratio, 4), False


def _classify_vitals(
    obs: dict[str, Any],
    traits: dict[str, Any],
) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    dead_flag = buddy.get("dead") is True

    health_ratio, health_zero = _compute_vital_ratio(
        buddy.get("health"),
        buddy.get("health_max"),
    )
    sanity_ratio, _ = _compute_vital_ratio(
        buddy.get("sanity"),
        buddy.get("sanity_max"),
        default_max=traits.get("sanity_max_default"),
    )
    hunger_ratio, _ = _compute_vital_ratio(
        buddy.get("hunger"),
        buddy.get("hunger_max"),
    )

    is_dead = dead_flag or health_zero

    if is_dead:
        health_tier = "dead"
        sanity_tier = "dead"
        if health_ratio is None:
            health_ratio = 0.0
    else:
        if health_ratio is None:
            health_tier = "unknown"
        elif health_ratio < HEALTH_CRITICAL_RATIO:
            health_tier = "critical"
        elif health_ratio < HEALTH_WOUNDED_RATIO:
            health_tier = "wounded"
        else:
            health_tier = "stable"

        if sanity_ratio is None:
            sanity_tier = "unknown"
        elif sanity_ratio < SANITY_SHADOW_DANGER_RATIO:
            sanity_tier = "shadow_danger"
        elif sanity_ratio < SANITY_CAUTION_RATIO:
            sanity_tier = "caution"
        else:
            sanity_tier = "stable"

    return {
        "dead": is_dead,
        "health_tier": health_tier,
        "sanity_tier": sanity_tier,
        "health_ratio": health_ratio,
        "sanity_ratio": sanity_ratio,
        "hunger_ratio": hunger_ratio,
        "health_raw": float(buddy["health"]) if _num(buddy.get("health")) else None,
    }


def _is_food_stale_or_spoiled(row: dict[str, Any]) -> bool:
    if row.get("stale") is True or row.get("spoiled") is True:
        return True
    for key in ("freshness_state", "spoilage", "state"):
        val = row.get(key)
        if isinstance(val, str) and val.strip().lower() in ("stale", "spoiled", "rotten"):
            return True
    for key in ("freshness", "perish_percent", "spoilage_ratio"):
        val = row.get(key)
        if _num(val) and float(val) < 0.50:
            return True
    return False


def _collect_carried_stock(
    obs: dict[str, Any],
    household: Any = None,
) -> tuple[dict[str, int], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return verified ``(inventory_counts, observed_foods_by_prefab, observed_healers_by_prefab)``."""
    member = _resolve_household_member(obs, household)
    if member and member.get("verified") is False:
        return {}, {}, {}

    buddy = _as_dict(obs.get("buddy"))
    inv = _clean_inventory(buddy.get("inventory"))

    foods_meta: dict[str, dict[str, Any]] = {}
    for row in _as_list(obs.get("foods")):
        if not isinstance(row, dict):
            continue
        prefab = row.get("prefab")
        if not isinstance(prefab, str) or not prefab.strip():
            continue
        name = prefab.strip()
        raw_count = row.get("count")
        if raw_count is None:
            qty = inv.get(name, 1)
        else:
            qty = _pos_int(raw_count)
        if qty <= 0:
            continue
        if name not in inv:
            inv[name] = qty
        else:
            inv[name] = max(inv[name], qty)
        foods_meta[name] = dict(row)

    healers_meta: dict[str, dict[str, Any]] = {}
    for row in _as_list(obs.get("healers")):
        if not isinstance(row, dict):
            continue
        prefab = row.get("prefab")
        if not isinstance(prefab, str) or not prefab.strip():
            continue
        name = prefab.strip()
        raw_count = row.get("count")
        if raw_count is None:
            qty = inv.get(name, 1)
        else:
            qty = _pos_int(raw_count)
        if qty <= 0:
            continue
        if name not in inv:
            inv[name] = qty
        else:
            inv[name] = max(inv[name], qty)
        healers_meta[name] = dict(row)

    return inv, foods_meta, healers_meta


def _collect_equipment_state(
    obs: dict[str, Any],
    inv: dict[str, int],
) -> tuple[set[str], set[str]]:
    """Return ``(equipped_prefabs, carried_unequipped_prefabs)``."""
    equipped: set[str] = set()
    carried_gear: set[str] = set()

    for row in _as_list(obs.get("equipment")):
        if not isinstance(row, dict):
            continue
        prefab = row.get("prefab")
        if not isinstance(prefab, str) or not prefab.strip():
            continue
        name = prefab.strip()
        if row.get("equipped") is True:
            equipped.add(name)
        else:
            carried_gear.add(name)

    buddy = _as_dict(obs.get("buddy"))
    buddy_eq = buddy.get("equipped")
    if isinstance(buddy_eq, dict):
        for val in buddy_eq.values():
            if isinstance(val, str) and val.strip():
                equipped.add(val.strip())
    elif isinstance(buddy_eq, (list, tuple, set)):
        for val in buddy_eq:
            if isinstance(val, str) and val.strip():
                equipped.add(val.strip())

    for name, qty in inv.items():
        if qty > 0 and name in SANITY_GEAR_AURA:
            carried_gear.add(name)

    carried_unequipped = carried_gear - equipped
    return equipped, carried_unequipped


def _collect_observed_fixtures(
    obs: dict[str, Any],
    camp_fixtures: Any = None,
    household: Any = None,
) -> set[str]:
    found: set[str] = set()

    def _add_fixture_entry(entry: Any, *, require_observed_status: bool) -> None:
        if isinstance(entry, str) and entry.strip():
            found.add(entry.strip())
            return
        if not isinstance(entry, dict):
            return
        prefab = entry.get("prefab") or entry.get("type") or entry.get("name")
        if not isinstance(prefab, str) or not prefab.strip():
            return
        status = entry.get("status")
        if require_observed_status:
            if status == "observed":
                found.add(prefab.strip())
        else:
            if status is None or status in ("observed", "ready", "available", "built"):
                if entry.get("available") is not False and entry.get("present") is not False:
                    found.add(prefab.strip())

    # 1. Explicit camp_fixtures argument.
    if isinstance(camp_fixtures, (list, tuple, set)):
        for item in camp_fixtures:
            _add_fixture_entry(item, require_observed_status=False)
    elif isinstance(camp_fixtures, dict):
        if isinstance(camp_fixtures.get("buildings"), list):
            for item in camp_fixtures["buildings"]:
                _add_fixture_entry(item, require_observed_status=False)
        if isinstance(camp_fixtures.get("fixtures"), list):
            for item in camp_fixtures["fixtures"]:
                _add_fixture_entry(item, require_observed_status=False)
        for key, val in camp_fixtures.items():
            if key in ("buildings", "fixtures"):
                continue
            if isinstance(key, str) and key.strip():
                if val is True or (_num(val) and float(val) > 0):
                    found.add(key.strip())
                elif isinstance(val, dict):
                    merged = dict(val)
                    merged.setdefault("prefab", key.strip())
                    _add_fixture_entry(merged, require_observed_status=False)

    # 2. obs["places"]["buildings"] (must be status == "observed").
    places = _as_dict(obs.get("places"))
    for row in _as_list(places.get("buildings")):
        _add_fixture_entry(row, require_observed_status=True)

    # 3. obs["camp_work"]["fixtures"].
    camp_work = _as_dict(obs.get("camp_work"))
    for row in _as_list(camp_work.get("fixtures")):
        _add_fixture_entry(row, require_observed_status=False)

    # 4. household["buildings"].
    hh = _as_dict(household)
    for item in _as_list(hh.get("buildings")):
        _add_fixture_entry(item, require_observed_status=False)

    return found


def _has_active_enemies(obs: dict[str, Any]) -> bool:
    if obs.get("escape"):
        return True
    for enemy in _as_list(obs.get("enemies")):
        if isinstance(enemy, str) and enemy.strip():
            return True
        if not isinstance(enemy, dict):
            continue
        if enemy.get("targeting_buddy") is True:
            return True
        if enemy.get("hostile") is False:
            continue
        dist = enemy.get("distance")
        if not _num(dist) or float(dist) <= ENEMY_DANGER_DISTANCE:
            return True
    return False


def _resolve_food_deltas(
    prefab: str,
    foods_meta: dict[str, dict[str, Any]],
) -> tuple[float | None, float | None, float | None, bool]:
    """Return ``(health_delta, sanity_delta, hunger_delta, has_observed_meta)``."""
    row = foods_meta.get(prefab)
    base = (
        SAFE_HEAL_FOODS.get(prefab)
        or SAFE_SANITY_FOODS.get(prefab)
        or CONDITIONAL_SANITY_DRAIN_HEALS.get(prefab)
    )
    if row is not None:
        h = float(row["health_delta"]) if _num(row.get("health_delta")) else (base.get("health", 0.0) if base else None)
        s = float(row["sanity_delta"]) if _num(row.get("sanity_delta")) else (base.get("sanity", 0.0) if base else None)
        hu = float(row["hunger_delta"]) if _num(row.get("hunger_delta")) else (base.get("hunger", 0.0) if base else None)
        return h, s, hu, True
    if base is not None:
        return base.get("health", 0.0), base.get("sanity", 0.0), base.get("hunger", 0.0), False
    return None, None, None, False


def _evaluate_peer_assist(
    *,
    peer_obs: Any,
    household: Any,
    need_health: bool,
    need_sanity: bool,
) -> dict[str, Any] | None:
    if not (need_health or need_sanity):
        return None
    if not isinstance(peer_obs, dict) or not peer_obs:
        return None

    peer_char, peer_traits = _resolve_character(peer_obs)
    peer_vitals = _classify_vitals(peer_obs, peer_traits)
    if peer_vitals["dead"]:
        return None
    if _has_active_enemies(peer_obs):
        return None

    peer_inv, peer_foods, peer_healers = _collect_carried_stock(peer_obs, household)
    if not peer_inv:
        return None

    peer_health_tier = peer_vitals["health_tier"]
    peer_sanity_tier = peer_vitals["sanity_tier"]

    # Refuse health assist when peer itself is wounded, critical, or dead.
    can_share_health = need_health and peer_health_tier in ("stable", "unknown")
    # Refuse sanity assist when peer itself is in caution, shadow_danger, or dead.
    can_share_sanity = need_sanity and peer_sanity_tier in ("stable", "unknown")

    health_min_qty = 1 if peer_health_tier == "stable" else 2
    sanity_min_qty = 1 if peer_sanity_tier == "stable" else 2

    items: list[dict[str, Any]] = []
    seen_prefabs: set[str] = set()

    if can_share_health:
        for prefab in PEER_HEALTH_ASSIST_PREFABS:
            qty = peer_inv.get(prefab, 0)
            if qty < health_min_qty or _is_forbidden_prefab(prefab):
                continue
            if prefab in peer_foods and _is_food_stale_or_spoiled(peer_foods[prefab]):
                continue
            items.append(
                {
                    "prefab": prefab,
                    "category": "health",
                    "available": qty,
                    "request_count": 1,
                }
            )
            seen_prefabs.add(prefab)

    if can_share_sanity:
        for prefab in PEER_SANITY_ASSIST_PREFABS:
            qty = peer_inv.get(prefab, 0)
            if qty < sanity_min_qty or _is_forbidden_prefab(prefab) or prefab in seen_prefabs:
                continue
            if prefab in peer_foods and _is_food_stale_or_spoiled(peer_foods[prefab]):
                continue
            items.append(
                {
                    "prefab": prefab,
                    "category": "sanity",
                    "available": qty,
                    "request_count": 1,
                }
            )
            seen_prefabs.add(prefab)

    if not items:
        return None

    needs_list: list[str] = []
    if any(i["category"] == "health" for i in items):
        needs_list.append("health")
    if any(i["category"] == "sanity" for i in items):
        needs_list.append("sanity")

    need_cn = "与".join("回血" if n == "health" else "回理智" for n in needs_list)
    top_names = "、".join(i["prefab"] for i in items[:3])
    return {
        "needed": True,
        "needs": needs_list,
        "peer_character": peer_char,
        "peer_health_tier": peer_health_tier,
        "peer_sanity_tier": peer_sanity_tier,
        "items": items,
        "reason": f"自身危急且缺少自救物资，队友状态稳定且有多余补给（{top_names}），请求支援{need_cn}物品",
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def evaluate_medical_and_sanity(
    obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    camp_fixtures: Any = None,
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate medical & sanity status and produce verified recovery actions.

    Pure, deterministic, zero-I/O, zero-mutation.
    """
    safe_obs = obs if isinstance(obs, dict) else {}
    world = _as_dict(safe_obs.get("world"))

    raw_phase = world.get("phase")
    phase = raw_phase.strip().lower() if isinstance(raw_phase, str) and raw_phase.strip() else None

    if isinstance(season, str) and season.strip():
        resolved_season = season.strip().lower()
    else:
        raw_season = world.get("season")
        resolved_season = raw_season.strip().lower() if isinstance(raw_season, str) and raw_season.strip() else None

    character, traits = _resolve_character(safe_obs)
    insomniac = bool(traits.get("insomniac", False))
    stale_food_penalty = bool(traits.get("stale_food_penalty", False))
    darkness_sanity_mult = float(traits.get("darkness_sanity_mult", 1.0))

    vitals = _classify_vitals(safe_obs, traits)
    health_tier: str = vitals["health_tier"]
    sanity_tier: str = vitals["sanity_tier"]
    health_ratio: float | None = vitals["health_ratio"]
    sanity_ratio: float | None = vitals["sanity_ratio"]
    hunger_ratio: float | None = vitals["hunger_ratio"]
    is_dead: bool = vitals["dead"]

    inv, foods_meta, healers_meta = _collect_carried_stock(safe_obs, household)
    equipped, carried_unequipped_gear = _collect_equipment_state(safe_obs, inv)
    observed_fixtures = _collect_observed_fixtures(safe_obs, camp_fixtures=camp_fixtures, household=household)
    active_enemies = _has_active_enemies(safe_obs)

    # Track forbidden / unsafe carried items that are explicitly ignored.
    forbidden_ignored: set[str] = set()
    for name in inv:
        if _is_forbidden_prefab(name):
            forbidden_ignored.add(name)
        elif name in foods_meta and stale_food_penalty and _is_food_stale_or_spoiled(foods_meta[name]):
            forbidden_ignored.add(name)

    sanity_is_low = sanity_tier in ("shadow_danger", "caution", "dead") or (
        sanity_ratio is not None and sanity_ratio < SANITY_CAUTION_RATIO
    )
    if "blue_cap" in inv and (sanity_is_low or sanity_tier == "unknown"):
        forbidden_ignored.add("blue_cap")

    pause_risky_work = is_dead or health_tier == "critical" or sanity_tier == "shadow_danger"

    # Handle dead buddy immediately.
    if is_dead:
        char_label = traits.get("label", character)
        blocked_msg = "角色已阵亡，无法执行医疗或理智自救，暂停全部作业并等待复活。"
        summary_lines = [
            f"角色：{char_label}（{character}）｜状态：已阵亡，强制暂停所有作业。",
            f"受阻：{blocked_msg}",
        ]
        return {
            "character": character,
            "insomniac": insomniac,
            "darkness_sanity_mult": darkness_sanity_mult,
            "season": resolved_season,
            "health_tier": "dead",
            "sanity_tier": "dead",
            "health_ratio": health_ratio,
            "sanity_ratio": sanity_ratio,
            "pause_risky_work": True,
            "recommended_actions": [],
            "forbidden_items_ignored": sorted(forbidden_ignored),
            "peer_assist": None,
            "blocked": blocked_msg,
            "summary_lines": summary_lines,
        }

    needs_health = health_tier in ("critical", "wounded")
    needs_sanity = sanity_tier in ("shadow_danger", "caution")

    recommended_actions: list[dict[str, Any]] = []
    used_action_prefabs: set[str] = set()

    # -----------------------------------------------------------------------
    # 1. Health recovery candidates (verified carried stock only)
    # -----------------------------------------------------------------------
    heal_actions: list[dict[str, Any]] = []
    if needs_health:
        base_heal_prio = 10 if health_tier == "critical" else 30

        # 1a. Medical heal items (healingsalve, bandage, observed healers).
        heal_item_candidates: list[tuple[float, str, int]] = []
        for name, qty in inv.items():
            if _is_forbidden_prefab(name):
                continue
            if name in SAFE_HEAL_ITEMS:
                h_gain = SAFE_HEAL_ITEMS[name]["health"]
                if name in healers_meta and _num(healers_meta[name].get("health_delta")):
                    h_gain = float(healers_meta[name]["health_delta"])
                if h_gain > 0:
                    heal_item_candidates.append((h_gain, name, qty))
            elif name in healers_meta:
                h_delta = healers_meta[name].get("health_delta")
                if _num(h_delta) and float(h_delta) > 0:
                    heal_item_candidates.append((float(h_delta), name, qty))

        heal_item_candidates.sort(key=lambda row: (-row[0], row[1]))
        for h_gain, name, qty in heal_item_candidates:
            heal_actions.append(
                {
                    "priority": base_heal_prio,
                    "kind": "use_heal",
                    "prefab": name,
                    "count": qty,
                    "expected_gain": {"health": round(h_gain, 2)},
                    "reason": f"使用随身药品 {name}（库存 {qty}）直接回复生命 +{h_gain:g}",
                }
            )

        # 1b. Safe healing foods (carried in inventory or obs["foods"]).
        heal_food_candidates: list[tuple[int, float, float, str, int, float]] = []
        for name, qty in inv.items():
            if name in SAFE_HEAL_ITEMS or name in healers_meta:
                continue
            if _is_forbidden_prefab(name):
                continue
            if name in foods_meta and stale_food_penalty and _is_food_stale_or_spoiled(foods_meta[name]):
                forbidden_ignored.add(name)
                continue

            h_delta, s_delta, _, has_obs_meta = _resolve_food_deltas(name, foods_meta)
            if h_delta is None or h_delta <= 0:
                continue

            # Guard sanity-draining healing foods (especially raw blue_cap: -15 sanity).
            s_val = s_delta if s_delta is not None else 0.0
            if name in CONDITIONAL_SANITY_DRAIN_HEALS or s_val < 0:
                if sanity_tier != "stable":
                    forbidden_ignored.add(name)
                    continue
                # Only allow sanity-draining food as a lower-priority option when sanity is stably >= 50%.
                penalty_bucket = 1
            else:
                penalty_bucket = 0

            # Only allow known safe healing foods OR foods explicitly verified in obs["foods"].
            if name not in SAFE_HEAL_FOODS and name not in CONDITIONAL_SANITY_DRAIN_HEALS and not has_obs_meta:
                continue

            heal_food_candidates.append((penalty_bucket, -h_delta, -s_val, name, qty, s_val))

        heal_food_candidates.sort()
        for penalty_bucket, neg_h, _, name, qty, s_val in heal_food_candidates:
            h_gain = -neg_h
            prio = base_heal_prio + (2 if penalty_bucket == 0 and h_gain >= 20 else 4 if penalty_bucket == 0 else 8)
            exp: dict[str, float] = {"health": round(h_gain, 2)}
            if s_val != 0:
                exp["sanity"] = round(s_val, 2)
            note = f"（注意扣理智 {s_val:g}，仅理智稳定时备选）" if s_val < 0 else ""
            heal_actions.append(
                {
                    "priority": prio,
                    "kind": "eat_heal_food",
                    "prefab": name,
                    "count": qty,
                    "expected_gain": exp,
                    "reason": f"食用随身安全回血食物 {name}（库存 {qty}），预计生命 +{h_gain:g}{note}",
                }
            )

        for act in heal_actions:
            recommended_actions.append(act)
            used_action_prefabs.add(act["prefab"])

    # -----------------------------------------------------------------------
    # 2. Sanity recovery candidates (verified carried stock / gear / tent)
    # -----------------------------------------------------------------------
    sanity_direct_actions: list[dict[str, Any]] = []
    tent_recommended = False
    tent_blocked_reason: str | None = None

    # Dual-purpose heal foods (e.g., jerky / surfnturf) that already restore sanity.
    dual_sanity_covered = False
    if needs_sanity:
        base_sanity_prio = 20 if sanity_tier == "shadow_danger" else 40
        for act in heal_actions:
            s_gain = act.get("expected_gain", {}).get("sanity", 0.0)
            if _num(s_gain) and float(s_gain) > 0:
                dual_sanity_covered = True
                if act["priority"] > base_sanity_prio:
                    act["priority"] = base_sanity_prio

        # 2a. Safe sanity foods.
        sanity_food_candidates: list[tuple[int, float, float, str, int, float]] = []
        for name, qty in inv.items():
            if name in used_action_prefabs:
                continue
            if _is_forbidden_prefab(name):
                continue
            if name in foods_meta and stale_food_penalty and _is_food_stale_or_spoiled(foods_meta[name]):
                forbidden_ignored.add(name)
                continue

            h_delta, s_delta, _, has_obs_meta = _resolve_food_deltas(name, foods_meta)
            if s_delta is None or s_delta <= 0:
                continue

            if name not in SAFE_SANITY_FOODS and not has_obs_meta:
                continue

            h_val = h_delta if h_delta is not None else 0.0
            # Avoid HP-draining sanity foods (e.g., taffy -3 HP) when health is critical.
            if h_val < 0 and health_tier == "critical":
                continue

            hp_penalty_bucket = 0 if h_val >= 0 else 1
            sanity_food_candidates.append((hp_penalty_bucket, -s_delta, -h_val, name, qty, h_val))

        sanity_food_candidates.sort()
        for hp_penalty_bucket, neg_s, _, name, qty, h_val in sanity_food_candidates:
            s_gain = -neg_s
            exp = {"sanity": round(s_gain, 2)}
            if h_val != 0:
                exp["health"] = round(h_val, 2)
            prio = base_sanity_prio + (0 if hp_penalty_bucket == 0 else 3)
            sanity_direct_actions.append(
                {
                    "priority": prio,
                    "kind": "eat_sanity_food",
                    "prefab": name,
                    "count": qty,
                    "expected_gain": exp,
                    "reason": f"食用随身安全回理智食物 {name}（库存 {qty}），预计理智 +{s_gain:g}",
                }
            )

        # 2b. Unequipped carried sanity gear (tophat / garland / walrushat).
        equipped_best_aura = max(
            (SANITY_GEAR_AURA[g] for g in equipped if g in SANITY_GEAR_AURA),
            default=0.0,
        )
        gear_candidates = [
            (SANITY_GEAR_AURA[g], g)
            for g in carried_unequipped_gear
            if g in SANITY_GEAR_AURA and SANITY_GEAR_AURA[g] > equipped_best_aura
        ]
        gear_candidates.sort(key=lambda row: (-row[0], row[1]))
        if gear_candidates:
            aura, gear_prefab = gear_candidates[0]
            sanity_direct_actions.append(
                {
                    "priority": base_sanity_prio + 2,
                    "kind": "equip_sanity_gear",
                    "prefab": gear_prefab,
                    "count": inv.get(gear_prefab, 1),
                    "expected_gain": {"sanity_per_min": aura},
                    "reason": f"装备随身未穿戴的回理智头饰 {gear_prefab}（+{aura:g}/分钟理智回复）",
                }
            )

    # 2c. Tent sleeping (for sanity or health recovery, STRICTLY non-insomniac!).
    if needs_sanity or needs_health:
        has_tent = "tent" in observed_fixtures
        has_siesta = "siestaleanhut" in observed_fixtures
        if insomniac and (has_tent or has_siesta):
            tent_blocked_reason = "薇克巴顿具备失眠特性，严禁使用帐篷/午睡棚回理智或回血"
        elif has_tent and not insomniac:
            can_sleep_phase = phase in ("dusk", "night")
            can_sleep_hunger = hunger_ratio is not None and hunger_ratio >= TENT_MIN_HUNGER_RATIO
            if can_sleep_phase and can_sleep_hunger and not active_enemies:
                tent_recommended = True
                if sanity_tier == "shadow_danger":
                    sleep_prio = 24
                elif health_tier == "critical":
                    sleep_prio = 18
                elif health_tier == "wounded":
                    sleep_prio = 36
                else:
                    sleep_prio = 44
                sanity_direct_actions.append(
                    {
                        "priority": sleep_prio,
                        "kind": "sleep_tent",
                        "fixture": "tent",
                        "prefab": "tent",
                        "expected_gain": {"sanity": 50.0, "health": 60.0},
                        "reason": (
                            f"营地已观测到帐篷，当前为{phase}且安全无敌对威胁、"
                            f"饱食度 {round(hunger_ratio * 100)}% (≥{TENT_MIN_HUNGER_RATIO:.0%})，可进帐篷恢复理智与生命"
                        ),
                    }
                )

    for act in sanity_direct_actions:
        recommended_actions.append(act)

    # 2d. Actionable sanity fallback when no carried sanity item/gear/tent is available.
    if needs_sanity and not sanity_direct_actions and not dual_sanity_covered:
        petals_qty = inv.get("petals", 0)
        equipped_has_sanity_hat = any(g in SANITY_GEAR_AURA for g in equipped)
        fallback_prio = 28 if sanity_tier == "shadow_danger" else 48
        if petals_qty >= GARLAND_PETALS_COST and not equipped_has_sanity_hat:
            recommended_actions.append(
                {
                    "priority": fallback_prio,
                    "kind": "gather_flowers_or_prototype",
                    "prefab": "flowerhat",
                    "count": petals_qty,
                    "expected_gain": {"sanity_per_min": SANITY_GEAR_AURA["flowerhat"]},
                    "reason": (
                        f"随身无现成回理智食物，但携带 {petals_qty} 片花瓣（>=12），"
                        "可现场制作并佩戴花环（flowerhat），或解锁新科技原型（+15理智）"
                    ),
                }
            )
        else:
            recommended_actions.append(
                {
                    "priority": fallback_prio,
                    "kind": "gather_flowers_or_prototype",
                    "prefab": "petals",
                    "expected_gain": {"sanity": 15.0},
                    "reason": (
                        "随身无可用回理智物品/装备，建议就近采摘鲜花（每朵+5理智，集齐12花瓣制花环）"
                        "或在科学/炼金机器解锁新配方原型（每次+15理智）"
                    ),
                }
            )

    recommended_actions.sort(key=lambda row: (row["priority"], row["kind"], str(row.get("prefab") or row.get("fixture") or "")))

    # -----------------------------------------------------------------------
    # 3. Peer medical/sanity assist & explicit blocked status
    # -----------------------------------------------------------------------
    has_carried_heal = len(heal_actions) > 0
    has_carried_sanity = dual_sanity_covered or any(
        act["kind"] in ("eat_sanity_food", "equip_sanity_gear", "sleep_tent")
        for act in sanity_direct_actions
    )

    peer_assist = _evaluate_peer_assist(
        peer_obs=peer_obs,
        household=household,
        need_health=(health_tier == "critical" and not has_carried_heal),
        need_sanity=(sanity_tier == "shadow_danger" and not has_carried_sanity),
    )

    blocked: str | None = None
    if health_tier == "critical" and not has_carried_heal:
        if peer_assist and "health" in peer_assist.get("needs", []):
            blocked = "生命危急（<45%）且随身无任何已核实的安全回血物品，已发出队友医疗支援请求并暂停高危作业。"
        else:
            blocked = "生命危急（<45%）且随身无任何已核实的安全回血物品（无队友可用余粮支援），暂停高危作业并撤回安全营地。"

    # -----------------------------------------------------------------------
    # 4. Concise Chinese summary lines
    # -----------------------------------------------------------------------
    char_label = traits.get("label", character)
    h_pct = f"{round(health_ratio * 100)}%" if health_ratio is not None else "未知"
    s_pct = f"{round(sanity_ratio * 100)}%" if sanity_ratio is not None else "未知"
    h_cn = HEALTH_TIER_LABELS.get(health_tier, health_tier)
    s_cn = SANITY_TIER_LABELS.get(sanity_tier, sanity_tier)

    trait_tags: list[str] = []
    if insomniac:
        trait_tags.append("失眠禁帐篷")
    if stale_food_penalty:
        trait_tags.append("避不新鲜食物")
    if darkness_sanity_mult < 1.0:
        trait_tags.append(f"暗夜降智x{darkness_sanity_mult:g}")
    trait_str = f"[{'/'.join(trait_tags)}]" if trait_tags else ""

    pause_str = "｜暂停高危作业" if pause_risky_work else ""
    summary_lines: list[str] = [
        f"角色：{char_label}({character}){trait_str}｜生命：{h_cn}({h_pct})｜理智：{s_cn}({s_pct}){pause_str}"
    ]

    if blocked:
        summary_lines.append(f"受阻：{blocked}")
    elif recommended_actions:
        top_desc = "；".join(
            f"{a['kind']}({a.get('prefab') or a.get('fixture')})"
            for a in recommended_actions[:3]
        )
        summary_lines.append(f"优先自救：{top_desc}")
    else:
        summary_lines.append("状态良好：无需紧急医疗或理智干预")

    if tent_blocked_reason:
        summary_lines.append(f"特性约束：{tent_blocked_reason}")
    if peer_assist:
        summary_lines.append(f"队友支援：{peer_assist['reason']}")
    if forbidden_ignored:
        summary_lines.append(f"已拦截禁用/高危品：{', '.join(sorted(forbidden_ignored))}")

    return {
        "character": character,
        "insomniac": insomniac,
        "darkness_sanity_mult": darkness_sanity_mult,
        "season": resolved_season,
        "health_tier": health_tier,
        "sanity_tier": sanity_tier,
        "health_ratio": health_ratio,
        "sanity_ratio": sanity_ratio,
        "pause_risky_work": pause_risky_work,
        "recommended_actions": recommended_actions,
        "forbidden_items_ignored": sorted(forbidden_ignored),
        "peer_assist": peer_assist,
        "blocked": blocked,
        "summary_lines": summary_lines,
    }


def format_medical_brief(result: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese medical & sanity brief."""
    if not isinstance(result, dict) or not result:
        return "【医疗与理智】状态未知，按保守安全原则执行。"

    char = str(result.get("character") or "default")
    traits = CHARACTER_TRAITS.get(char, CHARACTER_TRAITS["default"])
    char_label = traits.get("label", char)
    insomniac = bool(result.get("insomniac"))

    health_tier = str(result.get("health_tier") or "unknown")
    sanity_tier = str(result.get("sanity_tier") or "unknown")
    health_ratio = result.get("health_ratio")
    sanity_ratio = result.get("sanity_ratio")

    h_pct = f"{round(health_ratio * 100)}%" if _num(health_ratio) else "未知"
    s_pct = f"{round(sanity_ratio * 100)}%" if _num(sanity_ratio) else "未知"
    h_cn = HEALTH_TIER_LABELS.get(health_tier, health_tier)
    s_cn = SANITY_TIER_LABELS.get(sanity_tier, sanity_tier)

    insom_tag = "·失眠禁帐篷" if insomniac else ""
    pause_tag = "【暂停高危作业】" if result.get("pause_risky_work") else ""
    line1 = f"【医疗与理智·{char_label}{insom_tag}】生命{h_cn}({h_pct})｜理智{s_cn}({s_pct}){pause_tag}"

    lines = [line1]

    blocked = result.get("blocked")
    actions = [a for a in _as_list(result.get("recommended_actions")) if isinstance(a, dict)]
    if isinstance(blocked, str) and blocked.strip():
        lines.append(f"受阻：{blocked.strip()}")
    elif actions:
        top = actions[:2]
        parts = [f"{a.get('kind')}({a.get('prefab') or a.get('fixture') or ''})" for a in top]
        lines.append(f"建议：{'；'.join(parts)} — {top[0].get('reason', '')}")
    else:
        lines.append("建议：当前生命与理智状态稳定，可正常推进营地工作。")

    peer_assist = result.get("peer_assist")
    forbidden = [x for x in _as_list(result.get("forbidden_items_ignored")) if isinstance(x, str) and x]
    if isinstance(peer_assist, dict) and peer_assist.get("needed"):
        peer_items = "、".join(str(i.get("prefab")) for i in _as_list(peer_assist.get("items"))[:3] if isinstance(i, dict))
        lines.append(f"队友支援：向 {peer_assist.get('peer_character', '队友')} 请求 {peer_items}。")
    elif forbidden:
        lines.append(f"已忽略禁用/伤智物品：{', '.join(forbidden[:5])}。")

    return "\n".join(lines[:3])
