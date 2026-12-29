"""Wendy's decision inputs. No dispatch, task reservation or fixed deadlines."""
from collections import Counter

from team_capabilities.camp.buddy_camp import materials

SUPPLIES = frozenset("""
goldnugget beef_bell horn beefalowool log twigs cutgrass pinecone torch rocks flint pigskin silk houndstooth rope ice
berries acorn carrot froglegs froglegs_cooked rabbit trap meat smallmeat monstermeat meatballs bonestew sewing_kit
heatrock footballhat hambat gears spidergland armorwood winterhat beefalohat
earmuffshat pickaxe spear hammer
""".split())
HUNTS = {"spider", "spider_warrior", "spiderqueen", "spiderden", "knight",
         "bishop", "rook", "pigman", "tallbird", "hound"}
DROPS = {"horn", "beefalowool", "silk", "spidergland", "monstermeat", "pigskin", "meat", "gears", "houndstooth"}


def fields(row, keys):
    return {k: row[k] for k in keys.split() if k in row}


def storage(obs):
    """Never silently pool distant, uninspected or other players' chests."""
    farm = obs.get("farm") or {}
    owned = set(farm.get("supplies_bins") or []) if farm.get("solo_storage") else set()
    seen, boxes = set(), []
    for box in obs.get("containers") or ():
        guid = box.get("guid")
        if not guid or guid in seen:
            continue
        seen.add(guid)
        row = fields(box, "guid prefab x z contents_known items_complete")
        row["自建登记"] = guid in owned
        if box.get("contents_known"):
            stock = Counter()
            for stack in box.get("items") or ():
                if stack.get("prefab") in SUPPLIES and type(stack.get("count")) is int:
                    stock[stack["prefab"]] += stack["count"]
            row["已见物资"] = dict(stock)
        boxes.append(row)
    return {"附近容器": boxes, "登记但未见": sorted(owned - seen)}


def extra_costs(recipes, stock):
    """Alternative baskets. Subtract finished gear once, then price shared inputs once."""
    result = {}
    for label, group in (("帐篷和针线包", ("tent", "sewing_kit")),
                         ("猪皮帽和火腿棒", ("footballhat", "hambat")),
                         ("牛铃和牛角帽", ("beef_bell", "beefalohat")),
                         ("另做暖石", ("heatrock",)),
                         ("另备营火和火把", ("campfire", "torch"))):
        if "beefalohat" in group and stock.get("beefalohat"):
            result[label] = {"已备牛角帽": True}
            continue
        bill, unknown = [], []
        for item in group:
            if item in {"sewing_kit", "footballhat", "hambat", "beef_bell", "beefalohat"} and stock.get(item):
                continue
            recipe = recipes.get(item) or {}
            if recipe.get("buffered"):
                continue
            if recipe.get("supported") and recipe.get("ingredients"):
                bill.extend(recipe["ingredients"])
            else:
                unknown.append(item)
        if unknown:
            result[label] = {"配方未确认": unknown}
        else:
            result[label] = {"还缺": dict(materials({"ingredients": bill}, recipes, stock))}
    return result


def combat_helmet(recipes, stock, equipment):
    """Price protection on its own, regardless of fresh meat for a ham bat."""
    hats = [h for h in equipment if h.get("prefab") == "footballhat"]
    wearable = [h for h in hats if h.get("usable")]
    state = ("已装备" if any(h.get("equipped") for h in wearable) else
             "可换上" if wearable else "不可用" if hats else
             "在包待核对" if stock.get("footballhat") else "未备")
    report = {"状态": state}
    if wearable or (not hats and stock.get("footballhat")):
        return report
    recipe = recipes.get("footballhat") or {}
    if recipe.get("supported") and recipe.get("ingredients"):
        report["还缺"] = {} if recipe.get("buffered") else dict(materials(recipe, recipes, stock))
        report.update(fields(recipe, "ready reason"))
    else:
        report["配方未确认"] = True
    return report


def outlook(obs, board):
    actor = obs["buddy"]
    stock = actor.get("inventory") or {}
    thermal = obs.get("thermal") or {}
    equip = obs.get("equipment") or ()
    sight = obs.get("perception") or {}
    areas = board.get("world_map") or {}
    clues = areas.get("field_notes") or []
    return {
        "季节": fields(obs.get("world") or {}, "season remaining_days_in_season phase"),
        "随身": {k:v for k,v in stock.items() if k in SUPPLIES},
        "容器另计": storage(obs),
        "热源": [fields(t, "building_id prefab lit fuel_percent distance")
               for t in (obs.get("refueling") or {}).get("targets") or ()][:4],
        "猪皮头盔": combat_helmet(obs.get("recipes") or {}, stock, equip),
        "保暖": fields(thermal, "stones winter_insulation"),
        "照明和战备": [fields(t, "prefab equipped usable fuel_percent armor damage")
                    for t in equip if t.get("armor") or t.get("damage") or t.get("prefab") == "torch"][:10],
        "各方案按随身单独试算": extra_costs(obs.get("recipes") or {}, stock),
        "姐姐": {k:obs[k] for k in ("sister_summoned", "sister_health", "sister_health_max",
                  "sister_distance", "sister_target", "sister_active", "sister_combat_hits") if k in obs},
        "姐姐的花与当前指令": obs.get("sister_commands"),
        "牛铃和牛群": obs.get("beefalo_hunt"),
        "取丝复查": {
            "已入包": stock.get("silk", 0),
            "可拾未入包": [fields(e, "guid x z distance") for e in obs.get("nearby") or ()
                       if e.get("kind") == "pickup" and e.get("product") == "silk" and e.get("can_take")][:6],
            "可见蛛后": [fields(e, "guid distance x z") for e in obs.get("enemies") or ()
                     if e.get("prefab") == "spiderqueen"][:3],
        },
        "附近蛛巢": [fields(p, "guid x z stage health guards_inside")
                  for p in sight.get("pois") or () if p.get("prefab") == "spiderden"],
        "可见战况": [fields(t, "prefab guid distance health health_max targeting_buddy x z")
                  for t in obs.get("enemies") or () if t.get("prefab") in HUNTS][:12],
        "地面战利品未入包": [fields(t, "product guid distance x z")
                       for t in obs.get("nearby") or () if t.get("kind") == "pickup"
                       and t.get("can_take") and t.get("product") in DROPS][:10],
        "可选野外猪房": [fields(t, "guid x z distance remaining") for t in obs.get("work_targets") or ()
                       if t.get("work") == "HAMMER" and t.get("prefab") == "pighouse"],
        "可选野外猪头柱": [fields(t, "guid x z distance remaining") for t in obs.get("work_targets") or ()
                       if t.get("work") == "HAMMER" and t.get("prefab") == "pighead"],
        "上次交战": board.get("last_battle"),
        "历史目击需复查": clues,
        "道路": [fields(c, "gx gz road_kind") for c in sight.get("cells") or () if c.get("road")][:8],
    }
