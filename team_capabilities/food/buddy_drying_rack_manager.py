"""Pure drying rack cluster, jerky recovery ROI, and rain-pause guard manager for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation policy helper:
- Authentic DST Drying Rack (``meatrack``) rules:
  - ``MEATRACK_RECIPE = {"twigs": 3, "charcoal": 2, "rope": 3}``.
  - Never blocks ``cookpot`` progression: sets ``defer_until_cookpot=True`` and defers
    building ``meatrack`` when ``cookpot`` is not yet built and available ``charcoal < 8``
    (``cookpot`` requires 6 charcoal + ``meatrack`` requires 2 charcoal).
  - Target cluster size: ``4`` racks (``autumn`` / ``winter`` baseline), scalable up to
    ``6`` racks when abundant meat is available.
  - Dryable meat ROI ranking (highest value first — especially critical for Wickerbottom,
    who cannot sleep in tents or siesta lean-tos):
    1. ``meat`` (and ``fishmeat``) -> ``meat_dried`` (+20 HP, +15 sanity, +25 hunger, 20-day shelf life)
    2. ``smallmeat`` / ``drumstick`` / ``froglegs`` / ``batwing`` / ``pondfish`` (and ``fishmeat_small``)
       -> ``smallmeat_dried`` (+8 HP, +10 sanity, +12.5 hunger, 20-day shelf life)
    3. ``monstermeat`` -> ``monstermeat_dried`` (-3 HP, -5 sanity, +18.75 hunger, 20-day shelf life):
       ONLY loaded if ``birdcage`` is absent or the ``monstermeat`` stack is about to rot;
       always warns against direct consumption (use as crockpot meat filler instead).
  - Rain Pause Rule: when ``is_raining=True`` (or world reports ``israining=True``, common
    in Spring), outdoor drying progress pauses (``rain_paused=True``) — pauses loading new
    raw meat, warns about rain delay, and STILL harvests any already-ready jerky immediately
    before it spoils on the rack.
  - Low-Hunger Meat Protection: when buddy hunger is low (``<= 35%``) without sufficient
    ready-to-eat safe food, protects carried raw meat for immediate cooking/eating instead
    of locking it on drying racks for 1-2 days (while still harvesting ready jerky).
  - Strict Priority Order: ``harvest_ready_jerky`` > ``load_empty_racks`` > ``build_more_racks``.
"""
from __future__ import annotations

import math
from typing import Any

MEATRACK_RECIPE: dict[str, int] = {
    "twigs": 3,
    "charcoal": 2,
    "rope": 3,
}

COOKPOT_CHARCOAL_COST: int = 6
COOKPOT_SAFE_CHARCOAL_THRESHOLD: int = COOKPOT_CHARCOAL_COST + MEATRACK_RECIPE["charcoal"]  # 8

DEFAULT_TARGET_RACKS: int = 4
ABUNDANT_MEAT_TARGET_RACKS: int = 6
MAX_TARGET_RACKS: int = 6
ABUNDANT_MEAT_THRESHOLD: int = 6

LOW_HUNGER_RATIO_THRESHOLD: float = 0.35
LOW_HUNGER_DEFAULT_MAX: float = 150.0
MIN_READY_SAFE_FOOD_FOR_LOW_HUNGER: int = 2
NEAR_ROT_FRESHNESS_THRESHOLD: float = 0.25

PRIORITY_ORDER: tuple[str, ...] = (
    "harvest_ready_jerky",
    "load_empty_racks",
    "build_more_racks",
)

DRYABLE_MEAT_INFO: dict[str, dict[str, Any]] = {
    # Tier 1: Large Jerky (+20 HP, +15 sanity, +25 hunger, 20-day shelf life, 2-day dry)
    "meat": {
        "product": "meat_dried",
        "roi_tier": 1,
        "rank": 0,
        "health": 20.0,
        "sanity": 15.0,
        "hunger": 25.0,
        "shelf_life_days": 20,
        "dry_days": 2,
        "direct_eat_safe": True,
        "label_zh": "大肉",
        "product_zh": "大肉干",
    },
    "fishmeat": {
        "product": "meat_dried",
        "roi_tier": 1,
        "rank": 1,
        "health": 20.0,
        "sanity": 15.0,
        "hunger": 25.0,
        "shelf_life_days": 20,
        "dry_days": 2,
        "direct_eat_safe": True,
        "label_zh": "生鱼肉",
        "product_zh": "大肉干",
    },
    # Tier 2: Small Jerky (+8 HP, +10 sanity, +12.5 hunger, 20-day shelf life, 1-day dry)
    "smallmeat": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 2,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "小肉",
        "product_zh": "小肉干",
    },
    "drumstick": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 3,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "鸟腿",
        "product_zh": "小肉干",
    },
    "froglegs": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 4,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "蛙腿",
        "product_zh": "小肉干",
    },
    "batwing": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 5,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "蝙蝠翅膀",
        "product_zh": "小肉干",
    },
    "pondfish": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 6,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "淡水鱼",
        "product_zh": "小肉干",
    },
    "fishmeat_small": {
        "product": "smallmeat_dried",
        "roi_tier": 2,
        "rank": 7,
        "health": 8.0,
        "sanity": 10.0,
        "hunger": 12.5,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": True,
        "label_zh": "小鱼块",
        "product_zh": "小肉干",
    },
    # Tier 3: Monster Jerky (-3 HP, -5 sanity, +18.75 hunger — conditional only, NEVER direct-eat)
    "monstermeat": {
        "product": "monstermeat_dried",
        "roi_tier": 3,
        "rank": 8,
        "health": -3.0,
        "sanity": -5.0,
        "hunger": 18.75,
        "shelf_life_days": 20,
        "dry_days": 1,
        "direct_eat_safe": False,
        "label_zh": "怪物肉",
        "product_zh": "怪物肉干",
    },
}

