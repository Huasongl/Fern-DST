"""LLM action safety firewall and hallucinated-ID interception gateway for DST-Buddy.

Pure, deterministic, zero-I/O, zero-mutation validation gateway that inspects raw
LLM-proposed action dictionaries before submission to the executor, catching:
1. Role & slot restriction violations (forager restrictions, ``farm_plot`` observed farmer constraint).
2. Live entity ID hallucinations (``building_id``, ``plot_id``, ``container_guid``) and
   unverified / player-private chest access protection.
3. Crock Pot, seed, and fuel safety redlines (no seeds / ``monsterlasagna`` / ``wetgoop``
   in Crock Pots; no forbidden fuels or wood in light gear; no eating named ``*_seeds``
   or generic ``seeds`` above the starvation redline).
4. Night-Light Lock (prevents unequipping/swapping active hand light to non-light hand tools
   during dark nights without a head light, nearby firepit, or full moon).
5. Observed ignition target and torch checks and active ``hazard_zones`` structure placement guard.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
import json
import math
from typing import Any

from team_capabilities.runtime.buddy_config import DEFAULT_FORAGER_BLOCKED
from team_capabilities.planning.buddy_equipment_planner import (
    HAND_LIGHTS,
    HEAD_LIGHTS,
    PREFAB_TO_SLOT,
    TASK_TOOLS,
    WEAPONS,
)
from team_capabilities.camp.buddy_fuel_manager import (
    BURNABLE_TARGETS,
    LIGHT_EQUIPMENT_TARGETS,
    LIGHT_FUEL_RANK,
    is_forbidden_fuel,
)
from team_capabilities.food.buddy_recipes_planner import (
    is_forbidden_ingredient,
    predict_crockpot_dish,
)

# ---- Rule Identifiers ----

RULE_MALFORMED_PLAN = "malformed_plan"
RULE_MALFORMED_ACTION = "malformed_action"
RULE_ROLE_RESTRICTION = "role_restriction"
RULE_FARM_PLOT_SLOT = "farm_plot_slot_constraint"
RULE_HALLUCINATED_BUILDING = "hallucinated_building_id"
RULE_HALLUCINATED_PLOT = "hallucinated_plot_id"
RULE_HALLUCINATED_CONTAINER = "hallucinated_container_guid"
RULE_UNVERIFIED_CONTAINER = "unverified_container"
RULE_CROCKPOT_SAFETY = "crockpot_safety"
RULE_REFUEL_SAFETY = "refuel_safety"
RULE_EAT_SEED_REDLINE = "eat_seed_redline"
RULE_NIGHT_LIGHT_LOCK = "night_light_lock"
RULE_ANTI_ARSON = "anti_arson"
RULE_HAZARD_ZONE = "hazard_zone_guard"

# ---- Domain Constants ----

SEED_EAT_HUNGER_REDLINE: float = 0.15
HAZARD_BUFFER_MARGIN: float = 4.0
DEFAULT_HAZARD_RADIUS: float = 8.0

_BUILDING_CHECK_ACTIONS: frozenset[str] = frozenset({
    "cook_meal",
    "cook_load",
    "start_meal",
    "harvest_meal",
    "refuel",
    "dry_meat",
})

_STORAGE_ACTIONS: frozenset[str] = frozenset({"withdraw", "deposit"})
_STRUCTURE_ACTIONS: frozenset[str] = frozenset({"structure", "place"})

_MONSTER_INGREDIENTS: frozenset[str] = frozenset({
    "monstermeat",
    "cookedmonstermeat",
    "monstermeat_dried",
    "durian",
    "durian_cooked",
})

_GENERIC_SEEDS: frozenset[str] = frozenset({"seeds", "seeds_cooked"})

# Safe non-seed carried foods (aligned with buddy_forage.CARRIED_SAFE_FOODS + common DST cooked foods).
_SAFE_CARRIED_FOODS: frozenset[str] = frozenset({
    "acorn_cooked",
    "asparagus",
    "asparagus_cooked",
    "baconeggs",
    "banana",
    "banana_cooked",
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "bird_egg_cooked",
    "bonestew",
    "butter",
    "butterflywings",
    "cactus_flower",
    "cactus_meat_cooked",
    "carrot",
    "carrot_cooked",
    "cave_banana",
    "cave_banana_cooked",
    "cookedgreen_cap",
    "cookedmeat",
    "cookedsmallmeat",
    "corn",
    "corn_cooked",
    "dragonfruit",
    "dragonfruit_cooked",
    "dragonpie",
    "drumstick_cooked",
    "eggplant",
    "eggplant_cooked",
    "fig",
    "fig_cooked",
    "fish_cooked",
    "fishsticks",
    "froglegs_cooked",
    "garlic_cooked",
    "green_cap_cooked",
    "honey",
    "honeyham",
    "honeynuggets",
    "hotchili",
    "icecream",
    "jammypreserves",
    "kelp_cooked",
    "kelp_dried",
    "meat_dried",
    "meatballs",
    "onion_cooked",
    "perogies",
    "pomegranate",
    "pomegranate_cooked",
    "potato_cooked",
    "pumpkin",
    "pumpkin_cooked",
    "ratatouille",
    "rock_avocado_fruit_ripe_cooked",
    "smallmeat_dried",
    "stuffedeggplant",
    "tallbirdegg_cooked",
    "tomato",
    "tomato_cooked",
    "trailmix",
    "watermelon",
    "watermelon_cooked",
    "watermelonicle",
})

_HAND_LIGHT_SET: frozenset[str] = frozenset(HAND_LIGHTS) | frozenset({
    "lighter",
    "yellowstaff",
})

_HEAD_LIGHT_SET: frozenset[str] = frozenset(HEAD_LIGHTS)

_NON_LIGHT_HAND_TOOLS: frozenset[str] = (
    frozenset(p for tools in TASK_TOOLS.values() for p in tools)
    | frozenset(WEAPONS)
    | frozenset({
        "pitchfork",
        "razor",
        "bugnet",
        "fishingrod",
        "oceanfishingrod",
        "oar",
        "oar_driftwood",
        "umbrella",
        "grass_umbrella",
        "cane",
        "walkingcane",
        "nightsword",
        "boomerang",
        "whip",
        "ruins_bat",
        "glasscutter",
    })
) - _HAND_LIGHT_SET

_LIGHT_FUEL_SET: frozenset[str] = frozenset(LIGHT_FUEL_RANK)
_LOWER_TRIM_FIELDS: frozenset[str] = frozenset({
    "type",
    "prefab",
    "fuel_prefab",
    "product",
    "target_prefab",
    "building_prefab",
    "recipe_id",
    "slot",
    "item",
    "equipment",
})
_TRIM_ONLY_FIELDS: frozenset[str] = frozenset({
    "building_id",
    "plot_id",
    "anchor_id",
    "task_key",
    "id",
    "work",
})


# ---- Pure Helpers ----

def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _valid_int_id(value: Any) -> bool:
    return type(value) is int and value > 0


def _clean_lower(value: Any) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def _is_named_seed(prefab: str) -> bool:
    if not prefab or prefab in _GENERIC_SEEDS:
        return False
    return prefab.endswith("_seeds") or prefab.endswith("_seeds_cooked")


def _is_any_seed(prefab: str) -> bool:
    return prefab in _GENERIC_SEEDS or _is_named_seed(prefab)


def _sanitize_action(raw_action: Any) -> dict[str, Any] | None:
    """Return a deep-copied, whitespace-normalized action dict without mutating input."""
    if not isinstance(raw_action, dict):
        return None
    cleaned = deepcopy(raw_action)
    for key in _LOWER_TRIM_FIELDS:
        val = cleaned.get(key)
        if isinstance(val, str):
            cleaned[key] = val.strip().lower()
    for key in _TRIM_ONLY_FIELDS:
        val = cleaned.get(key)
        if isinstance(val, str):
            cleaned[key] = val.strip()
    if isinstance(cleaned.get("ingredients"), (list, tuple)):
        cleaned["ingredients"] = [
            item.strip().lower() if isinstance(item, str) else item
            for item in cleaned["ingredients"]
        ]
    return cleaned


def _resolve_restricted_actions(role: Any, restricted_actions: Any) -> set[str]:
    if restricted_actions is not None:
        if isinstance(restricted_actions, Iterable) and not isinstance(
            restricted_actions, (str, bytes, Mapping)
        ):
            return {
                item.strip().lower()
                for item in restricted_actions
                if isinstance(item, str) and item.strip()
            }
        return set()
    if _clean_lower(role) == "forager":
        return {str(x).strip().lower() for x in DEFAULT_FORAGER_BLOCKED if isinstance(x, str)}
    return set()


def ignition_options(obs: dict[str, Any]) -> tuple[list[int], bool]:
    """Use the game's current safety scan. Never infer flammability from a map mark."""
    camp = _as_dict(obs.get("camp_work"))
    torch = any(isinstance(item, dict) and item.get("prefab") == "torch" and item.get("usable") is True
                for item in _as_list(obs.get("equipment")))
    if camp.get("available") is not True or "ignite_tree" not in _as_list(obs.get("capabilities")):
        return [], torch
    candidates = [tree["guid"] for tree in _as_list(camp.get("trees"))
                  if isinstance(tree, dict) and _valid_int_id(tree.get("guid"))
                  and tree.get("status") == "ignitable" and not tree.get("unsafe_reason")]
    return candidates, torch


