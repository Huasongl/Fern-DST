"""Pure Wickerbottom book & Wendy/Abigail synergy strategist for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation module that
unlocks DST-Buddy's default duo superpowers (``buddy1 = Wendy``,
``buddy2 = Wickerbottom``) with strict safety guards:

1. Wickerbottom Magic Books (``WICKER_BOOKS``):
   - ``book_horticulture`` and its upgrade (-33 sanity, up to 10 or 15
     plants). Check actual growth candidates, especially in winter.
   - ``book_silviculture`` (sanity -33, grows trees/saplings; blocked in
     winter).
   - ``book_birds`` (sanity -50, summons birds; only away from camp or when
     feathers/morsels/eggs are needed; warns ``sanity_heavy``).
   - ``book_sleep`` (sanity -33, emergency crowd-control sleep for nearby
     hostile mobs; allowed when enemies target Wickerbottom).
   - ``book_tentacles`` (sanity -50, NEVER read within 40 units of
     ``camp_anchor`` because tentacles permanently trap camp).
   - Strict Sanity Floor Guard: NEVER recommends reading ANY book if
     ``current_sanity - book_cost <= 0.25 * sanity_max``, if enemies are
     targeting Wickerbottom (except ``book_sleep``), or if
     ``character != "wickerbottom"``.
   - Tracks ``papyrus`` craftability (``4 reeds -> 1 papyrus``) and
     ``bookstation`` durability repair hints (``durability < 0.30``).

2. Wendy & Abigail Synergy (``evaluate_wendy_abigail``):
   - Inspects ``abigail_flower`` presence, Abigail summon/charge state,
     Wendy health, camp proximity, and nearby entities.
   - Stance policy (``soothe`` vs ``rile``):
     * ``soothe`` (defensive — default & mandatory): whenever near neutral
       mobs (``beefalo``, ``pigman``, ``bunnyman``, ``tallbird``, ``catcoon``),
       doing peaceful work near ``camp_anchor``, or when Wendy health ``< 50%``.
     * ``rile`` (aggressive): ONLY when actively clearing safe swarm targets
       (``spider``, ``spider_warrior``, ``bee``, ``killerbee``, ``frog``,
       ``mosquito``) AND Wendy health ``>= 60%`` AND no neutral herds nearby.
   - ``sisturn`` synergy: checks camp fixtures for ``sisturn``; if built,
     ``petals >= 4`` in inventory, and not full, recommends filling ``sisturn``
     for free camp sanity aura (+25/min for Wendy + boosts Abigail, supporting
     camp sanity economy).
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Constants & Domain Knowledge Tables
# ---------------------------------------------------------------------------

SANITY_FLOOR_RATIO: float = 0.25
TENTACLES_MIN_CAMP_DISTANCE: float = 40.0
BIRDS_AWAY_CAMP_DISTANCE: float = 25.0
BOOKSTATION_REPAIR_THRESHOLD: float = 0.30
REEDS_PER_PAPYRUS: int = 4

WICKER_SANITY_MAX_DEFAULT: float = 250.0
WENDY_SANITY_MAX_DEFAULT: float = 200.0
DEFAULT_SANITY_MAX: float = 200.0
DEFAULT_HEALTH_MAX: float = 150.0

WENDY_SOOTHE_HEALTH_RATIO: float = 0.50
WENDY_RILE_MIN_HEALTH_RATIO: float = 0.60
SISTURN_PETALS_REQUIRED: int = 4
SISTURN_SANITY_AURA_PER_MIN: float = 25.0

ENEMY_TARGET_DISTANCE: float = 20.0
NEUTRAL_MOB_DISTANCE: float = 24.0
SWARM_ENGAGE_DISTANCE: float = 20.0
CAMP_PEACEFUL_DISTANCE: float = 24.0

WICKER_BOOKS: dict[str, dict[str, Any]] = {
    "book_horticulture": {
        "prefab": "book_horticulture",
        "label": "实用园艺学",
        "sanity_cost": 33,
        "max_targets": 10,
        "category": "horticulture",
        "allow_under_attack": False,
        "min_camp_distance": None,
        "winter_blocked": False,
        "warnings": (),
        "description": "催长最多10株适用作物或移植植物，按现场生长状态核实",
    },
    "book_horticulture_upgraded": {
        "prefab": "book_horticulture_upgraded",
        "label": "实用园艺学·进阶",
        "sanity_cost": 33,
        "max_targets": 15,
        "category": "horticulture",
        "allow_under_attack": False,
        "min_camp_distance": None,
        "winter_blocked": False,
        "warnings": (),
        "description": "催长最多15株适用作物或移植植物，按现场生长状态核实",
    },
    "book_silviculture": {
        "prefab": "book_silviculture",
        "label": "应用造林学",
        "sanity_cost": 33,
        "max_targets": 10,
        "category": "silviculture",
        "allow_under_attack": False,
        "min_camp_distance": None,
        "winter_blocked": True,
        "warnings": (),
        "description": "加速附近树木与树苗生长（冬季无效）",
    },
    "book_birds": {
        "prefab": "book_birds",
        "label": "世界上的鸟类",
        "sanity_cost": 50,
        "max_targets": None,
        "category": "birds",
        "allow_under_attack": False,
        "min_camp_distance": BIRDS_AWAY_CAMP_DISTANCE,
        "winter_blocked": False,
        "warnings": ("sanity_heavy",),
        "description": "召唤鸟群获取羽毛/小肉/鸟蛋（高耗理智，仅在远离营地或确有需求时阅读）",
    },
    "book_sleep": {
        "prefab": "book_sleep",
        "label": "睡前故事",
        "sanity_cost": 33,
        "max_targets": None,
        "category": "crowd_control",
        "allow_under_attack": True,
        "min_camp_distance": None,
        "winter_blocked": False,
        "warnings": (),
        "description": "紧急催眠附近敌对生物控场脱险",
    },
    "book_tentacles": {
        "prefab": "book_tentacles",
        "label": "触手之上",
        "sanity_cost": 50,
        "max_targets": None,
        "category": "combat_trap",
        "allow_under_attack": False,
        "min_camp_distance": TENTACLES_MIN_CAMP_DISTANCE,
        "winter_blocked": False,
        "warnings": ("camp_hazard", "sanity_heavy"),
        "description": "召唤沼泽触手陷阱（严禁距营地40格内阅读，触手会永久封死营地）",
    },
}

NEUTRAL_MOB_PREFABS: frozenset[str] = frozenset(
    {
        "beefalo",
        "babybeefalo",
        "pigman",
        "pigguard",
        "bunnyman",
        "tallbird",
        "smallbird",
        "teenbird",
        "catcoon",
    }
)

SAFE_SWARM_PREFABS: frozenset[str] = frozenset(
    {
        "spider",
        "spider_warrior",
        "bee",
        "killerbee",
        "frog",
        "mosquito",
    }
)

HORTICULTURE_BUSH_PREFABS: frozenset[str] = frozenset(
    {
        "berrybush",
        "berrybush2",
        "berrybush_juicy",
        "grass",
        "rock_avocado_bush",
        "bananabush",
        "monkeytail",
        "slow_farmplot",
        "fast_farmplot",
    }
)

SILVICULTURE_PREFABS: frozenset[str] = frozenset(
    {
        "evergreen",
        "evergreen_sparse",
        "deciduoustree",
        "twiggytree",
        "sapling",
        "sapling_moon",
        "pinecone_sapling",
        "acorn_sapling",
        "twiggy_nut_sapling",
        "lumpy_sapling",
        "moon_tree",
        "palmconetree",
        "marsh_tree",
    }
)

CAMP_STRUCTURE_PREFABS: frozenset[str] = frozenset(
    {
        "firepit",
        "coldfirepit",
        "cookpot",
        "icebox",
        "saltbox",
        "treasurechest",
        "dragonflychest",
        "researchlab",
        "researchlab2",
        "bookstation",
        "sisturn",
        "tent",
        "siestaleanhut",
    }
)

BIRD_NEED_KEYWORDS: frozenset[str] = frozenset(
    {
        "feather",
        "feathers",
        "feather_crow",
        "feather_robin",
        "feather_robin_winter",
        "feather_canary",
        "smallmeat",
        "morsel",
        "morsels",
        "bird_egg",
        "egg",
        "eggs",
    }
)

TENTACLE_TRAP_TARGETS: frozenset[str] = frozenset(
    {
        "spiderden",
        "spiderqueen",
        "mermhouse",
        "merm",
        "houndmound",
        "walrus_camp",
        "deerclops",
        "bearger",
        "moose",
        "dragonfly",
        "beequeen",
        "beequeenhive",
        "klaus",
        "toadstool",
    }
)

REEDS_PREFABS: tuple[str, ...] = ("cutreeds", "reeds")


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers
# ---------------------------------------------------------------------------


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
        name = _norm_str(key)
        qty = _pos_int(val)
        if name and qty > 0:
            out[name] = out.get(name, 0) + qty
    return out


def _extract_xy(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        if _num(raw[0]) and _num(raw[1]):
            return (float(raw[0]), float(raw[1]))
        return None
    if isinstance(raw, dict):
        if _num(raw.get("x")) and _num(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        if _num(raw.get("x")) and _num(raw.get("y")):
            return (float(raw["x"]), float(raw["y"]))
        for nested_key in ("pos", "position", "center", "anchor"):
            if nested_key in raw:
                xy = _extract_xy(raw[nested_key])
                if xy is not None:
                    return xy
    return None


def _distance_2d(a: tuple[float, float] | None, b: tuple[float, float] | None) -> float | None:
    if a is None or b is None:
        return None
    return round(math.hypot(a[0] - b[0], a[1] - b[1]), 2)


def _resolve_character(obs: dict[str, Any]) -> str:
    buddy = _as_dict(obs.get("buddy"))
    for candidate in (
        buddy.get("prefab"),
        buddy.get("character"),
        obs.get("character"),
        obs.get("prefab"),
    ):
        cleaned = _norm_str(candidate)
        if cleaned:
            return cleaned
    return "default"


def _resolve_season(
    obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
    explicit_season: Any = None,
) -> str | None:
    direct = _norm_str(explicit_season)
    if direct:
        return direct
    for src in (obs, _as_dict(peer_obs)):
        world = _as_dict(src.get("world"))
        s = _norm_str(world.get("season"))
        if s:
            return s
    return None


def _resolve_camp_distance(
    obs: dict[str, Any],
    camp_anchor: Any = None,
) -> float | None:
    buddy = _as_dict(obs.get("buddy"))
    buddy_xy = _extract_xy(buddy) or _extract_xy(obs.get("pos")) or _extract_xy(obs.get("position"))

    anchor_xy = _extract_xy(camp_anchor)
    if anchor_xy is None:
        anchor_xy = _extract_xy(obs.get("camp_anchor"))
    if anchor_xy is None:
        places = _as_dict(obs.get("places"))
        anchor_xy = _extract_xy(places.get("camp")) or _extract_xy(places.get("base"))

    if buddy_xy is not None and anchor_xy is not None:
        return _distance_2d(buddy_xy, anchor_xy)

    for raw_dist in (buddy.get("camp_distance"), obs.get("camp_distance")):
        if _num(raw_dist) and float(raw_dist) >= 0.0:
            return round(float(raw_dist), 2)
    return None


def _extract_durability_ratio(item: dict[str, Any]) -> float | None:
    for key in ("durability", "uses_ratio", "finiteuses", "condition"):
        val = item.get(key)
        if _num(val):
            fv = float(val)
            if 0.0 <= fv <= 1.0:
                return round(fv, 4)
            if 1.0 < fv <= 100.0:
                return round(fv / 100.0, 4)
    for key in ("percent", "durability_percent"):
        val = item.get(key)
        if _num(val):
            fv = float(val)
            if 0.0 <= fv <= 1.0:
                return round(fv, 4)
            if 1.0 < fv <= 100.0:
                return round(fv / 100.0, 4)
    uses = item.get("uses")
    max_uses = item.get("max_uses")
    if _num(uses) and _num(max_uses) and float(max_uses) > 0.0:
        ratio = max(0.0, min(1.0, float(uses) / float(max_uses)))
        return round(ratio, 4)
    return None


def _collect_item_records(obs: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    buddy = _as_dict(obs.get("buddy"))

    def _ingest(raw: Any) -> None:
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict):
                    prefab = _norm_str(entry.get("prefab") or entry.get("name"))
                    if prefab:
                        records.append({"prefab": prefab, "raw": entry})
                elif isinstance(entry, str):
                    prefab = _norm_str(entry)
                    if prefab:
                        records.append({"prefab": prefab, "raw": {"prefab": prefab}})
        elif isinstance(raw, dict):
            for slot_key, entry in raw.items():
                if isinstance(entry, dict):
                    prefab = _norm_str(entry.get("prefab") or entry.get("name") or slot_key)
                    if prefab:
                        records.append({"prefab": prefab, "raw": entry})
                elif isinstance(entry, str):
                    prefab = _norm_str(entry)
                    if prefab:
                        records.append({"prefab": prefab, "raw": {"prefab": prefab}})

    _ingest(obs.get("equipment"))
    _ingest(obs.get("items"))
    _ingest(obs.get("books"))
    _ingest(obs.get("inventory_items"))
    _ingest(buddy.get("equipped"))
    _ingest(buddy.get("equipment"))
    _ingest(buddy.get("items"))
    _ingest(buddy.get("books"))
    return records


def _collect_fixtures(
    obs: dict[str, Any],
    camp_fixtures: Any = None,
) -> tuple[set[str], dict[str, list[dict[str, Any]]]]:
    """Collect observed camp fixture prefabs and their raw detail dicts."""
    found: set[str] = set()
    details: dict[str, list[dict[str, Any]]] = {}

    def _add(entry: Any, *, require_observed: bool = False) -> None:
        if isinstance(entry, str):
            prefab = _norm_str(entry)
            if prefab:
                found.add(prefab)
            return
        if not isinstance(entry, dict):
            return
        prefab = _norm_str(entry.get("prefab") or entry.get("name"))
        if not prefab:
            return
        status = _norm_str(entry.get("status"))
        if require_observed and status is not None and status not in ("observed", "present", "built", "ready"):
            return
        if status in ("missing", "unverified", "planned", "destroyed", "burned"):
            return
        if entry.get("available") is False or entry.get("present") is False or entry.get("built") is False:
            return
        found.add(prefab)
        details.setdefault(prefab, []).append(entry)

    if isinstance(camp_fixtures, (list, tuple, set, frozenset)):
        for item in camp_fixtures:
            _add(item)
    elif isinstance(camp_fixtures, dict):
        for list_key in ("buildings", "fixtures"):
            if isinstance(camp_fixtures.get(list_key), (list, tuple)):
                for item in camp_fixtures[list_key]:
                    _add(item)
        for key, val in camp_fixtures.items():
            if key in ("buildings", "fixtures", "sisturn_full", "bookstation_books"):
                continue
            prefab = _norm_str(key)
            if not prefab:
                continue
            if val is True or (_num(val) and float(val) > 0):
                found.add(prefab)
            elif isinstance(val, dict):
                merged = dict(val)
                merged.setdefault("prefab", prefab)
                _add(merged)

    places = _as_dict(obs.get("places"))
    for row in _as_list(places.get("buildings")):
        _add(row, require_observed=True)

    camp_work = _as_dict(obs.get("camp_work"))
    for row in _as_list(camp_work.get("fixtures")):
        _add(row)

    for row in _as_list(obs.get("containers")):
        _add(row)

    for row in _as_list(obs.get("nearby")):
        if isinstance(row, dict):
            prefab = _norm_str(row.get("prefab") or row.get("name"))
            if prefab in ("bookstation", "sisturn", "birdcage") or prefab in CAMP_STRUCTURE_PREFABS:
                _add(row)
        elif isinstance(row, str):
            prefab = _norm_str(row)
            if prefab in ("bookstation", "sisturn", "birdcage") or prefab in CAMP_STRUCTURE_PREFABS:
                found.add(prefab)

    return found, details


def _extract_entities(obs: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in keys:
        raw = obs.get(key)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if isinstance(item, str):
                prefab = _norm_str(item)
                if prefab:
                    out.append({"prefab": prefab, "distance": None, "raw": {}})
            elif isinstance(item, dict):
                prefab = _norm_str(item.get("prefab") or item.get("name") or item.get("type"))
                if not prefab:
                    continue
                raw_dist = item.get("distance", item.get("dist"))
                dist = float(raw_dist) if _num(raw_dist) and float(raw_dist) >= 0.0 else None
                out.append({"prefab": prefab, "distance": dist, "raw": item})
    return out


def _detect_targeting_enemies(obs: dict[str, Any], character: str) -> tuple[bool, list[dict[str, Any]]]:
    """Detect active hostile enemies targeting or threatening the buddy."""
    buddy = _as_dict(obs.get("buddy"))
    buddy_guid = buddy.get("guid")
    targeting: list[dict[str, Any]] = []

    if obs.get("escape"):
        targeting.append({"prefab": "active_threat", "distance": None, "targeting_self": True})

    for ent in _extract_entities(obs, "enemies", "hostiles"):
        raw = ent["raw"]
        if raw.get("hostile") is False:
            continue
        explicit_target = raw.get("targeting_buddy")
        if explicit_target is None:
            explicit_target = raw.get("targeting_self")
        target_field = raw.get("target")
        is_target = (
            explicit_target is True
            or raw.get("targeting") is True
            or (
                target_field is not None
                and target_field in ("self", "buddy", character, buddy_guid)
            )
        )
        dist = ent["distance"]
        if explicit_target is False and not is_target:
            if dist is not None and dist <= 8.0:
                targeting.append({"prefab": ent["prefab"], "distance": dist, "targeting_self": False})
            continue
        if is_target or dist is None or dist <= ENEMY_TARGET_DISTANCE:
            targeting.append({"prefab": ent["prefab"], "distance": dist, "targeting_self": True})

    for ent in _extract_entities(obs, "nearby"):
        raw = ent["raw"]
        explicit_target = raw.get("targeting_buddy") is True or raw.get("targeting_self") is True
        if explicit_target and raw.get("hostile") is not False:
            targeting.append({"prefab": ent["prefab"], "distance": ent["distance"], "targeting_self": True})

    return bool(targeting), targeting


def _is_vital_dead(buddy: dict[str, Any]) -> bool:
    if buddy.get("dead") is True:
        return True
    h = buddy.get("health")
    return _num(h) and float(h) <= 0.0


def _compute_ratio(
    val: Any,
    val_max: Any,
    *,
    default_max: float | None = None,
) -> tuple[float | None, float | None, float | None]:
    """Return ``(current, max_val, ratio)`` safely without mutation."""
    if not _num(val):
        return None, None, None
    cur = float(val)
    if val_max is None:
        if default_max is not None and default_max > 0.0:
            denom = float(default_max)
        else:
            return cur, None, None
    elif _num(val_max) and float(val_max) > 0.0:
        denom = float(val_max)
    else:
        return cur, None, None
    ratio = round(max(0.0, min(1.0, cur / denom)), 4)
    return cur, denom, ratio


# ---------------------------------------------------------------------------
# 1. Wickerbottom Magic Books Strategist
# ---------------------------------------------------------------------------


def _inspect_carried_books(
    obs: dict[str, Any],
    inv: dict[str, int],
) -> dict[str, dict[str, Any]]:
    books: dict[str, dict[str, Any]] = {}

    for prefab, count in inv.items():
        if prefab in WICKER_BOOKS:
            books[prefab] = {
                "prefab": prefab,
                "count": count,
                "durability": None,
            }

    for rec in _collect_item_records(obs):
        prefab = rec["prefab"]
        if prefab not in WICKER_BOOKS:
            continue
        dur = _extract_durability_ratio(rec["raw"])
        if prefab not in books:
            books[prefab] = {
                "prefab": prefab,
                "count": 1,
                "durability": dur,
            }
        elif dur is not None:
            prev = books[prefab]["durability"]
            books[prefab]["durability"] = dur if prev is None else min(prev, dur)

    return books


def _count_plant_targets(
    obs: dict[str, Any],
    farm_plants: Any,
) -> tuple[int, int, int]:
    """Return ``(growing_crops, unripe_bushes, silviculture_targets)``."""
    explicit_farm = _pos_int(farm_plants)
    farm_dict = _as_dict(obs.get("farm"))
    obs_farm = _pos_int(farm_dict.get("plants"))
    growing_crops = max(explicit_farm, obs_farm)

    nearby_crop_count = 0
    unripe_bushes = 0
    silviculture_targets = 0

    for ent in _extract_entities(obs, "nearby", "plants"):
        prefab = ent["prefab"]
        raw = ent["raw"]
        if raw.get("burnt") is True or raw.get("stump") is True or raw.get("withered") is True:
            continue
        if prefab.startswith("farm_plant_"):
            if raw.get("ripe") is not True and raw.get("pickable") is not True:
                nearby_crop_count += 1
        elif prefab in HORTICULTURE_BUSH_PREFABS:
            if (
                raw.get("pickable") is False
                or raw.get("ripe") is False
                or raw.get("empty") is True
                or raw.get("growing") is True
                or _norm_str(raw.get("state")) in ("growing", "empty", "unripe", "barren")
            ):
                unripe_bushes += 1
        elif prefab in SILVICULTURE_PREFABS:
            if raw.get("full_grown") is not True:
                silviculture_targets += 1

    growing_crops = max(growing_crops, nearby_crop_count)
    return growing_crops, unripe_bushes, silviculture_targets


def _detect_birds_needed(obs: dict[str, Any]) -> bool:
    needs = obs.get("needs")
    if isinstance(needs, (list, tuple, set)):
        for item in needs:
            name = _norm_str(item)
            if name and name in BIRD_NEED_KEYWORDS:
                return True
    elif isinstance(needs, dict):
        for key, val in needs.items():
            name = _norm_str(key)
            if name and name in BIRD_NEED_KEYWORDS and bool(val):
                return True
    for flag in ("need_feathers", "need_morsels", "need_eggs", "need_birds"):
        if obs.get(flag) is True:
            return True
    return False


def _detect_tentacle_targets(obs: dict[str, Any]) -> list[str]:
    targets: list[str] = []
    for ent in _extract_entities(obs, "nearby", "enemies"):
        if ent["prefab"] in TENTACLE_TRAP_TARGETS:
            targets.append(ent["prefab"])
    return sorted(set(targets))


def evaluate_wicker_books(
    obs: dict[str, Any] | None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    farm_plants: int = 0,
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate Wickerbottom's magic books, sanity floor, papyrus & bookstation."""
    safe_obs = _as_dict(obs)
    buddy = _as_dict(safe_obs.get("buddy"))
    character = _resolve_character(safe_obs)
    is_wicker = character == "wickerbottom"
    dead = _is_vital_dead(buddy)
    resolved_season = _resolve_season(safe_obs, explicit_season=season)
    is_winter = resolved_season == "winter"

    inv = _clean_inventory(buddy.get("inventory"))
    carried_books = _inspect_carried_books(safe_obs, inv)
    fixtures, _ = _collect_fixtures(safe_obs, camp_fixtures)
    camp_distance = _resolve_camp_distance(safe_obs, camp_anchor)

    sanity_cur, sanity_max, sanity_ratio = _compute_ratio(
        buddy.get("sanity"),
        buddy.get("sanity_max"),
        default_max=WICKER_SANITY_MAX_DEFAULT if is_wicker else DEFAULT_SANITY_MAX,
    )
    sanity_floor = (
        round(SANITY_FLOOR_RATIO * sanity_max, 2)
        if sanity_max is not None
        else None
    )

    under_attack, targeting_enemies = _detect_targeting_enemies(safe_obs, character)
    growing_crops, unripe_bushes, silviculture_targets = _count_plant_targets(safe_obs, farm_plants)
    garden = _as_dict(_as_dict(safe_obs.get("library")).get("garden"))
    horticulture_targets = garden.get("candidates")
    if type(horticulture_targets) is not int:
        horticulture_targets = growing_crops + unripe_bushes
    birds_needed = _detect_birds_needed(safe_obs)
    tentacle_targets = _detect_tentacle_targets(safe_obs)

    # Papyrus craftability (4 reeds -> 1 papyrus)
    reeds_count = sum(inv.get(p, 0) for p in REEDS_PREFABS)
    papyrus_count = inv.get("papyrus", 0)
    craftable_papyrus = reeds_count // REEDS_PER_PAPYRUS
    reeds_short = 0 if craftable_papyrus > 0 else (REEDS_PER_PAPYRUS - reeds_count)
    papyrus_hint: str | None = None
    if is_wicker and craftable_papyrus > 0:
        papyrus_hint = (
            f"随身携带{reeds_count}根芦苇，可合成{craftable_papyrus}张莎草纸(papyrus)"
            f"（4芦苇→1莎草纸，当前库存{papyrus_count}张）。"
        )
    papyrus_status: dict[str, Any] = {
        "papyrus_count": papyrus_count,
        "reeds_count": reeds_count,
        "reeds_per_papyrus": REEDS_PER_PAPYRUS,
        "craftable_papyrus": craftable_papyrus,
        "can_craft": craftable_papyrus > 0,
        "reeds_needed_for_next": reeds_short,
        "hint": papyrus_hint,
    }

    # Bookstation durability repair tracking (durability < 0.30)
    has_bookstation = "bookstation" in fixtures
    low_durability_books: list[dict[str, Any]] = []
    for prefab in sorted(carried_books.keys()):
        info = carried_books[prefab]
        dur = info.get("durability")
        if dur is not None and dur < BOOKSTATION_REPAIR_THRESHOLD:
            low_durability_books.append(
                {
                    "prefab": prefab,
                    "label": WICKER_BOOKS[prefab]["label"],
                    "durability": dur,
                }
            )
    repair_needed = len(low_durability_books) > 0
    repair_hint: str | None = None
    if repair_needed:
        names = "、".join(
            f"{b['label']}({round(b['durability'] * 100)}%)"
            for b in low_durability_books
        )
        if has_bookstation:
            repair_hint = (
                f"低耐久魔法书[{names}]低于30%，请放入营地书架(bookstation)免费修复耐久。"
            )
        else:
            repair_hint = (
                f"低耐久魔法书[{names}]低于30%，建议在营地建造书架(bookstation)进行耐久修复。"
            )
    bookstation_status: dict[str, Any] = {
        "has_bookstation": has_bookstation,
        "repair_threshold": BOOKSTATION_REPAIR_THRESHOLD,
        "low_durability_books": low_durability_books,
        "repair_needed": repair_needed,
        "hint": repair_hint,
    }

    # Evaluate each carried book against all strict guards
    book_evaluations: dict[str, dict[str, Any]] = {}
    blocked_books: list[dict[str, Any]] = []
    eligible_candidates: list[tuple[int, str, dict[str, Any]]] = []

    camp_anchor_known = (
        _extract_xy(camp_anchor) is not None
        or _extract_xy(safe_obs.get("camp_anchor")) is not None
        or _extract_xy(_as_dict(safe_obs.get("places")).get("camp")) is not None
        or camp_distance is not None
    )
    near_camp_structures = any(
        ent["prefab"] in CAMP_STRUCTURE_PREFABS
        and (ent["distance"] is None or ent["distance"] < TENTACLES_MIN_CAMP_DISTANCE)
        for ent in _extract_entities(safe_obs, "nearby")
    )

    for prefab in sorted(carried_books.keys()):
        spec = WICKER_BOOKS[prefab]
        cost = int(spec["sanity_cost"])
        post_sanity = round(sanity_cur - cost, 2) if sanity_cur is not None else None
        post_ratio = (
            round(post_sanity / sanity_max, 4)
            if post_sanity is not None and sanity_max is not None and sanity_max > 0
            else None
        )
        warnings = list(spec["warnings"])
        allowed = True
        recommended = False
        reason_code = "ready"
        reason = ""

        # Gate 1: Character must be Wickerbottom
        if not is_wicker:
            allowed = False
            reason_code = "not_wickerbottom"
            reason = f"当前角色为{character}，非薇克巴顿无法阅读《{spec['label']}》。"
        # Gate 2: Must be alive
        elif dead:
            allowed = False
            reason_code = "dead"
            reason = "角色已阵亡，无法阅读魔法书。"
        # Gate 3: Strict Sanity Floor Guard (post-read sanity must be strictly > 25% max)
        elif sanity_cur is None or sanity_max is None or sanity_floor is None:
            allowed = False
            reason_code = "sanity_unknown"
            reason = "理智值未核实，触发理智底线保护，禁止阅读魔法书。"
        elif post_sanity is not None and post_sanity <= sanity_floor:
            allowed = False
            reason_code = "sanity_floor_guard"
            reason = (
                f"理智底线拦截：阅读《{spec['label']}》(-{cost})后理智将降至"
                f"{post_sanity:g}/{sanity_max:g}（≤25%影怪警戒线{sanity_floor:g}），禁止阅读。"
            )
            if "sanity_floor_blocked" not in warnings:
                warnings.append("sanity_floor_blocked")
        # Gate 4: Enemies targeting Wickerbottom (only book_sleep permitted)
        elif under_attack and not spec["allow_under_attack"]:
            allowed = False
            reason_code = "under_attack"
            reason = (
                f"敌对目标正在锁定薇克巴顿，禁止阅读非控场书《{spec['label']}》"
                "（仅紧急允许《睡前故事》）。"
            )
        # Gate 5: Book-specific safety & context guards
        elif prefab == "book_tentacles":
            if camp_distance is not None and camp_distance < TENTACLES_MIN_CAMP_DISTANCE:
                allowed = False
                reason_code = "too_close_to_camp"
                reason = (
                    f"营地禁区拦截：距营地仅{camp_distance:g}格（<40格），"
                    "严禁阅读《触手之上》，触手会永久封死营地！"
                )
            elif near_camp_structures and (camp_distance is None or camp_distance < TENTACLES_MIN_CAMP_DISTANCE):
                allowed = False
                reason_code = "too_close_to_camp"
                reason = "附近存在营地建筑，严禁在营地周边40格内阅读《触手之上》！"
            elif camp_distance is None:
                allowed = False
                reason_code = "camp_distance_unknown"
                reason = (
                    "无法核实与营地距离是否≥40格，出于基地安全禁止阅读《触手之上》"
                    + ("（已设置营地锚点但当前坐标未知）。" if camp_anchor_known else "。")
                )
            else:
                if tentacle_targets:
                    recommended = True
                    reason_code = "combat_trap_away_from_camp"
                    reason = (
                        f"距营地{camp_distance:g}格(≥40格)且发现高危巢穴/目标"
                        f"({','.join(tentacle_targets)})，可布设触手陷阱（注意高耗理智）。"
                    )
                    eligible_candidates.append((40, prefab, {"targets": tentacle_targets}))
                else:
                    reason_code = "no_tentacle_target"
                    reason = (
                        f"距营地{camp_distance:g}格安全距离外，但附近无明确高危陷阱目标，暂不消耗50理智阅读《触手之上》。"
                    )
        elif prefab in ("book_horticulture", "book_horticulture_upgraded"):
            if garden.get("settling"):
                allowed = False
                reason_code = "growth_pending"
                reason = "上次催长仍在生效，复查植株变化。"
            elif is_winter and "candidates" not in garden:
                allowed = False
                reason_code = "winter_no_growth"
                reason = f"缺少冬季生长状态，先复查《{spec['label']}》的目标。"
            elif horticulture_targets <= 0:
                reason_code = "no_horticulture_targets"
                reason = f"附近无在田生长作物或未成熟浆果丛，暂不阅读《{spec['label']}》。"
            else:
                recommended = True
                reason_code = "grow_horticulture"
                max_t = int(spec["max_targets"])
                eff_targets = min(horticulture_targets, max_t)
                reason = (
                    f"附近检测到{horticulture_targets}株候选植株，"
                    f"阅读《{spec['label']}》可催熟{eff_targets}株（耗理智{cost}，读后剩余{post_sanity:g}）。"
                )
                # Prefer basic horticulture for <=10 targets,
                # upgraded horticulture for >=11 targets (covers up to 15).
                if prefab == "book_horticulture_upgraded":
                    prio = 18 if horticulture_targets >= 11 else 24
                else:
                    prio = 20 if horticulture_targets <= 10 else 22
                eligible_candidates.append((prio, prefab, {"target_count": eff_targets}))
        elif prefab == "book_silviculture":
            if is_winter:
                allowed = False
                reason_code = "winter_no_growth"
                reason = "冬季树木/树苗生长受限，暂不阅读《应用造林学》。"
            elif silviculture_targets <= 0:
                reason_code = "no_silviculture_targets"
                reason = "附近无可催熟的树木或树苗，暂不阅读《应用造林学》。"
            else:
                recommended = True
                reason_code = "grow_silviculture"
                reason = (
                    f"检测到{silviculture_targets}棵树木/树苗，可阅读《应用造林学》催长"
                    f"（耗理智{cost}，读后剩余{post_sanity:g}）。"
                )
                eligible_candidates.append((28, prefab, {"target_count": silviculture_targets}))
        elif prefab == "book_birds":
            away_from_camp = camp_distance is not None and camp_distance >= BIRDS_AWAY_CAMP_DISTANCE
            if not away_from_camp and not birds_needed:
                allowed = False
                reason_code = "birds_near_camp_unneeded"
                reason = (
                    "《世界上的鸟类》高耗理智(50)，仅在远离营地或急需羽毛/小肉/鸟蛋时阅读。"
                )
            else:
                recommended = True
                reason_code = "summon_birds"
                why = "远离营地" if away_from_camp else "急需羽毛/小肉/鸟蛋"
                reason = (
                    f"{why}，可阅读《世界上的鸟类》召唤鸟群（注意sanity_heavy高耗理智{cost}，读后剩余{post_sanity:g}）。"
                )
                eligible_candidates.append((35, prefab, {"away_from_camp": away_from_camp, "birds_needed": birds_needed}))
        elif prefab == "book_sleep":
            if under_attack:
                recommended = True
                reason_code = "emergency_crowd_control"
                reason = (
                    f"敌对目标逼近，紧急阅读《睡前故事》催眠控场脱险"
                    f"（耗理智{cost}，读后剩余{post_sanity:g}）。"
                )
                eligible_candidates.append((5, prefab, {"enemy_count": len(targeting_enemies)}))
            else:
                reason_code = "no_hostile_crowd"
                reason = "当前无敌对生物逼近，保留《睡前故事》用于紧急控场。"

        eval_entry: dict[str, Any] = {
            "prefab": prefab,
            "label": spec["label"],
            "sanity_cost": cost,
            "post_read_sanity": post_sanity,
            "post_read_sanity_ratio": post_ratio,
            "durability": carried_books[prefab].get("durability"),
            "allowed": allowed,
            "recommended": recommended,
            "reason_code": reason_code,
            "reason": reason,
            "warnings": warnings,
        }
        book_evaluations[prefab] = eval_entry
        if not allowed:
            blocked_books.append(
                {
                    "prefab": prefab,
                    "label": spec["label"],
                    "reason_code": reason_code,
                    "reason": reason,
                    "warnings": warnings,
                }
            )

    recommended_book: dict[str, Any] | None = None
    if eligible_candidates:
        eligible_candidates.sort(key=lambda item: (item[0], item[1]))
        _, best_prefab, extra = eligible_candidates[0]
        best = dict(book_evaluations[best_prefab])
        best["details"] = extra
        recommended_book = best

    return {
        "active": is_wicker,
        "is_wickerbottom": is_wicker,
        "character": character,
        "dead": dead,
        "season": resolved_season,
        "sanity_current": sanity_cur,
        "sanity_max": sanity_max,
        "sanity_ratio": sanity_ratio,
        "sanity_floor": sanity_floor,
        "sanity_floor_ratio": SANITY_FLOOR_RATIO,
        "under_attack": under_attack,
        "camp_distance": camp_distance,
        "horticulture_targets": horticulture_targets,
        "growing_crops": growing_crops,
        "unripe_bushes": unripe_bushes,
        "silviculture_targets": silviculture_targets,
        "owned_books": sorted(carried_books.keys()),
        "recommended_book": recommended_book,
        "book_evaluations": book_evaluations,
        "blocked_books": blocked_books,
        "papyrus": papyrus_status,
        "bookstation": bookstation_status,
    }