DRYABLE_MEAT_RANK: tuple[str, ...] = tuple(
    sorted(DRYABLE_MEAT_INFO.keys(), key=lambda p: DRYABLE_MEAT_INFO[p]["rank"])
)

DRIED_MEAT_PRODUCTS: frozenset[str] = frozenset({
    "meat_dried",
    "smallmeat_dried",
    "monstermeat_dried",
})

READY_SAFE_FOOD_PREFABS: frozenset[str] = frozenset({
    "meat_dried",
    "smallmeat_dried",
    "cookedmeat",
    "cookedsmallmeat",
    "drumstick_cooked",
    "froglegs_cooked",
    "batwing_cooked",
    "fishmeat_cooked",
    "fishmeat_small_cooked",
    "meatballs",
    "perogies",
    "baconeggs",
    "bonestew",
    "honeyham",
    "honeynuggets",
    "dragonpie",
    "trailmix",
    "ratatouille",
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "carrot",
    "carrot_cooked",
    "bird_egg_cooked",
    "acorn_cooked",
    "butter",
    "butterflywings",
    "honey",
    "cactus_meat_cooked",
    "cactus_flower",
    "cave_banana",
    "cave_banana_cooked",
    "banana",
    "banana_cooked",
    "corn",
    "corn_cooked",
    "dragonfruit",
    "dragonfruit_cooked",
    "eggplant_cooked",
    "potato_cooked",
    "pumpkin_cooked",
    "tomato",
    "tomato_cooked",
    "watermelon",
    "asparagus",
    "asparagus_cooked",
    "cookedgreen_cap",
    "surfnturf",
    "turkeydinner",
    "frogglebunwich",
    "fishtacos",
    "fishsticks",
    "waffles",
    "icecream",
    "watermelonicle",
    "tallscotcheggs",
})

VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})

_SEASON_LABELS_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
    "unknown": "未知季节",
}

_PRODUCT_LABELS_ZH: dict[str, str] = {
    "meat_dried": "大肉干",
    "smallmeat_dried": "小肉干",
    "monstermeat_dried": "怪物肉干",
}

_READY_PHASES: frozenset[str] = frozenset({"ready", "done", "finished"})
_EMPTY_PHASES: frozenset[str] = frozenset({"empty", "idle", "available"})
_DRYING_PHASES: frozenset[str] = frozenset({"drying", "busy", "active"})
_BURNT_STATES: frozenset[str] = frozenset({"burnt", "burned", "destroyed"})


def _valid_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _to_float(value: Any) -> float | None:
    return float(value) if _valid_number(value) else None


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


def _normalize_ratio(value: Any) -> float | None:
    num = _to_float(value)
    if num is None or num < 0.0:
        return None
    if num <= 1.0:
        return num
    if num <= 100.0:
        return num / 100.0
    return None


def _is_dead_obs(obs: dict[str, Any]) -> bool:
    buddy = _as_dict(obs.get("buddy"))
    return buddy.get("dead") is True or obs.get("dead") is True


def _resolve_target_racks(target_racks: Any) -> int:
    if type(target_racks) is int and target_racks >= 0:
        return min(target_racks, MAX_TARGET_RACKS)
    return DEFAULT_TARGET_RACKS


def _resolve_season(obs: dict[str, Any], season_arg: Any) -> str:
    norm_arg = _norm_str(season_arg)
    if norm_arg in VALID_SEASONS:
        return norm_arg
    world = _as_dict(obs.get("world"))
    candidate = _norm_str(world.get("season") or obs.get("season"))
    if candidate in VALID_SEASONS:
        return candidate
    return "unknown"


def _resolve_is_raining(obs: dict[str, Any], is_raining_arg: Any) -> bool:
    if is_raining_arg is True:
        return True
    world = _as_dict(obs.get("world"))
    for src in (world, obs):
        for key in ("israining", "is_raining", "raining"):
            if src.get(key) is True:
                return True
    return False


