"""Pure production prerequisite and fallback rules for DST-Buddy (A2).

Read-only, deterministic, zero-network, zero-side-effect.
Consumes live companion observations (plus optional task board / commitments)
and returns structured prerequisite status, missing materials, peer handoff
budgets, explicit block reasons, resume conditions, and safe alternatives.

Design guarantees:
- Never hardcodes recipe ingredient costs (always reads live observation.recipes).
- Surface usable charcoal sources to the planner. Only the current world scan
  can authorize a tree, and the model chooses whether to light it.
- Never recommends crafting a hoe or tilling empty soil when no sowable seeds are
  available or seed reserves would be exhausted.
- Reports exact safe fertilizer sources when soil nutrients are deficient.
- Never recommends crafting duplicate watering cans when one is already owned
  (full or empty), and blocks watering cleanly when no safe freshwater exists.
- Keeps unknown telemetry as None rather than guessing coordinates or seasons.
"""
from __future__ import annotations

from collections import Counter
import math
from typing import Any

from team_capabilities.camp.buddy_camp import FIRE, PORTALS, materials
from team_capabilities.food.buddy_fields import CROPS, SEASONS, SEEDS, SOURCES, field_plan, stock as seed_stock

EMERGENCY_RESERVE: dict[str, int] = {"cutgrass": 5, "twigs": 2, "log": 2}
RARE_DEFER_MATERIALS: frozenset[str] = frozenset(
    {"charcoal", "silk", "gears", "beefalowool", "rabbit", "transistor"}
)
WATERING_PREFABS: frozenset[str] = frozenset({"wateringcan", "premiumwateringcan"})
HOME_ANCHOR_PREFABS: tuple[str, ...] = ("researchlab", "researchlab2", "firepit", "treasurechest")

NUTRIENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "index": 0,
        "key": "growth",
        "label": "催长",
        "sources": SOURCES[0],
        "safety_note": "优先使用腐烂鱼或安全获取的格罗姆黏液，不为肥料浪费可吃食物",
    },
    {
        "index": 1,
        "key": "compost",
        "label": "堆肥",
        "sources": SOURCES[1],
        "safety_note": "优先使用已有腐烂物、堆肥或臭鸡蛋，不为肥料浪费可吃食物",
    },
    {
        "index": 2,
        "key": "manure",
        "label": "粪肥",
        "sources": SOURCES[2],
        "safety_note": "仅在安全路线拾取落单便便或鸟粪，不追危险牛群、不擅闯洞穴",
    },
)

# Declarative production graph (ordered by normal progression; winter prep
# dynamically elevates firepit / heatrock / winter gear).
PRODUCTION_GRAPH: tuple[dict[str, Any], ...] = (
    {
        "id": "portal_site",
        "stage": "P0-A",
        "owner": "forager",
        "requires": (),
        "alternatives": (),
    },
    {
        "id": "campfire",
        "stage": "P0-A",
        "owner": "camp_manager",
        "recipe_id": "campfire",
        "requires": ("portal_site",),
        "alternatives": (),
        "conditional": "emergency_fire",
    },
    {
        "id": "researchlab",
        "stage": "P0-B",
        "owner": "camp_manager",
        "recipe_id": "researchlab",
        "requires": ("portal_site",),
        "alternatives": ("shovel",),
    },
    {
        "id": "home_anchor",
        "stage": "P0-B",
        "owner": "shared",
        "requires": ("portal_site",),
        "alternatives": ("researchlab", "firepit", "treasurechest"),
    },
    {
        "id": "shovel",
        "stage": "P0-B",
        "owner": "camp_manager",
        "recipe_id": "shovel",
        "requires": ("researchlab",),
        "alternatives": ("farm_plow_item", "meatrack"),
    },
    {
        "id": "farm_plow_item",
        "stage": "P0-C",
        "owner": "camp_manager",
        "recipe_id": "farm_plow_item",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("shovel", "meatrack", "cookpot"),
        "conditional": "need_plow",
    },
    {
        "id": "farm_hoe",
        "stage": "P0-C",
        "owner": "camp_manager",
        "recipe_id": "farm_hoe",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("shovel", "cookpot", "meatrack"),
        "conditional": "need_hoe",
    },
    {
        "id": "wateringcan",
        "stage": "P0-C",
        "owner": "camp_manager",
        "recipe_id": "wateringcan",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("farm_cycle", "cookpot", "meatrack"),
        "conditional": "need_wateringcan",
    },
    {
        "id": "hammer",
        "stage": "P0-C",
        "owner": "camp_manager",
        "recipe_id": "hammer",
        "requires": ("researchlab",),
        "alternatives": ("farm_cycle",),
        "conditional": "need_hammer",
    },
    {
        "id": "farm_cycle",
        "stage": "P0-C",
        "owner": "camp_manager",
        "requires": ("home_anchor",),
        "alternatives": ("shovel", "cookpot", "meatrack"),
    },
    {
        "id": "cookpot",
        "stage": "P0-B",
        "owner": "camp_manager",
        "recipe_id": "cookpot",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("farm_cycle", "shovel", "meatrack"),
        "non_blocking_materials": ("charcoal",),
    },
    {
        "id": "meatrack",
        "stage": "P0-B",
        "owner": "camp_manager",
        "recipe_id": "meatrack",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("farm_cycle", "shovel"),
        "non_blocking_materials": ("charcoal",),
    },
    {
        "id": "treasurechest",
        "stage": "P0-C",
        "owner": "camp_manager",
        "recipe_id": "treasurechest",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("farm_cycle", "cookpot"),
    },
    {
        "id": "researchlab2",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "researchlab2",
        "requires": ("home_anchor", "researchlab"),
        "alternatives": ("firepit", "heatrock"),
    },
    {
        "id": "firepit",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "firepit",
        "requires": ("portal_site",),
        "alternatives": ("campfire",),
    },
    {
        "id": "heatrock",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "heatrock",
        "requires": ("researchlab2",),
        "alternatives": ("firepit", "earmuffshat"),
    },
    {
        "id": "earmuffshat",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "earmuffshat",
        "requires": (),
        "alternatives": ("firepit", "heatrock"),
        "conditional": "winter_prep",
    },
    {
        "id": "winterhat",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "winterhat",
        "requires": ("researchlab2",),
        "alternatives": ("earmuffshat", "heatrock", "firepit"),
    },
    {
        "id": "tent",
        "stage": "P1",
        "owner": "camp_manager",
        "recipe_id": "tent",
        "requires": ("home_anchor", "researchlab2"),
        "alternatives": (),
    },
)


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _equipped_prefabs(obs: dict[str, Any]) -> set[str]:
    return {
        str(e.get("prefab"))
        for e in (obs.get("equipment") or [])
        if isinstance(e, dict) and e.get("equipped") and e.get("prefab")
    }