# ---------------------------------------------------------------------------
# 2. Wendy & Abigail Synergy Strategist
# ---------------------------------------------------------------------------


def _inspect_abigail_state(
    obs: dict[str, Any],
    inv: dict[str, int],
) -> dict[str, Any]:
    buddy = _as_dict(obs.get("buddy"))
    records = _collect_item_records(obs)

    flower_in_inv = inv.get("abigail_flower", 0) > 0
    flower_record: dict[str, Any] | None = None
    for rec in records:
        if rec["prefab"] == "abigail_flower":
            flower_record = rec["raw"]
            break

    abigail_flower_present = flower_in_inv or flower_record is not None

    abigail_info = _as_dict(obs.get("abigail")) or _as_dict(buddy.get("abigail"))
    abigail_nearby = any(
        ent["prefab"] == "abigail"
        for ent in _extract_entities(obs, "nearby", "allies", "companions")
    )

    summoned = bool(
        abigail_nearby
        or abigail_info.get("summoned") is True
        or buddy.get("abigail_summoned") is True
        or (flower_record and flower_record.get("summoned") is True)
    )

    charge_raw = abigail_info.get("charge")
    if charge_raw is None:
        charge_raw = buddy.get("abigail_charge")
    if charge_raw is None and flower_record is not None:
        charge_raw = flower_record.get("charge")
    charge: float | None = None
    if _num(charge_raw):
        fv = float(charge_raw)
        charge = round(fv / 100.0 if fv > 1.0 and fv <= 100.0 else max(0.0, min(1.0, fv)), 4)

    ready_flag = (
        abigail_info.get("ready") is True
        or (flower_record is not None and flower_record.get("ready") is True)
        or (charge is not None and charge >= 1.0)
    )
    level_raw = abigail_info.get("level") or buddy.get("abigail_level")
    level = _pos_int(level_raw) if level_raw is not None else None

    if summoned:
        summon_state = "summoned"
    elif not abigail_flower_present:
        summon_state = "missing_flower"
    elif ready_flag:
        summon_state = "ready_to_summon"
    elif charge is not None and charge < 1.0:
        summon_state = "charging"
    else:
        summon_state = "flower_carried"

    current_stance = _norm_str(abigail_info.get("stance") or buddy.get("abigail_stance"))
    if current_stance not in ("soothe", "rile"):
        current_stance = None

    return {
        "abigail_flower_present": abigail_flower_present,
        "summoned": summoned,
        "summon_state": summon_state,
        "charge": charge,
        "level": level,
        "current_stance": current_stance,
    }