def _extract_observed_buildings(obs: dict[str, Any]) -> tuple[bool, dict[str, dict[str, Any]]]:
    """Return ``(has_fixture_table, {building_id: merged_metadata})`` from ``obs``."""
    camp_work = _as_dict(obs.get("camp_work"))
    places = _as_dict(obs.get("places"))
    raw_fixtures = camp_work.get("fixtures")
    raw_buildings = places.get("buildings")

    has_table = isinstance(raw_fixtures, list) or isinstance(raw_buildings, list)
    records: dict[str, dict[str, Any]] = {}

    if isinstance(raw_buildings, list):
        for entry in raw_buildings:
            row = _as_dict(entry)
            bid = row.get("id") or row.get("building_id")
            if isinstance(bid, str) and bid.strip():
                key = bid.strip()
                records[key] = dict(row)

    if isinstance(raw_fixtures, list):
        for entry in raw_fixtures:
            row = _as_dict(entry)
            bid = row.get("building_id") or row.get("id")
            if isinstance(bid, str) and bid.strip():
                key = bid.strip()
                merged = dict(records.get(key, {}))
                merged.update(row)
                records[key] = merged

    return has_table, records


def _extract_farm_options(obs: dict[str, Any]) -> tuple[bool, set[str]]:
    """Return ``(has_farm_options, set_of_plot_ids)`` from ``obs['farm']['options']``."""
    farm = _as_dict(obs.get("farm"))
    raw_options = farm.get("options")
    if not isinstance(raw_options, list):
        return False, set()
    ids: set[str] = set()
    for entry in raw_options:
        if isinstance(entry, str) and entry.strip():
            ids.add(entry.strip())
        elif isinstance(entry, dict):
            pid = entry.get("id") or entry.get("plot_id")
            if isinstance(pid, str) and pid.strip():
                ids.add(pid.strip())
    return True, ids


