"""Pure DST birdcage egg production, rotten-egg gunpowder chain, and crop seed conversion planner.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation module for DST-Buddy:
1. Authentic DST Birdcage Prerequisites:
   - Requires an intact ``birdcage`` fixture (recipe: ``2 papyrus + 6 goldnugget + 2 seeds``)
     AND an occupied bird (``has_bird=True``).
   - If the birdcage is empty, requires placing a carried live bird or capturing one with
     ``birdtrap`` (``3 twigs + 4 silk``) baited with ``seeds``.
2. Meat -> Egg Conversion:
   - Birds eat ``cookedmonstermeat`` (and ``monstermeat_dried``), raw/cooked ``meat``,
     ``smallmeat``, ``drumstick``, ``froglegs``, ``fish``/``pondfish``, and other valid
     meats to produce ``1 bird_egg``.
   - CRITICAL DST RULE: Birds strictly REFUSE raw ``monstermeat``; raw ``monstermeat``
     must be cooked over a cooking fire (``firepit``/``campfire``) into
     ``cookedmonstermeat`` first.
   - Priority order: ``cookedmonstermeat`` (highest value: turns toxic monster meat into
     safe ``bird_egg``) > expiring minor meats (``smallmeat``/``froglegs``/``drumstick``/
     ``pondfish``/``fish``) > fresh minor meats > surplus prime ``meat``/``cookedmeat``
     (NEVER feed prime ``meat`` when ``hunger < 45%`` and buddy needs food!).
3. Egg Routing by Goal:
   - ``goal="pierogi"``: keep ``bird_egg`` fresh (route to ``icebox`` or immediate
     ``perogies`` cooking).
   - ``goal="gunpowder"``: intentionally leave designated raw ``bird_egg`` OUTSIDE
     ``icebox`` (``keep_out_of_icebox=True``) to spoil into ``rottenegg`` for
     ``gunpowder = 1 nitre + 1 charcoal + 1 rottenegg``, tracking ``rottenegg`` deficits.
   - ``goal="seed_convert"``: feed harvested crop produce (``dragonfruit``, ``tomato``,
     ``potato``, ``carrot``, ``watermelon``, ``pumpkin``, ``eggplant``, ``garlic``,
     ``onion``, ``pepper``, ``asparagus``, ``corn``, ``pomegranate``) to yield
     ``1~2 <crop>_seeds`` (+ 50% chance generic ``seeds``), ONLY when crop count exceeds
     the cooking reserve (``>= 2`` or explicit ``seed_deficit``) while protecting the
     buddy's last meal when hungry.
4. Anti-Spoil Refresh Trick:
   - Feeding stale/near-spoiled ``bird_egg_cooked`` back to the caged bird yields a
     brand-new 100%-fresh ``bird_egg`` (and stale raw ``bird_egg`` not earmarked for
     gunpowder can be cooked into ``bird_egg_cooked`` first, then refreshed).
5. Safety Pause Guard:
   - Pauses birdcage chores on death, active combat/nearby enemies, freezing/overheating,
     pitch darkness, acute starvation, or critical low health.
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Public Authentic DST Constants
# ---------------------------------------------------------------------------

SUPPORTED_GOALS: tuple[str, ...] = ("pierogi", "gunpowder", "seed_convert")

BIRDCAGE_RECIPE: dict[str, int] = {
    "papyrus": 2,
    "goldnugget": 6,
    "seeds": 2,
}

BIRDTRAP_RECIPE: dict[str, int] = {
    "twigs": 3,
    "silk": 4,
}

GUNPOWDER_RECIPE: dict[str, int] = {
    "nitre": 1,
    "charcoal": 1,
    "rottenegg": 1,
}

LIVE_BIRD_PREFABS: frozenset[str] = frozenset({
    "crow",
    "robin",
    "robin_winter",
    "canary",
    "puffin",
})

COOKING_FIRE_PREFABS: frozenset[str] = frozenset({
    "firepit",
    "campfire",
    "chiminea",
    "stafflight",
})

ICEBOX_FIXTURE_PREFABS: frozenset[str] = frozenset({
    "icebox",
    "saltbox",
})

COOKPOT_FIXTURE_PREFABS: frozenset[str] = frozenset({
    "cookpot",
    "portablecookpot",
})

# Raw monster meat is strictly refused by DST caged birds.
REFUSED_RAW_MEATS: frozenset[str] = frozenset({
    "monstermeat",
})

# Tier 1: Toxic monster meats rendered safe by cooking/drying -> highest egg-conversion value.
MONSTER_FEED_MEATS: tuple[str, ...] = (
    "cookedmonstermeat",
    "monstermeat_dried",
)

# Tier 2 / 3: Minor meats & fish acceptable to caged birds.
MINOR_FEED_MEATS: tuple[str, ...] = (
    "smallmeat",
    "cookedsmallmeat",
    "froglegs",
    "froglegs_cooked",
    "drumstick",
    "drumstick_cooked",
    "pondfish",
    "fish",
    "fish_cooked",
    "fishmeat_small",
    "fishmeat_small_cooked",
    "batwing",
    "batwing_cooked",
    "eel",
    "eel_cooked",
    "pondeel",
    "smallmeat_dried",
)

# Tier 4: Prime meats (never fed when hunger < 45% or buddy needs food).
PRIME_FEED_MEATS: tuple[str, ...] = (
    "meat",
    "cookedmeat",
    "fishmeat",
    "fishmeat_cooked",
    "plantmeat",
    "plantmeat_cooked",
    "meat_dried",
)

# Authentic DST crops that a caged bird converts into 1~2 <crop>_seeds (+50% generic seeds).
CONVERTIBLE_CROPS: tuple[str, ...] = (
    "dragonfruit",
    "tomato",
    "potato",
    "carrot",
    "watermelon",
    "pumpkin",
    "eggplant",
    "garlic",
    "onion",
    "pepper",
    "asparagus",
    "corn",
    "pomegranate",
)

# Priority order when no explicit target_crop or seed_deficits is specified.
CROP_VALUE_ORDER: tuple[str, ...] = (
    "dragonfruit",
    "tomato",
    "potato",
    "pepper",
    "garlic",
    "onion",
    "pumpkin",
    "watermelon",
    "eggplant",
    "asparagus",
    "corn",
    "pomegranate",
    "carrot",
)

CROP_TO_SEED_PREFAB: dict[str, str] = {
    crop: f"{crop}_seeds" for crop in CONVERTIBLE_CROPS
}

SEED_TO_CROP_PREFAB: dict[str, str] = {
    f"{crop}_seeds": crop for crop in CONVERTIBLE_CROPS
}

# Safe ready-to-eat foods (used to judge whether buddy has backup meals beyond prime meat / last crop).
SAFE_BACKUP_FOODS: frozenset[str] = frozenset({
    "meatballs",
    "perogies",
    "dragonpie",
    "honeyham",
    "honeynuggets",
    "baconeggs",
    "bonestew",
    "ratatouille",
    "trailmix",
    "fishsticks",
    "frogglebunwich",
    "butterflymuffin",
    "kabobs",
    "taffy",
    "jerky",
    "meat_dried",
    "smallmeat_dried",
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "honey",
    "butterflywings",
    "cookedsmallmeat",
    "drumstick_cooked",
    "froglegs_cooked",
    "carrot_cooked",
    "potato_cooked",
    "tomato_cooked",
    "corn_cooked",
    "pumpkin_cooked",
    "eggplant_cooked",
    "dragonfruit_cooked",
    "watermelon_cooked",
    "pomegranate_cooked",
    "asparagus_cooked",
    "garlic_cooked",
    "onion_cooked",
    "pepper_cooked",
    "cactus_meat_cooked",
    "kelp_cooked",
    "kelp_dried",
    "bird_egg_cooked",
})

PIEROGI_VEGGIE_PREFABS: frozenset[str] = frozenset({
    "carrot",
    "carrot_cooked",
    "potato",
    "potato_cooked",
    "tomato",
    "tomato_cooked",
    "corn",
    "corn_cooked",
    "pumpkin",
    "pumpkin_cooked",
    "eggplant",
    "eggplant_cooked",
    "asparagus",
    "asparagus_cooked",
    "garlic",
    "garlic_cooked",
    "onion",
    "onion_cooked",
    "pepper",
    "pepper_cooked",
    "red_cap",
    "green_cap",
    "blue_cap",
    "cactus_meat",
    "kelp",
    "lichen",
    "cutlichen",
})

# Thresholds
HUNGER_PROTECT_RATIO: float = 0.45
STARVATION_PAUSE_RATIO: float = 0.20
CRITICAL_HEALTH_PAUSE_RATIO: float = 0.30
FREEZING_TEMP_C: float = 10.0
OVERHEATING_TEMP_C: float = 65.0
NEARBY_HOSTILE_DISTANCE: float = 16.0
EXPIRING_FRESHNESS_THRESHOLD: float = 0.50
STALE_EGG_THRESHOLD: float = 0.50
GENERIC_SEED_BONUS_CHANCE: float = 0.50
DEFAULT_CROP_COOKING_RESERVE: int = 1
DEFAULT_CROP_MIN_COUNT: int = 2
REEDS_PER_PAPYRUS: int = 4

_GOAL_ALIASES: dict[str, str] = {
    "pierogi": "pierogi",
    "perogies": "pierogi",
    "egg": "pierogi",
    "eggs": "pierogi",
    "food": "pierogi",
    "gunpowder": "gunpowder",
    "rottenegg": "gunpowder",
    "rotten_egg": "gunpowder",
    "spoil": "gunpowder",
    "seed_convert": "seed_convert",
    "seeds": "seed_convert",
    "seed": "seed_convert",
    "crop_seeds": "seed_convert",
    "farm_seeds": "seed_convert",
}

_GOAL_LABELS_ZH: dict[str, str] = {
    "pierogi": "饺子鲜蛋",
    "gunpowder": "腐蛋火药链",
    "seed_convert": "作物换种",
}

_PREFAB_LABELS_ZH: dict[str, str] = {
    "birdcage": "鸟笼",
    "birdtrap": "捕鸟陷阱",
    "papyrus": "莎草纸",
    "goldnugget": "金块",
    "seeds": "种子",
    "twigs": "树枝",
    "silk": "蜘蛛丝",
    "monstermeat": "生怪物肉",
    "cookedmonstermeat": "熟怪物肉",
    "monstermeat_dried": "怪物肉干",
    "meat": "大肉",
    "cookedmeat": "熟大肉",
    "smallmeat": "小肉",
    "cookedsmallmeat": "熟小肉",
    "drumstick": "鸡腿",
    "drumstick_cooked": "熟鸡腿",
    "froglegs": "蛙腿",
    "froglegs_cooked": "熟蛙腿",
    "pondfish": "淡水鱼",
    "fish": "鱼",
    "fish_cooked": "熟鱼",
    "bird_egg": "鸟蛋",
    "bird_egg_cooked": "熟鸟蛋",
    "rottenegg": "臭鸡蛋",
    "nitre": "硝石",
    "charcoal": "木炭",
    "gunpowder": "火药",
    "dragonfruit": "火龙果",
    "tomato": "番茄",
    "potato": "土豆",
    "carrot": "胡萝卜",
    "watermelon": "西瓜",
    "pumpkin": "南瓜",
    "eggplant": "茄子",
    "garlic": "大蒜",
    "onion": "洋葱",
    "pepper": "辣椒",
    "asparagus": "芦笋",
    "corn": "玉米",
    "pomegranate": "石榴",
}

_SAFETY_LABELS_ZH: dict[str, str] = {
    "dead": "角色已死亡",
    "active_danger": "附近有敌对威胁",
    "starvation": "极度饥饿(<20%)需先果腹",
    "critical_health": "生命危急(<30%)需先回血",
    "freezing": "过冷失温需先保暖",
    "overheating": "过热中暑需先降温",
    "darkness": "夜晚无光需先照明",
}


# ---------------------------------------------------------------------------
# Defensive Coercion & Parsing Helpers (Pure, Zero-Mutation)
# ---------------------------------------------------------------------------

def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _valid_num(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return math.isfinite(float(value))
    return False


def _to_float(value: Any) -> float | None:
    if not _valid_num(value):
        return None
    return float(value)


def _non_neg_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float) and math.isfinite(value):
        iv = int(value)
        return iv if iv > 0 else 0
    return 0


def _clean_prefab(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _normalize_ratio(value: Any) -> float | None:
    num = _to_float(value)
    if num is None or num < 0.0:
        return None
    if num <= 1.0:
        return num
    if num <= 100.0:
        return num / 100.0
    return None


def _extract_freshness(entry: Any) -> float | None:
    row = _as_dict(entry)
    for key in ("freshness", "perish_percent", "spoilage", "spoilage_ratio"):
        if key in row:
            ratio = _normalize_ratio(row.get(key))
            if ratio is not None:
                return ratio
    state = _clean_prefab(row.get("freshness_state") or row.get("perish_state"))
    if state in ("spoiling", "red", "near_spoiled", "expiring"):
        return 0.15
    if state in ("stale", "yellow"):
        return 0.40
    if state in ("fresh", "green"):
        return 0.85
    return None


def _vital_ratio(
    buddy: dict[str, Any],
    val_key: str,
    max_key: str,
    pct_keys: tuple[str, ...],
    default_max: float,
) -> float | None:
    for pk in pct_keys:
        if pk in buddy:
            r = _normalize_ratio(buddy.get(pk))
            if r is not None:
                return r
    cur = _to_float(buddy.get(val_key))
    if cur is None:
        return None
    mx = _to_float(buddy.get(max_key))
    if mx is None or mx <= 0.0:
        mx = default_max
    return max(0.0, min(1.0, cur / mx))


def _label_zh(prefab: str) -> str:
    if prefab in _PREFAB_LABELS_ZH:
        return _PREFAB_LABELS_ZH[prefab]
    if prefab.endswith("_seeds"):
        crop = prefab[:-6]
        if crop in _PREFAB_LABELS_ZH:
            return f"{_PREFAB_LABELS_ZH[crop]}种子"
    return prefab


# ---------------------------------------------------------------------------
# Inventory & Freshness Stack Extraction
# ---------------------------------------------------------------------------

def _collect_inventory_and_stacks(
    obs: dict[str, Any],
) -> tuple[dict[str, int], dict[str, list[dict[str, Any]]]]:
    """Extract carried item counts and per-prefab freshness stack records without double counting."""
    buddy = _as_dict(obs.get("buddy"))
    raw_inv = buddy.get("inventory")
    counts: dict[str, int] = {}
    stacks: dict[str, list[dict[str, Any]]] = {}

    if isinstance(raw_inv, dict):
        for k, v in raw_inv.items():
            prefab = _clean_prefab(k)
            qty = _non_neg_int(v)
            if prefab and qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
    elif isinstance(raw_inv, list):
        for entry in raw_inv:
            row = _as_dict(entry)
            prefab = _clean_prefab(row.get("prefab") or row.get("name"))
            if not prefab:
                continue
            qty = _non_neg_int(row.get("count", 1))
            if qty <= 0:
                continue
            counts[prefab] = counts.get(prefab, 0) + qty
            fresh = _extract_freshness(row)
            if fresh is not None:
                stacks.setdefault(prefab, []).append({"count": qty, "freshness": fresh})

    # Harvest freshness metadata from buddy["items"] and obs["foods"].
    # If inventory dict was missing/empty, also populate counts from these lists.
    inv_was_populated = len(counts) > 0
    aux_counts: dict[str, int] = {}
    seen_guids: set[Any] = set()

    for source in (_as_list(buddy.get("items")), _as_list(obs.get("foods"))):
        for entry in source:
            row = _as_dict(entry)
            prefab = _clean_prefab(row.get("prefab") or row.get("name"))
            if not prefab:
                continue
            guid = row.get("guid")
            if guid is not None and not isinstance(guid, (dict, list, set, bool)):
                if guid in seen_guids:
                    continue
                seen_guids.add(guid)
            raw_qty = row.get("count")
            qty = _non_neg_int(raw_qty) if raw_qty is not None else 1
            if qty <= 0:
                continue
            if not inv_was_populated:
                aux_counts[prefab] = aux_counts.get(prefab, 0) + qty
            fresh = _extract_freshness(row)
            if fresh is not None:
                stacks.setdefault(prefab, []).append({"count": qty, "freshness": fresh})

    if not inv_was_populated:
        counts = aux_counts

    # Also capture equipment prefabs (e.g., carried/equipped birdtrap) if not already counted.
    for entry in _as_list(obs.get("equipment")):
        row = _as_dict(entry)
        prefab = _clean_prefab(row.get("prefab"))
        if prefab == "birdtrap" and row.get("usable") is not False:
            if counts.get("birdtrap", 0) <= 0:
                counts["birdtrap"] = 1

    # Reconcile stack counts against authoritative total counts per prefab.
    normalized_stacks: dict[str, list[dict[str, Any]]] = {}
    for prefab, total in counts.items():
        raw_list = stacks.get(prefab) or []
        if not raw_list:
            normalized_stacks[prefab] = [{"count": total, "freshness": None}]
            continue
        # Sort lowest freshness first so expiring portions are prioritized cleanly.
        ordered = sorted(raw_list, key=lambda r: (r["freshness"] is None, r["freshness"] or 1.0))
        reconciled: list[dict[str, Any]] = []
        remaining = total
        for rec in ordered:
            if remaining <= 0:
                break
            take = min(remaining, max(1, _non_neg_int(rec.get("count", 1))))
            reconciled.append({"count": take, "freshness": rec["freshness"]})
            remaining -= take
        if remaining > 0:
            reconciled.append({"count": remaining, "freshness": None})
        normalized_stacks[prefab] = reconciled

    return counts, normalized_stacks


def _min_freshness(stacks: dict[str, list[dict[str, Any]]], prefab: str) -> float | None:
    vals = [s["freshness"] for s in stacks.get(prefab, []) if s.get("freshness") is not None]
    return min(vals) if vals else None


def _stale_count(
    stacks: dict[str, list[dict[str, Any]]],
    prefab: str,
    threshold: float = STALE_EGG_THRESHOLD,
) -> tuple[int, float | None]:
    stale = 0
    min_f: float | None = None
    for s in stacks.get(prefab, []):
        f = s.get("freshness")
        if f is not None and f <= threshold:
            stale += _non_neg_int(s.get("count", 0))
            min_f = f if min_f is None else min(min_f, f)
    return stale, min_f


# ---------------------------------------------------------------------------
# Fixture & Birdcage Detection
# ---------------------------------------------------------------------------

def _collect_all_fixtures(obs: dict[str, Any], camp_fixtures: Any) -> list[dict[str, Any]]:
    """Collect normalized fixture dicts from explicit camp_fixtures and observation."""
    collected: list[dict[str, Any]] = []

    def _ingest(container: Any) -> None:
        if container is None:
            return
        if isinstance(container, list):
            for item in container:
                if isinstance(item, dict):
                    collected.append(item)
                elif isinstance(item, str) and item.strip():
                    collected.append({"prefab": item.strip().lower()})
        elif isinstance(container, dict):
            if isinstance(container.get("fixtures"), list):
                _ingest(container["fixtures"])
                return
            if isinstance(container.get("buildings"), list):
                _ingest(container["buildings"])
                return
            if "prefab" in container or "name" in container:
                collected.append(container)
                return
            # Mapping of prefab/id -> bool | int | dict | list
            for key, val in container.items():
                k_clean = _clean_prefab(key)
                if isinstance(val, dict):
                    if "prefab" in val or "name" in val:
                        collected.append(val)
                    elif k_clean:
                        row = dict(val)
                        row["prefab"] = k_clean
                        collected.append(row)
                elif isinstance(val, list):
                    _ingest(val)
                elif isinstance(val, bool) and val and k_clean:
                    collected.append({"prefab": k_clean})
                elif _valid_num(val) and float(val) > 0 and k_clean:
                    collected.append({"prefab": k_clean})

    _ingest(camp_fixtures)
    _ingest(obs.get("camp_fixtures"))
    camp_work = _as_dict(obs.get("camp_work"))
    _ingest(camp_work.get("fixtures"))
    places = _as_dict(obs.get("places"))
    _ingest(places.get("buildings"))
    _ingest(obs.get("structures"))
    _ingest(obs.get("nearby_structures"))
    _ingest(obs.get("entities"))
    return collected


def _is_burnt(fixture: dict[str, Any]) -> bool:
    if fixture.get("burnt") is True:
        return True
    phase = _clean_prefab(fixture.get("phase") or fixture.get("state"))
    return phase in ("burnt", "burned", "destroyed")


def _fixture_has_bird(fixture: dict[str, Any]) -> tuple[bool, str | None]:
    """Determine if a birdcage fixture has an occupied bird (and optional bird prefab)."""
    bird_val = fixture.get("bird") or fixture.get("occupant") or fixture.get("bird_prefab")
    bird_prefab: str | None = None
    if isinstance(bird_val, str) and bird_val.strip():
        cleaned = bird_val.strip().lower()
        if cleaned not in ("none", "empty", "null", "false"):
            bird_prefab = cleaned
    elif isinstance(bird_val, dict):
        p = _clean_prefab(bird_val.get("prefab") or bird_val.get("name"))
        if p:
            bird_prefab = p

    if fixture.get("has_bird") is True or fixture.get("occupied") is True:
        return True, bird_prefab
    if fixture.get("has_bird") is False or fixture.get("occupied") is False:
        return False, None
    if fixture.get("empty") is True:
        return False, None
    if bird_prefab is not None:
        return True, bird_prefab
    if isinstance(bird_val, bool):
        return bird_val, None

    phase = _clean_prefab(fixture.get("phase") or fixture.get("state"))
    if phase in ("occupied", "has_bird", "bird", "awake", "sleeping", "fed", "full"):
        return True, bird_prefab
    if phase in ("empty", "idle", "vacant", "unoccupied"):
        return False, None
    return False, None


def _inspect_camp_fixtures(
    obs: dict[str, Any],
    camp_fixtures: Any,
) -> tuple[dict[str, Any], dict[str, bool]]:
    fixtures = _collect_all_fixtures(obs, camp_fixtures)
    has_birdcage = False
    has_bird = False
    birdcage_id: str | None = None
    bird_prefab: str | None = None
    has_cooking_fire = False
    has_icebox = False
    has_cookpot = False
    has_placed_birdtrap = False

    for fx in fixtures:
        prefab = _clean_prefab(fx.get("prefab") or fx.get("name"))
        if not prefab or _is_burnt(fx):
            continue
        if prefab == "birdcage":
            occ, b_prefab = _fixture_has_bird(fx)
            bid = fx.get("building_id") or fx.get("id")
            bid_str = str(bid) if isinstance(bid, (str, int)) and not isinstance(bid, bool) else None
            if not has_birdcage:
                has_birdcage = True
                has_bird = occ
                birdcage_id = bid_str
                bird_prefab = b_prefab
            elif occ and not has_bird:
                # Prefer an occupied birdcage if multiple cages exist in camp.
                has_bird = True
                birdcage_id = bid_str
                bird_prefab = b_prefab
        elif prefab in COOKING_FIRE_PREFABS:
            has_cooking_fire = True
        elif prefab in ICEBOX_FIXTURE_PREFABS:
            has_icebox = True
        elif prefab in COOKPOT_FIXTURE_PREFABS:
            has_cookpot = True
        elif prefab == "birdtrap":
            has_placed_birdtrap = True

    cage_info = {
        "has_birdcage": has_birdcage,
        "has_bird": has_bird,
        "building_id": birdcage_id,
        "bird_prefab": bird_prefab,
        "has_placed_birdtrap": has_placed_birdtrap,
    }
    support = {
        "has_cooking_fire": has_cooking_fire,
        "has_icebox": has_icebox,
        "has_cookpot": has_cookpot,
    }
    return cage_info, support


# ---------------------------------------------------------------------------
# Safety Pause Evaluation
# ---------------------------------------------------------------------------

def _evaluate_safety(
    obs: dict[str, Any],
    hunger_ratio: float | None,
    health_ratio: float | None,
) -> list[str]:
    reasons: list[str] = []
    buddy = _as_dict(obs.get("buddy"))
    world = _as_dict(obs.get("world"))

    if buddy.get("dead") is True or obs.get("dead") is True:
        reasons.append("dead")

    # Active combat / nearby hostile enemies
    danger_flag = (
        buddy.get("under_attack") is True
        or buddy.get("in_combat") is True
        or obs.get("danger") is True
        or obs.get("in_combat") is True
        or obs.get("under_attack") is True
    )
    if not danger_flag:
        for enemy in _as_list(obs.get("enemies")):
            erow = _as_dict(enemy)
            if not erow:
                continue
            if erow.get("targeting_buddy") is True or erow.get("aggressive") is True or erow.get("hostile") is True:
                dist = _to_float(erow.get("distance") if "distance" in erow else erow.get("dist"))
                if dist is None or dist <= NEARBY_HOSTILE_DISTANCE:
                    danger_flag = True
                    break
            else:
                dist = _to_float(erow.get("distance") if "distance" in erow else erow.get("dist"))
                if dist is None or dist <= NEARBY_HOSTILE_DISTANCE:
                    # Any listed entry in obs["enemies"] without a far distance counts as immediate threat
                    if _clean_prefab(erow.get("prefab") or erow.get("name")) or dist is not None:
                        danger_flag = True
                        break
    if danger_flag:
        reasons.append("active_danger")

    # Acute starvation
    if buddy.get("starving") is True or (
        hunger_ratio is not None and hunger_ratio <= STARVATION_PAUSE_RATIO
    ):
        reasons.append("starvation")

    # Critical low health
    if health_ratio is not None and health_ratio < CRITICAL_HEALTH_PAUSE_RATIO:
        reasons.append("critical_health")

    # Temperature emergencies
    temp = _to_float(buddy.get("temperature"))
    if buddy.get("freezing") is True or (temp is not None and temp <= FREEZING_TEMP_C):
        reasons.append("freezing")
    if buddy.get("overheating") is True or (temp is not None and temp >= OVERHEATING_TEMP_C):
        reasons.append("overheating")

    # Pitch darkness at night
    phase = _clean_prefab(world.get("phase") or obs.get("phase"))
    if phase == "night" and buddy.get("in_light") is False:
        reasons.append("darkness")

    return reasons


# ---------------------------------------------------------------------------
# Seed Deficit & Recipe Material Helpers
# ---------------------------------------------------------------------------

def _missing_for_recipe(
    recipe: dict[str, int],
    inventory: dict[str, int],
    multiplier: int = 1,
) -> dict[str, int]:
    mult = max(1, multiplier)
    missing: dict[str, int] = {}
    for prefab, qty in recipe.items():
        need = qty * mult
        have = inventory.get(prefab, 0)
        if have < need:
            missing[prefab] = need - have
    return missing


def _normalize_seed_deficits(seed_deficits: Any) -> dict[str, int]:
    """Normalize seed_deficits keys (accepting '<crop>' or '<crop>_seeds') to crop -> positive int."""
    if not isinstance(seed_deficits, dict):
        return {}
    result: dict[str, int] = {}
    for raw_key, raw_val in seed_deficits.items():
        key = _clean_prefab(raw_key)
        qty = _non_neg_int(raw_val)
        if not key or qty <= 0:
            continue
        crop = SEED_TO_CROP_PREFAB.get(key, key)
        if crop in CROP_TO_SEED_PREFAB:
            result[crop] = result.get(crop, 0) + qty
    return result


def _count_safe_backup_foods(
    inventory: dict[str, int],
    *,
    exclude: set[str] | None = None,
) -> int:
    excluded = exclude or set()
    total = 0
    for prefab, qty in inventory.items():
        if prefab in excluded or qty <= 0:
            continue
        if prefab in SAFE_BACKUP_FOODS or prefab in CROP_TO_SEED_PREFAB:
            total += qty
    return total


# ---------------------------------------------------------------------------
# Summary Line Builder
# ---------------------------------------------------------------------------

def _build_summary_lines(
    *,
    stage: str,
    goal: str,
    safety_reasons: list[str],
    birdcage: dict[str, Any],
    cook_first_queue: list[dict[str, Any]],
    feed_plan: list[dict[str, Any]],
    egg_refresh_plan: list[dict[str, Any]],
    seed_convert_plan: list[dict[str, Any]],
    egg_routing: dict[str, Any],
    gunpowder_chain: dict[str, Any],
    protected_items: list[dict[str, Any]],
) -> list[str]:
    goal_zh = _GOAL_LABELS_ZH.get(goal, goal)
    lines: list[str] = []

    if stage == "paused_safety":
        reason_text = "、".join(_SAFETY_LABELS_ZH.get(r, r) for r in safety_reasons) or "安全风险"
        lines.append(f"【鸟笼经济·暂停】当前因{reason_text}，暂停喂鸟与换种，优先保命自救。")
        return lines

    if stage == "build_birdcage":
        missing = birdcage.get("missing_birdcage_materials") or {}
        if missing:
            miss_str = "、".join(f"{_label_zh(k)}x{v}" for k, v in missing.items())
            lines.append(f"【鸟笼经济·缺鸟笼】营地尚未建鸟笼（需2莎草纸+6金块+2种子），当前还缺：{miss_str}。")
        else:
            lines.append("【鸟笼经济·可建鸟笼】营地缺鸟笼但材料已齐（2莎草纸+6金块+2种子），可先在二本旁建造鸟笼。")
        return lines

    if stage == "place_bird":
        birds = birdcage.get("carried_live_birds") or {}
        bird_str = "、".join(f"{k}x{v}" for k, v in birds.items())
        lines.append(f"【鸟笼经济·入笼】鸟笼为空但随身携带活鸟（{bird_str}），直接放入鸟笼即可启动产蛋/换种循环。")
        return lines

    if stage == "capture_bird":
        has_trap = bool(birdcage.get("has_birdtrap"))
        has_bait = bool(birdcage.get("has_bait_seeds"))
        if has_trap and has_bait:
            lines.append("【鸟笼经济·空笼待捕】鸟笼空置，已有捕鸟陷阱与种子诱饵，请放置捕鸟陷阱抓鸟入笼。")
        elif not has_trap:
            miss = birdcage.get("missing_birdtrap_materials") or {}
            miss_str = "、".join(f"{_label_zh(k)}x{v}" for k, v in miss.items())
            extra = f"（还缺{miss_str}）" if miss_str else "（材料已齐）"
            lines.append(f"【鸟笼经济·空笼缺捕鸟器】鸟笼空置，需先制作捕鸟陷阱(3树枝+4蛛丝){extra}并备种子诱饵抓鸟。")
        else:
            lines.append("【鸟笼经济·空笼缺诱饵】鸟笼空置且已有捕鸟陷阱，补充种子(seeds)作诱饵即可捕鸟入笼。")
        return lines

    # Active birdcage economy summary
    head_parts: list[str] = [f"【鸟笼经济·{goal_zh}】"]
    if feed_plan:
        top = feed_plan[0]
        total_eggs = sum(_non_neg_int(x.get("expected_eggs", 0)) for x in feed_plan)
        head_parts.append(
            f"优先喂{_label_zh(top['prefab'])}x{top['count']}等产蛋（共可产{total_eggs}枚鸟蛋）"
        )
    elif seed_convert_plan:
        top = seed_convert_plan[0]
        head_parts.append(
            f"喂{_label_zh(top['prefab'])}x{top['count']}换取{top['min_seeds']}~{top['max_seeds']}粒{_label_zh(top['output_seed'])}"
        )
    elif egg_refresh_plan:
        top = egg_refresh_plan[0]
        head_parts.append(
            f"刷新不新鲜{_label_zh(top['prefab'])}x{top['count']}为100%新鲜鸟蛋"
        )
    elif cook_first_queue:
        top = cook_first_queue[0]
        head_parts.append(
            f"鸟拒食生怪物肉，请先烤熟{_label_zh(top['prefab'])}x{top['count']}再喂鸟产蛋"
        )
    elif stage == "spoil_for_gunpowder":
        head_parts.append(
            f"保留{egg_routing.get('designated_gunpowder_eggs', 0)}枚鸟蛋放冰箱外腐化成臭鸡蛋"
        )
    else:
        head_parts.append("鸟笼在位待命，当前暂无待转化食材。")
    lines.append("".join(head_parts) + ("。" if not head_parts[-1].endswith("。") else ""))

    # Second line: routing / gunpowder / cook-first / refresh highlights
    detail_parts: list[str] = []
    if cook_first_queue and stage != "cook_monstermeat_first":
        raw_mm = [x for x in cook_first_queue if x.get("prefab") == "monstermeat"]
        if raw_mm:
            detail_parts.append(f"另有生怪物肉x{raw_mm[0]['count']}须先烤熟再喂")
    if egg_refresh_plan and stage != "refresh_eggs":
        ref_cnt = sum(_non_neg_int(x.get("count", 0)) for x in egg_refresh_plan)
        detail_parts.append(f"可刷鲜蛋x{ref_cnt}")
    if goal == "gunpowder":
        deficit = _non_neg_int(gunpowder_chain.get("rottenegg_deficit", 0))
        keep_out = bool(egg_routing.get("keep_out_of_icebox"))
        craftable = _non_neg_int(gunpowder_chain.get("craftable_now", 0))
        if keep_out:
            detail_parts.append(f"臭鸡蛋缺口{deficit}枚：目标鸟蛋务必放冰箱外腐化")
        elif craftable > 0:
            detail_parts.append(f"臭鸡蛋已达标，当前可直接合成火药x{craftable}")
        else:
            detail_parts.append("臭鸡蛋储备已达目标")
    elif goal == "pierogi":
        dest = egg_routing.get("destination")
        if dest == "cook_pierogi":
            detail_parts.append("鲜蛋优先下锅做饺子(perogies)或入冰箱保鲜")
        elif dest == "icebox":
            detail_parts.append("鲜蛋存入冰箱保鲜备做饺子")
    if detail_parts:
        lines.append("；".join(detail_parts) + "。")

    # Third line: protective guards (hungry prime meat / last crop meal)
    prot_msgs: list[str] = []
    for item in protected_items:
        reason = item.get("reason")
        if reason == "low_hunger_protect_prime_meat":
            prot_msgs.append(f"饥饿<45%禁止喂大肉({_label_zh(item['prefab'])}x{item['count']})")
        elif reason == "hungry_protect_last_meal":
            prot_msgs.append(f"饥饿保护最后口粮({_label_zh(item['prefab'])}x{item['count']}不换种)")
    if prot_msgs:
        lines.append("保护规则：" + "；".join(prot_msgs[:2]) + "。")

    return lines[:3]


# ---------------------------------------------------------------------------
# Public Core Evaluator
# ---------------------------------------------------------------------------

def evaluate_birdcage_economy(
    obs: Any,
    *,
    camp_fixtures: Any = None,
    goal: str = "pierogi",
    target_crop: str | None = None,
    target_rotteneggs: int = 0,
    seed_deficits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate DST birdcage egg production, rotten-egg gunpowder chain, and crop seed conversion.

    Pure, deterministic, zero-I/O, zero-mutation planner.
    """
    obs_map = _as_dict(obs)
    buddy = _as_dict(obs_map.get("buddy"))
    warnings: list[str] = []

    # Normalize goal
    raw_goal = _clean_prefab(goal) if isinstance(goal, str) else ""
    norm_goal = _GOAL_ALIASES.get(raw_goal, "")
    if not norm_goal:
        norm_goal = "pierogi"
        if raw_goal:
            warnings.append(f"unknown_goal_fallback:{raw_goal}")

    # Normalize target_crop
    norm_target_crop: str | None = None
    if isinstance(target_crop, str) and target_crop.strip():
        tc = target_crop.strip().lower()
        tc = SEED_TO_CROP_PREFAB.get(tc, tc)
        if tc in CROP_TO_SEED_PREFAB:
            norm_target_crop = tc
        else:
            warnings.append(f"unsupported_target_crop:{tc}")
    elif target_crop is not None:
        warnings.append("invalid_target_crop_type")

    # Normalize target_rotteneggs
    explicit_target_rotteneggs = _non_neg_int(target_rotteneggs)
    norm_seed_deficits = _normalize_seed_deficits(seed_deficits)

    # Extract vitals & inventory
    hunger_ratio = _vital_ratio(
        buddy,
        "hunger",
        "hunger_max",
        ("hunger_percent", "hunger_ratio"),
        150.0,
    )
    health_ratio = _vital_ratio(
        buddy,
        "health",
        "health_max",
        ("health_percent", "health_ratio"),
        150.0,
    )
    low_hunger = hunger_ratio is not None and hunger_ratio < HUNGER_PROTECT_RATIO

    inventory, stacks = _collect_inventory_and_stacks(obs_map)
    cage_raw, camp_support = _inspect_camp_fixtures(obs_map, camp_fixtures)

    carried_live_birds = {
        prefab: inventory[prefab]
        for prefab in sorted(LIVE_BIRD_PREFABS)
        if inventory.get(prefab, 0) > 0
    }

    has_birdcage = bool(cage_raw["has_birdcage"])
    has_bird = bool(cage_raw["has_bird"])
    has_birdtrap = inventory.get("birdtrap", 0) > 0 or bool(cage_raw["has_placed_birdtrap"])
    has_bait_seeds = inventory.get("seeds", 0) > 0 or any(
        inventory.get(seed_p, 0) > 0 for seed_p in SEED_TO_CROP_PREFAB
    )

    missing_birdcage_materials = _missing_for_recipe(BIRDCAGE_RECIPE, inventory)
    # Note if reeds can craft missing papyrus (4 reeds -> 1 papyrus)
    reeds_owned = inventory.get("cutreeds", 0) + inventory.get("reeds", 0)
    if missing_birdcage_materials.get("papyrus", 0) > 0 and reeds_owned >= REEDS_PER_PAPYRUS:
        warnings.append("reeds_can_refine_to_papyrus")

    missing_birdtrap_materials = (
        {} if has_birdtrap else _missing_for_recipe(BIRDTRAP_RECIPE, inventory)
    )

    birdcage_info: dict[str, Any] = {
        "has_birdcage": has_birdcage,
        "has_bird": has_bird,
        "building_id": cage_raw["building_id"],
        "bird_prefab": cage_raw["bird_prefab"],
        "carried_live_birds": carried_live_birds,
        "needs_birdtrap": has_birdcage and (not has_bird) and (not carried_live_birds),
        "has_birdtrap": has_birdtrap,
        "has_bait_seeds": has_bait_seeds,
        "birdcage_recipe": dict(BIRDCAGE_RECIPE),
        "missing_birdcage_materials": missing_birdcage_materials,
        "birdtrap_recipe": dict(BIRDTRAP_RECIPE),
        "missing_birdtrap_materials": missing_birdtrap_materials,
    }

    # Gunpowder & egg stockpile snapshot (always computed for observability)
    raw_eggs_owned = inventory.get("bird_egg", 0)
    cooked_eggs_owned = inventory.get("bird_egg_cooked", 0)
    rottenegg_owned = inventory.get("rottenegg", 0)
    nitre_owned = inventory.get("nitre", 0)
    charcoal_owned = inventory.get("charcoal", 0)

    if norm_goal == "gunpowder":
        if explicit_target_rotteneggs > 0:
            effective_target_rotteneggs = explicit_target_rotteneggs
        else:
            # Infer reasonable gunpowder target when goal="gunpowder" without explicit count
            pairable = min(nitre_owned, charcoal_owned)
            effective_target_rotteneggs = max(1, pairable)
    else:
        effective_target_rotteneggs = explicit_target_rotteneggs

    rottenegg_deficit = max(0, effective_target_rotteneggs - rottenegg_owned)
    designated_gunpowder_eggs = (
        min(raw_eggs_owned, rottenegg_deficit) if norm_goal == "gunpowder" and rottenegg_deficit > 0 else 0
    )
    eggs_needed_to_produce = (
        max(0, rottenegg_deficit - raw_eggs_owned) if norm_goal == "gunpowder" else 0
    )
    craftable_gunpowder_now = min(rottenegg_owned, nitre_owned, charcoal_owned)
    missing_gunpowder_materials = (
        _missing_for_recipe(GUNPOWDER_RECIPE, inventory, multiplier=effective_target_rotteneggs)
        if effective_target_rotteneggs > 0
        else {}
    )

    gunpowder_chain: dict[str, Any] = {
        "active": norm_goal == "gunpowder" or explicit_target_rotteneggs > 0,
        "recipe": dict(GUNPOWDER_RECIPE),
        "target_rotteneggs": effective_target_rotteneggs,
        "rottenegg_owned": rottenegg_owned,
        "rottenegg_deficit": rottenegg_deficit,
        "eggs_designated_to_spoil": designated_gunpowder_eggs,
        "eggs_needed_to_produce": eggs_needed_to_produce,
        "nitre_owned": nitre_owned,
        "charcoal_owned": charcoal_owned,
        "craftable_now": craftable_gunpowder_now,
        "missing_materials": missing_gunpowder_materials,
    }

    keep_out_of_icebox = bool(norm_goal == "gunpowder" and rottenegg_deficit > 0)
    non_gunpowder_raw_eggs = max(0, raw_eggs_owned - designated_gunpowder_eggs)

    has_pierogi_veggie = any(inventory.get(v, 0) > 0 for v in PIEROGI_VEGGIE_PREFABS)
    has_pierogi_meat = any(
        inventory.get(m, 0) > 0
        for m in (MONSTER_FEED_MEATS + MINOR_FEED_MEATS + PRIME_FEED_MEATS + ("monstermeat",))
    )

    if keep_out_of_icebox:
        egg_destination = "keep_out_of_icebox"
        egg_routing_reason = (
            f"火药链目标还缺{rottenegg_deficit}枚臭鸡蛋，指定鸟蛋必须放在冰箱外加速腐化"
        )
    elif norm_goal == "pierogi":
        if camp_support["has_cookpot"] and (raw_eggs_owned > 0 or cooked_eggs_owned > 0) and has_pierogi_veggie and has_pierogi_meat:
            egg_destination = "cook_pierogi"
            egg_routing_reason = "鲜蛋优先直接下锅制作饺子(perogies)，余量存入冰箱保鲜"
        elif camp_support["has_icebox"]:
            egg_destination = "icebox"
            egg_routing_reason = "鲜蛋存入冰箱保鲜，备作饺子(perogies)食材"
        else:
            egg_destination = "carry_fresh"
            egg_routing_reason = "保持鸟蛋新鲜备作饺子(perogies)，不新鲜时可用烤熟喂鸟法刷新"
    elif norm_goal == "seed_convert":
        egg_destination = "icebox" if camp_support["has_icebox"] and non_gunpowder_raw_eggs > 0 else "none"
        egg_routing_reason = "当前以作物换种为主，已有鲜蛋存入冰箱保鲜"
    else:
        egg_destination = "icebox" if camp_support["has_icebox"] else "carry_fresh"
        egg_routing_reason = "臭鸡蛋目标已满足，多余鲜蛋存入冰箱保鲜"

    egg_routing: dict[str, Any] = {
        "goal": norm_goal,
        "raw_eggs_owned": raw_eggs_owned,
        "cooked_eggs_owned": cooked_eggs_owned,
        "keep_out_of_icebox": keep_out_of_icebox,
        "designated_gunpowder_eggs": designated_gunpowder_eggs,
        "icebox_eggs": non_gunpowder_raw_eggs if not keep_out_of_icebox else 0,
        "destination": egg_destination,
        "reason": egg_routing_reason,
    }

    cook_first_queue: list[dict[str, Any]] = []
    feed_plan: list[dict[str, Any]] = []
    egg_refresh_plan: list[dict[str, Any]] = []
    seed_convert_plan: list[dict[str, Any]] = []
    protected_items: list[dict[str, Any]] = []
    recommended_actions: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. Safety Pause Gate
    # ------------------------------------------------------------------
    safety_reasons = _evaluate_safety(obs_map, hunger_ratio, health_ratio)
    if safety_reasons:
        stage = "paused_safety"
        recommended_actions.append({
            "priority": 1,
            "kind": "pause_for_safety",
            "reasons": list(safety_reasons),
            "reason": "检测到高危生存状态，暂停鸟笼操作优先自救",
        })
        summary_lines = _build_summary_lines(
            stage=stage,
            goal=norm_goal,
            safety_reasons=safety_reasons,
            birdcage=birdcage_info,
            cook_first_queue=cook_first_queue,
            feed_plan=feed_plan,
            egg_refresh_plan=egg_refresh_plan,
            seed_convert_plan=seed_convert_plan,
            egg_routing=egg_routing,
            gunpowder_chain=gunpowder_chain,
            protected_items=protected_items,
        )
        return {
            "stage": stage,
            "goal": norm_goal,
            "paused": True,
            "safety_reasons": safety_reasons,
            "hunger_ratio": hunger_ratio,
            "health_ratio": health_ratio,
            "low_hunger": low_hunger,
            "birdcage": birdcage_info,
            "camp_support": camp_support,
            "cook_first_queue": cook_first_queue,
            "feed_plan": feed_plan,
            "egg_refresh_plan": egg_refresh_plan,
            "seed_convert_plan": seed_convert_plan,
            "protected_items": protected_items,
            "egg_routing": egg_routing,
            "gunpowder_chain": gunpowder_chain,
            "recommended_actions": recommended_actions,
            "warnings": warnings,
            "summary_lines": summary_lines,
        }

    # ------------------------------------------------------------------
    # 2. Birdcage Fixture Prerequisite Gate
    # ------------------------------------------------------------------
    if not has_birdcage:
        stage = "build_birdcage"
        recommended_actions.append({
            "priority": 1,
            "kind": "build_birdcage",
            "prefab": "birdcage",
            "recipe": dict(BIRDCAGE_RECIPE),
            "missing_materials": dict(missing_birdcage_materials),
            "craftable_now": len(missing_birdcage_materials) == 0,
            "reason": (
                "材料已齐，在炼金引擎旁建造鸟笼(birdcage)"
                if not missing_birdcage_materials
                else "营地缺少鸟笼(2莎草纸+6金块+2种子)，先补齐材料再建鸟笼"
            ),
        })
        summary_lines = _build_summary_lines(
            stage=stage,
            goal=norm_goal,
            safety_reasons=safety_reasons,
            birdcage=birdcage_info,
            cook_first_queue=cook_first_queue,
            feed_plan=feed_plan,
            egg_refresh_plan=egg_refresh_plan,
            seed_convert_plan=seed_convert_plan,
            egg_routing=egg_routing,
            gunpowder_chain=gunpowder_chain,
            protected_items=protected_items,
        )
        return {
            "stage": stage,
            "goal": norm_goal,
            "paused": False,
            "safety_reasons": safety_reasons,
            "hunger_ratio": hunger_ratio,
            "health_ratio": health_ratio,
            "low_hunger": low_hunger,
            "birdcage": birdcage_info,
            "camp_support": camp_support,
            "cook_first_queue": cook_first_queue,
            "feed_plan": feed_plan,
            "egg_refresh_plan": egg_refresh_plan,
            "seed_convert_plan": seed_convert_plan,
            "protected_items": protected_items,
            "egg_routing": egg_routing,
            "gunpowder_chain": gunpowder_chain,
            "recommended_actions": recommended_actions,
            "warnings": warnings,
            "summary_lines": summary_lines,
        }

    # ------------------------------------------------------------------
    # 3. Occupied Bird Prerequisite Gate
    # ------------------------------------------------------------------
    if not has_bird:
        if carried_live_birds:
            stage = "place_bird"
            first_bird = next(iter(carried_live_birds))
            recommended_actions.append({
                "priority": 1,
                "kind": "place_bird_in_cage",
                "prefab": first_bird,
                "target": "birdcage",
                "building_id": birdcage_info["building_id"],
                "count": 1,
                "reason": f"鸟笼空置，立即将随身活鸟({first_bird})放入鸟笼",
            })
        else:
            stage = "capture_bird"
            if not has_birdtrap:
                recommended_actions.append({
                    "priority": 1,
                    "kind": "craft_birdtrap",
                    "prefab": "birdtrap",
                    "recipe": dict(BIRDTRAP_RECIPE),
                    "missing_materials": dict(missing_birdtrap_materials),
                    "craftable_now": len(missing_birdtrap_materials) == 0,
                    "reason": "鸟笼空置且无捕鸟陷阱，需先制作birdtrap(3树枝+4蛛丝)",
                })
            if not has_bait_seeds:
                recommended_actions.append({
                    "priority": 2,
                    "kind": "acquire_bait_seeds",
                    "prefab": "seeds",
                    "count": 1,
                    "reason": "捕鸟陷阱需要种子(seeds)作诱饵以加速捕获活鸟",
                })
            recommended_actions.append({
                "priority": 3 if (not has_birdtrap or not has_bait_seeds) else 1,
                "kind": "capture_bird",
                "tool": "birdtrap",
                "bait": "seeds",
                "ready_to_place": has_birdtrap and has_bait_seeds,
                "reason": "用捕鸟陷阱(birdtrap)配种子诱饵捕获活鸟并放入鸟笼",
            })
        summary_lines = _build_summary_lines(
            stage=stage,
            goal=norm_goal,
            safety_reasons=safety_reasons,
            birdcage=birdcage_info,
            cook_first_queue=cook_first_queue,
            feed_plan=feed_plan,
            egg_refresh_plan=egg_refresh_plan,
            seed_convert_plan=seed_convert_plan,
            egg_routing=egg_routing,
            gunpowder_chain=gunpowder_chain,
            protected_items=protected_items,
        )
        return {
            "stage": stage,
            "goal": norm_goal,
            "paused": False,
            "safety_reasons": safety_reasons,
            "hunger_ratio": hunger_ratio,
            "health_ratio": health_ratio,
            "low_hunger": low_hunger,
            "birdcage": birdcage_info,
            "camp_support": camp_support,
            "cook_first_queue": cook_first_queue,
            "feed_plan": feed_plan,
            "egg_refresh_plan": egg_refresh_plan,
            "seed_convert_plan": seed_convert_plan,
            "protected_items": protected_items,
            "egg_routing": egg_routing,
            "gunpowder_chain": gunpowder_chain,
            "recommended_actions": recommended_actions,
            "warnings": warnings,
            "summary_lines": summary_lines,
        }

    # ------------------------------------------------------------------
    # 4. Birdcage Is Ready (has_birdcage=True, has_bird=True)
    # ------------------------------------------------------------------

    # 4a. Raw Monster Meat Rule: Birds REFUSE raw monstermeat -> cook first!
    raw_mm_count = inventory.get("monstermeat", 0)
    if raw_mm_count > 0:
        cook_first_queue.append({
            "prefab": "monstermeat",
            "output_prefab": "cookedmonstermeat",
            "count": raw_mm_count,
            "purpose": "feed_bird_for_egg",
            "needs_cooking_fire": not camp_support["has_cooking_fire"],
            "reason": "DST鸟笼拒食生怪物肉(monstermeat)，必须先在火堆烤熟为cookedmonstermeat再喂鸟产蛋",
        })
        protected_items.append({
            "prefab": "monstermeat",
            "count": raw_mm_count,
            "reason": "bird_refuses_raw_monstermeat",
        })

    # 4b. Anti-Spoil Refresh Trick (bird_egg_cooked -> brand-new 100%-fresh bird_egg)
    if cooked_eggs_owned > 0:
        stale_cooked, min_cooked_f = _stale_count(stacks, "bird_egg_cooked", STALE_EGG_THRESHOLD)
        cooked_min_all = _min_freshness(stacks, "bird_egg_cooked")
        # Refresh stale cooked eggs; or if freshness is unknown and goal is pierogi/gunpowder,
        # refresh cooked eggs (in DST bird_egg_cooked spoils into spoiled_food, NOT rottenegg!).
        if stale_cooked > 0:
            egg_refresh_plan.append({
                "kind": "refresh_cooked_egg",
                "prefab": "bird_egg_cooked",
                "output_prefab": "bird_egg",
                "output_freshness": 1.0,
                "count": stale_cooked,
                "current_freshness": min_cooked_f,
                "reason": "将不新鲜的熟鸟蛋(bird_egg_cooked)回喂鸟笼，直接刷新为100%新鲜生鸟蛋",
            })
        elif cooked_min_all is None and norm_goal in ("pierogi", "gunpowder"):
            egg_refresh_plan.append({
                "kind": "refresh_cooked_egg",
                "prefab": "bird_egg_cooked",
                "output_prefab": "bird_egg",
                "output_freshness": 1.0,
                "count": cooked_eggs_owned,
                "current_freshness": None,
                "reason": (
                    "熟鸟蛋会腐烂成普通腐烂物而非臭鸡蛋，回喂鸟笼转为100%新鲜生鸟蛋"
                    if norm_goal == "gunpowder"
                    else "可将熟鸟蛋(bird_egg_cooked)回喂鸟笼刷新为100%新鲜生鸟蛋"
                ),
            })

    # Stale raw bird_egg (ONLY refresh eggs NOT designated to spoil into rottenegg for gunpowder!)
    if non_gunpowder_raw_eggs > 0:
        stale_raw, min_raw_f = _stale_count(stacks, "bird_egg", STALE_EGG_THRESHOLD)
        refreshable_raw = min(stale_raw, non_gunpowder_raw_eggs)
        if refreshable_raw > 0:
            cook_first_queue.append({
                "prefab": "bird_egg",
                "output_prefab": "bird_egg_cooked",
                "count": refreshable_raw,
                "purpose": "refresh_egg",
                "needs_cooking_fire": not camp_support["has_cooking_fire"],
                "reason": "生鸟蛋临近变质，先烤成bird_egg_cooked再回喂鸟笼刷新为100%新鲜鸟蛋",
            })
            egg_refresh_plan.append({
                "kind": "cook_then_refresh_egg",
                "prefab": "bird_egg",
                "intermediate_prefab": "bird_egg_cooked",
                "output_prefab": "bird_egg",
                "output_freshness": 1.0,
                "count": refreshable_raw,
                "current_freshness": min_raw_f,
                "reason": "先将临期生鸟蛋烤熟再喂鸟，获得100%新鲜bird_egg（防变质刷新技巧）",
            })

    # 4c. Meat -> Egg Feed Plan (Priority: cookedmonstermeat > expiring minor > fresh minor > surplus prime meat)
    if norm_goal in ("pierogi", "gunpowder"):
        feed_candidates: list[tuple[tuple[int, float, int], dict[str, Any]]] = []

        # Tier 1: cookedmonstermeat / monstermeat_dried (always highest value!)
        for idx, prefab in enumerate(MONSTER_FEED_MEATS):
            qty = inventory.get(prefab, 0)
            if qty <= 0:
                continue
            f = _min_freshness(stacks, prefab)
            feed_candidates.append((
                (1, f if f is not None else 0.75, idx),
                {
                    "tier": "cooked_monster_meat",
                    "prefab": prefab,
                    "count": qty,
                    "freshness": f,
                    "expected_eggs": qty,
                    "reason": f"最高优先级：将有毒{_label_zh(prefab)}转化为安全鸟蛋(bird_egg)x{qty}",
                },
            ))

        # Tier 2 & 3: minor meats (expiring <= 0.50 strictly ahead of fresh minor meats)
        for idx, prefab in enumerate(MINOR_FEED_MEATS):
            qty = inventory.get(prefab, 0)
            if qty <= 0:
                continue
            stale_qty, stale_f = _stale_count(stacks, prefab, EXPIRING_FRESHNESS_THRESHOLD)
            fresh_qty = max(0, qty - stale_qty)
            if stale_qty > 0:
                feed_candidates.append((
                    (2, stale_f if stale_f is not None else 0.40, idx),
                    {
                        "tier": "expiring_minor_meat",
                        "prefab": prefab,
                        "count": stale_qty,
                        "freshness": stale_f,
                        "expected_eggs": stale_qty,
                        "reason": f"临期小肉/鱼类({_label_zh(prefab)})优先换蛋防浪费",
                    },
                ))
            if fresh_qty > 0:
                # Fresh portion (when not all stale)
                fresh_f = _min_freshness(stacks, prefab) if stale_qty == 0 else None
                feed_candidates.append((
                    (3, fresh_f if fresh_f is not None else 0.85, idx),
                    {
                        "tier": "minor_meat",
                        "prefab": prefab,
                        "count": fresh_qty,
                        "freshness": fresh_f,
                        "expected_eggs": fresh_qty,
                        "reason": f"用{_label_zh(prefab)}x{fresh_qty}喂鸟换取鸟蛋",
                    },
                ))

        # Tier 4: surplus prime meat (STRICTLY FORBIDDEN if hunger < 45%!)
        backup_food_count = _count_safe_backup_foods(inventory, exclude=set(PRIME_FEED_MEATS))
        for idx, prefab in enumerate(PRIME_FEED_MEATS):
            qty = inventory.get(prefab, 0)
            if qty <= 0:
                continue
            if low_hunger:
                protected_items.append({
                    "prefab": prefab,
                    "count": qty,
                    "reason": "low_hunger_protect_prime_meat",
                })
                continue
            # Keep 1 prime meat reserve when backup food supply is thin (< 2)
            reserve = 1 if backup_food_count < 2 else 0
            surplus = max(0, qty - reserve)
            if reserve > 0:
                protected_items.append({
                    "prefab": prefab,
                    "count": min(qty, reserve),
                    "reason": "prime_meat_food_reserve",
                })
            if surplus <= 0:
                continue
            f = _min_freshness(stacks, prefab)
            feed_candidates.append((
                (4, f if f is not None else 0.85, idx),
                {
                    "tier": "surplus_prime_meat",
                    "prefab": prefab,
                    "count": surplus,
                    "freshness": f,
                    "expected_eggs": surplus,
                    "reason": f"饱食充足，可用富余{_label_zh(prefab)}x{surplus}补产鸟蛋",
                },
            ))

        feed_candidates.sort(key=lambda item: item[0])
        for rank, (_, entry) in enumerate(feed_candidates, start=1):
            entry_with_prio = dict(entry, priority=rank)
            feed_plan.append(entry_with_prio)

    # 4d. Crop -> Named Seed Conversion Plan (goal == "seed_convert")
    if norm_goal == "seed_convert":
        candidate_crops: list[str] = []
        if norm_target_crop is not None:
            candidate_crops.append(norm_target_crop)
        for crop in CROP_VALUE_ORDER:
            if crop in norm_seed_deficits and crop not in candidate_crops:
                candidate_crops.append(crop)
        if not candidate_crops:
            candidate_crops = [c for c in CROP_VALUE_ORDER if inventory.get(c, 0) > 0]

        if norm_target_crop is not None and inventory.get(norm_target_crop, 0) <= 0:
            warnings.append(f"target_crop_unavailable:{norm_target_crop}")

        for crop in candidate_crops:
            qty = inventory.get(crop, 0)
            if qty <= 0:
                continue
            deficit = norm_seed_deficits.get(crop, 0)
            other_safe_food = _count_safe_backup_foods(inventory, exclude={crop})

            # Anti-starvation last-meal guard:
            # When hungry (< 45%) and buddy has insufficient other safe food, protect meals!
            if low_hunger and other_safe_food < 2:
                # Keep up to 2 meals (or all if <= 2) so hungry buddy never starves
                meal_reserve = min(qty, max(1, 2 - other_safe_food))
                feedable = max(0, qty - meal_reserve)
                if feedable <= 0:
                    protected_items.append({
                        "prefab": crop,
                        "count": qty,
                        "reason": "hungry_protect_last_meal",
                    })
                    continue
                reserve_kept = qty - feedable
            elif deficit > 0:
                # Explicit seed_deficit allows converting even from count==1 IF well-fed with backup food;
                # otherwise still keep 1 cooking reserve when no backup food exists.
                reserve_kept = 0 if (not low_hunger and other_safe_food >= 1) else 1
                feedable = max(0, qty - reserve_kept)
                # Cap conversion count to what's needed to cover seed_deficit (at least 1 seed per crop)
                if feedable > 0:
                    feedable = min(feedable, deficit)
                    reserve_kept = qty - feedable
            else:
                # Default cooking reserve guard: ONLY convert when count >= 2, keeping >= 1 for cooking.
                if qty < DEFAULT_CROP_MIN_COUNT:
                    protected_items.append({
                        "prefab": crop,
                        "count": qty,
                        "reason": "below_cooking_reserve",
                    })
                    continue
                reserve_kept = DEFAULT_CROP_COOKING_RESERVE
                feedable = qty - reserve_kept

            if feedable <= 0:
                protected_items.append({
                    "prefab": crop,
                    "count": qty,
                    "reason": "hungry_protect_last_meal" if low_hunger else "below_cooking_reserve",
                })
                continue

            if reserve_kept > 0:
                protected_items.append({
                    "prefab": crop,
                    "count": reserve_kept,
                    "reason": "hungry_protect_last_meal" if low_hunger else "cooking_reserve",
                })

            seed_prefab = CROP_TO_SEED_PREFAB[crop]
            seed_convert_plan.append({
                "prefab": crop,
                "count": feedable,
                "reserve_kept": reserve_kept,
                "output_seed": seed_prefab,
                "min_seeds": feedable,
                "max_seeds": feedable * 2,
                "generic_seed_chance": GENERIC_SEED_BONUS_CHANCE,
                "seed_deficit": deficit,
                "reason": (
                    f"保留{reserve_kept}个{_label_zh(crop)}作烹饪口粮，"
                    f"喂{feedable}个换取{feedable}~{feedable * 2}粒{_label_zh(seed_prefab)}（+50%概率附赠普通种子）"
                ),
            })

    # ------------------------------------------------------------------
    # 5. Assemble Ordered Recommended Actions & Determine Stage
    # ------------------------------------------------------------------
    prio = 1

    # Gunpowder goal: always surface keep-out-of-icebox instruction when deficit > 0
    if keep_out_of_icebox:
        recommended_actions.append({
            "priority": prio,
            "kind": "keep_eggs_out_of_icebox",
            "prefab": "bird_egg",
            "count": designated_gunpowder_eggs,
            "rottenegg_deficit": rottenegg_deficit,
            "keep_out_of_icebox": True,
            "reason": (
                f"火药链尚缺{rottenegg_deficit}枚臭鸡蛋：将指定鸟蛋放在冰箱外（切勿入冰盒）使其自然腐化成rottenegg"
            ),
        })
        prio += 1

    if norm_goal == "gunpowder" and craftable_gunpowder_now > 0:
        recommended_actions.append({
            "priority": prio,
            "kind": "craft_gunpowder",
            "prefab": "gunpowder",
            "recipe": dict(GUNPOWDER_RECIPE),
            "count": craftable_gunpowder_now,
            "reason": f"材料齐备（硝石+木炭+臭鸡蛋），可直接合成火药(gunpowder)x{craftable_gunpowder_now}",
        })
        prio += 1

    # Seed conversion actions when goal == "seed_convert"
    for item in seed_convert_plan:
        recommended_actions.append({
            "priority": prio,
            "kind": "feed_bird_for_seeds",
            "prefab": item["prefab"],
            "count": item["count"],
            "output_seed": item["output_seed"],
            "min_seeds": item["min_seeds"],
            "max_seeds": item["max_seeds"],
            "generic_seed_chance": item["generic_seed_chance"],
            "building_id": birdcage_info["building_id"],
            "reason": item["reason"],
        })
        prio += 1

    # Egg refresh actions (anti-spoil trick)
    for item in egg_refresh_plan:
        if item["kind"] == "refresh_cooked_egg":
            recommended_actions.append({
                "priority": prio,
                "kind": "refresh_egg",
                "prefab": "bird_egg_cooked",
                "output_prefab": "bird_egg",
                "output_freshness": 1.0,
                "count": item["count"],
                "building_id": birdcage_info["building_id"],
                "reason": item["reason"],
            })
        else:
            recommended_actions.append({
                "priority": prio,
                "kind": "cook_and_refresh_egg",
                "prefab": "bird_egg",
                "intermediate_prefab": "bird_egg_cooked",
                "output_prefab": "bird_egg",
                "output_freshness": 1.0,
                "count": item["count"],
                "needs_cooking_fire": not camp_support["has_cooking_fire"],
                "building_id": birdcage_info["building_id"],
                "reason": item["reason"],
            })
        prio += 1

    # Meat -> Egg feed actions
    for item in feed_plan:
        recommended_actions.append({
            "priority": prio,
            "kind": "feed_bird_for_egg",
            "prefab": item["prefab"],
            "tier": item["tier"],
            "count": item["count"],
            "expected_eggs": item["expected_eggs"],
            "building_id": birdcage_info["building_id"],
            "reason": item["reason"],
        })
        prio += 1

    # Raw monster meat cook-first action (NEVER feed raw monstermeat!)
    for item in cook_first_queue:
        if item["prefab"] == "monstermeat":
            recommended_actions.append({
                "priority": prio,
                "kind": "cook_monstermeat_first",
                "prefab": "monstermeat",
                "output_prefab": "cookedmonstermeat",
                "count": item["count"],
                "needs_cooking_fire": item["needs_cooking_fire"],
                "reason": item["reason"],
            })
            prio += 1

    # Egg preservation / pierogi routing action when goal == "pierogi" and eggs exist or will be produced
    projected_fresh_eggs = raw_eggs_owned + sum(_non_neg_int(x.get("expected_eggs", 0)) for x in feed_plan)
    if norm_goal == "pierogi" and projected_fresh_eggs > 0:
        if egg_destination == "cook_pierogi":
            recommended_actions.append({
                "priority": prio,
                "kind": "cook_pierogi",
                "prefab": "perogies",
                "egg_count": projected_fresh_eggs,
                "keep_out_of_icebox": False,
                "reason": egg_routing_reason,
            })
            prio += 1
        elif egg_destination == "icebox":
            recommended_actions.append({
                "priority": prio,
                "kind": "store_egg_in_icebox",
                "prefab": "bird_egg",
                "count": projected_fresh_eggs,
                "keep_out_of_icebox": False,
                "reason": egg_routing_reason,
            })
            prio += 1

    # Determine primary stage
    if norm_goal == "seed_convert" and seed_convert_plan:
        stage = "seed_convert"
    elif feed_plan:
        stage = "feed_for_eggs"
    elif egg_refresh_plan:
        stage = "refresh_eggs"
    elif any(x["prefab"] == "monstermeat" for x in cook_first_queue):
        stage = "cook_monstermeat_first"
    elif norm_goal == "gunpowder" and (keep_out_of_icebox or craftable_gunpowder_now > 0):
        stage = "spoil_for_gunpowder"
    else:
        stage = "idle"

    summary_lines = _build_summary_lines(
        stage=stage,
        goal=norm_goal,
        safety_reasons=safety_reasons,
        birdcage=birdcage_info,
        cook_first_queue=cook_first_queue,
        feed_plan=feed_plan,
        egg_refresh_plan=egg_refresh_plan,
        seed_convert_plan=seed_convert_plan,
        egg_routing=egg_routing,
        gunpowder_chain=gunpowder_chain,
        protected_items=protected_items,
    )

    return {
        "stage": stage,
        "goal": norm_goal,
        "paused": False,
        "safety_reasons": safety_reasons,
        "hunger_ratio": hunger_ratio,
        "health_ratio": health_ratio,
        "low_hunger": low_hunger,
        "birdcage": birdcage_info,
        "camp_support": camp_support,
        "cook_first_queue": cook_first_queue,
        "feed_plan": feed_plan,
        "egg_refresh_plan": egg_refresh_plan,
        "seed_convert_plan": seed_convert_plan,
        "protected_items": protected_items,
        "egg_routing": egg_routing,
        "gunpowder_chain": gunpowder_chain,
        "recommended_actions": recommended_actions,
        "warnings": warnings,
        "summary_lines": summary_lines,
    }