def _detect_sisturn_full(
    obs: dict[str, Any],
    camp_fixtures: Any,
    fixture_details: dict[str, list[dict[str, Any]]],
) -> bool:
    for container in (
        obs,
        _as_dict(obs.get("camp_work")),
        _as_dict(obs.get("buddy")),
        camp_fixtures if isinstance(camp_fixtures, dict) else {},
    ):
        if container.get("sisturn_full") is True:
            return True

    for row in fixture_details.get("sisturn", []):
        if (
            row.get("full") is True
            or row.get("is_full") is True
            or row.get("sisturn_full") is True
            or row.get("filled") is True
            or _norm_str(row.get("state")) == "full"
        ):
            return True
        for count_key in ("petals", "petal_count", "flowers", "flower_count"):
            val = row.get(count_key)
            if _num(val) and float(val) >= SISTURN_PETALS_REQUIRED:
                return True
        items = row.get("items")
        if isinstance(items, list) and len(items) >= SISTURN_PETALS_REQUIRED:
            return True
    return False


def evaluate_wendy_abigail(
    obs: dict[str, Any] | None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
) -> dict[str, Any]:
    """Evaluate Wendy's Abigail stance policy (soothe vs rile) and Sisturn synergy."""
    safe_obs = _as_dict(obs)
    buddy = _as_dict(safe_obs.get("buddy"))
    character = _resolve_character(safe_obs)
    is_wendy = character == "wendy"
    dead = _is_vital_dead(buddy)

    inv = _clean_inventory(buddy.get("inventory"))
    fixtures, fixture_details = _collect_fixtures(safe_obs, camp_fixtures)
    camp_distance = _resolve_camp_distance(safe_obs, camp_anchor)

    sisturn_built = "sisturn" in fixtures
    sisturn_full = _detect_sisturn_full(safe_obs, camp_fixtures, fixture_details)
    petals_count = inv.get("petals", 0)
    should_fill_sisturn = bool(
        is_wendy and not dead and sisturn_built and not sisturn_full and petals_count >= SISTURN_PETALS_REQUIRED
    )

    sisturn_hint: str | None = None
    if should_fill_sisturn:
        sisturn_hint = (
            f"营地姐妹骨灰罐(sisturn)未满且随身有{petals_count}片花瓣(≥4)，"
            f"建议立即放入4片花瓣激活免费理智光环（温蒂+{SISTURN_SANITY_AURA_PER_MIN:g}/分并强化阿比盖尔，缓解全队理智消耗）。"
        )
    elif is_wendy and sisturn_built and not sisturn_full and petals_count < SISTURN_PETALS_REQUIRED:
        need = SISTURN_PETALS_REQUIRED - petals_count
        sisturn_hint = f"姐妹骨灰罐(sisturn)待补充花瓣，还差{need}片花瓣。"

    sisturn_status: dict[str, Any] = {
        "built": sisturn_built,
        "full": sisturn_full,
        "petals_in_inventory": petals_count,
        "petals_required": SISTURN_PETALS_REQUIRED,
        "should_fill": should_fill_sisturn,
        "sanity_aura_per_min": SISTURN_SANITY_AURA_PER_MIN,
        "hint": sisturn_hint,
    }

    if not is_wendy:
        return {
            "active": False,
            "is_wendy": False,
            "character": character,
            "dead": dead,
            "health_ratio": None,
            "camp_distance": camp_distance,
            "abigail_flower_present": False,
            "summoned": False,
            "summon_state": "not_applicable",
            "charge": None,
            "level": None,
            "stance": None,
            "stance_reason_code": "not_wendy",
            "stance_reason": f"当前角色为{character}，不适用温蒂与阿比盖尔策略。",
            "neutral_mobs_nearby": [],
            "safe_swarm_targets": [],
            "sisturn": sisturn_status,
            "recommendations": [],
        }

    _, _, health_ratio = _compute_ratio(
        buddy.get("health"),
        buddy.get("health_max"),
        default_max=DEFAULT_HEALTH_MAX,
    )
    abigail = _inspect_abigail_state(safe_obs, inv)

    neutral_mobs_nearby: list[str] = []
    safe_swarm_targets: list[str] = []

    for ent in _extract_entities(safe_obs, "nearby", "enemies", "entities", "mobs"):
        prefab = ent["prefab"]
        dist = ent["distance"]
        if prefab in NEUTRAL_MOB_PREFABS:
            if dist is None or dist <= NEUTRAL_MOB_DISTANCE:
                neutral_mobs_nearby.append(prefab)
        elif prefab in SAFE_SWARM_PREFABS:
            if dist is None or dist <= SWARM_ENGAGE_DISTANCE:
                safe_swarm_targets.append(prefab)

    neutral_unique = sorted(set(neutral_mobs_nearby))
    swarm_unique = sorted(set(safe_swarm_targets))
    near_camp = camp_distance is not None and camp_distance <= CAMP_PEACEFUL_DISTANCE

    # Stance policy: DEFAULT & MANDATORY "soothe"; "rile" ONLY when clearing
    # safe swarm targets AND health >= 60% AND no neutral mobs nearby.
    if dead:
        stance = "soothe"
        stance_reason_code = "dead"
        stance_reason = "温蒂已阵亡，保持阿比盖尔安抚(soothe)状态。"
    elif neutral_unique:
        stance = "soothe"
        stance_reason_code = "neutral_mobs_nearby"
        stance_reason = (
            f"附近存在中立生物({','.join(neutral_unique)})，强制安抚(soothe)阿比盖尔，"
            "严防误激怒牛群或猪村！"
        )
    elif health_ratio is not None and health_ratio < WENDY_SOOTHE_HEALTH_RATIO:
        stance = "soothe"
        stance_reason_code = "low_health"
        stance_reason = (
            f"温蒂生命偏低({round(health_ratio * 100)}% < 50%)，强制安抚(soothe)阿比盖尔保命护航。"
        )
    elif (
        swarm_unique
        and health_ratio is not None
        and health_ratio >= WENDY_RILE_MIN_HEALTH_RATIO
    ):
        stance = "rile"
        stance_reason_code = "clear_safe_swarm"
        stance_reason = (
            f"温蒂血量健康({round(health_ratio * 100)}% ≥ 60%)且无中立生物，"
            f"激怒(rile)阿比盖尔高效清理群体目标({','.join(swarm_unique)})。"
        )
    elif swarm_unique and (health_ratio is None or health_ratio < WENDY_RILE_MIN_HEALTH_RATIO):
        stance = "soothe"
        stance_reason_code = "health_below_rile_threshold"
        pct = f"{round(health_ratio * 100)}%" if health_ratio is not None else "未知"
        stance_reason = (
            f"虽发现群体目标({','.join(swarm_unique)})，但温蒂血量({pct})未达60%安全线，维持安抚(soothe)。"
        )
    elif near_camp:
        stance = "soothe"
        stance_reason_code = "camp_peaceful_work"
        stance_reason = "营地和平作业期间默认保持阿比盖尔安抚(soothe)防误伤。"
    else:
        stance = "soothe"
        stance_reason_code = "default_defensive"
        stance_reason = "无安全群怪清理目标，默认保持阿比盖尔安抚(soothe)防御姿态。"

    recommendations: list[dict[str, Any]] = []
    if not dead:
        if abigail["summon_state"] == "ready_to_summon":
            recommendations.append(
                {
                    "kind": "summon_abigail",
                    "prefab": "abigail_flower",
                    "stance": stance,
                    "reason": "阿比盖尔之花已充能完毕，可召唤阿比盖尔协同护航。",
                }
            )
        recommendations.append(
            {
                "kind": "set_abigail_stance",
                "stance": stance,
                "reason_code": stance_reason_code,
                "reason": stance_reason,
            }
        )
        if should_fill_sisturn:
            recommendations.append(
                {
                    "kind": "fill_sisturn",
                    "prefab": "petals",
                    "fixture": "sisturn",
                    "count": SISTURN_PETALS_REQUIRED,
                    "reason": sisturn_hint or "向姐妹骨灰罐补充4片花瓣。",
                }
            )

    return {
        "active": True,
        "is_wendy": True,
        "character": character,
        "dead": dead,
        "health_ratio": health_ratio,
        "camp_distance": camp_distance,
        "abigail_flower_present": abigail["abigail_flower_present"],
        "summoned": abigail["summoned"],
        "summon_state": abigail["summon_state"],
        "charge": abigail["charge"],
        "level": abigail["level"],
        "stance": stance,
        "stance_reason_code": stance_reason_code,
        "stance_reason": stance_reason,
        "neutral_mobs_nearby": neutral_unique,
        "safe_swarm_targets": swarm_unique,
        "sisturn": sisturn_status,
        "recommendations": recommendations,
    }