def _extract_containers(obs: dict[str, Any]) -> tuple[bool, dict[int, dict[str, Any]]]:
    """Return ``(has_containers_list, {guid: row})`` from ``obs['containers']``."""
    raw = obs.get("containers")
    if not isinstance(raw, list):
        return False, {}
    by_guid: dict[int, dict[str, Any]] = {}
    for entry in raw:
        row = _as_dict(entry)
        g = row.get("guid")
        if not _valid_int_id(g):
            g = row.get("container_guid")
        if _valid_int_id(g):
            by_guid[g] = row
    return True, by_guid


def _extract_hunger_ratio(obs: dict[str, Any]) -> float | None:
    buddy = _as_dict(obs.get("buddy"))
    vitals = _as_dict(_as_dict(obs.get("player")).get("vitals"))

    for source in (buddy, vitals, obs):
        h = source.get("hunger")
        h_max = source.get("hunger_max")
        if _valid_num(h) and _valid_num(h_max) and float(h_max) > 0.0:
            return max(0.0, min(1.0, float(h) / float(h_max)))
        ratio = source.get("hunger_ratio")
        if _valid_num(ratio):
            val = float(ratio)
            if val > 1.0:
                val = val / 100.0
            return max(0.0, min(1.0, val))
    return None


def _other_safe_carried_foods(obs: dict[str, Any]) -> list[str]:
    """Return sorted list of safe non-seed carried foods available in ``obs``."""
    safe_found: set[str] = set()
    unsafe_override: set[str] = set()

    raw_foods = obs.get("foods")
    if isinstance(raw_foods, list):
        for entry in raw_foods:
            row = _as_dict(entry)
            prefab = _clean_lower(row.get("prefab"))
            if not prefab or _is_any_seed(prefab):
                continue
            count = row.get("count", 1)
            if not (_valid_num(count) and float(count) > 0):
                continue
            h_delta = row.get("hunger_delta", 0)
            hp_delta = row.get("health_delta", 0)
            san_delta = row.get("sanity_delta", 0)
            if (
                _valid_num(h_delta)
                and float(h_delta) > 0
                and _valid_num(hp_delta)
                and float(hp_delta) >= 0
                and _valid_num(san_delta)
                and float(san_delta) >= 0
            ):
                safe_found.add(prefab)
            else:
                unsafe_override.add(prefab)

    buddy = _as_dict(obs.get("buddy"))
    raw_inv = buddy.get("inventory")
    if isinstance(raw_inv, dict):
        for raw_prefab, raw_qty in raw_inv.items():
            prefab = _clean_lower(raw_prefab)
            if (
                prefab
                and not _is_any_seed(prefab)
                and prefab in _SAFE_CARRIED_FOODS
                and prefab not in unsafe_override
                and _valid_num(raw_qty)
                and float(raw_qty) > 0
            ):
                safe_found.add(prefab)
    elif isinstance(raw_inv, list):
        for entry in raw_inv:
            if isinstance(entry, str):
                prefab = _clean_lower(entry)
                if prefab in _SAFE_CARRIED_FOODS and prefab not in unsafe_override:
                    safe_found.add(prefab)
            elif isinstance(entry, dict):
                prefab = _clean_lower(entry.get("prefab"))
                qty = entry.get("count", 1)
                if (
                    prefab in _SAFE_CARRIED_FOODS
                    and prefab not in unsafe_override
                    and _valid_num(qty)
                    and float(qty) > 0
                ):
                    safe_found.add(prefab)

    return sorted(safe_found)


def _normalize_slot_name(value: Any, prefab: str = "") -> str | None:
    s = _clean_lower(value)
    if s in ("hands", "hand", "equipslot_hands"):
        return "hands"
    if s in ("head", "equipslot_head"):
        return "head"
    if s in ("body", "equipslot_body"):
        return "body"
    if prefab in PREFAB_TO_SLOT:
        return PREFAB_TO_SLOT[prefab]
    if prefab in _NON_LIGHT_HAND_TOOLS or prefab in _HAND_LIGHT_SET:
        return "hands"
    if prefab in _HEAD_LIGHT_SET:
        return "head"
    return None


def _item_usable(row: dict[str, Any]) -> bool:
    if row.get("usable") is False:
        return False
    for key in ("durability", "percent", "fuel_percent", "condition", "finiteuses"):
        val = row.get(key)
        if _valid_num(val) and float(val) <= 0.0:
            return False
    return True


