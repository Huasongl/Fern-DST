"""Wickerbottom's decision inputs. Pure, read-only, zero-I/O, zero-mutation."""
from __future__ import annotations

import math
from collections import Counter
from typing import Any

from team_capabilities.camp.buddy_camp import materials

SANITY_WARN: float = 120.0
SANITY_CRITICAL: float = 80.0
SANITY_SHADOW_RISK: float = 50.0
SANITY_FLOOR_RATIO: float = 0.25
BOOK_COST_DEFAULT: float = 33.0
STONE_LOW_DURABILITY: float = 0.25
EMERGENCY_RATION_MIN: int = 2
CAMP_FIRE_ROAST_RADIUS: float = 3.0
FAR_FROM_HOME_DIST: float = 65.0
DUSK_RETURN_SECONDS: float = 90.0

# Wickerbottom starts with +1 Science tier; Science-1 recipes are known
# intrinsically and do NOT award +15 prototype sanity.
FREE_SCIENCE1_RECIPES: frozenset[str] = frozenset(
    {
        "spear",
        "armorwood",
        "wateringcan",
        "shovel",
        "boards",
        "cutstone",
        "rope",
        "papyrus",
        "backpack",
        "cookpot",
        "farm_plow_item",
        "farm_hoe",
        "treasurechest",
        "razor",
        "beef_bell",
        "beefalohat",
        "winterhat",
        "earmuffshat",
        "researchlab",
        "researchlab2",
    }
)

SCIENCE2_PROTOTYPE_SANITY: frozenset[str] = frozenset(
    {
        "footballhat",
        "hambat",
        "sewing_kit",
        "bandage",
        "healingsalve",
        "birdcage",
        "birdtrap",
        "heatrock",
        "icebox",
        "bookstation",
        "winterometer",
        "rainometer",
        "meatrack",
        "lantern",
        "minerhat",
        "boomerang",
        "umbrella",
    }
)

HIGH_THREATS: frozenset[str] = frozenset(
    {
        "tentacle",
        "spiderqueen",
        "tallbird",
        "hound",
        "firehound",
        "icehound",
        "knight",
        "bishop",
        "rook",
        "merm",
        "walrus",
        "deerclops",
    }
)

ROASTABLE_RAW: frozenset[str] = frozenset(
    {
        "froglegs",
        "meat",
        "smallmeat",
        "drumstick",
        "acorn",
        "berries",
        "berries_juicy",
        "carrot",
        "potato",
        "tomato",
        "green_cap",
        "blue_cap",
    }
)

NON_ESSENTIAL_GATHER_PREFABS: frozenset[str] = frozenset(
    {
        "petals",
        "berries",
        "berries_juicy",
        "carrot",
        "log",
        "pinecone",
        "acorn",
        "twigs",
        "cutgrass",
        "flint",
        "rocks",
        "seeds",
        "nitre",
        "flower",
    }
)

RETURN_OR_SURVIVAL_TYPES: frozenset[str] = frozenset(
    {"move_to", "eat", "give_buddy", "heal", "refuel", "harvest_meal"}
)


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _xy(obj: Any) -> tuple[float, float] | None:
    if isinstance(obj, dict):
        if _num(obj.get("x")) and _num(obj.get("z")):
            return float(obj["x"]), float(obj["z"])
        pos = obj.get("position")
        if isinstance(pos, dict) and _num(pos.get("x")) and _num(pos.get("z")):
            return float(pos["x"]), float(pos["z"])
    return None


def _dist(a: tuple[float, float] | None, b: tuple[float, float] | None) -> float | None:
    if a is None or b is None:
        return None
    return round(math.hypot(a[0] - b[0], a[1] - b[1]), 2)


def _fields(row: dict[str, Any], keys: str) -> dict[str, Any]:
    return {k: row[k] for k in keys.split() if k in row}


def _find_glommer_clue(obs: dict[str, Any], board: dict[str, Any]) -> dict[str, Any] | None:
    sight = obs.get("perception") or {}
    for poi in sight.get("pois") or ():
        if isinstance(poi, dict) and poi.get("prefab") == "statueglommer":
            return _fields(poi, "guid x z distance")
    world_map = board.get("world_map") or {}
    for note in world_map.get("field_notes") or ():
        if isinstance(note, dict) and note.get("prefab") == "statueglommer":
            return _fields(note, "prefab x z day")
    direct = obs.get("glommer_statue")
    if isinstance(direct, dict) and _xy(direct) is not None:
        return _fields(direct, "guid x z distance")
    return None