# ---------------------------------------------------------------------------
# 3. Unified Duo Character Abilities Evaluator & Brief Formatter
# ---------------------------------------------------------------------------


def _evaluate_duo_synergy(
    obs: dict[str, Any],
    peer_obs: dict[str, Any] | None,
    wicker_plan: dict[str, Any],
    wendy_plan: dict[str, Any],
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    farm_plants: int = 0,
    season: str | None = None,
) -> dict[str, Any]:
    character = _resolve_character(obs)
    safe_peer = _as_dict(peer_obs)
    peer_character = _resolve_character(safe_peer) if safe_peer else None
    is_duo = (
        peer_character is not None
        and {character, peer_character} == {"wendy", "wickerbottom"}
    )

    hints: list[str] = []
    peer_summary: dict[str, Any] | None = None

    self_inv = _clean_inventory(_as_dict(obs.get("buddy")).get("inventory"))
    peer_inv = _clean_inventory(_as_dict(safe_peer.get("buddy")).get("inventory")) if safe_peer else {}

    if is_duo:
        if character == "wickerbottom" and peer_character == "wendy":
            peer_wendy = evaluate_wendy_abigail(
                safe_peer,
                camp_anchor=camp_anchor,
                camp_fixtures=camp_fixtures,
            )
            peer_summary = {
                "character": "wendy",
                "stance": peer_wendy.get("stance"),
                "sisturn_should_fill": _as_dict(peer_wendy.get("sisturn")).get("should_fill", False),
                "sisturn_full": _as_dict(peer_wendy.get("sisturn")).get("full", False),
            }
            peer_sisturn = _as_dict(peer_wendy.get("sisturn"))
            if peer_sisturn.get("full") or peer_sisturn.get("should_fill"):
                hints.append(
                    "双人协同：温蒂姐妹骨灰罐可分担营地理智消耗，将回理智食物优先留给薇克巴顿读书。"
                )
            elif (
                peer_sisturn.get("built")
                and not peer_sisturn.get("full")
                and self_inv.get("petals", 0) >= SISTURN_PETALS_REQUIRED
            ):
                hints.append(
                    "双人协同：薇克巴顿随身花瓣≥4，可交接给温蒂填满姐妹骨灰罐(sisturn)。"
                )
            if peer_wendy.get("stance") == "rile":
                hints.append("双人协同：阿比盖尔已激怒清理群怪，薇克巴顿可在安全距离外推进园艺/营地事务。")
            peer_books = [k for k in peer_inv if k in WICKER_BOOKS]
            if peer_books:
                hints.append(
                    f"双人协同：队友温蒂携带魔法书({','.join(sorted(peer_books))})，可交接给薇克巴顿使用。"
                )
        elif character == "wendy" and peer_character == "wickerbottom":
            peer_wicker = evaluate_wicker_books(
                safe_peer,
                camp_anchor=camp_anchor,
                camp_fixtures=camp_fixtures,
                farm_plants=farm_plants,
                season=season,
            )
            peer_rec = peer_wicker.get("recommended_book")
            peer_summary = {
                "character": "wickerbottom",
                "recommended_book": peer_rec.get("prefab") if isinstance(peer_rec, dict) else None,
                "sanity_ratio": peer_wicker.get("sanity_ratio"),
            }
            if _as_dict(wendy_plan.get("sisturn")).get("should_fill"):
                hints.append(
                    "双人协同：温蒂填满姐妹骨灰罐可省下营地回理智食物，支撑薇克巴顿持续施放魔法书。"
                )
            carried_wicker_books = [k for k in self_inv if k in WICKER_BOOKS]
            if carried_wicker_books:
                hints.append(
                    f"双人协同：温蒂随身携有魔法书({','.join(sorted(carried_wicker_books))})，请交还薇克巴顿阅读。"
                )
            if isinstance(peer_rec, dict) and peer_rec.get("prefab") in (
                "book_horticulture",
                "book_horticulture_upgraded",
            ):
                hints.append("双人协同：薇克巴顿准备催熟农田，温蒂保持阿比盖尔安抚并协助采收。")

    return {
        "is_wendy_wicker_duo": is_duo,
        "peer_character": peer_character,
        "peer_summary": peer_summary,
        "hints": hints,
    }