def _extract_inventory_counts(obs: dict[str, Any]) -> dict[str, int]:
    """Return fresh ``{prefab: positive_int}`` dict without mutating ``obs``."""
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


def _extract_entry_freshness(entry: dict[str, Any]) -> float | None:
    for key in ("freshness", "perish_percent", "spoilage", "spoilage_ratio"):
        if key in entry:
            ratio = _normalize_ratio(entry.get(key))
            if ratio is not None:
                return ratio
    state = _norm_str(entry.get("freshness_state") or entry.get("perish_state"))
    if state in ("spoiling", "red", "near_spoiled", "expiring", "rotting"):
        return 0.15
    if state in ("stale", "yellow"):
        return 0.40
    if state in ("fresh", "green"):
        return 0.85
    return None


def _extract_freshness_by_prefab(obs: dict[str, Any]) -> dict[str, float]:
    """Return lowest observed freshness ratio per prefab without mutating ``obs``."""
    freshness_map: dict[str, float] = {}

    def _record(prefab_raw: Any, ratio: float | None) -> None:
        prefab = _norm_str(prefab_raw)
        if not prefab or ratio is None:
            return
        prev = freshness_map.get(prefab)
        if prev is None or ratio < prev:
            freshness_map[prefab] = ratio

    def _scan_list(raw: Any) -> None:
        for entry in _as_list(raw):
            if isinstance(entry, dict):
                _record(entry.get("prefab"), _extract_entry_freshness(entry))

    def _scan_dict_ratios(raw: Any) -> None:
        if isinstance(raw, dict):
            for prefab_raw, val in raw.items():
                if isinstance(val, dict):
                    _record(prefab_raw, _extract_entry_freshness(val))
                else:
                    ratio = _normalize_ratio(val)
                    if ratio is not None:
                        _record(prefab_raw, ratio)
                    elif isinstance(val, str):
                        _record(prefab_raw, _extract_entry_freshness({"freshness_state": val}))

    buddy = _as_dict(obs.get("buddy"))
    _scan_list(obs.get("foods"))
    _scan_list(buddy.get("foods"))
    _scan_dict_ratios(obs.get("freshness"))
    _scan_dict_ratios(obs.get("inventory_freshness"))
    _scan_dict_ratios(buddy.get("freshness"))
    _scan_dict_ratios(buddy.get("inventory_freshness"))

    raw_inv = buddy.get("inventory") if buddy.get("inventory") is not None else obs.get("inventory")
    if isinstance(raw_inv, list):
        _scan_list(raw_inv)
    elif isinstance(raw_inv, dict):
        if isinstance(raw_inv.get("items"), list):
            _scan_list(raw_inv.get("items"))

    return freshness_map


def _extract_hunger_ratio(obs: dict[str, Any]) -> float | None:
    buddy = _as_dict(obs.get("buddy"))
    for src in (buddy, obs):
        for pct_key in ("hunger_pct", "hunger_percent", "hunger_ratio"):
            if pct_key in src:
                ratio = _normalize_ratio(src.get(pct_key))
                if ratio is not None:
                    return ratio
        cur = _to_float(src.get("hunger"))
        if cur is not None and cur >= 0.0:
            mx = _to_float(src.get("hunger_max"))
            if mx is None or mx <= 0.0:
                mx = LOW_HUNGER_DEFAULT_MAX
            return max(0.0, min(1.0, cur / mx))
    return None


def _count_ready_safe_foods(obs: dict[str, Any], inv: dict[str, int]) -> int:
    """Count carried ready-to-eat safe foods (excluding raw dryable meats & monster foods)."""
    total = 0
    counted_prefabs: set[str] = set()
    for prefab, qty in inv.items():
        if qty > 0 and prefab in READY_SAFE_FOOD_PREFABS:
            total += qty
            counted_prefabs.add(prefab)

    buddy = _as_dict(obs.get("buddy"))
    for food_list in (obs.get("foods"), buddy.get("foods")):
        for entry in _as_list(food_list):
            if not isinstance(entry, dict):
                continue
            prefab = _norm_str(entry.get("prefab"))
            if not prefab or prefab in counted_prefabs or prefab in DRYABLE_MEAT_INFO:
                continue
            if prefab == "monstermeat_dried":
                continue
            if entry.get("container_guid") is not None:
                continue
            hunger_d = _to_float(entry.get("hunger_delta"))
            health_d = _to_float(entry.get("health_delta"))
            sanity_d = _to_float(entry.get("sanity_delta"))
            if (
                hunger_d is not None
                and hunger_d > 0.0
                and (health_d is None or health_d >= 0.0)
                and (sanity_d is None or sanity_d >= 0.0)
            ):
                qty = _positive_int(entry.get("count", 1))
                if qty > 0:
                    total += qty
                    counted_prefabs.add(prefab)
    return total