def _extract_equipped_slots(obs: dict[str, Any]) -> dict[str, tuple[str, bool] | None]:
    """Return ``{'hands': (prefab, usable) | None, 'head': ..., 'body': ...}``."""
    slots: dict[str, tuple[str, bool] | None] = {"hands": None, "head": None, "body": None}
    buddy = _as_dict(obs.get("buddy"))

    def _record(slot: str | None, prefab: str, usable: bool) -> None:
        if slot not in slots or not prefab:
            return
        prev = slots[slot]
        if prev is None or (usable and not prev[1]):
            slots[slot] = (prefab, usable)

    sources = [
        obs.get("equipment"),
        buddy.get("equipment"),
        buddy.get("equipped"),
    ]
    for src in sources:
        if isinstance(src, list):
            for entry in src:
                row = _as_dict(entry)
                prefab = _clean_lower(row.get("prefab"))
                if not prefab or row.get("equipped") is not True:
                    continue
                slot = _normalize_slot_name(row.get("slot"), prefab)
                _record(slot, prefab, _item_usable(row))
        elif isinstance(src, dict):
            for raw_slot, val in src.items():
                slot = _normalize_slot_name(raw_slot)
                if isinstance(val, str) and val.strip():
                    prefab = val.strip().lower()
                    _record(slot or _normalize_slot_name(None, prefab), prefab, True)
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab"))
                    if not prefab or val.get("equipped") is False:
                        continue
                    eff_slot = _normalize_slot_name(val.get("slot"), prefab) or slot
                    _record(eff_slot, prefab, _item_usable(val))

    for key, slot in (("hands", "hands"), ("hand", "hands"), ("head", "head"), ("body", "body")):
        val = buddy.get(key)
        if isinstance(val, str) and val.strip():
            _record(slot, val.strip().lower(), True)
        elif isinstance(val, dict):
            prefab = _clean_lower(val.get("prefab"))
            if prefab and val.get("equipped") is not False:
                _record(slot, prefab, _item_usable(val))

    return slots


def _is_nearby_firepit(obs: dict[str, Any]) -> bool:
    world = _as_dict(obs.get("world"))
    buddy = _as_dict(obs.get("buddy"))
    if (
        obs.get("nearby_firepit") is True
        or world.get("nearby_firepit") is True
        or buddy.get("nearby_firepit") is True
    ):
        return True
    camp_work = _as_dict(obs.get("camp_work"))
    # Live servers report the flame in refueling, not necessarily in fixtures.
    # A torch can itself light the actor. Require an independent nearby fire
    # with enough fuel to last until dawn, not merely a remembered location.
    refuel = _as_dict(obs.get("refueling"))
    remaining = world.get("seconds_until_next_phase")
    pos = _parse_point(buddy.get("position"))
    if (buddy.get("in_light") is True and pos and refuel.get("available") is True
            and world.get("phase") == "night" and world.get("next_phase") == "day"
            and _valid_num(remaining) and remaining >= 0):
        for entry in _as_list(refuel.get("targets")):
            fire = _as_dict(entry)
            location = _parse_point(fire)
            burn, distance = fire.get("burn_seconds"), fire.get("distance")
            if (fire.get("prefab") in ("firepit", "campfire") and fire.get("lit") is True
                    and fire.get("fire_data_source") == "server_fueled"
                    and _valid_num(burn) and burn >= remaining + 5
                    and _valid_num(distance) and 0 <= distance <= 3
                    and location and math.dist(pos, location) <= 3):
                return True
    for entry in _as_list(camp_work.get("fixtures")):
        row = _as_dict(entry)
        prefab = _clean_lower(row.get("prefab"))
        if prefab in ("firepit", "campfire", "coldfirepit", "coldfire"):
            if row.get("nearby") is True and (
                row.get("lit") is True
                or _clean_lower(row.get("phase")) in ("lit", "burning", "active")
            ):
                return True
    return False


def _parse_point(obj: Any) -> tuple[float, float] | None:
    if isinstance(obj, dict):
        x, z = obj.get("x"), obj.get("z")
        if _valid_num(x) and _valid_num(z):
            return (float(x), float(z))
        for nested in ("position", "pos", "center"):
            sub = obj.get(nested)
            if isinstance(sub, dict):
                sx, sz = sub.get("x"), sub.get("z")
                if _valid_num(sx) and _valid_num(sz):
                    return (float(sx), float(sz))
    elif isinstance(obj, (tuple, list)) and len(obj) >= 2:
        if _valid_num(obj[0]) and _valid_num(obj[1]):
            return (float(obj[0]), float(obj[1]))
    return None


