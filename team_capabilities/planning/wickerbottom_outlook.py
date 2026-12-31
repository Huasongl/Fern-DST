"""Wickerbottom's decision inputs. Pure, read-only, zero-I/O, zero-mutation."""
from __future__ import annotations

import math
from typing import Any

from team_capabilities.camp.buddy_camp import materials

SANITY_WARN: float = 120.0
SANITY_CRITICAL: float = 80.0
SANITY_SHADOW_RISK: float = 50.0
SANITY_FLOOR_RATIO: float = 0.25
BOOK_COST_DEFAULT: float = 33.0
STONE_LOW_DURABILITY: float = 0.25
EMERGENCY_RATION_MIN: int = 2
DUO_SIDE_DISH_TARGET: int = 6
LOW_HUNGER_BERRY_TRAP: float = 25.0
TORCH_SAFE_RESERVE: float = 0.70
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
        "healingsalve",
        "birdtrap",
        "bookstation",
        "winterometer",
        "rainometer",
        "meatrack",
        "umbrella",
        "researchlab2",
    }
)

SCIENCE2_PROTOTYPE_SANITY: frozenset[str] = frozenset(
    {
        "footballhat",
        "hambat",
        "sewing_kit",
        "bandage",
        "birdcage",
        "heatrock",
        "icebox",
        "lantern",
        "minerhat",
        "boomerang",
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

SIDE_DISH_FILLERS: frozenset[str] = frozenset(
    {
        "berries",
        "berries_juicy",
        "carrot",
        "ice",
        "acorn",
        "acorn_cooked",
        "potato",
        "tomato",
        "asparagus",
        "garlic",
        "red_cap",
        "green_cap",
        "blue_cap",
        "butterflywings",
    }
)

POT_MEATS: frozenset[str] = frozenset(
    {"meat", "smallmeat", "monstermeat", "froglegs", "drumstick", "pondfish", "fishmeat_small"}
)

VEGGIE_PREFABS: frozenset[str] = frozenset(
    {
        "carrot",
        "potato",
        "tomato",
        "asparagus",
        "garlic",
        "red_cap",
        "green_cap",
        "blue_cap",
        "eggplant",
        "pumpkin",
        "corn",
    }
)

HALF_VEGGIE_PREFABS: frozenset[str] = frozenset({"red_cap", "green_cap", "blue_cap"})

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
    {"move_to", "visit_building", "eat", "give_buddy", "heal", "refuel", "harvest_meal"}
)

RETURN_MOVE_TYPES: frozenset[str] = frozenset({"move_to", "visit_building"})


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


def _has_structure(obs: dict[str, Any], prefab: str) -> bool:
    for b in (obs.get("places") or {}).get("buildings") or ():
        if isinstance(b, dict) and b.get("prefab") == prefab and b.get("status") not in ("missing", "unavailable"):
            return True
    for s in obs.get("structures") or ():
        if isinstance(s, dict) and s.get("prefab") == prefab:
            return True
    return False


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


def sanity_check(
    obs: dict[str, Any],
    board: dict[str, Any] | None = None,
    peer: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarize Wickerbottom's non-sleep sanity economy, Bookcase, and Glommer readiness."""
    board = board or {}
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    world = obs.get("world") or {}
    library = obs.get("library") or {}
    recipes = obs.get("recipes") or {}
    equip = [e for e in obs.get("equipment") or () if isinstance(e, dict)]

    sanity = float(actor["sanity"]) if _num(actor.get("sanity")) else None
    sanity_max = (
        float(actor["sanity_max"])
        if _num(actor.get("sanity_max")) and float(actor["sanity_max"]) > 0
        else 250.0
    )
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
    ready_protos: list[str] = []
    blocked_protos: list[str] = []
    for name in sorted(SCIENCE2_PROTOTYPE_SANITY):
        rec = recipes.get(name)
        if not isinstance(rec, dict) or rec.get("supported") is not True:
            continue
        tech = rec.get("technology")
        if isinstance(tech, dict) and tech.get("SCIENCE") != 2:
            continue
        if rec.get("known") is True or rec.get("can_prototype") is not True:
            continue
        if name in FREE_SCIENCE1_RECIPES:
            continue
        proto_candidates.append(name)
        if rec.get("ready") is True or (
            rec.get("ingredients") and not materials(rec, recipes, stock)
        ):
            ready_protos.append(name)
        else:
            blocked_protos.append(name)

    sanity_foods = [
        _fields(f, "prefab count freshness sanity_delta health_delta")
        for f in obs.get("foods") or ()
        if isinstance(f, dict)
        and f.get("freshness") == "fresh"
        and not f.get("container_guid")
        and f.get("can_eat") is not False
        and _num(f.get("sanity_delta"))
        and float(f["sanity_delta"]) > 0
    ]

    portable_sanity = sum(
        f["sanity_delta"] * f.get("count", 1) for f in sanity_foods
        if _num(f.get("count", 1)) and f.get("count", 1) > 0
    )
    books_summary = []
    low_books = []
    for b in library.get("books") or ():
        if not isinstance(b, dict):
            continue
        prefab = b.get("prefab") or "book_horticulture"
        cost = 50.0 if prefab in ("book_birds", "book_tentacles") else BOOK_COST_DEFAULT
        safe_floor = sanity is not None and (sanity - cost) > sanity_max * SANITY_FLOOR_RATIO
        uses = b.get("uses")
        entry = {
            "prefab": prefab,
            "uses": uses,
            "above_floor": bool(b.get("above_floor")) if "above_floor" in b else safe_floor,
        }
        books_summary.append(entry)
        if _num(uses) and float(uses) <= 1.0:
            low_books.append(prefab)

    glommer_flower_visible = [
        _fields(t, "guid prefab product kind distance x z")
        for t in obs.get("nearby") or ()
        if isinstance(t, dict)
        and (
            t.get("product") in ("glommerflower", "glommerfuel")
            or t.get("prefab") in ("glommerflower", "glommerfuel")
        )
    ]

    # Live visible mushroom POIs (observation.pois / perception.pois) + remembered revisit sites
    live_mushrooms: list[dict[str, Any]] = []
    seen_mush: set[Any] = set()
    for src in (obs.get("pois") or (), (obs.get("perception") or {}).get("pois") or ()):
        for poi in src:
            if not isinstance(poi, dict) or poi.get("prefab") not in ("blue_mushroom", "green_mushroom"):
                continue
            key = poi.get("guid") or (poi.get("prefab"), poi.get("x"), poi.get("z"))
            if key in seen_mush:
                continue
            seen_mush.add(key)
            live_mushrooms.append(_fields(poi, "guid prefab x z distance harvestable"))

    phase = world.get("phase")
    revisit_mushrooms: list[dict[str, Any]] = []
    for note in (board.get("world_map") or {}).get("field_notes") or ():
        if isinstance(note, dict) and note.get("prefab") in ("blue_mushroom", "green_mushroom"):
            row = _fields(note, "prefab x z seen_day open_phase depleted")
            open_phase = row.get("open_phase") or ("night" if row["prefab"] == "blue_mushroom" else "dusk")
            row["open_phase"] = open_phase
            row["本相位开放"] = (phase == open_phase) and not bool(row.get("depleted"))
            revisit_mushrooms.append(row)

    fresh_caps = dict(library.get("fresh_caps") or {})
    raw_blue_in_foods = any(
        isinstance(f, dict) and f.get("prefab") == "blue_cap"
        for f in (obs.get("foods") or ())
    )
    if fresh_caps.get("blue_cap") or stock.get("blue_cap"):
        blue_cap_tip = (
            "blue_cap已在foods可生吃(+20血+12.5饱/-15理智)；回理智须近火用eat(blue_cap_cooked,1)回+10理智/-3血(不回饱食)"
            if raw_blue_in_foods
            else "blue_cap未列在foods(任务板禁下eat生吃，仅作0.5配菜)；回理智须近火用eat(blue_cap_cooked,1)回+10理智/-3血(不回饱食)"
        )
    else:
        blue_cap_tip = None

    near_lit_fire = any(
        isinstance(t, dict) and t.get("lit") and _num(t.get("distance")) and float(t["distance"]) <= 8.0
        for t in (obs.get("refueling") or {}).get("targets") or ()
    )
    flowerhat_equipped = any(e.get("prefab") == "flowerhat" and e.get("equipped") is True for e in equip)
    flowerhat_held = (type(stock.get("flowerhat")) is int and stock["flowerhat"] > 0) or any(
        e.get("prefab") == "flowerhat" for e in equip
    )
    petals_qty = int(stock["petals"]) if type(stock.get("petals")) is int and stock["petals"] > 0 else 0
    nearby_flowers = sum(
        1
        for t in obs.get("nearby") or ()
        if isinstance(t, dict)
        and (t.get("prefab") == "flower" or t.get("product") == "petals")
        and t.get("can_take") is not False
    )
    carried_caps = {
        k: int(fresh_caps.get(k) or stock.get(k) or 0)
        for k in ("green_cap", "blue_cap")
        if int(fresh_caps.get(k) or stock.get(k) or 0) > 0
    }
    peer_caps: dict[str, int] = {}
    if isinstance(peer, dict):
        p_buddy = peer.get("buddy") if isinstance(peer.get("buddy"), dict) else peer
        p_stock = p_buddy.get("inventory") or {}
        peer_caps = {
            k: int(p_stock[k])
            for k in ("green_cap", "blue_cap")
            if type(p_stock.get(k)) is int and p_stock[k] > 0
        }

    tonight_opportunities: list[str] = []
    if flowerhat_equipped:
        tonight_opportunities.append("已佩戴花环(持续缓回理智)")
    elif flowerhat_held:
        tonight_opportunities.append("包内已有花环(flowerhat)可直接equip")
    elif petals_qty >= 12:
        tonight_opportunities.append(f"花瓣充足({petals_qty}片)，可立即合戴花环(flowerhat)")
    if carried_caps:
        cap_desc = "/".join(f"{k}x{v}" for k, v in carried_caps.items())
        if near_lit_fire:
            tonight_opportunities.append(f"近亮火可立即烤吃蘑菇({cap_desc})实得回理智")
        else:
            tonight_opportunities.append(f"包内有待烤蘑菇({cap_desc})，需先到亮火旁烤吃")
    if peer_caps:
        p_desc = "/".join(f"{k}x{v}" for k, v in peer_caps.items())
        tonight_opportunities.append(f"队友持蘑菇({p_desc})，可提前商议交接回火坑烤吃")
    if nearby_flowers > 0:
        tonight_opportunities.append(f"附近可见{nearby_flowers}朵花，顺手采摘每朵+5理智")
    if sanity_foods:
        tonight_opportunities.append(f"随身有{len(sanity_foods)}类新鲜正向理智料理可直接食用")
    if ready_protos:
        tonight_opportunities.append(f"零缺料可做二本原型(+15理智): {','.join(ready_protos[:4])}")

    not_tonight: list[str] = []
    farm_obs = obs.get("farm") if isinstance(obs.get("farm"), dict) else {}
    if int(farm_obs.get("plants") or 0) > 0 and not int(farm_obs.get("ripe") or 0):
        not_tonight.append("在田未熟作物不可计入今晚回理智来源")
    if not _has_structure(obs, "birdcage") and not farm_obs.get("cage"):
        bc_rec = recipes.get("birdcage") or {}
        if bc_rec.get("ingredients") and materials(bc_rec, recipes, stock):
            not_tonight.append("缺芦苇/纸或未建成的鸟笼不可计入今晚回理智来源")
    if blocked_protos:
        not_tonight.append(f"尚缺料的二本原型暂不可计入今晚回理智: {','.join(blocked_protos[:4])}")

    early_tip = None
    day_num = world.get("day")
    if (
        sanity is not None
        and sanity >= SANITY_WARN
        and (sanity < sanity_max - 20.0 or (_num(day_num) and float(day_num) <= 6.0 and sanity < sanity_max - 10.0))
        and tonight_opportunities
    ):
        early_tip = "理智已开始下滑且手边有可用机会，建议开局阶段即顺手落实回理智，不等跌破120再补救。"

    return {
        "当前理智": round(sanity, 1) if sanity is not None else None,
        "理智上限": round(sanity_max, 1),
        "状态": level,
        "需优先恢复": level in ("注意", "告急", "影怪风险"),
        "当下可用回理智机会": tonight_opportunities,
        "不可计入今晚回理智": not_tonight,
        "早期主动维护提示": early_tip,
        "新鲜待烤蘑菇": fresh_caps,
        "蓝蘑菇生熟提示": blue_cap_tip,
        "现场菇点": live_mushrooms[:6],
        "菇点回访（上次目击，采前复查）": revisit_mushrooms[:6],
        "新鲜正向理智食物": sanity_foods[:6],
        "二本原型回理智候选": proto_candidates[:8],
        "零缺料二本原型": ready_protos[:6],
        "书架已建": _has_structure(obs, "bookstation"),
        "低耐久需书架修补": low_books,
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
        "园艺量产复查": {
            "单读基础理智成本": BOOK_COST_DEFAULT,
            "单读后预计理智": round(sanity - BOOK_COST_DEFAULT, 1) if sanity is not None else None,
            "随身新鲜正向料理理智合计": portable_sanity,
            "抵消一次园艺书尚缺理智": max(0, BOOK_COST_DEFAULT - portable_sanity),
            "回补口径": "只算随身新鲜可吃的正收益。野花、未烤蘑菇、田里作物和队友库存另查。",
            "书架提示": "放回有余次的书才可修复，薇克巴顿在12单位内时修复加倍，不恢复人物理智。",
            "核实": "量产田可主动读书，复查催熟结果、收获留种、复播、取餐进食后的理智及书耐久再决定下一读。",
        },
    }


def food_and_sharing(obs: dict[str, Any], peer: dict[str, Any] | None = None) -> dict[str, Any]:
    """Track Wickerbottom's spoilage-sensitive rations, duo side-dishes, and crockpot cues."""
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    foods = [f for f in obs.get("foods") or () if isinstance(f, dict) and f.get("prefab")]
    hunger = float(actor["hunger"]) if _num(actor.get("hunger")) else None

    fresh_ready = []
    stale_items = []
    ready_count = 0
    ready_full_meals = 0
    fresh_side_dishes: dict[str, int] = {}
    fresh_food_prefabs: dict[str, int] = {}

    remaining = dict(stock)
    seen = set()
    for f in foods:
        prefab = f["prefab"]
        guid = f.get("guid")
        if f.get("container_guid") or (guid is not None and guid in seen):
            continue
        if guid is not None:
            seen.add(guid)
        cnt = int(f["count"]) if type(f.get("count")) is int and f["count"] > 0 else 0
        qty = remaining.get(prefab)
        cnt = min(cnt, qty) if type(qty) is int and qty > 0 else 0
        remaining[prefab] = (qty - cnt) if cnt else qty
        h_delta = float(f["hunger_delta"]) if _num(f.get("hunger_delta")) else 0.0
        freshness = f.get("freshness")
        if freshness == "fresh":
            fresh_food_prefabs[prefab] = fresh_food_prefabs.get(prefab, 0) + cnt
            if (cnt and h_delta >= 9.0 and prefab not in ("acorn","seeds","seeds_cooked")
                    and not prefab.endswith("_seeds") and not f.get("spoiled") and not f.get("stale")
                    and all(_num(f.get(k, 0)) and f.get(k, 0) >= 0 for k in ("health_delta","sanity_delta"))):
                ready_count += cnt
                if h_delta >= 25.0:
                    ready_full_meals += cnt
                fresh_ready.append(_fields(f, "prefab count hunger_delta health_delta sanity_delta"))
            if prefab in SIDE_DISH_FILLERS and cnt > 0:
                fresh_side_dishes[prefab] = fresh_side_dishes.get(prefab, 0) + cnt
        elif freshness in ("stale", "spoiled"):
            stale_items.append(_fields(f, "prefab count freshness hunger_delta"))

    # Also count non-perishable/unlisted side-dish inventory (e.g., ice, acorn) when not already counted as stale.
    stale_names = {item["prefab"] for item in stale_items}
    for k in sorted(SIDE_DISH_FILLERS):
        qty = stock.get(k)
        if type(qty) is int and qty > 0 and k not in fresh_side_dishes and k not in stale_names:
            fresh_side_dishes[k] = qty

    side_dish_total = sum(fresh_side_dishes.values())

    # High-value Wickerbottom Crock Pot dish cues from current fresh stock
    meat_total = sum(
        int(stock[k]) for k in POT_MEATS if type(stock.get(k)) is int and stock[k] > 0 and k not in stale_names
    )
    berry_total = fresh_side_dishes.get("berries", 0) + fresh_side_dishes.get("berries_juicy", 0)
    acorn_total = fresh_side_dishes.get("acorn", 0) + fresh_side_dishes.get("acorn_cooked", 0)
    veggie_total = sum(fresh_side_dishes.get(v, 0) for v in VEGGIE_PREFABS)
    veggie_value = sum(
        fresh_side_dishes.get(v, 0) * (0.5 if v in HALF_VEGGIE_PREFABS else 1.0)
        for v in VEGGIE_PREFABS
    )
    ice_total = fresh_side_dishes.get("ice", 0)
    stinger_base = fresh_side_dishes.get("tomato", 0) + fresh_side_dishes.get("asparagus", 0)
    potato_qty = fresh_side_dishes.get("potato", 0)
    garlic_qty = fresh_side_dishes.get("garlic", 0)
    twigs_qty = int(stock["twigs"]) if type(stock.get("twigs")) is int and stock["twigs"] > 0 else 0
    frog_qty = int(stock["froglegs"]) if type(stock.get("froglegs")) is int and stock["froglegs"] > 0 else 0

    pot_cues: list[str] = []
    if potato_qty >= 2 and garlic_qty >= 1 and side_dish_total >= 4:
        pot_cues.append("mashedpotatoes(2土豆+1大蒜+1配菜,+33理智+37.5饱食+20血)")
    if stinger_base >= 1 and ice_total >= 1 and veggie_value > 2.0:
        pot_cues.append("vegstinger(番茄/芦笋+冰+菜,+33理智+25饱食+3血)")
    if meat_total >= 1 and side_dish_total >= 3:
        pot_cues.append("meatballs(1肉+3配菜,+62.5饱食+5理智)")
    if acorn_total >= 1 and berry_total >= 2 and twigs_qty >= 1:
        pot_cues.append("trailmix(烤桦栗+2浆果+枝,+30血+5理智)")
    if frog_qty >= 1 and veggie_total >= 1 and twigs_qty >= 2:
        pot_cues.append("frogglebunwich(蛙腿+蔬菜+2枝,+20血+37.5饱食+5理智)")

    specialty_seeds = {
        k: int(v)
        for k, v in sorted(stock.items())
        if k.endswith("_seeds") and type(v) is int and v > 0
    }
    generic_seeds = int(stock["seeds"]) if type(stock.get("seeds")) is int and stock["seeds"] > 0 else 0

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
        "饱食": round(hunger, 1) if hunger is not None else None,
        "生命": round(float(actor["health"]), 1) if _num(actor.get("health")) else None,
        "立即可食鲜粮": fresh_ready[:8],
        "应急鲜粮份数": ready_count,
        "缺随身应急粮": ready_count < EMERGENCY_RATION_MIN,
        "留种专种(不计入应急粮)": specialty_seeds,
        "普通种子(不计入应急粮)": generic_seeds,
        "双人配菜库存": fresh_side_dishes,
        "配菜总数": side_dish_total,
        "缺双人配菜": side_dish_total < DUO_SIDE_DISH_TARGET,
        "低饱食防大额生采": hunger is not None and hunger < LOW_HUNGER_BERRY_TRAP,
        "变黄或将腐食物": stale_items[:6],
        "挑食变质警告": len(stale_items) > 0,
        "可做锅菜线索": pot_cues,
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
        p_hunger = float(p_buddy["hunger"]) if _num(p_buddy.get("hunger")) else None
        p_ready_meals = sum(
            int(p_stock[k])
            for k in (
                "meatballs",
                "bonestew",
                "frogglebunwich",
                "mashedpotatoes",
                "vegstinger",
                "trailmix",
                "cookedmeat",
                "cookedsmallmeat",
                "froglegs_cooked",
            )
            if type(p_stock.get(k)) is int and p_stock[k] > 0
        )
        result["队友分食参考"] = {
            "队友饱食": round(p_hunger, 1) if p_hunger is not None else None,
            "队友生命": round(float(p_buddy["health"]), 1) if _num(p_buddy.get("health")) else None,
            "队友随身肉与熟菜": p_meats,
        }
        meal_warnings: list[str] = []
        total_full_meals_for_two = ready_full_meals + p_ready_meals + len(ready_pots)
        if hunger is not None and p_hunger is not None and hunger < 55.0 and p_hunger < 55.0 and total_full_meals_for_two < 2:
            meal_warnings.append("双方均偏饿且正餐不足2份，开锅前先定这一锅给谁，另一人另备垫吃或第二锅")
        if len(ready_pots) == 1 and ready_full_meals == 0 and p_hunger is not None and p_hunger < 45.0:
            meal_warnings.append("仅有1锅待取且队友偏饿，避免两人都指望同一锅")
        result["双人分餐核对"] = {
            "小克饱食": round(hunger, 1) if hunger is not None else None,
            "小克立即可食鲜粮份数": ready_count,
            "小克随身正餐份数": ready_full_meals,
            "队友饱食": round(p_hunger, 1) if p_hunger is not None else None,
            "队友随身熟菜份数": p_ready_meals,
            "待取熟锅数": len(ready_pots),
            "核对口径": "区分成菜/取出/递出/对方入包/吃下，同一食材只计一次",
            "预警": meal_warnings,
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
        ("书架", ("bookstation",)),
    ):
        if len(group) == 1 and (stock.get(group[0]) or (group[0] == "bookstation" and _has_structure(obs, "bookstation"))):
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


FARM_TOOLS: tuple[str, ...] = (
    "farm_plow_item",
    "farm_hoe",
    "wateringcan",
    "premiumwateringcan",
    "shovel",
    "hammer",
)

NUTRIENT_LABELS: tuple[str, str, str] = ("催长", "堆肥", "粪肥")


def farm_status(obs: dict[str, Any]) -> dict[str, Any]:
    """Summarize Wickerbottom's home farm, tools, tile nutrients, weeds, water, and bird breeding."""
    farm = obs.get("farm") or {}
    tile = farm.get("tile") if isinstance(farm.get("tile"), dict) else {}
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    equip = [e for e in obs.get("equipment") or () if isinstance(e, dict)]
    recipes = obs.get("recipes") or {}
    world = obs.get("world") or {}

    out = _fields(
        farm,
        "near_home plowing fields plants dry untended empty_mounds weeds_or_rot need_hoe grid "
        "need_shovel need_hammer hazardous_weed empty_can need_water_refill water_trip "
        "hoe_equipped site_blocked trial_only demand cage bird_trap bird_held "
        "seed_types seed_bin supplies_bin",
    )
    if "weeds_or_rot" not in out and "weeds_or_rot" in tile:
        out["weeds_or_rot"] = tile["weeds_or_rot"]
    if "demand" not in out and "demand" in tile:
        out["demand"] = tile["demand"]

    held_tools: dict[str, bool] = {}
    for tool_name in FARM_TOOLS:
        has_tool = (type(stock.get(tool_name)) is int and stock[tool_name] > 0) or any(
            e.get("prefab") == tool_name and e.get("usable", True) is not False for e in equip
        )
        if has_tool:
            held_tools[tool_name] = True
    out["随身种田工具"] = held_tools

    carried_seeds = {
        k: int(v)
        for k, v in sorted(stock.items())
        if (k == "seeds" or k.endswith("_seeds")) and type(v) is int and v > 0
    }
    out["随身可播种子"] = carried_seeds

    if tile:
        nutrients = tile.get("nutrients") if isinstance(tile.get("nutrients"), list) else []
        demand = tile.get("demand") if isinstance(tile.get("demand"), list) else []
        missing_nutrients = [
            NUTRIENT_LABELS[i]
            for i in range(min(3, len(nutrients), len(demand)))
            if _num(nutrients[i]) and _num(demand[i]) and float(nutrients[i]) < float(demand[i])
        ]
        tile_summary: dict[str, Any] = {
            "养分": nutrients,
            "需求": demand,
            "缺肥维度": missing_nutrients,
        }
        if tile.get("counts"):
            tile_summary["在田作物"] = dict(tile["counts"])
        if tile.get("family"):
            tile_summary["邻株家族"] = dict(tile["family"])
        if tile.get("giants"):
            tile_summary["巨型待敲"] = tile["giants"]
        if "water_ready" in tile:
            tile_summary["水壶就绪"] = bool(tile["water_ready"])
        out["田块养分与作物"] = tile_summary

    tool_bills: dict[str, Any] = {}
    for label, prefab in (
        ("耕地机", "farm_plow_item"),
        ("园艺锄", "farm_hoe"),
        ("浇水壶", "wateringcan"),
        ("鸟笼", "birdcage"),
    ):
        if held_tools.get(prefab) or (prefab == "birdcage" and (_has_structure(obs, "birdcage") or farm.get("cage"))):
            tool_bills[label] = {"已有": True}
            continue
        rec = recipes.get(prefab) or {}
        if rec.get("buffered"):
            tool_bills[label] = {"还缺": {}}
        elif rec.get("supported") and rec.get("ingredients"):
            tool_bills[label] = {"还缺": dict(materials(rec, recipes, stock))}
    if tool_bills:
        out["种田工具缺料试算"] = tool_bills

    blockers: list[str] = []
    season = world.get("season")
    rem_days = world.get("remaining_days_in_season")
    soon_change = _num(rem_days) and float(rem_days) <= 3.0
    fields = int(farm.get("fields") or 0)
    empty_mounds = int(farm.get("empty_mounds") or 0)
    if farm.get("near_home") is False:
        blockers.append("未近营地8格内，仍可按现场 farm_fill 在淡水塘补水，返田再查作物")
    elif fields and not farm.get("options") and not farm.get("plowing"):
        blockers.append("到营地不等于到田边，靠近已开地块复查作物、土壤和锄头")
    if soon_change:
        blockers.append("临近换季(<=3天)，暂缓新开田或播下季失效种子")
    if fields == 0 and not farm.get("plowing") and not held_tools.get("farm_plow_item") and not soon_change and season in ("autumn", "spring"):
        blockers.append("尚未开田，需先做耕地机(farm_plow_item)于白天开地")
    if farm.get("site_blocked"):
        blockers.append("开田点被占用，需清理营地周边空地")
    if farm.get("need_hoe") or (not farm.get("grid") and fields >= 1 and carried_seeds and not empty_mounds
                               and not farm.get("hoe_equipped") and not farm.get("plowing")):
        if held_tools.get("farm_hoe"):
            blockers.append("需先equip园艺锄(farm_hoe)才能翻土出till选项")
        else:
            blockers.append("需先做并装备园艺锄(farm_hoe)才能翻土开坑")
    if farm.get("need_shovel"):
        blockers.append("装备铲子(shovel)，farm_weed 清杂、farm_level 铲旧空坑，按当前选项逐个确认")
    if farm.get("need_hammer"):
        blockers.append("有巨型作物需装备锤子(hammer)执行farm_split后拾取")
    if farm.get("hazardous_weed"):
        blockers.append("田内有危险杂草，避开硬挖")
    if farm.get("empty_can") or farm.get("need_water_refill"):
        blockers.append("水壶已空，白天安全时去淡水池塘执行farm_fill补水")
    if tile.get("counts") and farm.get("trial_only") is not True:
        out["生长选择"] = "自然长冲巨大，或主动选择催熟量产。受影响作物本茬失去巨大资格。"
    if blockers:
        out["田间阻塞提示"] = blockers

    verified = farm.get("verified") if isinstance(farm.get("verified"), dict) else {}
    if farm.get("field_view") in ("partial", "unseen") or ("field_view" not in farm and farm.get("near_home") is False):
        away_info: dict[str, Any] = {"说明": "当前只见局部或未见田，不否定历史实绩，去地块中心复查"}
        if verified.get("last_seen_day"):
            away_info["上次田边核实天"] = verified["last_seen_day"]
        if verified.get("last_seen_plants") is not None:
            away_info["上次可见株数"] = verified["last_seen_plants"]
        if isinstance(verified.get("last_seen_counts"), dict) and verified["last_seen_counts"]:
            away_info["上次可见品种"] = dict(verified["last_seen_counts"])
        out["离田可见性说明"] = away_info

    live_counts = tile.get("counts") if isinstance(tile.get("counts"), dict) else {}
    known_counts = live_counts or (
        verified.get("last_seen_counts") if isinstance(verified.get("last_seen_counts"), dict) else {}
    )
    breed_notes: list[str] = []
    potato_standing = int(known_counts.get("potato") or 0)
    potato_seeds = int(carried_seeds.get("potato_seeds") or 0)
    if potato_standing == 1 and potato_seeds == 0:
        breed_notes.append("当前仅1株土豆，单茬难凑2颗做土豆泥，收获后优先留种扩株再稳做菜")
    non_stinger_active = [
        c
        for c in ("potato", "pumpkin", "garlic", "onion")
        if int(known_counts.get(c) or 0) > 0 or int(carried_seeds.get(c + "_seeds") or 0) > 0
    ]
    if non_stinger_active and farm.get("cage") != "occupied":
        breed_notes.append(
            f"已有品种({','.join(non_stinger_active)})无鸟笼时照常留种复种与扩株，不必干等番茄或鸟笼"
        )
    if breed_notes:
        out["现有品种扩繁提示"] = breed_notes

    out["可执行田间选项"] = [
        _fields(opt, "id action seed material product x z")
        for opt in farm.get("options") or ()
        if isinstance(opt, dict) and opt.get("id")
    ][:10]
    camp_facts = obs.get("camp_facts") if isinstance(obs.get("camp_facts"), dict) else {}
    farm_acceptance = camp_facts.get("农耕验收")
    if isinstance(farm_acceptance, dict):
        out["农耕验收"] = dict(farm_acceptance)
    elif farm_acceptance is not None:
        out["农耕验收"] = farm_acceptance
    return out


def _blocking_non_essential_deps(board: dict[str, Any]) -> list[dict[str, Any]]:
    """Detect non-essential gather or eat tasks that block return-home, eating, or sharing."""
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
            d_type = d_target.get("type")
            if d_type == "inventory" and d_target.get("prefab") in NON_ESSENTIAL_GATHER_PREFABS:
                flagged.append(
                    {
                        "受阻任务": task["id"],
                        "受阻类型": t_type,
                        "非必要前置": dep_id,
                        "前置采集物": d_target.get("prefab"),
                    }
                )
            elif t_type in RETURN_MOVE_TYPES and d_type == "eat":
                flagged.append(
                    {
                        "受阻任务": task["id"],
                        "受阻类型": t_type,
                        "非必要前置": dep_id,
                        "前置采集物": f"eat:{d_target.get('prefab')}",
                    }
                )
    return flagged


def return_safety(obs: dict[str, Any], board: dict[str, Any] | None = None) -> dict[str, Any]:
    """Flag return-home pressure, torch/twig reserve guards, nearby threats, and blocked deps."""
    board = board or {}
    actor = obs.get("buddy") or {}
    stock = actor.get("inventory") or {}
    world = obs.get("world") or {}
    equip = [e for e in obs.get("equipment") or () if isinstance(e, dict)]

    actor_xy = _xy(actor)
    home_xy = _xy((obs.get("places") or {}).get("home"))
    home_dist = _dist(actor_xy, home_xy)

    phase = world.get("phase")
    rem = next((float(world[k]) for k in ("seconds_until_next_phase", "remaining_seconds_in_phase")
                if _num(world.get(k)) and world[k] >= 0), None)

    torches = [
        _fields(e, "guid equipped usable fuel_percent burn_seconds")
        for e in equip
        if e.get("prefab") == "torch"
    ]
    usable_torch_fuel = sum(
        float(t["fuel_percent"])
        for t in torches
        if t.get("usable") is not False and _num(t.get("fuel_percent"))
    )

    twigs_qty = int(stock["twigs"]) if type(stock.get("twigs")) is int and stock["twigs"] > 0 else 0
    grass_qty = int(stock["cutgrass"]) if type(stock.get("cutgrass")) is int and stock["cutgrass"] > 0 else 0
    near_lit_fire = any(
        isinstance(t, dict) and t.get("lit") and _num(t.get("distance")) and float(t["distance"]) <= 8.0
        for t in (obs.get("refueling") or {}).get("targets") or ()
    )
    can_craft_backup_torch = twigs_qty >= 2 and grass_qty >= 2
    lighting_depletion_risk = usable_torch_fuel < TORCH_SAFE_RESERVE and not can_craft_backup_torch and not near_lit_fire
    cookpot_breaks_torch_reserve = (
        usable_torch_fuel < TORCH_SAFE_RESERVE and not near_lit_fire and 6 <= twigs_qty < 8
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
    if lighting_depletion_risk:
        pressures.append("火把低于70%且缺备用2枝2草")
    if cookpot_breaks_torch_reserve:
        pressures.append("建锅将耗光备用火把树枝(需先凑8枝或先合火把)")
    if _num(actor.get("hunger")) and float(actor["hunger"]) < 45.0:
        pressures.append("低饱食需尽快进食")
    if _num(actor.get("health")) and float(actor["health"]) < 65.0:
        pressures.append("低生命需避战回营")

    # Old clients expose only a percentage. DST default dry torch lasts 75s.
    usable = [t for t in torches if t.get("usable") is not False]
    def seconds(t):
        if _num(t.get("burn_seconds")):
            return max(0, t["burn_seconds"])
        return max(0, t["fuel_percent"] * 75) if _num(t.get("fuel_percent")) else 0

    hand = sum(seconds(t) for t in usable if t.get("equipped"))
    reserve = sum(seconds(t) for t in usable if not t.get("equipped"))
    # Concurrent sources burn together. Never add the fire to active torch time.
    nearby_fire = max((f["burn_seconds"] for f in (obs.get("refueling") or {}).get("targets") or ()
                       if isinstance(f, dict) and f.get("lit") and _num(f.get("burn_seconds"))
                       and _num(f.get("distance")) and f["distance"] <= 3), default=0)
    lit = actor.get("in_light")
    coverage = max(hand, nearby_fire if lit is True else 0) + reserve
    required = rem + 10 if phase == "night" and rem is not None and not world.get("isfullmoon") else None
    deficit = math.ceil(max(0, required - coverage)) if required is not None else None
    if required is not None:
        lighting_depletion_risk = bool(deficit) or lit is False
        if deficit:
            pressures.append("已知光源不足以覆盖剩余夜晚和换装余量")
        if lit is False:
            pressures.append("脚下无光")
    blocked = _blocking_non_essential_deps(board)
    return {
        "距营地": home_dist,
        "昼夜相位": phase,
        "当前相位剩余秒": round(rem, 1) if rem is not None else None,
        "火把余量合计": round(usable_torch_fuel, 3),
        "照明秒数估算": {"脚下有光": lit, "手持": int(hand), "备用": int(reserve),
                       "近火": int(nearby_fire), "含换装余量缺秒": deficit,
                       "部分按晴天估计": any(not _num(t.get("burn_seconds")) for t in usable)},
        "可合备用火把(2枝2草)": can_craft_backup_torch,
        "照明防耗尽预警": lighting_depletion_risk,
        "建锅留枝预警": cookpot_breaks_torch_reserve,
        "附近高危威胁": threats,
        "返营压力": pressures,
        "非必要采集阻塞返营或进食": blocked,
    }


def engagement(enemies, hats):
    threats = [e for e in enemies if e.get("targeting_buddy") or e.get("targeting_owner")
               or e.get("hostile") or e.get("prefab") in HIGH_THREATS]
    pursued = [e for e in threats if e.get("targeting_buddy") or e.get("targeting_owner")]
    rows = []
    for e in threats:
        if e.get("prefab") not in {"knight", "knight_nightmare", "hound", "icehound", "firehound"}:
            continue
        near = [other for other in threats if e is not other and
                (dist := _dist(_xy(e), _xy(other))) is not None and dist <= 12]
        rows.append({**_fields(e, "guid prefab distance health x z"), "周边12单位其他威胁": len(near)})
    worn = next((h for h in hats if h.get("equipped")), {})
    spare = max((h for h in hats if not h.get("equipped") and _num(h.get("armor_percent"))),
                key=lambda h: h["armor_percent"], default={})
    return {"同时锁定": len(pursued), "可见目标": rows[:8],
            "当前盔耐久": worn.get("armor_percent"), "最好备用盔": _fields(spare, "guid armor_percent"),
            "检查退路": len(pursued) > 1 or any(r["周边12单位其他威胁"] for r in rows)
                         or (_num(worn.get("armor_percent")) and worn["armor_percent"] < .3)}


def combat_review(obs: dict[str, Any]) -> dict[str, Any]:
    """Expose actual costs and options. No task order or forced hunt."""
    gear = [i for i in obs.get("equipment") or [] if isinstance(i, dict) and i.get("usable") is not False]
    hats = [i for i in gear if i.get("prefab") == "footballhat"]
    weapons = [i for i in gear if _num(i.get("damage")) and i["damage"] > 0 and i.get("prefab") != "torch"]
    weapon = max(weapons, key=lambda i: i["damage"], default={})
    enemies = [e for e in obs.get("enemies") or [] if isinstance(e, dict)]
    dogs = []
    for e in enemies:
        if e.get("prefab") not in ("hound", "firehound", "icehound", "mutatedhound"):
            continue
        row = _fields(e, "prefab guid distance health targeting_buddy")
        if weapon and _num(e.get("health")) and e["health"] > 0:
            row["按面板估计命中次数"] = math.ceil(e["health"] / weapon["damage"])
        dogs.append(row)
    buddy = obs.get("buddy") or {}
    health, maximum = buddy.get("health"), buddy.get("health_max")
    armor = [i["armor_percent"] for i in hats if _num(i.get("armor_percent"))]
    return {
        "猪皮帽": [_fields(i, "guid equipped armor armor_percent") for i in hats],
        "接战复查": engagement(enemies, hats),
        "备帽提示": "检查备用头盔和材料" if armor and max(armor) < .3 else None,
        "可用武器": _fields(weapon, "prefab equipped damage"),
        "猎犬": dogs,
        "附近平静牛候选（移动前复核路线）": [_fields(e, "guid x z distance") for e in enemies
                                  if e.get("prefab") == "beefalo" and e.get("calm_herd")][:5],
        "最近受击": _fields(obs.get("recent_hit") or {}, "attacker damage raw_damage hp helmet armor_left"),
        "缺失生命": max(0, maximum - health) if _num(health) and _num(maximum) else None,
        "回血食物": [_fields(i, "prefab health_delta count freshness") for i in obs.get("foods") or []
                     if isinstance(i, dict) and _num(i.get("health_delta")) and i["health_delta"] > 0][:5],
        "治疗物品": (obs.get("healers") or [])[:4] if isinstance(obs.get("healers"), list) else [],
    }


def outlook(
    obs: dict[str, Any],
    board: dict[str, Any] | None = None,
    peer: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble Wickerbottom's complete read-only decision snapshot."""
    board = board or {}
    food = food_and_sharing(obs, peer)
    if peer is None:
        food["单人配菜库存"] = food.pop("双人配菜库存")
        food.pop("缺双人配菜")
        food["一份肉丸配菜还缺"] = max(0, 3 - food["配菜总数"])
    return {
        "季节": _fields(obs.get("world") or {}, "season remaining_days_in_season phase moonphase isfullmoon"),
        "理智维护": sanity_check(obs, board, peer),
        "分食与口粮": food,
        "保暖与过冬": warmth_and_winter(obs),
        "战斗与恢复": combat_review(obs),
        "农田与园艺": farm_status(obs),
        "返营与风控": return_safety(obs, board),
    }