def _detect_wickerbottom(obs: dict[str, Any]) -> tuple[bool, bool]:
    """Return ``(self_is_wickerbottom, team_has_wickerbottom)``."""
    buddy = _as_dict(obs.get("buddy"))
    self_candidates = (
        buddy.get("prefab"),
        buddy.get("character"),
        obs.get("prefab"),
        obs.get("character"),
    )
    self_is_wicker = any(_norm_str(c) == "wickerbottom" for c in self_candidates)
    if self_is_wicker:
        return True, True

    team_has_wicker = False
    for group_key in ("peers", "team", "members", "buddies"):
        raw = obs.get(group_key)
        if isinstance(raw, list):
            for member in raw:
                if isinstance(member, dict):
                    if any(
                        _norm_str(member.get(k)) == "wickerbottom"
                        for k in ("prefab", "character")
                    ):
                        team_has_wicker = True
                        break
                elif _norm_str(member) == "wickerbottom":
                    team_has_wicker = True
                    break
        elif isinstance(raw, dict):
            for key, member in raw.items():
                if _norm_str(key) == "wickerbottom":
                    team_has_wicker = True
                    break
                if isinstance(member, dict) and any(
                    _norm_str(member.get(k)) == "wickerbottom"
                    for k in ("prefab", "character")
                ):
                    team_has_wicker = True
                    break
        if team_has_wicker:
            break

    return False, team_has_wicker


def _extract_building_id(entry: dict[str, Any]) -> str | None:
    for key in ("building_id", "id"):
        raw = entry.get(key)
        if isinstance(raw, str):
            cleaned = raw.strip()
            if cleaned:
                return cleaned
    guid = _positive_int(entry.get("guid"))
    if guid > 0:
        return f"building:{guid}"
    return None


def _normalize_rack_phase(entry: dict[str, Any]) -> str | None:
    raw_phase = _norm_str(entry.get("phase") or entry.get("state") or entry.get("status"))
    if raw_phase in _READY_PHASES:
        return "ready"
    if raw_phase in _EMPTY_PHASES:
        return "empty"
    if raw_phase in _DRYING_PHASES:
        return "drying"
    if raw_phase in ("unavailable", "blocked"):
        return "unavailable"
    if entry.get("ready") is True or entry.get("is_done") is True:
        return "ready"
    if entry.get("drying") is True or entry.get("is_drying") is True:
        return "drying"
    if entry.get("empty") is True:
        return "empty"
    return None


def _is_burnt_fixture(entry: dict[str, Any]) -> bool:
    if entry.get("burnt") is True:
        return True
    for key in ("phase", "state", "status"):
        if _norm_str(entry.get(key)) in _BURNT_STATES:
            return True
    return False