def evaluate_character_abilities(
    obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    camp_anchor: Any = None,
    camp_fixtures: Any = None,
    farm_plants: int = 0,
    season: str | None = None,
) -> dict[str, Any]:
    """Evaluate Wickerbottom book strategy and Wendy/Abigail duo synergy.

    Pure, deterministic, zero-I/O, zero-mutation.
    """
    safe_obs = _as_dict(obs)
    safe_peer = _as_dict(peer_obs) if isinstance(peer_obs, dict) else None

    character = _resolve_character(safe_obs)
    peer_character = _resolve_character(safe_peer) if safe_peer else None
    resolved_season = _resolve_season(safe_obs, safe_peer, explicit_season=season)
    camp_distance = _resolve_camp_distance(safe_obs, camp_anchor)

    wicker_plan = evaluate_wicker_books(
        safe_obs,
        camp_anchor=camp_anchor,
        camp_fixtures=camp_fixtures,
        farm_plants=farm_plants,
        season=resolved_season,
    )
    wendy_plan = evaluate_wendy_abigail(
        safe_obs,
        camp_anchor=camp_anchor,
        camp_fixtures=camp_fixtures,
    )
    duo_synergy = _evaluate_duo_synergy(
        safe_obs,
        safe_peer,
        wicker_plan,
        wendy_plan,
        camp_anchor=camp_anchor,
        camp_fixtures=camp_fixtures,
        farm_plants=farm_plants,
        season=resolved_season,
    )

    recommended_actions: list[dict[str, Any]] = []
    warnings: list[str] = []

    if wicker_plan["is_wickerbottom"]:
        rec_book = wicker_plan.get("recommended_book")
        if isinstance(rec_book, dict):
            recommended_actions.append(
                {
                    "kind": "read_book",
                    "prefab": rec_book["prefab"],
                    "label": rec_book["label"],
                    "sanity_cost": rec_book["sanity_cost"],
                    "post_read_sanity": rec_book["post_read_sanity"],
                    "reason_code": rec_book["reason_code"],
                    "reason": rec_book["reason"],
                    "warnings": list(rec_book.get("warnings") or []),
                }
            )
            for w in rec_book.get("warnings") or []:
                if w not in warnings:
                    warnings.append(w)

        for blk in wicker_plan.get("blocked_books") or []:
            code = blk.get("reason_code")
            if code in ("sanity_floor_guard", "too_close_to_camp", "under_attack") and code not in warnings:
                warnings.append(code)

        bs = wicker_plan["bookstation"]
        if bs.get("repair_needed"):
            recommended_actions.append(
                {
                    "kind": "repair_books_at_bookstation" if bs.get("has_bookstation") else "build_bookstation",
                    "fixture": "bookstation",
                    "books": [b["prefab"] for b in bs["low_durability_books"]],
                    "reason": bs["hint"],
                }
            )
        pap = wicker_plan["papyrus"]
        if pap.get("can_craft"):
            recommended_actions.append(
                {
                    "kind": "craft_papyrus",
                    "prefab": "papyrus",
                    "count": pap["craftable_papyrus"],
                    "reason": pap["hint"],
                }
            )

    if wendy_plan["is_wendy"]:
        for rec in wendy_plan.get("recommendations") or []:
            recommended_actions.append(dict(rec))
        if wendy_plan.get("neutral_mobs_nearby"):
            warnings.append("neutral_mobs_soothe_guard")

    # Build concise 1-3 line Chinese summary lines
    summary_lines: list[str] = []
    if wicker_plan["is_wickerbottom"]:
        rec_book = wicker_plan.get("recommended_book")
        if isinstance(rec_book, dict):
            warn_tag = f"（警示:{','.join(rec_book['warnings'])}）" if rec_book.get("warnings") else ""
            summary_lines.append(
                f"【薇克巴顿·魔法书】推荐阅读《{rec_book['label']}》({rec_book['prefab']})，"
                f"耗理智{rec_book['sanity_cost']}→剩余{rec_book['post_read_sanity']:g}{warn_tag}。"
            )
        elif wicker_plan.get("blocked_books"):
            first_blk = wicker_plan["blocked_books"][0]
            summary_lines.append(f"【薇克巴顿·魔法书】暂禁读书：{first_blk['reason']}")
        else:
            summary_lines.append("【薇克巴顿·魔法书】当前无需阅读魔法书，保持理智储备。")

        if wicker_plan["bookstation"]["repair_needed"] and wicker_plan["bookstation"]["hint"]:
            summary_lines.append(f"书架维护：{wicker_plan['bookstation']['hint']}")
        elif wicker_plan["papyrus"]["can_craft"] and wicker_plan["papyrus"]["hint"]:
            summary_lines.append(f"莎草纸备料：{wicker_plan['papyrus']['hint']}")

        if duo_synergy["hints"]:
            summary_lines.append(duo_synergy["hints"][0])
    elif wendy_plan["is_wendy"]:
        stance_cn = "激怒(rile)" if wendy_plan["stance"] == "rile" else "安抚(soothe)"
        summary_lines.append(
            f"【温蒂·阿比盖尔】姿态={stance_cn}｜{wendy_plan['stance_reason']}"
        )
        if wendy_plan["sisturn"]["should_fill"] and wendy_plan["sisturn"]["hint"]:
            summary_lines.append(f"姐妹骨灰罐：{wendy_plan['sisturn']['hint']}")
        elif duo_synergy["hints"]:
            summary_lines.append(duo_synergy["hints"][0])
        elif wendy_plan["sisturn"]["hint"]:
            summary_lines.append(f"姐妹骨灰罐：{wendy_plan['sisturn']['hint']}")

        if len(summary_lines) < 3 and duo_synergy["hints"] and duo_synergy["hints"][0] not in summary_lines:
            summary_lines.append(duo_synergy["hints"][0])
    else:
        summary_lines.append(
            f"【角色技能·{character}】非薇克巴顿/温蒂，无需执行魔法书或阿比盖尔协同动作。"
        )
        if wicker_plan.get("owned_books"):
            summary_lines.append(
                f"提示：随身携带魔法书({','.join(wicker_plan['owned_books'])})，请交由薇克巴顿保管阅读。"
            )

    return {
        "character": character,
        "peer_character": peer_character,
        "season": resolved_season,
        "camp_distance": camp_distance,
        "wickerbottom": wicker_plan,
        "wendy": wendy_plan,
        "duo_synergy": duo_synergy,
        "recommended_actions": recommended_actions,
        "warnings": warnings,
        "summary_lines": summary_lines[:3],
    }