def format_birdcage_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese summary of an evaluate_birdcage_economy result."""
    if not isinstance(plan, dict):
        return "鸟笼经济规划结果无效，无法生成摘要。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [
            str(line).strip()
            for line in raw_lines
            if isinstance(line, str) and line.strip()
        ]
        if cleaned:
            return "\n".join(cleaned[:3])

    stage = str(plan.get("stage") or "idle")
    goal = str(plan.get("goal") or "pierogi")
    safety = [str(x) for x in _as_list(plan.get("safety_reasons")) if x]
    birdcage = _as_dict(plan.get("birdcage"))
    cook_q = [x for x in _as_list(plan.get("cook_first_queue")) if isinstance(x, dict)]
    feed = [x for x in _as_list(plan.get("feed_plan")) if isinstance(x, dict)]
    refresh = [x for x in _as_list(plan.get("egg_refresh_plan")) if isinstance(x, dict)]
    seed_p = [x for x in _as_list(plan.get("seed_convert_plan")) if isinstance(x, dict)]
    routing = _as_dict(plan.get("egg_routing"))
    gp = _as_dict(plan.get("gunpowder_chain"))
    prot = [x for x in _as_list(plan.get("protected_items")) if isinstance(x, dict)]

    lines = _build_summary_lines(
        stage=stage,
        goal=goal,
        safety_reasons=safety,
        birdcage=birdcage,
        cook_first_queue=cook_q,
        feed_plan=feed,
        egg_refresh_plan=refresh,
        seed_convert_plan=seed_p,
        egg_routing=routing,
        gunpowder_chain=gp,
        protected_items=prot,
    )
    return "\n".join(lines[:3])


__all__ = [
    "SUPPORTED_GOALS",
    "BIRDCAGE_RECIPE",
    "BIRDTRAP_RECIPE",
    "GUNPOWDER_RECIPE",
    "LIVE_BIRD_PREFABS",
    "COOKING_FIRE_PREFABS",
    "ICEBOX_FIXTURE_PREFABS",
    "COOKPOT_FIXTURE_PREFABS",
    "REFUSED_RAW_MEATS",
    "MONSTER_FEED_MEATS",
    "MINOR_FEED_MEATS",
    "PRIME_FEED_MEATS",
    "CONVERTIBLE_CROPS",
    "CROP_TO_SEED_PREFAB",
    "SEED_TO_CROP_PREFAB",
    "HUNGER_PROTECT_RATIO",
    "STARVATION_PAUSE_RATIO",
    "STALE_EGG_THRESHOLD",
    "evaluate_birdcage_economy",
    "format_birdcage_brief",
]