def sanity_check(obs: dict[str, Any], board: dict[str, Any] | None = None) -> dict[str, Any]:
    """Summarize Wickerbottom's non-sleep sanity economy and Glommer readiness."""
    board = board or {}
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    world = obs.get("world") or {}
    library = obs.get("library") or {}
    recipes = obs.get("recipes") or {}

    sanity = float(actor["sanity"]) if _num(actor.get("sanity")) else None
    sanity_max = float(actor["sanity_max"]) if _num(actor.get("sanity_max")) and float(actor["sanity_max"]) > 0 else 250.0
    if sanity is None:
        level = "未知"
    elif sanity < SANITY_SHADOW_RISK:
        level = "影怪风险"
    elif sanity < SANITY_CRITICAL:
        level = "告急"
    elif sanity < SANITY_WARN:
        level = "注意"
    else:
        level = "正常"

    # Only Science-2 prototypes (can_prototype and not known) award +15 sanity.
    proto_candidates: list[str] = []
    for name in sorted(SCIENCE2_PROTOTYPE_SANITY):
        rec = recipes.get(name)
        if not isinstance(rec, dict) or rec.get("supported") is not True:
            continue
        if rec.get("known") is True or rec.get("can_prototype") is not True:
            continue
        if name in FREE_SCIENCE1_RECIPES:
            continue
        proto_candidates.append(name)

    sanity_foods = [
        _fields(f, "prefab count freshness sanity_delta health_delta")
        for f in obs.get("foods") or ()
        if isinstance(f, dict) and f.get("freshness") == "fresh"
        and _num(f.get("sanity_delta")) and float(f["sanity_delta"]) > 0
    ]

    books_summary = []
    for b in library.get("books") or ():
        if not isinstance(b, dict):
            continue
        prefab = b.get("prefab") or "book_horticulture"
        cost = 50.0 if prefab in ("book_birds", "book_tentacles") else BOOK_COST_DEFAULT
        safe_floor = sanity is not None and (sanity - cost) > sanity_max * SANITY_FLOOR_RATIO
        books_summary.append(
            {
                "prefab": prefab,
                "uses": b.get("uses"),
                "above_floor": bool(b.get("above_floor")) if "above_floor" in b else safe_floor,
            }
        )

    glommer_flower_visible = [
        _fields(t, "guid prefab product kind distance x z")
        for t in obs.get("nearby") or ()
        if isinstance(t, dict)
        and (t.get("product") in ("glommerflower", "glommerfuel")
             or t.get("prefab") in ("glommerflower", "glommerfuel"))
    ]

    return {
        "当前理智": round(sanity, 1) if sanity is not None else None,
        "理智上限": round(sanity_max, 1),
        "状态": level,
        "需优先恢复": level in ("注意", "告急", "影怪风险"),
        "新鲜待烤蘑菇": dict(library.get("fresh_caps") or {}),
        "新鲜正向理智食物": sanity_foods[:6],
        "二本原型回理智候选": proto_candidates[:8],
        "格罗姆": {
            "雕像线索": _find_glommer_clue(obs, board),
            "月相": world.get("moonphase"),
            "满月": bool(world.get("isfullmoon")),
            "随身花与黏液": {
                k: int(stock[k])
                for k in ("glommerflower", "glommerfuel")
                if type(stock.get(k)) is int and stock[k] > 0
            },
            "附近可见花或黏液": glommer_flower_visible[:4],
        },
        "随身园艺书": books_summary,
        "附近催长候选": dict(library.get("garden") or {}),
    }