def _audit_camp_fixtures(
    obs: dict[str, Any],
    camp_fixtures: Any,
) -> dict[str, Any]:
    """Audit ``meatrack`` racks plus ``cookpot`` and ``birdcage`` presence."""
    racks_by_id: dict[str, dict[str, Any]] = {}
    anonymous_racks: list[dict[str, Any]] = []
    cookpot_built = False
    birdcage_built = False

    def _register_rack(
        bid: str | None,
        phase: str | None,
        product: str | None,
    ) -> None:
        if bid is None:
            anonymous_racks.append({
                "building_id": None,
                "phase": phase or "unavailable",
                "product": product,
            })
            return
        existing = racks_by_id.get(bid)
        if existing is None:
            racks_by_id[bid] = {
                "building_id": bid,
                "phase": phase or "unavailable",
                "product": product,
            }
            return
        # Upgrade phase/product if earlier record had less specific metadata.
        if existing["phase"] == "unavailable" and phase is not None:
            existing["phase"] = phase
        if existing["product"] is None and product is not None:
            existing["product"] = product

    def _ingest(raw: Any) -> None:
        nonlocal cookpot_built, birdcage_built
        if raw is None:
            return
        if isinstance(raw, (list, tuple, set, frozenset)):
            for item in raw:
                if isinstance(item, str):
                    prefab = _norm_str(item)
                    if prefab == "cookpot":
                        cookpot_built = True
                    elif prefab == "birdcage":
                        birdcage_built = True
                    elif prefab == "meatrack":
                        _register_rack(None, None, None)
                elif isinstance(item, dict):
                    prefab = _norm_str(item.get("prefab") or item.get("name"))
                    if not prefab:
                        continue
                    if item.get("present") is False or _is_burnt_fixture(item):
                        continue
                    if prefab == "cookpot":
                        cookpot_built = True
                    elif prefab == "birdcage":
                        if item.get("has_bird") is False or item.get("occupied") is False:
                            continue
                        birdcage_built = True
                    elif prefab == "meatrack":
                        bid = _extract_building_id(item)
                        phase = _normalize_rack_phase(item)
                        product = _norm_str(item.get("product") or item.get("item"))
                        _register_rack(bid, phase, product)
            return

        if isinstance(raw, dict):
            if any(k in raw for k in ("fixtures", "buildings", "structures")):
                _ingest(raw.get("fixtures"))
                _ingest(raw.get("buildings"))
                _ingest(raw.get("structures"))
                return
            # Single fixture dict shape: {"prefab": "meatrack", ...}
            if "prefab" in raw or "name" in raw:
                _ingest([raw])
                return
            # Map shape: {"cookpot": True, "birdcage": False, "meatrack": 2}
            for key, val in raw.items():
                prefab = _norm_str(key)
                if not prefab:
                    continue
                if prefab == "cookpot":
                    if val is True or _positive_int(val) > 0:
                        cookpot_built = True
                elif prefab == "birdcage":
                    if val is True or _positive_int(val) > 0:
                        birdcage_built = True
                elif prefab == "meatrack":
                    if isinstance(val, list):
                        _ingest(val)
                    elif isinstance(val, dict):
                        if "prefab" not in val:
                            val_copy = dict(val)
                            val_copy["prefab"] = "meatrack"
                            _ingest([val_copy])
                        else:
                            _ingest([val])
                    else:
                        cnt = _positive_int(val) if not isinstance(val, bool) else (1 if val else 0)
                        for _ in range(cnt):
                            _register_rack(None, None, None)

    # Order: richest sources first (explicit camp_fixtures, then obs.camp_work.fixtures, then buildings).
    _ingest(camp_fixtures)
    camp_work = _as_dict(obs.get("camp_work"))
    _ingest(camp_work.get("fixtures"))
    places = _as_dict(obs.get("places"))
    _ingest(places.get("buildings"))
    camp = _as_dict(obs.get("camp"))
    _ingest(camp.get("fixtures"))
    _ingest(camp.get("buildings"))
    _ingest(obs.get("fixtures"))
    _ingest(obs.get("buildings"))
    _ingest(obs.get("structures"))
    _ingest(obs.get("nearby"))

    all_racks = list(racks_by_id.values()) + anonymous_racks
    ready_ids: list[str] = []
    empty_ids: list[str] = []
    drying_ids: list[str] = []
    unavailable_ids: list[str] = []

    for rack in all_racks:
        bid = rack["building_id"]
        phase = rack["phase"]
        if bid is None:
            continue
        if phase == "ready":
            ready_ids.append(bid)
        elif phase == "empty":
            empty_ids.append(bid)
        elif phase == "drying":
            drying_ids.append(bid)
        else:
            unavailable_ids.append(bid)

    return {
        "total": len(all_racks),
        "racks": all_racks,
        "ready_ids": ready_ids,
        "empty_ids": empty_ids,
        "drying_ids": drying_ids,
        "unavailable_ids": unavailable_ids,
        "cookpot_built": cookpot_built,
        "birdcage_built": birdcage_built,
    }


def _compute_craftability(inv: dict[str, int]) -> tuple[int, dict[str, int]]:
    """Return ``(craftable_now, missing_for_one)`` for ``MEATRACK_RECIPE``."""
    craftable = min(
        inv.get(item, 0) // need for item, need in MEATRACK_RECIPE.items()
    )
    missing: dict[str, int] = {}
    for item, need in MEATRACK_RECIPE.items():
        have = inv.get(item, 0)
        if have < need:
            missing[item] = need - have
    return craftable, missing


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    season = _SEASON_LABELS_ZH.get(str(plan.get("season", "unknown")), "未知季节")
    total = int(plan.get("total", 0) or 0)
    target = int(plan.get("target_racks", DEFAULT_TARGET_RACKS) or DEFAULT_TARGET_RACKS)
    ready_ids = _as_list(plan.get("ready_ids"))
    empty_ids = _as_list(plan.get("empty_ids"))
    drying_ids = _as_list(plan.get("drying_ids"))
    harvest_actions = _as_list(plan.get("harvest_actions"))
    load_actions = _as_list(plan.get("load_actions"))
    build_deficit = int(plan.get("build_deficit", 0) or 0)

    status_parts = [f"共{total}/{target}架(可收{len(ready_ids)}/空{len(empty_ids)}/晾晒{len(drying_ids)})"]
    action_parts: list[str] = []
    if harvest_actions:
        action_parts.append(f"优先收肉干×{len(harvest_actions)}")
    if load_actions:
        loaded_names = ",".join(
            str(a.get("prefab")) for a in load_actions[:3] if isinstance(a, dict) and a.get("prefab")
        )
        action_parts.append(f"挂肉×{len(load_actions)}({loaded_names})")
    if build_deficit > 0:
        action_parts.append(f"补建晒肉架×{build_deficit}")
    if not action_parts:
        action_parts.append("暂无待执行晾晒动作")

    lines: list[str] = [
        f"晒肉架【{season}】：{status_parts[0]}；{' -> '.join(action_parts)}。"
    ]

    guard_bits: list[str] = []
    if plan.get("rain_paused") is True:
        guard_bits.append("雨天停晒守卫生效(室外晾晒暂停，仍优先收已熟肉干防烂)")
    if plan.get("defer_until_cookpot") is True:
        guard_bits.append(
            f"木炭({int(plan.get('charcoal_count', 0) or 0)}<{COOKPOT_SAFE_CHARCOAL_THRESHOLD})优先保烹饪锅，暂缓建晒肉架"
        )
    if plan.get("low_hunger_meat_protected") is True:
        guard_bits.append("低饥饿护肉生效(保留生肉立即烹饪充饥，暂不挂架)")
    if plan.get("monster_jerky_warning") is True:
        guard_bits.append("怪物肉干严禁直吃(-3血/-5智)，仅作入锅填充或喂鸟")
    if guard_bits:
        lines.append("守卫提示：" + "；".join(guard_bits) + "。")

    if plan.get("wickerbottom_sanity_priority") is True:
        lines.append(
            "薇克巴顿提示：无法睡帐篷，大肉干(+20血/+15智/+25饥饿，20天保质)为核心回智回血补给，优先晒大肉。"
        )
    elif plan.get("at_target_cap") is True and int(plan.get("recommended_target_racks", target) or target) > target:
        lines.append(
            f"集群已达当前上限({total}/{target}架)；若肉源持续充裕，可将目标扩至{ABUNDANT_MEAT_TARGET_RACKS}架。"
        )

    return lines[:3]