def _carried_prefabs(obs: dict[str, Any]) -> set[str]:
    inv = (obs.get("buddy") or {}).get("inventory") or {}
    eq = {
        str(e.get("prefab"))
        for e in (obs.get("equipment") or [])
        if isinstance(e, dict) and e.get("prefab")
    }
    return {str(k) for k, v in inv.items() if _num(v) and v > 0} | eq


def allocatable_inventory(
    inventory: dict[str, int] | None,
    *,
    committed: dict[str, int] | None = None,
    emergency_reserve: dict[str, int] | None = EMERGENCY_RESERVE,
) -> dict[str, int]:
    """Compute transferable stock: max(0, stock - emergency_reserve - committed)."""
    stock = Counter({k: int(v) for k, v in (inventory or {}).items() if _num(v) and v > 0})
    reserve = emergency_reserve or {}
    held = committed or {}
    out: dict[str, int] = {}
    for prefab, count in stock.items():
        avail = count - max(0, int(reserve.get(prefab, 0))) - max(0, int(held.get(prefab, 0)))
        if avail > 0:
            out[prefab] = avail
    return out


def is_winter_prep(world: dict[str, Any] | None) -> bool:
    w = world or {}
    season = w.get("season")
    if season == "winter":
        return True
    if season == "autumn":
        left = w.get("remaining_days_in_season")
        return _num(left) and left <= 6
    return False


WINTER_FUEL_PER_BUDDY: dict[str, int] = {"cutgrass": 20, "twigs": 20, "log": 20}
WINTER_GEAR_PREFABS: tuple[str, ...] = ("beefalohat", "winterhat", "earmuffshat")


def _safe_carried_hunger_points(obs: dict[str, Any]) -> float:
    """Count only observed safe carried non-seed food hunger points."""
    inv = (obs.get("buddy") or {}).get("inventory") or {}
    total = 0.0
    for f in obs.get("foods") or []:
        name = f.get("prefab")
        if not name or "seeds" in str(name):
            continue
        qty = inv.get(name, 0)
        if not (_num(qty) and qty > 0):
            continue
        hd = f.get("hunger_delta")
        if _num(hd) and hd > 0 and all(_num(f.get(k)) and f[k] >= 0 for k in ("health_delta", "sanity_delta")):
            total += float(qty) * float(hd)
    return round(total, 2)


def evaluate_winter_readiness(
    manager_obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    daily_burn_per_buddy: float | None = None,
    target_food_days: float = 3.0,
) -> dict[str, Any]:
    """Evaluate P1 winter food runway, fuel reserves, and thermal gear readiness.

    Follows the shared accounting contract:
    - Never counts unharvested crops, dishes still in pots, or unverified chests.
    - Leaves ``food_days_remaining`` as None when daily burn rate is unknown.
    """
    obs = manager_obs or {}
    peer = peer_obs or {}
    world = obs.get("world") or {}
    hh = household if isinstance(household, dict) else {}
    hh_members = hh.get("members") if isinstance(hh.get("members"), dict) else {}
    actors = [o for o in (obs, peer) if isinstance(o, dict) and o.get("buddy") and not (o.get("buddy") or {}).get("dead")]
    actor_count = max(1, len(actors))

    # Total safe hunger points from A1 household when verified, else live observations.
    if hh_members and all(isinstance(v, dict) and v.get("verified") and _num(v.get("hunger_points")) for v in hh_members.values()):
        total_hunger_points = round(sum(float(v["hunger_points"]) for v in hh_members.values()), 2)
    else:
        total_hunger_points = round(sum(_safe_carried_hunger_points(o) for o in actors), 2)

    if _num(daily_burn_per_buddy) and daily_burn_per_buddy > 0:
        team_daily_burn = float(daily_burn_per_buddy) * actor_count
        food_days_remaining: float | None = round(total_hunger_points / team_daily_burn, 2)
        food_deficit_points: float | None = round(max(0.0, target_food_days * team_daily_burn - total_hunger_points), 2)
    else:
        food_days_remaining = None
        food_deficit_points = None

    # Fuel reserves (counted once across verified carried stocks).
    if isinstance(hh.get("stock"), dict):
        combined_stock = Counter({k: int(v) for k, v in hh["stock"].items() if _num(v) and v > 0})
    else:
        combined_stock = Counter()
        for o in actors:
            for k, v in ((o.get("buddy") or {}).get("inventory") or {}).items():
                if _num(v) and v > 0:
                    combined_stock[k] += int(v)

    fuel_targets = {k: v * actor_count for k, v in WINTER_FUEL_PER_BUDDY.items()}
    fuel_shortages = {k: max(0, target - combined_stock.get(k, 0)) for k, target in fuel_targets.items()}
    fuel_shortages = {k: v for k, v in fuel_shortages.items() if v > 0}

    # Thermal gear & camp firepit check.
    places = obs.get("places") or {}
    has_firepit = any(
        b.get("prefab") == "firepit" and b.get("status") == "observed"
        for b in (places.get("buildings") or [])
    )
    heatrocks = sum(1 for o in actors if "heatrock" in _carried_prefabs(o))
    winter_hats = sum(1 for o in actors if any(g in _carried_prefabs(o) for g in WINTER_GEAR_PREFABS))
    missing_gear = []
    if not has_firepit:
        missing_gear.append("firepit")
    if heatrocks < actor_count:
        missing_gear.append(f"heatrock×{actor_count - heatrocks}")
    if winter_hats < actor_count:
        missing_gear.append(f"winter_hat×{actor_count - winter_hats}")

    return {
        "winter_prep_active": is_winter_prep(world),
        "season": world.get("season"),
        "remaining_days_in_season": world.get("remaining_days_in_season"),
        "alive_buddies": actor_count,
        "total_hunger_points": total_hunger_points,
        "food_days_remaining": food_days_remaining,
        "food_deficit_points": food_deficit_points,
        "fuel_stock": {k: combined_stock.get(k, 0) for k in WINTER_FUEL_PER_BUDDY},
        "fuel_targets": fuel_targets,
        "fuel_shortages": fuel_shortages,
        "has_firepit": has_firepit,
        "heatrock_count": heatrocks,
        "winter_hat_count": winter_hats,
        "missing_gear": missing_gear,
        # Unknown consumption is not evidence that the food target was met.
        "ready_for_winter": (bool(actors) and not fuel_shortages and not missing_gear
                             and food_days_remaining is not None and food_days_remaining >= target_food_days),
    }