def format_ability_brief(plan: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese summary of character ability decisions."""
    if not isinstance(plan, dict) or not plan:
        return "【角色协同】状态未知，默认保持保守安全策略。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [str(line).strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    character = _norm_str(plan.get("character")) or "default"
    wicker = _as_dict(plan.get("wickerbottom"))
    wendy = _as_dict(plan.get("wendy"))
    lines: list[str] = []

    if wicker.get("is_wickerbottom"):
        rec = wicker.get("recommended_book")
        if isinstance(rec, dict) and rec.get("prefab"):
            label = rec.get("label") or rec["prefab"]
            lines.append(f"【薇克巴顿·魔法书】推荐阅读《{label}》({rec['prefab']})。")
        else:
            lines.append("【薇克巴顿·魔法书】当前不建议阅读魔法书。")
        bs = _as_dict(wicker.get("bookstation"))
        if bs.get("repair_needed") and isinstance(bs.get("hint"), str):
            lines.append(f"书架维护：{bs['hint']}")
    elif wendy.get("is_wendy"):
        stance = wendy.get("stance") or "soothe"
        stance_cn = "激怒(rile)" if stance == "rile" else "安抚(soothe)"
        lines.append(f"【温蒂·阿比盖尔】姿态={stance_cn}。")
        sis = _as_dict(wendy.get("sisturn"))
        if sis.get("should_fill") and isinstance(sis.get("hint"), str):
            lines.append(f"姐妹骨灰罐：{sis['hint']}")
    else:
        lines.append(f"【角色协同·{character}】无专属魔法书或阿比盖尔协同指令。")

    return "\n".join(lines[:3])