def food_and_sharing(obs: dict[str, Any], peer: dict[str, Any] | None = None) -> dict[str, Any]:
    """Track Wickerbottom's freshness-sensitive rations, fire-side eating, and duo sharing."""
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    foods = [f for f in obs.get("foods") or () if isinstance(f, dict) and f.get("prefab")]

    fresh_ready = []
    stale_items = []
    ready_count = 0
    for f in foods:
        prefab = f["prefab"]
        cnt = int(f["count"]) if type(f.get("count")) is int and f["count"] > 0 else 0
        h_delta = float(f["hunger_delta"]) if _num(f.get("hunger_delta")) else 0.0
        freshness = f.get("freshness")
        if freshness == "fresh" and h_delta >= 9.0:
            ready_count += cnt
            fresh_ready.append(_fields(f, "prefab count hunger_delta health_delta sanity_delta"))
        elif freshness in ("stale", "spoiled"):
            stale_items.append(_fields(f, "prefab count freshness hunger_delta"))

    raw_roastable = {
        k: int(stock[k])
        for k in sorted(ROASTABLE_RAW)
        if type(stock.get(k)) is int and stock[k] > 0
    }

    lit_fires = [
        _fields(t, "building_id prefab lit fuel_percent distance")
        for t in (obs.get("refueling") or {}).get("targets") or ()
        if isinstance(t, dict) and t.get("lit")
    ]
    direct_eat_fire = any(
        _num(t.get("distance")) and float(t["distance"]) <= CAMP_FIRE_ROAST_RADIUS
        for t in lit_fires
    )

    ready_pots = [
        _fields(fx, "building_id prefab phase product")
        for fx in (obs.get("camp_work") or {}).get("fixtures") or ()
        if isinstance(fx, dict) and fx.get("prefab") == "cookpot" and fx.get("phase") == "ready"
    ]

    result: dict[str, Any] = {
        "饱食": round(float(actor["hunger"]), 1) if _num(actor.get("hunger")) else None,
        "生命": round(float(actor["health"]), 1) if _num(actor.get("health")) else None,
        "立即可食鲜粮": fresh_ready[:8],
        "应急鲜粮份数": ready_count,
        "缺随身应急粮": ready_count < EMERGENCY_RATION_MIN,
        "变黄或将腐食物": stale_items[:6],
        "待烤生料": raw_roastable,
        "火边可直接独立eat": direct_eat_fire,
        "待取熟锅（单下harvest_meal）": ready_pots[:3],
    }

    if isinstance(peer, dict):
        p_buddy = peer.get("buddy") if isinstance(peer.get("buddy"), dict) else peer
        p_stock = p_buddy.get("inventory") or {}
        p_meats = {
            k: int(p_stock[k])
            for k in ("froglegs", "meat", "smallmeat", "monstermeat", "meatballs", "bonestew")
            if type(p_stock.get(k)) is int and p_stock[k] > 0
        }
        result["队友分食参考"] = {
            "队友饱食": round(float(p_buddy["hunger"]), 1) if _num(p_buddy.get("hunger")) else None,
            "队友生命": round(float(p_buddy["health"]), 1) if _num(p_buddy.get("health")) else None,
            "队友随身肉与熟菜": p_meats,
        }
    return result


def warmth_and_winter(obs: dict[str, Any]) -> dict[str, Any]:
    """Price Wickerbottom's winter insulation options, thermal stone health, and pickaxe trap."""
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    recipes = obs.get("recipes") or {}
    thermal = obs.get("thermal") or {}
    equip = [e for e in obs.get("equipment") or () if isinstance(e, dict)]

    stones = [s for s in thermal.get("stones") or () if isinstance(s, dict)]
    low_stones = [
        _fields(s, "guid durability temp")
        for s in stones
        if _num(s.get("durability")) and float(s["durability"]) < STONE_LOW_DURABILITY
    ]

    equipped_pickaxe = next(
        (
            e.get("guid")
            for e in equip
            if e.get("prefab") == "pickaxe" and e.get("equipped") is True
        ),
        None,
    )

    baskets = {}
    for label, group in (
        ("兔耳罩兜底", ("earmuffshat",)),
        ("冬帽", ("winterhat",)),
        ("牛角帽", ("beefalohat",)),
        ("另做暖石", ("heatrock",)),
        ("针线包", ("sewing_kit",)),
        ("冰箱", ("icebox",)),
        ("浇水壶", ("wateringcan",)),
    ):
        if len(group) == 1 and stock.get(group[0]):
            baskets[label] = {"已有": True}
            continue
        bill: list[dict[str, Any]] = []
        unknown: list[str] = []
        for item in group:
            rec = recipes.get(item) or {}
            if rec.get("buffered"):
                continue
            if rec.get("supported") and rec.get("ingredients"):
                bill.extend(rec["ingredients"])
            else:
                unknown.append(item)
        if unknown:
            baskets[label] = {"配方未确认": unknown}
        else:
            baskets[label] = {"还缺": dict(materials({"ingredients": bill}, recipes, stock))}

    has_head_warmth = any(
        (type(stock.get(hat)) is int and stock[hat] > 0)
        or any(e.get("prefab") == hat for e in equip)
        for hat in ("beefalohat", "winterhat", "earmuffshat")
    )

    return {
        "冬季保暖值": thermal.get("winter_insulation"),
        "已有保暖头饰": has_head_warmth,
        "暖石": stones[:3],
        "暖石低耐久预警": low_stones,
        "手持镐阻塞暖石制作": equipped_pickaxe is not None,
        "手持镐编号": equipped_pickaxe,
        "各方案按随身单独试算": baskets,
    }