def evaluate_watering(manager_obs: dict[str, Any], farm_plan: dict[str, Any] | None = None) -> dict[str, Any]:
    """Evaluate watering capability; never recommend duplicate watering cans."""
    obs = manager_obs or {}
    field = obs.get("farm") or {}
    world = obs.get("world") or {}
    carried = _carried_prefabs(obs)
    owned_cans = sorted(WATERING_PREFABS & carried)
    has_can = bool(owned_cans or field.get("empty_can"))
    opts = field.get("options") or []
    fill_opt = next((r for r in opts if r.get("action") == "farm_fill"), None)
    water_opt = next((r for r in opts if r.get("action") == "farm_water"), None)
    dry_count = int(field.get("dry") or 0)
    has_field = bool(field.get("has_field") or (field.get("fields") or 0) > 0)
    frozen_season = world.get("season") == "winter"

    if water_opt:
        from executor.farm_queue import care_tiles
        water_action = {"type":"farm_plot", "plot_id":water_opt["id"]}
        plots = care_tiles(water_opt, obs)
        if len(plots) > 1:
            water_action["count"] = min(9, len(plots))
        return {
            "status": "ready",
            "has_can": True,
            "owned_cans": owned_cans,
            "need_craft": False,
            "dry_plants": dry_count,
            "action": water_action,
            "block_reason": None,
            "resume_condition": None,
            "alternatives": (),
        }
    if fill_opt:
        return {
            "status": "ready",
            "has_can": True,
            "owned_cans": owned_cans,
            "need_craft": False,
            "dry_plants": dry_count,
            "action": {"type": "farm_plot", "plot_id": fill_opt["id"]},
            "block_reason": None,
            "resume_condition": None,
            "alternatives": (),
        }
    if field.get("empty_can") or (has_can and dry_count > 0):
        reason = "water_source_frozen" if frozen_season else "water_source_unavailable"
        return {
            "status": "blocked",
            "has_can": True,
            "owned_cans": owned_cans,
            "need_craft": False,
            "dry_plants": dry_count,
            "action": None,
            "block_reason": reason,
            "resume_condition": "降雨、淡水塘解冻或靠近可用淡水塘后补水；不重复造壶，不去海边取水",
            "alternatives": ("farm_cycle", "cookpot", "meatrack", "shovel"),
        }
    if has_field and dry_count > 0 and not has_can:
        if frozen_season:
            return {
                "status": "blocked",
                "has_can": False,
                "owned_cans": [],
                "need_craft": False,
                "dry_plants": dry_count,
                "action": None,
                "block_reason": "water_source_frozen",
                "resume_condition": "冬季淡水塘结冰暂不造壶；待解冻、降雨或选低耗水作物后复查",
                "alternatives": ("farm_cycle", "cookpot", "meatrack"),
            }
        return {
            "status": "needs_tool",
            "has_can": False,
            "owned_cans": [],
            "need_craft": True,
            "dry_plants": dry_count,
            "action": None,
            "block_reason": "missing_wateringcan",
            "resume_condition": "制作水壶并确认附近有可用淡水塘后浇水",
            "alternatives": ("farm_cycle", "cookpot", "meatrack"),
        }
    return {
        "status": "idle",
        "has_can": has_can,
        "owned_cans": owned_cans,
        "need_craft": False,
        "dry_plants": dry_count,
        "action": None,
        "block_reason": None,
        "resume_condition": None,
        "alternatives": (),
    }