def _parse_active_hazards(hazard_zones: Any, obs: dict[str, Any]) -> list[dict[str, Any]]:
    raw = hazard_zones
    if raw is None:
        raw = _as_dict(obs.get("perception")).get("hazards")
    if raw is None:
        return []
    items: list[Any]
    if isinstance(raw, dict):
        items = [raw]
    elif isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        items = list(raw)
    else:
        return []

    parsed: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            if item.get("active") is False:
                continue
            pt = _parse_point(item)
            if pt is None:
                continue
            raw_r = item.get("radius", item.get("r", DEFAULT_HAZARD_RADIUS))
            if not _valid_num(raw_r) or float(raw_r) <= 0.0:
                continue
            name = item.get("name") or item.get("kind") or item.get("reason") or "hazard"
            parsed.append({
                "x": pt[0],
                "z": pt[1],
                "radius": float(raw_r),
                "name": str(name),
            })
        elif isinstance(item, (tuple, list)) and len(item) >= 3:
            if (
                _valid_num(item[0])
                and _valid_num(item[1])
                and _valid_num(item[2])
                and float(item[2]) > 0.0
            ):
                parsed.append({
                    "x": float(item[0]),
                    "z": float(item[1]),
                    "radius": float(item[2]),
                    "name": "hazard",
                })
    return parsed


def _dedup_key(action: dict[str, Any]) -> str:
    """Build a deterministic canonical dedup key for a sanitized action."""
    normalized = deepcopy(action)
    if normalized.get("type") == "cook_meal" and isinstance(normalized.get("ingredients"), list):
        if all(isinstance(x, str) for x in normalized["ingredients"]):
            normalized["ingredients"] = sorted(normalized["ingredients"])
    try:
        return json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except TypeError:
        return repr(sorted(normalized.items(), key=lambda kv: str(kv[0])))


def _reject(action: Any, rule: str, reason: str, warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "action": deepcopy(action),
        "rule": rule,
        "reason": reason,
        "warnings": list(warnings or []),
    }


def _accept(action: dict[str, Any], warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "ok": True,
        "action": action,
        "rule": None,
        "reason": "",
        "warnings": list(warnings or []),
    }


# ---- Core Public API ----