def evaluate_drying_racks(
    obs: Any,
    *,
    camp_fixtures: Any = None,
    season: str | None = None,
    is_raining: bool = False,
    target_racks: int = DEFAULT_TARGET_RACKS,
) -> dict[str, Any]:
    """Evaluate DST drying rack cluster status, jerky ROI loading, and safety guards.

    Pure, deterministic, zero-I/O, zero-mutation function.
    """
    safe_obs = obs if isinstance(obs, dict) else {}
    dead = _is_dead_obs(safe_obs)

    resolved_season = _resolve_season(safe_obs, season)
    rain_paused = _resolve_is_raining(safe_obs, is_raining)
    effective_target_racks = _resolve_target_racks(target_racks)

    inv = _extract_inventory_counts(safe_obs)
    freshness_by_prefab = _extract_freshness_by_prefab(safe_obs)
    hunger_ratio = _extract_hunger_ratio(safe_obs)
    ready_safe_food_count = _count_ready_safe_foods(safe_obs, inv)
    self_is_wicker, team_has_wicker = _detect_wickerbottom(safe_obs)
    wickerbottom_sanity_priority = self_is_wicker or team_has_wicker

    audit = _audit_camp_fixtures(safe_obs, camp_fixtures)
    total_racks = audit["total"]
    ready_ids = audit["ready_ids"]
    empty_ids = audit["empty_ids"]
    drying_ids = audit["drying_ids"]
    unavailable_ids = audit["unavailable_ids"]
    racks = audit["racks"]
    cookpot_built = audit["cookpot_built"]
    birdcage_built = audit["birdcage_built"]

    charcoal_count = inv.get("charcoal", 0)
    defer_until_cookpot = (not cookpot_built) and (charcoal_count < COOKPOT_SAFE_CHARCOAL_THRESHOLD)

    dryable_inventory: dict[str, int] = {
        prefab: inv[prefab]
        for prefab in DRYABLE_MEAT_RANK
        if inv.get(prefab, 0) > 0
    }
    dried_inventory: dict[str, int] = {
        prefab: inv[prefab]
        for prefab in sorted(DRIED_MEAT_PRODUCTS)
        if inv.get(prefab, 0) > 0
    }

    non_monster_dryable_count = sum(
        qty for prefab, qty in dryable_inventory.items() if prefab != "monstermeat"
    )
    recommended_target_racks = (
        ABUNDANT_MEAT_TARGET_RACKS
        if non_monster_dryable_count >= ABUNDANT_MEAT_THRESHOLD
        else DEFAULT_TARGET_RACKS
    )

    warnings: list[str] = []
    notes: list[str] = []
    skipped_meats: list[dict[str, Any]] = []

    if rain_paused:
        warnings.append(
            "当前降雨(rain_paused=True)：室外晒肉架晾晒进度已暂停（春季多雨尤为明显），暂缓挂新肉，但须立即收获已晒好的肉干以防在架上腐烂。"
        )

    wickerbottom_note: str | None = None
    if wickerbottom_sanity_priority:
        wickerbottom_note = (
            "薇克巴顿(Wickerbottom)无法睡帐篷/凉棚，肉干（大肉干 +20血/+15理智/+25饥饿，保质20天；"
            "小肉干 +8血/+10理智/+12.5饥饿）是其核心回智回血补给，优先晾晒大肉(meat)。"
        )
        notes.append(wickerbottom_note)

    # ------------------------------------------------------------------
    # Priority 1: Harvest any already-ready jerky IMMEDIATELY (even in rain or low hunger).
    # ------------------------------------------------------------------
    harvest_actions: list[dict[str, Any]] = []
    rack_lookup = {r["building_id"]: r for r in racks if r.get("building_id")}
    if not dead:
        for bid in ready_ids:
            rack = rack_lookup.get(bid, {})
            product = rack.get("product")
            product_zh = _PRODUCT_LABELS_ZH.get(product, product or "肉干")
            reason = (
                f"雨天也须立即收获已完成的{product_zh}({bid})，防止在架上腐烂浪费"
                if rain_paused
                else f"优先收获已完成的{product_zh}({bid})，释放晒肉架并入包保鲜"
            )
            harvest_actions.append({
                "type": "harvest_rack",
                "building_id": bid,
                "product": product,
                "priority": 1,
                "reason": reason,
            })

    # ------------------------------------------------------------------
    # Priority 2: Load empty racks in strict ROI order (subject to rain & low-hunger guards).
    # ------------------------------------------------------------------
    low_hunger_meat_protected = False
    if (
        not dead
        and hunger_ratio is not None
        and hunger_ratio <= LOW_HUNGER_RATIO_THRESHOLD
        and ready_safe_food_count < MIN_READY_SAFE_FOOD_FOR_LOW_HUNGER
        and dryable_inventory
    ):
        low_hunger_meat_protected = True
        warnings.append(
            f"低饥饿护肉生效(饥饿约{round(hunger_ratio * 100)}%，随身即食安全食物仅{ready_safe_food_count}份)："
            "晾晒需1-2天，保留生肉用于立刻烹饪/充饥，暂不挂上晒肉架。"
        )

    load_actions: list[dict[str, Any]] = []
    monster_freshness = freshness_by_prefab.get("monstermeat")
    monster_about_to_rot = (
        monster_freshness is not None
        and monster_freshness <= NEAR_ROT_FRESHNESS_THRESHOLD
    )

    if not dead and empty_ids and not rain_paused and not low_hunger_meat_protected:
        # Build ranked meat queue according to ROI tiers.
        meat_queue: list[str] = []
        for prefab in DRYABLE_MEAT_RANK:
            qty = dryable_inventory.get(prefab, 0)
            if qty <= 0:
                continue
            if prefab == "monstermeat":
                if birdcage_built and not monster_about_to_rot:
                    skipped_meats.append({
                        "prefab": "monstermeat",
                        "count": qty,
                        "reason": "birdcage_preferred",
                        "detail": "营地已有鸟笼且怪物肉未临近腐烂，优先烤熟喂鸟换蛋或入烹饪锅，不占晒肉架",
                    })
                    continue
            meat_queue.extend([prefab] * qty)

        for bid, prefab in zip(empty_ids, meat_queue):
            info = DRYABLE_MEAT_INFO[prefab]
            if prefab == "monstermeat":
                rot_reason = "临近腐烂应急晒干" if monster_about_to_rot else "营地暂无鸟笼"
                reason = (
                    f"{rot_reason}，将怪物肉挂架({bid})制怪物肉干延长保质期；"
                    "注意怪物肉干不可直接食用(-3血/-5智)，仅作烹饪锅肉类填充"
                )
            else:
                reason = (
                    f"按ROI第{info['roi_tier']}档优先挂{info['label_zh']}({prefab})至{bid}，"
                    f"产出{info['product_zh']}(+{info['health']:g}血/+{info['sanity']:g}智/+{info['hunger']:g}饥饿)"
                )
            load_actions.append({
                "type": "dry_meat",
                "building_id": bid,
                "prefab": prefab,
                "expected_product": info["product"],
                "roi_tier": info["roi_tier"],
                "priority": 2,
                "reason": reason,
            })
    elif not dead and dryable_inventory.get("monstermeat", 0) > 0 and birdcage_built and not monster_about_to_rot:
        skipped_meats.append({
            "prefab": "monstermeat",
            "count": dryable_inventory["monstermeat"],
            "reason": "birdcage_preferred",
            "detail": "营地已有鸟笼且怪物肉未临近腐烂，优先烤熟喂鸟换蛋或入烹饪锅，不占晒肉架",
        })

    # Monster jerky direct-eat safety warning (whenever monstermeat_dried is scheduled, on racks, or carried).
    monster_on_rack = any(
        r.get("product") == "monstermeat_dried" for r in racks
    )
    monster_scheduled = any(
        a.get("expected_product") == "monstermeat_dried" for a in load_actions
    )
    monster_jerky_carried = dried_inventory.get("monstermeat_dried", 0) > 0
    monster_jerky_warning = monster_on_rack or monster_scheduled or monster_jerky_carried
    if monster_jerky_warning:
        warnings.append(
            "警告：怪物肉干(monstermeat_dried)直接食用仍会扣血(-3 HP)扣理智(-5 SAN)，"
            "切勿直接食用，最适合作为烹饪锅肉类填充物（肉丸/饺子/培根煎蛋/蜜汁火腿）或喂笼中鸟。"
        )

    # ------------------------------------------------------------------
    # Priority 3: Build more racks up to target cap (never blocking cookpot charcoal).
    # ------------------------------------------------------------------
    raw_build_deficit = max(0, effective_target_racks - total_racks)
    at_target_cap = total_racks >= effective_target_racks
    craftable_racks_now, missing_for_next_rack = _compute_craftability(inv)

    build_deficit = 0 if (dead or defer_until_cookpot) else raw_build_deficit
    build_actions: list[dict[str, Any]] = []

    if defer_until_cookpot and raw_build_deficit > 0:
        warnings.append(
            f"烹饪锅(cookpot)尚未建成且木炭不足({charcoal_count}<{COOKPOT_SAFE_CHARCOAL_THRESHOLD}，"
            f"锅需{COOKPOT_CHARCOAL_COST}+晒肉架需{MEATRACK_RECIPE['charcoal']})，暂缓建造晒肉架以免卡烹饪锅进度。"
        )
    elif build_deficit > 0:
        build_actions.append({
            "type": "structure",
            "prefab": "meatrack",
            "count": build_deficit,
            "recipe": dict(MEATRACK_RECIPE),
            "craftable_now": craftable_racks_now,
            "missing_ingredients": dict(missing_for_next_rack),
            "priority": 3,
            "reason": (
                f"当前晒肉架 {total_racks}/{effective_target_racks} 架，补建 {build_deficit} 架"
                f"（配方：树枝×3、木炭×2、绳子×3）"
            ),
        })
    elif at_target_cap and total_racks > 0:
        notes.append(f"晒肉架集群已达目标上限({total_racks}/{effective_target_racks}架)，停止继续扩建。")

    # Unified strictly prioritized action list: harvest > load > build.
    priority_actions: list[dict[str, Any]] = [
        *harvest_actions,
        *load_actions,
        *build_actions,
    ]
    if harvest_actions:
        top_priority = "harvest_ready_jerky"
    elif load_actions:
        top_priority = "load_empty_racks"
    elif build_actions:
        top_priority = "build_more_racks"
    else:
        top_priority = "idle"

    plan: dict[str, Any] = {
        "season": resolved_season,
        "is_raining": rain_paused,
        "rain_paused": rain_paused,
        "total": total_racks,
        "ready_ids": ready_ids,
        "empty_ids": empty_ids,
        "drying_ids": drying_ids,
        "unavailable_ids": unavailable_ids,
        "racks": racks,
        "target_racks": effective_target_racks,
        "recommended_target_racks": recommended_target_racks,
        "at_target_cap": at_target_cap,
        "build_deficit": build_deficit,
        "raw_build_deficit": raw_build_deficit,
        "cookpot_built": cookpot_built,
        "birdcage_built": birdcage_built,
        "charcoal_count": charcoal_count,
        "defer_until_cookpot": defer_until_cookpot,
        "meatrack_recipe": dict(MEATRACK_RECIPE),
        "craftable_racks_now": craftable_racks_now,
        "missing_for_next_rack": missing_for_next_rack,
        "dryable_inventory": dryable_inventory,
        "dried_inventory": dried_inventory,
        "low_hunger_meat_protected": low_hunger_meat_protected,
        "hunger_ratio": hunger_ratio,
        "wickerbottom_sanity_priority": wickerbottom_sanity_priority,
        "wickerbottom_note": wickerbottom_note,
        "monster_jerky_warning": monster_jerky_warning,
        "top_priority": top_priority,
        "harvest_actions": harvest_actions,
        "load_actions": load_actions,
        "build_actions": build_actions,
        "priority_actions": priority_actions,
        "skipped_meats": skipped_meats,
        "warnings": warnings,
        "notes": notes,
        "summary_lines": [],
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_drying_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese drying rack summary from ``evaluate_drying_racks``."""
    if not isinstance(plan, dict) or not plan:
        return "晒肉架【未知季节】：暂无有效晒肉架规划数据。"
    existing = plan.get("summary_lines")
    if isinstance(existing, list):
        clean = [s.strip() for s in existing if isinstance(s, str) and s.strip()]
        if clean:
            return "\n".join(clean[:3])
    return "\n".join(_build_summary_lines(plan)[:3])


__all__ = [
    "MEATRACK_RECIPE",
    "COOKPOT_CHARCOAL_COST",
    "COOKPOT_SAFE_CHARCOAL_THRESHOLD",
    "DEFAULT_TARGET_RACKS",
    "ABUNDANT_MEAT_TARGET_RACKS",
    "MAX_TARGET_RACKS",
    "ABUNDANT_MEAT_THRESHOLD",
    "LOW_HUNGER_RATIO_THRESHOLD",
    "NEAR_ROT_FRESHNESS_THRESHOLD",
    "PRIORITY_ORDER",
    "DRYABLE_MEAT_INFO",
    "DRYABLE_MEAT_RANK",
    "DRIED_MEAT_PRODUCTS",
    "READY_SAFE_FOOD_PREFABS",
    "evaluate_drying_racks",
    "format_drying_brief",
]