def farm_status(obs: dict[str, Any]) -> dict[str, Any]:
    """Summarize Wickerbottom's home farm, weeds, water, nutrients, and bird breeding."""
    farm = obs.get("farm") or {}
    out = _fields(
        farm,
        "near_home plowing fields plants dry untended weeds_or_rot need_shovel "
        "need_water_refill hoe_equipped demand cage bird_trap bird_held",
    )
    out["可执行田间选项"] = [
        _fields(opt, "id action material product")
        for opt in farm.get("options") or ()
        if isinstance(opt, dict) and opt.get("id")
    ][:10]
    return out


def _blocking_non_essential_deps(board: dict[str, Any]) -> list[dict[str, Any]]:
    """Detect non-essential gather tasks that block return-home, eating, or sharing."""
    tasks = [t for t in board.get("tasks") or () if isinstance(t, dict) and t.get("id")]
    by_id = {t["id"]: t for t in tasks}
    flagged: list[dict[str, Any]] = []

    for task in tasks:
        if task.get("status") in ("done", "cancelled", "expired"):
            continue
        target = task.get("target") or {}
        t_type = target.get("type")
        if t_type not in RETURN_OR_SURVIVAL_TYPES:
            continue
        deps = task.get("depends_on") or ()
        for dep_id in deps:
            dep = by_id.get(dep_id)
            if not dep or dep.get("status") in ("done", "cancelled", "expired"):
                continue
            d_target = dep.get("target") or {}
            if d_target.get("type") == "inventory" and d_target.get("prefab") in NON_ESSENTIAL_GATHER_PREFABS:
                flagged.append(
                    {
                        "受阻任务": task["id"],
                        "受阻类型": t_type,
                        "非必要前置": dep_id,
                        "前置采集物": d_target.get("prefab"),
                    }
                )
    return flagged


def return_safety(obs: dict[str, Any], board: dict[str, Any] | None = None) -> dict[str, Any]:
    """Flag return-home pressure, torch reserves, nearby threats, and blocked survival deps."""
    board = board or {}
    actor = obs.get("buddy") or {}
    world = obs.get("world") or {}
    equip = [e for e in obs.get("equipment") or () if isinstance(e, dict)]

    actor_xy = _xy(actor)
    home_xy = _xy((obs.get("places") or {}).get("home"))
    home_dist = _dist(actor_xy, home_xy)

    phase = world.get("phase")
    rem = float(world["remaining_seconds_in_phase"]) if _num(world.get("remaining_seconds_in_phase")) else None

    torches = [
        _fields(e, "guid equipped usable fuel_percent")
        for e in equip
        if e.get("prefab") == "torch"
    ]
    usable_torch_fuel = sum(
        float(t["fuel_percent"])
        for t in torches
        if t.get("usable") is not False and _num(t.get("fuel_percent"))
    )

    threats = [
        _fields(e, "prefab guid distance targeting_buddy x z")
        for e in obs.get("enemies") or ()
        if isinstance(e, dict) and e.get("prefab") in HIGH_THREATS
    ][:8]

    pressures: list[str] = []
    if home_dist is not None and home_dist >= FAR_FROM_HOME_DIST:
        if phase == "night" or (phase == "dusk" and (rem is None or rem <= DUSK_RETURN_SECONDS)):
            pressures.append("夜近且距营地远")
    if obs.get("escape"):
        pressures.append("正在避险脱离")
    if usable_torch_fuel < 0.25 and (phase in ("dusk", "night") or (home_dist is not None and home_dist >= 30.0)):
        pressures.append("照明余量不足")
    if _num(actor.get("hunger")) and float(actor["hunger"]) < 45.0:
        pressures.append("低饱食需尽快进食")
    if _num(actor.get("health")) and float(actor["health"]) < 65.0:
        pressures.append("低生命需避战回营")

    blocked = _blocking_non_essential_deps(board)
    return {
        "距营地": home_dist,
        "昼夜相位": phase,
        "当前相位剩余秒": round(rem, 1) if rem is not None else None,
        "火把余量合计": round(usable_torch_fuel, 3),
        "附近高危威胁": threats,
        "返营压力": pressures,
        "非必要采集阻塞返营或进食": blocked,
    }


def outlook(
    obs: dict[str, Any],
    board: dict[str, Any] | None = None,
    peer: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble Wickerbottom's complete read-only decision snapshot."""
    board = board or {}
    return {
        "季节": _fields(obs.get("world") or {}, "season remaining_days_in_season phase moonphase isfullmoon"),
        "理智维护": sanity_check(obs, board),
        "分食与口粮": food_and_sharing(obs, peer),
        "保暖与过冬": warmth_and_winter(obs),
        "农田与园艺": farm_status(obs),
        "返营与风控": return_safety(obs, board),
    }