def validate_action(
    action: Any,
    *,
    slot: str,
    obs: Any,
    role: str = "camp_manager",
    restricted_actions: Iterable[str] | None = None,
    camp_anchor: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Validate a single LLM-proposed action against all DST-Buddy safety rules.

    Pure, deterministic, zero-I/O, zero-mutation.
    Returns ``{"ok": bool, "action": ..., "rule": str | None, "reason": str, "warnings": list[str]}``.
    """
    obs_map = _as_dict(obs)
    cleaned = _sanitize_action(action)
    if cleaned is None:
        return _reject(
            action,
            RULE_MALFORMED_ACTION,
            "动作格式无效：必须为字典对象 (dict)",
        )

    action_type = cleaned.get("type")
    if not isinstance(action_type, str) or not action_type:
        return _reject(
            cleaned,
            RULE_MALFORMED_ACTION,
            "动作缺少有效的字符串字段 type",
        )

    warnings: list[str] = []
    slot_norm = _clean_lower(slot)
    restricted = _resolve_restricted_actions(role, restricted_actions)

    # ---- Rule 1: Role & Restriction Gate ----
    if action_type in restricted:
        return _reject(
            cleaned,
            RULE_ROLE_RESTRICTION,
            f"角色/权限受限：角色 {role} ({slot}) 禁止执行 {action_type}",
        )

    actor = _as_dict(obs_map.get("buddy"))
    solo_farmer = (slot_norm == "buddy1" and actor.get("prefab") == "wendy"
                   and obs_map.get("host_manager") is True and bool(actor.get("guid"))
                   and actor["guid"] == _as_dict(obs_map.get("owner")).get("guid")
                   and _as_dict(obs_map.get("farm")).get("solo_storage") is True)
    if action_type == "farm_plot" and slot_norm != "buddy2" and not (
        slot_norm in {"buddy1", "buddy3", "buddy4"} and not obs_map.get("is_self")
        and (actor.get("prefab") == "wickerbottom" or solo_farmer)
        and "farm_plot" in (obs_map.get("capabilities") or ())
        and _extract_farm_options(obs_map)[0]
    ):
        return _reject(
            cleaned,
            RULE_FARM_PLOT_SLOT,
            f"农田槽位限制：{slot} 未获得当前营地的农田操作",
        )

    # The executor checks the tree again after equipping, just before LIGHT.
    if action_type == "ignite_tree":
        trees, torch = ignition_options(obs_map)
        guid = cleaned.get("tree_guid")
        if not _valid_int_id(guid) or guid not in trees:
            return _reject(cleaned, RULE_ANTI_ARSON, "请按最新观测选择 ignitable 树的 tree_guid，避开建筑、队友和火源。")
        if not torch:
            return _reject(cleaned, RULE_ANTI_ARSON, "当前没有可用火把，先备好火把再复查树木。")

    # ---- Rule 2: Live Entity ID Anti-Hallucination ----
    has_building_table, observed_buildings = _extract_observed_buildings(obs_map)
    matched_building: dict[str, Any] | None = None

    if action_type in _BUILDING_CHECK_ACTIONS:
        has_bid_key = "building_id" in cleaned and cleaned.get("building_id") is not None
        bid = cleaned.get("building_id")
        target_prefab_hint = _clean_lower(
            cleaned.get("target_prefab")
            or cleaned.get("target")
            or cleaned.get("item")
            or cleaned.get("equipment")
        )
        is_light_gear_refuel = (
            action_type == "refuel" and target_prefab_hint in LIGHT_EQUIPMENT_TARGETS
        )

        if has_bid_key:
            if not isinstance(bid, str) or not bid:
                return _reject(
                    cleaned,
                    RULE_HALLUCINATED_BUILDING,
                    f"{action_type} 的 building_id 格式无效: {bid!r}",
                )
            if has_building_table:
                matched_building = observed_buildings.get(bid)
                if matched_building is None:
                    return _reject(
                        cleaned,
                        RULE_HALLUCINATED_BUILDING,
                        f"幻觉建筑ID拦截：{action_type} 指定的 {bid} 不在当前观测建筑列表中",
                    )
                b_status = _clean_lower(matched_building.get("status"))
                b_phase = _clean_lower(matched_building.get("phase"))
                if b_status in ("missing", "unavailable") or b_phase == "burnt":
                    return _reject(
                        cleaned,
                        RULE_HALLUCINATED_BUILDING,
                        f"建筑不可用拦截：{bid} 当前状态为 {b_phase or b_status}，无法执行 {action_type}",
                    )
        elif has_building_table and action_type in ("cook_meal", "cook_load", "start_meal", "harvest_meal"):
            return _reject(
                cleaned,
                RULE_HALLUCINATED_BUILDING,
                f"幻觉建筑ID拦截：{action_type} 缺少已观测的 building_id",
            )
        elif has_building_table and action_type == "refuel" and not is_light_gear_refuel:
            return _reject(
                cleaned,
                RULE_HALLUCINATED_BUILDING,
                "幻觉建筑ID拦截：refuel 建筑目标缺少已观测的 building_id",
            )

    if action_type == "farm_plot":
        has_farm_options, valid_plot_ids = _extract_farm_options(obs_map)
        pid = cleaned.get("plot_id")
        if not isinstance(pid, str) or not pid:
            return _reject(
                cleaned,
                RULE_HALLUCINATED_PLOT,
                f"幻觉农田ID拦截：farm_plot 缺少有效的 plot_id ({pid!r})",
            )
        if has_farm_options and pid not in valid_plot_ids:
            return _reject(
                cleaned,
                RULE_HALLUCINATED_PLOT,
                f"幻觉农田ID拦截：plot_id={pid} 不在当前观测 obs.farm.options 中",
            )

    if action_type in _STORAGE_ACTIONS:
        has_containers, containers_by_guid = _extract_containers(obs_map)
        c_guid = cleaned.get("container_guid")
        if not _valid_int_id(c_guid):
            return _reject(
                cleaned,
                RULE_HALLUCINATED_CONTAINER,
                f"幻觉容器ID拦截：{action_type} 需要有效的正整数 container_guid，收到 {c_guid!r}",
            )
        if not has_containers or c_guid not in containers_by_guid:
            return _reject(
                cleaned,
                RULE_HALLUCINATED_CONTAINER,
                f"幻觉容器ID拦截：container_guid={c_guid} 未在当前观测 obs.containers 中出现",
            )
        container = containers_by_guid[c_guid]
        if (
            container.get("contents_known") is not True
            or container.get("items_complete") is not True
            or container.get("private") is True
            or container.get("player_private") is True
        ):
            return _reject(
                cleaned,
                RULE_UNVERIFIED_CONTAINER,
                f"未验证/私人箱子保护拦截：容器 {c_guid} 未同时满足 contents_known=True 且 items_complete=True，禁止 {action_type}",
            )

    # ---- Rule 3: Crockpot & Seed & Fuel Safety ----
    if action_type == "cook_meal":
        ingredients = cleaned.get("ingredients")
        if not isinstance(ingredients, list) or len(ingredients) != 4 or any(
            not isinstance(item, str) or not item for item in ingredients
        ):
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                "烹饪锅安全拦截：cook_meal 必须提供恰好 4 个有效食材 prefab",
            )

        for item in ingredients:
            if _is_any_seed(item):
                return _reject(
                    cleaned,
                    RULE_CROCKPOT_SAFETY,
                    f"烹饪锅种子红线拦截：严禁将种子 ({item}) 放入烹饪锅",
                )

        monster_count = sum(1 for item in ingredients if item in _MONSTER_INGREDIENTS)
        if monster_count >= 2:
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                f"烹饪锅安全拦截：包含 {monster_count} 份怪物食材，会做出怪物千层饼 (monsterlasagna)",
            )

        try:
            prediction = predict_crockpot_dish(ingredients)
        except ValueError as exc:
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                f"烹饪锅安全拦截：食材非法或不可入锅 ({exc})",
            )

        dish = prediction.get("dish")
        if dish == "wetgoop":
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                f"烹饪锅安全拦截：食材组合 {ingredients} 将做出潮湿黏糊 (wetgoop)",
            )
        if dish == "monsterlasagna" or not prediction.get("safe", True):
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                f"烹饪锅安全拦截：食材组合将做出不安全料理 ({dish})",
            )
        declared_product = cleaned.get("product")
        if isinstance(declared_product, str) and declared_product and declared_product not in prediction.get("tied_dishes", [dish]):
            warnings.append(
                f"cook_meal 声明产物 {declared_product} 与预测产物 {dish} 不一致"
            )

    elif action_type == "cook_load":
        ing = cleaned.get("prefab")
        if not isinstance(ing, str) or not ing or _is_any_seed(ing) or is_forbidden_ingredient(ing):
            return _reject(
                cleaned,
                RULE_CROCKPOT_SAFETY,
                f"烹饪锅安全拦截：cook_load 食材 {ing!r} 为种子或禁入锅物品",
            )

    elif action_type == "refuel":
        fuel_prefab = cleaned.get("fuel_prefab")
        if fuel_prefab is None:
            fuel_prefab = cleaned.get("prefab")
        if not isinstance(fuel_prefab, str) or not fuel_prefab:
            return _reject(
                cleaned,
                RULE_REFUEL_SAFETY,
                "燃料安全拦截：refuel 缺少有效的 fuel_prefab",
            )
        if is_forbidden_fuel(fuel_prefab):
            return _reject(
                cleaned,
                RULE_REFUEL_SAFETY,
                f"燃料安全拦截：严禁燃烧高价值或禁燃物品 ({fuel_prefab})",
            )

        target_prefab = _clean_lower(
            cleaned.get("target_prefab")
            or cleaned.get("target")
            or cleaned.get("building_prefab")
            or cleaned.get("item")
            or cleaned.get("equipment")
            or (matched_building.get("prefab") if matched_building else "")
        )
        if target_prefab in LIGHT_EQUIPMENT_TARGETS and fuel_prefab not in _LIGHT_FUEL_SET:
            return _reject(
                cleaned,
                RULE_REFUEL_SAFETY,
                f"燃料兼容性拦截：照明装备 {target_prefab} 禁止添加 {fuel_prefab}（仅允许 lightbulb/slurtleslime/fireflies）",
            )
        if target_prefab in BURNABLE_TARGETS and fuel_prefab in ({"nitre"} | _LIGHT_FUEL_SET):
            return _reject(
                cleaned,
                RULE_REFUEL_SAFETY,
                f"燃料兼容性拦截：普通火堆/设施 {target_prefab} 不可添加不兼容燃料 {fuel_prefab}",
            )

    elif action_type == "eat":
        prefab = cleaned.get("prefab")
        if not isinstance(prefab, str) or not prefab:
            return _reject(
                cleaned,
                RULE_MALFORMED_ACTION,
                "进食动作格式无效：eat 缺少有效的 prefab",
            )
        if _is_named_seed(prefab):
            return _reject(
                cleaned,
                RULE_EAT_SEED_REDLINE,
                f"种子红线拦截：严禁食用命名作物种子 ({prefab})，必须保留用于农田种植",
            )
        if prefab in _GENERIC_SEEDS:
            hunger_ratio = _extract_hunger_ratio(obs_map)
            if hunger_ratio is None or hunger_ratio > SEED_EAT_HUNGER_REDLINE:
                pct = f"{hunger_ratio * 100:.1f}%" if hunger_ratio is not None else "未知"
                return _reject(
                    cleaned,
                    RULE_EAT_SEED_REDLINE,
                    f"种子红线拦截：当前饱食度 {pct} 高于饥荒红线 15%，禁止食用普通种子 ({prefab})",
                )
            other_foods = _other_safe_carried_foods(obs_map)
            if other_foods:
                preview = ", ".join(other_foods[:4])
                return _reject(
                    cleaned,
                    RULE_EAT_SEED_REDLINE,
                    f"种子红线拦截：背包仍有安全食物 ({preview})，禁止食用普通种子 ({prefab})",
                )

    # ---- Rule 4: Night-Light Lock ----
    if action_type in ("equip", "unequip"):
        world = _as_dict(obs_map.get("world"))
        phase = _clean_lower(world.get("phase") or obs_map.get("phase"))
        raw_moon = _clean_lower(world.get("moon_phase") or obs_map.get("moon_phase"))
        is_full_moon = raw_moon in ("full", "full_moon", "fullmoon")
        nearby_fire = _is_nearby_firepit(obs_map)

        if phase == "night" and not is_full_moon and not nearby_fire:
            equipped = _extract_equipped_slots(obs_map)
            head_item = equipped.get("head")
            hand_item = equipped.get("hands")
            has_active_head_light = bool(
                head_item is not None and head_item[0] in _HEAD_LIGHT_SET and head_item[1]
            )
            holding_hand_light = bool(
                hand_item is not None and hand_item[0] in _HAND_LIGHT_SET and hand_item[1]
            )

            if holding_hand_light and not has_active_head_light:
                held_prefab = hand_item[0] if hand_item else "torch"
                if action_type == "equip":
                    target_item = _clean_lower(cleaned.get("prefab"))
                    target_slot = _normalize_slot_name(cleaned.get("slot"), target_item)
                    is_non_light_hand_swap = (
                        target_item in _NON_LIGHT_HAND_TOOLS
                        or (target_slot == "hands" and target_item not in _HAND_LIGHT_SET)
                    )
                    if is_non_light_hand_swap:
                        return _reject(
                            cleaned,
                            RULE_NIGHT_LIGHT_LOCK,
                            f"夜间光锁拦截：无满月无营火黑夜且未戴矿工帽，手持 {held_prefab} 时禁止切换为非照明手部工具 {target_item}，防止查理秒杀",
                        )
                elif action_type == "unequip":
                    target_item = _clean_lower(cleaned.get("prefab"))
                    target_slot = _normalize_slot_name(cleaned.get("slot"), target_item)
                    if target_slot == "hands" or target_item == held_prefab:
                        return _reject(
                            cleaned,
                            RULE_NIGHT_LIGHT_LOCK,
                            f"夜间光锁拦截：无满月无营火黑夜且未戴矿工帽，禁止卸下手持光源 {held_prefab}",
                        )

    # ---- Rule 5 (second half): Structure Placement Hazard Guard ----
    if action_type in _STRUCTURE_ACTIONS:
        hazards = _parse_active_hazards(hazard_zones, obs_map)
        if hazards:
            place_pt = (
                _parse_point(cleaned)
                or _parse_point(camp_anchor)
                or _parse_point(_as_dict(obs_map.get("buddy")).get("position"))
            )
            if place_pt is not None:
                prefab_label = cleaned.get("prefab") or cleaned.get("recipe_id") or "structure"
                for hz in hazards:
                    dist = math.hypot(place_pt[0] - hz["x"], place_pt[1] - hz["z"])
                    if dist <= hz["radius"]:
                        return _reject(
                            cleaned,
                            RULE_HAZARD_ZONE,
                            f"危险区建造拦截：禁止在活跃危险区 {hz['name']} 内放置建筑 {prefab_label}（距离 {dist:.1f} <= 半径 {hz['radius']:.1f}）",
                        )
                    if dist <= hz["radius"] + HAZARD_BUFFER_MARGIN:
                        warnings.append(
                            f"建筑 {prefab_label} 放置点接近活跃危险区 {hz['name']} 边缘（距离 {dist:.1f}，半径 {hz['radius']:.1f}）"
                        )

    return _accept(cleaned, warnings=warnings)


def validate_and_sanitize_plan(
    raw_actions: Any,
    *,
    slot: str,
    obs: Any,
    role: str = "camp_manager",
    restricted_actions: Iterable[str] | None = None,
    camp_anchor: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Batch-validate, normalize, and deduplicate an LLM-proposed action list.

    Pure, deterministic, zero-I/O, zero-mutation.
    Returns::
        {
            "accepted": [...],
            "rejected": [{"action": ..., "rule": ..., "reason": ...}],
            "warnings": [...],
            "stats": {"total": int, "accepted": int, "rejected": int, "deduplicated": int},
        }
    """
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    warnings: list[str] = []

    if raw_actions is None:
        return {
            "accepted": accepted,
            "rejected": rejected,
            "warnings": warnings,
            "stats": {"total": 0, "accepted": 0, "rejected": 0, "deduplicated": 0},
        }

    if not isinstance(raw_actions, (list, tuple)):
        rejected.append({
            "action": deepcopy(raw_actions),
            "rule": RULE_MALFORMED_PLAN,
            "reason": "动作计划格式无效：raw_actions 必须为列表 (list/tuple)",
        })
        return {
            "accepted": accepted,
            "rejected": rejected,
            "warnings": warnings,
            "stats": {"total": 1, "accepted": 0, "rejected": 1, "deduplicated": 0},
        }

    seen_keys: set[str] = set()
    deduplicated = 0

    for item in raw_actions:
        res = validate_action(
            item,
            slot=slot,
            obs=obs,
            role=role,
            restricted_actions=restricted_actions,
            camp_anchor=camp_anchor,
            hazard_zones=hazard_zones,
        )
        if res["warnings"]:
            for w in res["warnings"]:
                if w not in warnings:
                    warnings.append(w)
        if not res["ok"]:
            rejected.append({
                "action": res["action"],
                "rule": res["rule"],
                "reason": res["reason"],
            })
            continue

        key = _dedup_key(res["action"])
        if key in seen_keys:
            deduplicated += 1
            continue
        seen_keys.add(key)
        accepted.append(res["action"])

    return {
        "accepted": accepted,
        "rejected": rejected,
        "warnings": warnings,
        "stats": {
            "total": len(raw_actions),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "deduplicated": deduplicated,
        },
    }


def format_rejection_feedback(report: Any) -> str:
    """Render a concise Chinese LLM feedback prompt from a validation report.

    Returns ``""`` when there are no rejections and no warnings.
    """
    if not isinstance(report, dict):
        return ""
    rejected = report.get("rejected") if isinstance(report.get("rejected"), list) else []
    warnings = report.get("warnings") if isinstance(report.get("warnings"), list) else []

    if not rejected and not warnings:
        return ""

    lines: list[str] = []
    if rejected:
        lines.append(
            f"【动作安全网关拦截】共拦截 {len(rejected)} 项违规或幻觉动作，下轮规划请严格避开："
        )
        max_items = 10
        for idx, row in enumerate(rejected[:max_items], start=1):
            entry = _as_dict(row)
            act = entry.get("action")
            act_type = act.get("type") if isinstance(act, dict) and act.get("type") else "unknown"
            rule = entry.get("rule") or "unknown_rule"
            reason = entry.get("reason") or "未通过安全校验"
            lines.append(f"{idx}. [{act_type}] ({rule}) {reason}")
        if len(rejected) > max_items:
            lines.append(f"...其余 {len(rejected) - max_items} 项拦截已省略。")
        lines.append("请仅使用当前观测中真实存在的 ID，并严格遵守角色分工、配方、燃料与夜间光源红线。")

    if warnings:
        lines.append("【安全提醒】" + "；".join(str(w) for w in warnings[:5]))

    return "\n".join(lines)