def evaluate_seeding(
    manager_obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
    farm_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate seed supply; prevent tilling or crafting a hoe when no sowable seeds exist."""
    obs = manager_obs or {}
    peer = peer_obs or {}
    field = obs.get("farm") or {}
    world = obs.get("world") or {}
    season_code = SEASONS.get(world.get("season"), "?")

    def usable(seed: str) -> bool:
        if seed == "seeds":
            return True
        crop = SEEDS.get(seed)
        if not crop or crop not in CROPS:
            return False
        return season_code == "?" or season_code in CROPS[crop][0]

    bag, bank, chest = seed_stock(obs, field) if obs.get("buddy") else (Counter(), Counter(), None)
    peer_inv = (peer.get("buddy") or {}).get("inventory") or {}
    peer_viable = {
        k: int(v)
        for k, v in peer_inv.items()
        if k in SEEDS and _num(v) and v > 0 and usable(k)
    }
    bag_viable = sum(v for k, v in bag.items() if usable(k))
    bank_viable = sum(v for k, v in bank.items() if usable(k))
    fields_n = int(field.get("fields", int(bool(field.get("has_field")))))
    plants = int(field.get("plants", 0))
    max_plants = 9 * max(1, fields_n) if fields_n else 0
    has_field = fields_n > 0
    spare_to_sow = (not has_field) or plants < 4 * fields_n or (bag_viable + bank_viable) > 4 * fields_n
    has_room = has_field and plants < max_plants

    if not has_field:
        return {
            "allow_till": False,
            "need_hoe": False,
            "bag_viable": bag_viable,
            "bank_viable": bank_viable,
            "peer_viable": peer_viable,
            "block_reason": "no_farm_field",
            "resume_condition": "先用园艺耕作机在家附近开垦出有效农田",
            "alternatives": ("farm_plow_item", "shovel", "cookpot"),
        }
    if bag_viable + bank_viable <= 0:
        hint = "可请肥鱼交接随身种子" if peer_viable else "由外勤采集掉落种子或收获既有作物留种"
        return {
            "allow_till": False,
            "need_hoe": False,
            "bag_viable": 0,
            "bank_viable": 0,
            "peer_viable": peer_viable,
            "block_reason": "no_viable_seeds",
            "resume_condition": f"取得当季具名种子或起步普通种子后恢复翻土播种（{hint}）",
            "alternatives": ("shovel", "cookpot", "meatrack"),
        }
    if not spare_to_sow:
        return {
            "allow_till": False,
            "need_hoe": False,
            "bag_viable": bag_viable,
            "bank_viable": bank_viable,
            "peer_viable": peer_viable,
            "block_reason": "seed_reserve_protected",
            "resume_condition": "当前种子已触及每块田 4 粒留种红线，待下一茬收获扩繁后再继续翻土播种",
            "alternatives": ("farm_cycle", "cookpot", "meatrack"),
        }
    if not has_room:
        return {
            "allow_till": False,
            "need_hoe": False,
            "bag_viable": bag_viable,
            "bank_viable": bank_viable,
            "peer_viable": peer_viable,
            "block_reason": "field_capacity_full",
            "resume_condition": "现有田块已达 9 株上限，待收获空位或满足扩建第二块田条件后再翻土",
            "alternatives": ("farm_cycle", "cookpot", "meatrack"),
        }
    empty_mounds = int(field.get("empty_mounds") or 0)
    carried = _carried_prefabs(obs)
    has_hoe = "farm_hoe" in carried or bool(field.get("hoe_equipped"))
    need_withdraw = bag_viable == 0 and bank_viable > 0 and chest is not None
    tillable = (any(tile.get("phase") == "till" for tile in field["grid"])
                if field.get("grid") else empty_mounds == 0)
    return {
        "allow_till": not need_withdraw and tillable,
        "need_hoe": not has_hoe and tillable,
        "need_withdraw_from_chest": need_withdraw,
        "bag_viable": bag_viable,
        "bank_viable": bank_viable,
        "peer_viable": peer_viable,
        "block_reason": None,
        "resume_condition": None,
        "alternatives": (),
    }


def evaluate_nutrients(
    manager_obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Identify missing soil nutrients and report exact safe fertilizer sources."""
    obs = manager_obs or {}
    peer = peer_obs or {}
    field = obs.get("farm") or {}
    tile = field.get("tile") or {}
    nutrients = tile.get("nutrients")
    demand = tile.get("demand")
    if not (isinstance(nutrients, list) and len(nutrients) == 3 and isinstance(demand, list) and len(demand) == 3):
        return {
            "status": "unknown",
            "missing": [],
            "owned_matching": {},
            "peer_matching": {},
        }
    manager_inv = (obs.get("buddy") or {}).get("inventory") or {}
    peer_inv = (peer.get("buddy") or {}).get("inventory") or {}
    missing = []
    owned_matching: dict[str, int] = {}
    peer_matching: dict[str, int] = {}
    for spec in NUTRIENT_SPECS:
        idx = spec["index"]
        have_n, need_n = nutrients[idx], demand[idx]
        if _num(have_n) and _num(need_n) and have_n < need_n:
            own_hits = {s: int(manager_inv[s]) for s in spec["sources"] if _num(manager_inv.get(s)) and manager_inv[s] > 0}
            peer_hits = {s: int(peer_inv[s]) for s in spec["sources"] if _num(peer_inv.get(s)) and peer_inv[s] > 0}
            owned_matching.update(own_hits)
            peer_matching.update(peer_hits)
            missing.append(
                {
                    "key": spec["key"],
                    "label": spec["label"],
                    "current": have_n,
                    "required": need_n,
                    "deficit": need_n - have_n,
                    "sources": list(spec["sources"]),
                    "owned": own_hits,
                    "peer_owned": peer_hits,
                    "safety_note": spec["safety_note"],
                }
            )
    if not missing:
        return {
            "status": "sufficient",
            "missing": [],
            "owned_matching": {},
            "peer_matching": {},
        }
    return {
        "status": "deficient",
        "missing": missing,
        "owned_matching": owned_matching,
        "peer_matching": peer_matching,
        "resume_condition": "持有对应肥料并在安全白天触发 farm_feed 选项后补肥；无现成肥料时顺路安全收集，不为此空等",
    }


def _nearby_buildings(obs: dict[str, Any], center: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not center or not (_num(center.get("x")) and _num(center.get("z"))):
        return {}
    x, z = center["x"], center["z"]
    places = obs.get("places") or {}
    return {
        p["prefab"]: p
        for p in sorted(places.get("buildings") or [], key=lambda i: i.get("status") == "observed")
        if p.get("status") in ("observed", "unconfirmed")
        and _num(p.get("x"))
        and _num(p.get("z"))
        and math.hypot(p["x"] - x, p["z"] - z) <= 14
    }


def _evaluate_recipe_node(
    spec: dict[str, Any],
    *,
    obs: dict[str, Any],
    nearby: dict[str, dict[str, Any]],
    active_structures: set[str],
    center: dict[str, Any] | None,
    manager_inv: dict[str, int],
    peer_allocatable: dict[str, int],
    node_status: dict[str, str],
    prioritize_pot: bool = False,
) -> dict[str, Any]:
    rid = spec["recipe_id"]
    equipped = _equipped_prefabs(obs)
    recipes = obs.get("recipes") or {}
    b = obs.get("buddy") or {}
    unmet = [dep for dep in spec.get("requires", ()) if node_status.get(dep) != "done"]

    # Already satisfied?
    if rid in equipped or (manager_inv.get(rid, 0) > 0):
        return _node(spec, "done", evidence=f"carried_or_equipped:{rid}")
    if rid == "researchlab" and "researchlab2" in nearby and nearby["researchlab2"].get("status") == "observed":
        return _node(spec, "done", evidence="upgraded_to:researchlab2")
    if rid in nearby:
        row = nearby[rid]
        if row.get("status") == "observed":
            return _node(spec, "done", evidence=f"observed_building:{row.get('id', rid)}")
        return _node(
            spec,
            "blocked",
            block_reason="building_unconfirmed",
            resume_condition=f"回到营地核实已记录建筑 {rid} 是否存在，避免重复建造",
            alternatives=spec.get("alternatives", ()),
        )
    if rid in active_structures:
        return _node(spec, "in_progress", evidence=f"active_board_structure:{rid}")

    r = recipes.get(rid)
    if not r or not r.get("supported") or r.get("product") != rid:
        return _node(
            spec,
            "blocked",
            unmet_requires=unmet,
            block_reason="recipe_unavailable_or_unqueried",
            resume_condition=f"通过实时 recipes 查询确认 {rid} 配方与材料后复查",
            alternatives=spec.get("alternatives", ()),
        )

    needed = materials(r, recipes, manager_inv)
    handoff = {k: min(n, peer_allocatable.get(k, 0)) for k, n in needed.items() if peer_allocatable.get(k, 0) > 0}
    handoff = {k: v for k, v in handoff.items() if v > 0}
    still_missing = dict(needed - Counter(handoff))
    non_blocking = set(spec.get("non_blocking_materials") or ()) | RARE_DEFER_MATERIALS
    rare_missing = sorted(set(still_missing) & non_blocking)
    tech_locked = r.get("reason") == "technology_or_unlock_required"

    if rid == "cookpot" and not unmet and rare_missing == ["charcoal"]:
        from team_capabilities.execution.buddy_action_validator import ignition_options
        trees, torch = ignition_options(obs)
        # A tree makes this project actionable. It never counts as inventory.
        if prioritize_pot or (trees and torch):
            return _node(spec, "needs_materials", missing_materials=dict(needed),
                         handoff_from_peer=handoff, still_to_gather=still_missing,
                         resume_condition="按实际库存补木炭，可自主选安全树制炭，回营核实科技与配方后建锅",
                         alternatives=spec.get("alternatives", ()))

    if rare_missing:
        if "charcoal" in rare_missing:
            resume = "按缺口捡炭、砍焦树或自主选安全树用 ignite_tree(tree_guid) 制炭。点燃后离火，烧完砍树拾炭，入包后复查。"
        else:
            resume = f"安全取得稀缺材料 {', '.join(rare_missing)} 后恢复，暂不阻塞其他生产"
        return _node(
            spec,
            "deferred",
            unmet_requires=unmet,
            missing_materials=dict(needed),
            handoff_from_peer=handoff,
            still_to_gather=still_missing,
            block_reason="missing_rare_material:" + ",".join(rare_missing),
            resume_condition=resume,
            alternatives=spec.get("alternatives", ()),
        )

    if tech_locked or unmet:
        reason = "technology_or_unlock_required" if tech_locked else "prerequisites_unmet"
        resume = "靠近对应科技站（科学机器/炼金引擎）或先完成前置设施后复查"
        return _node(
            spec,
            "deferred",
            unmet_requires=unmet,
            missing_materials=dict(needed),
            handoff_from_peer=handoff,
            still_to_gather=still_missing,
            block_reason=reason,
            resume_condition=resume,
            alternatives=spec.get("alternatives", ()),
        )

    if r.get("ready"):
        if r.get("placement"):
            if "place" not in (obs.get("capabilities") or []):
                return _node(
                    spec,
                    "blocked",
                    block_reason="capability_missing:place",
                    resume_condition="当前能力开放 place 后执行放置",
                    alternatives=spec.get("alternatives", ()),
                )
            pos = b.get("position") or {}
            if center and _num(pos.get("x")) and _num(pos.get("z")) and math.hypot(pos["x"] - center["x"], pos["z"] - center["z"]) <= 10:
                return _node(
                    spec,
                    "ready",
                    candidate_action={
                        "type": "structure",
                        "recipe_id": rid,
                        "prefab": rid,
                        "x": center["x"],
                        "z": center["z"],
                        "radius": 6,
                    },
                    evidence=f"recipe_ready_in_range:{rid}",
                )
            return _node(
                spec,
                "blocked",
                block_reason="out_of_camp_placement_range",
                resume_condition="先安全返回营地中心 10 单位内，再执行建造（禁止远程放置）",
                alternatives=spec.get("alternatives", ()),
            )
        return _node(
            spec,
            "ready",
            candidate_action={"type": "inventory", "prefab": rid, "recipe_id": rid, "count": 1},
            evidence=f"recipe_ready:{rid}",
        )

    return _node(
        spec,
        "needs_materials",
        missing_materials=dict(needed),
        handoff_from_peer=handoff,
        still_to_gather=still_missing,
        resume_condition=f"补齐 {', '.join(f'{k}×{v}' for k, v in sorted(needed.items()))} 后制作 {rid}",
        alternatives=spec.get("alternatives", ()),
    )


def _node(
    spec: dict[str, Any],
    status: str,
    *,
    unmet_requires: list[str] | None = None,
    missing_materials: dict[str, int] | None = None,
    handoff_from_peer: dict[str, int] | None = None,
    still_to_gather: dict[str, int] | None = None,
    block_reason: str | None = None,
    resume_condition: str | None = None,
    alternatives: tuple[str, ...] = (),
    candidate_action: dict[str, Any] | None = None,
    evidence: str | None = None,
) -> dict[str, Any]:
    return {
        "id": spec["id"],
        "stage": spec["stage"],
        "owner": spec["owner"],
        "status": status,
        "requires": list(spec.get("requires", ())),
        "unmet_requires": list(unmet_requires or ()),
        "missing_materials": dict(missing_materials or {}),
        "handoff_from_peer": dict(handoff_from_peer or {}),
        "still_to_gather": dict(still_to_gather or {}),
        "block_reason": block_reason,
        "resume_condition": resume_condition,
        "alternatives": list(alternatives),
        "candidate_action": candidate_action,
        "evidence": evidence,
    }


def evaluate_production(
    manager_obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
    *,
    board: list[dict[str, Any]] | None = None,
    portal: dict[str, Any] | None = None,
    committed_manager: dict[str, int] | None = None,
    committed_peer: dict[str, int] | None = None,
    household: dict[str, Any] | None = None,
    manager_slot: str = "buddy2",
    peer_slot: str = "buddy1",
) -> dict[str, Any]:
    """Evaluate the full production prerequisite graph from current live observations.

    Optionally consumes the read-only A1 ``household`` dict attached by Router
    (using ``members[slot].available`` and ``world_id`` when present, and
    falling back to local observation accounting when absent).
    """
    obs = manager_obs or {}
    peer = peer_obs or {}
    hh = household if isinstance(household, dict) else {}
    hh_members = hh.get("members") if isinstance(hh.get("members"), dict) else {}
    from team_capabilities.camp.buddy_camp import solo_pot_priority
    solo_pot = manager_slot == "buddy1" and not peer and solo_pot_priority(obs,hh)
    world = obs.get("world") or {}
    places = obs.get("places") or {}
    home = places.get("home") or None
    if home and not (_num(home.get("x")) and _num(home.get("z"))):
        home = None
    portal_pt = portal if (portal and _num(portal.get("x")) and _num(portal.get("z"))) else None
    if portal_pt is None:
        for poi in (obs.get("perception") or {}).get("pois") or []:
            if poi.get("prefab") in PORTALS and _num(poi.get("x")) and _num(poi.get("z")):
                portal_pt = {"prefab": poi["prefab"], "x": poi["x"], "z": poi["z"]}
                break
    center = home or portal_pt
    nearby = _nearby_buildings(obs, center)
    winter_prep = is_winter_prep(world)
    trio_pot = (manager_slot == "buddy2" and (obs.get("buddy") or {}).get("prefab") == "wickerbottom"
                and set(hh_members) == {"buddy1","buddy2","buddy4"} and hh.get("complete")
                and world.get("world_id") and world["world_id"] == hh.get("world_id")
                and not winter_prep and world.get("season") == "autumn"
                and "cookpot" not in nearby and "cookpot" not in (hh.get("buildings") or ()))

    raw_manager_inv = (obs.get("buddy") or {}).get("inventory") or {}
    hh_mgr_avail = (hh_members.get(manager_slot) or {}).get("available") if isinstance(hh_members.get(manager_slot), dict) else None
    if isinstance(hh_mgr_avail, dict):
        manager_inv = {k: int(v) for k, v in hh_mgr_avail.items() if _num(v) and v > 0}
        # Preserve non-consumable tools/gear in manager_inv even if omitted from transferable stock.
        for k, v in raw_manager_inv.items():
            if _num(v) and v > 0 and k not in manager_inv and k not in EMERGENCY_RESERVE and not (committed_manager or {}).get(k):
                manager_inv[k] = int(v)
    else:
        manager_inv = {
            k: max(0, int(v) - max(0, int((committed_manager or {}).get(k, 0))))
            for k, v in raw_manager_inv.items()
            if _num(v) and v > 0
        }

    hh_peer_avail = (hh_members.get(peer_slot) or {}).get("available") if isinstance(hh_members.get(peer_slot), dict) else None
    if isinstance(hh_peer_avail, dict):
        peer_alloc = {k: int(v) for k, v in hh_peer_avail.items() if _num(v) and v > 0}
    else:
        peer_alloc = allocatable_inventory(
            (peer.get("buddy") or {}).get("inventory") or {},
            committed=committed_peer,
            emergency_reserve=EMERGENCY_RESERVE,
        )
    active_structures = {
        t["target"].get("prefab")
        for t in (board or [])
        if t.get("status") in ("in_progress", "ready", "maintaining")
        and (t.get("target") or {}).get("type") == "structure"
    }

    growing = field_plan(obs, peer) if obs.get("buddy") else {}
    watering = evaluate_watering(obs, growing)
    seeding = evaluate_seeding(obs, peer, growing)
    nutrients = evaluate_nutrients(obs, peer)
    field = obs.get("farm") or {}

    # Order graph: promote winter essentials during late autumn / winter.
    ordered_specs = list(PRODUCTION_GRAPH)
    if winter_prep:
        # Keep the alchemy engine ahead of the thermal stone that depends on it.
        winter_ids = {"portal_site", "firepit", "researchlab", "home_anchor", "researchlab2", "heatrock", "earmuffshat", "winterhat"}
        front = [s for s in ordered_specs if s["id"] in winter_ids]
        rest = [s for s in ordered_specs if s["id"] not in winter_ids]
        ordered_specs = front + rest

    from team_capabilities.survival.buddy_fire import emergency, ready_pit
    pit = next(s for s in ordered_specs if s["id"]=="firepit")
    ordered_specs.remove(pit)
    ordered_specs.insert(1 if winter_prep or ready_pit(obs,manager_inv) else
                         next(i for i,s in enumerate(ordered_specs) if s["id"]=="home_anchor")+1, pit)
    nodes: list[dict[str, Any]] = []
    node_status: dict[str, str] = {}

    for spec in ordered_specs:
        nid = spec["id"]
        cond = spec.get("conditional")

        # Skip conditional nodes that do not apply right now.
        if cond == "emergency_fire":
            need_fire = emergency(obs, nearby, manager_inv)
            if not need_fire:
                continue
        elif cond == "winter_prep" and not winter_prep:
            continue
        elif cond == "need_hammer" and not field.get("need_hammer"):
            continue
        elif cond == "need_plow":
            if not (home and "has_field" in field):
                continue
            cur_fields = int(growing.get("当前田块", int(bool(field.get("has_field")))))
            target_fields = int(growing.get("目标田块", 1))
            if field.get("plowing"):
                row = _node(
                    spec,
                    "in_progress",
                    evidence="farm_plowing_active",
                    resume_condition="等待园艺耕作机完成开田，不重复制作",
                )
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
            if field.get("site_blocked"):
                row = _node(
                    spec,
                    "blocked",
                    block_reason="plow_site_blocked",
                    resume_condition="白天沿家园周边换一侧空地复查合法开垦点，不重造耕地机",
                    alternatives=spec.get("alternatives", ()),
                )
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
            if field.get("has_field") and cur_fields >= target_fields:
                row = _node(spec, "done", evidence=f"fields:{cur_fields}")
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
        elif cond == "need_hoe":
            if not field.get("has_field"):
                continue
            if not seeding["allow_till"] and not seeding["need_hoe"]:
                row = _node(
                    spec,
                    "blocked",
                    block_reason=seeding["block_reason"] or "till_not_needed",
                    resume_condition=seeding["resume_condition"] or "当前无须空翻土，待具备适种种子与空位后再翻土",
                    alternatives=seeding["alternatives"] or spec.get("alternatives", ()),
                )
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
            if not seeding["need_hoe"]:
                row = _node(spec, "done", evidence="hoe_owned_or_mounds_ready")
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
        elif cond == "need_wateringcan":
            if watering["status"] == "blocked":
                row = _node(
                    spec,
                    "blocked",
                    block_reason=watering["block_reason"],
                    resume_condition=watering["resume_condition"],
                    alternatives=watering["alternatives"],
                    evidence="existing_can_or_frozen_source" if watering["has_can"] else None,
                )
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
            if watering["has_can"]:
                row = _node(spec, "done", evidence="wateringcan_owned:" + ",".join(watering["owned_cans"] or ["empty_can"]))
                nodes.append(row)
                node_status[nid] = row["status"]
                continue
            if not watering["need_craft"]:
                continue

        # Special non-recipe nodes.
        if nid == "portal_site":
            if center:
                row = _node(spec, "done", evidence=f"camp_center:({center['x']},{center['z']})")
            else:
                row = _node(
                    spec,
                    "ready",
                    candidate_action={
                        "type": "explore",
                        "cells": 6,
                        "stop_on_pois": sorted(PORTALS),
                    },
                    resume_condition="找到出生门或安全营地坐标后再放置设施（不猜坐标）",
                )
        elif nid == "home_anchor":
            if home:
                row = _node(spec, "done", evidence=f"home_set:({home['x']},{home['z']})")
            else:
                anchor = next((nearby[p] for p in HOME_ANCHOR_PREFABS if p in nearby and nearby[p].get("status") == "observed"), None)
                if anchor and "home" in (obs.get("capabilities") or []):
                    row = _node(
                        spec,
                        "ready",
                        candidate_action={"type": "set_home", "anchor_id": anchor["id"]},
                        evidence=f"anchor_observed:{anchor['id']}",
                    )
                else:
                    row = _node(
                        spec,
                        "deferred",
                        unmet_requires=["researchlab"],
                        block_reason="no_permanent_anchor",
                        resume_condition="在出生门附近建成常驻设施（科学机器/石火坑/木箱）后各自执行 set_home",
                        alternatives=("researchlab", "firepit", "treasurechest"),
                    )
        elif nid == "farm_cycle":
            if not home:
                row = _node(
                    spec,
                    "deferred",
                    unmet_requires=["home_anchor"],
                    block_reason="home_not_set",
                    resume_condition="设家后再核对家附近农田动作，暂做移栽或备料",
                    alternatives=spec.get("alternatives", ()),
                )
            elif growing.get("下一步"):
                row = _node(spec, "ready", candidate_action=growing["下一步"], evidence="farm_option_observed")
            elif growing.get("种子交接"):
                row = _node(spec, "ready", candidate_action=growing["种子交接"], evidence="verified_seed_bin")
            elif watering["status"] == "blocked":
                row = _node(
                    spec,
                    "blocked",
                    block_reason=watering["block_reason"],
                    resume_condition=watering["resume_condition"],
                    alternatives=watering["alternatives"],
                )
            elif seeding["block_reason"]:
                row = _node(
                    spec,
                    "blocked",
                    block_reason=seeding["block_reason"],
                    resume_condition=seeding["resume_condition"],
                    alternatives=seeding["alternatives"],
                )
            elif nutrients["status"] == "deficient":
                labels = ",".join(item["label"] for item in nutrients["missing"])
                row = _node(
                    spec,
                    "deferred",
                    block_reason="missing_nutrients:" + labels,
                    resume_condition=nutrients["resume_condition"],
                    alternatives=spec.get("alternatives", ()),
                )
            else:
                row = _node(
                    spec,
                    "deferred",
                    block_reason="no_farm_options_now",
                    resume_condition="白天靠近家园农田复查 farm.options，期间推进移栽、备餐或备料",
                    alternatives=spec.get("alternatives", ()),
                )
        else:
            row = _evaluate_recipe_node(
                spec,
                obs=obs,
                nearby=nearby,
                active_structures=active_structures,
                center=center,
                manager_inv=manager_inv,
                peer_allocatable=peer_alloc,
                node_status=node_status,
                prioritize_pot=solo_pot or trio_pot,
            )

        nodes.append(row)
        node_status[nid] = row["status"]

    # Build prioritized actionable queues for camp_manager and forager.
    manager_next = [
        n for n in nodes
        if n["owner"] in ("camp_manager", "shared")
        and n["status"] in ("ready", "needs_materials")
    ]
    if solo_pot or trio_pot:
        manager_next.sort(key=lambda n: n["id"] not in ("researchlab", "home_anchor", "firepit", "cookpot"))
    manager_next = manager_next[:3]
    hh_blocked = hh.get("blocked") if isinstance(hh.get("blocked"), dict) else {}
    peer_empty_search = set(hh_blocked.get(peer_slot) or ())
    forager_next = []
    for n in nodes:
        if n["owner"] == "forager" and n["status"] == "ready":
            forager_next.append({"id": n["id"], "kind": "explore", "action": n["candidate_action"]})
        elif n["status"] == "needs_materials" and (n["handoff_from_peer"] or n["still_to_gather"]):
            avoid = sorted(set(n["still_to_gather"]) & peer_empty_search)
            item = {
                "id": n["id"],
                "kind": "supply",
                "handoff": n["handoff_from_peer"],
                "gather": n["still_to_gather"],
            }
            if avoid:
                item["switch_source_or_region"] = avoid
            forager_next.append(item)
    if nutrients["status"] == "deficient":
        forager_next.append(
            {
                "id": "farm_nutrients",
                "kind": "fertilizer_sources",
                "missing": [
                    {
                        "label": m["label"],
                        "sources": m["sources"],
                        "peer_owned": m["peer_owned"],
                        "safety_note": m["safety_note"],
                    }
                    for m in nutrients["missing"]
                ],
            }
        )

    return {
        "world_id": world.get("world_id") or hh.get("world_id"),
        "day": world.get("day"),
        "phase": world.get("phase"),
        "season": world.get("season"),
        "remaining_days_in_season": world.get("remaining_days_in_season"),
        "winter_prep": winter_prep,
        "camp_center": center,
        "allocatable_peer_stock": peer_alloc,
        "nodes": nodes,
        "next_actions": {
            "camp_manager": manager_next,
            "forager": forager_next[:4],
        },
        "deferred": [
            {
                "id": n["id"],
                "reason": n["block_reason"],
                "resume_condition": n["resume_condition"],
                "alternatives": n["alternatives"],
            }
            for n in nodes
            if n["status"] == "deferred"
        ],
        "blocked": [
            {
                "id": n["id"],
                "reason": n["block_reason"],
                "resume_condition": n["resume_condition"],
                "alternatives": n["alternatives"],
            }
            for n in nodes
            if n["status"] == "blocked"
        ],
        "diagnostics": {
            "watering": watering,
            "seeding": seeding,
            "nutrients": nutrients,
            "winter": evaluate_winter_readiness(obs, peer, household=hh),
        },
    }


def evaluate_from_rows(
    manager_row: dict[str, Any],
    peer_row: dict[str, Any] | None = None,
    *,
    manager_slot: str = "buddy2",
    peer_slot: str = "buddy1",
) -> dict[str, Any]:
    """Convenience entry point accepting Router member rows (reads row['household'] if present)."""
    m_row = manager_row or {}
    p_row = peer_row or {}
    hh = m_row.get("household") or p_row.get("household")
    board = (m_row.get("current_task_board") or {}).get("tasks") or []
    return evaluate_production(
        m_row.get("observation") or {},
        p_row.get("observation") or {},
        board=board,
        portal=m_row.get("camp_portal"),
        household=hh if isinstance(hh, dict) else None,
        manager_slot=manager_slot,
        peer_slot=peer_slot,
    )
