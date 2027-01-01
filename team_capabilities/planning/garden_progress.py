"""Shared farming review. No task submission or cross-player plot IDs."""
from collections import Counter

from team_capabilities.food.buddy_fields import SEASONS, SEEDS, field_plan, stage_review, stock

STINGER_CROPS = ("tomato", "asparagus")
BREEDS = (*STINGER_CROPS, "potato", "garlic", "pumpkin", "onion")
TOOLS = ("farm_plow_item", "farm_hoe", "wateringcan", "birdtrap", "birdcage", "papyrus")
BIRD = {
    "farm_birdloot": "捡回种子或鸟粪", "farm_birdstore": "将活鸟放入笼中",
    "farm_birdcheck": "查捕鸟器并核实活鸟", "farm_birdset": "安放捕鸟器",
    "farm_birdpumpkin": "用南瓜换种",
    "farm_birdgarlic": "用大蒜换种", "farm_birdonion": "用洋葱换种",
    "farm_birdbait": "留足播种用种后放饵", "farm_birdtomato": "用番茄换种",
    "farm_birdasparagus": "用芦笋换种", "farm_birdpotato": "用土豆换种",
}


def team_gardens(members):
    """Share sightings by observer, without exposing anyone else's plot handles."""
    return {slot: _garden_view(slot, obs)
            for slot, row in members.items() if (obs := row.get("observation"))
            and (obs.get("farm") or "farm_plot" in (obs.get("capabilities") or ()))}


def _garden_view(slot, obs):
    from team_capabilities.camp.buddy_camp import materials
    bag = (obs.get("buddy") or {}).get("inventory") or {}
    farm = obs.get("farm") or {}
    verified = farm.get("verified") or {}
    visible = farm.get("field_view") == "full"
    partial = farm.get("field_view") == "partial"
    result = {"耕作者": slot, "当前田块": farm.get("fields") if visible else ("局部可见" if partial else "离田待复查")}
    if not visible and "last_seen_fields" in verified:
        result["上次目视"] = dict(天=verified.get("last_seen_day"), 田块=verified["last_seen_fields"])
        if isinstance(verified.get("last_seen_counts"), dict):
            result["上次目视"]["品种"] = verified["last_seen_counts"]
    if visible or partial:
        result["田况" if visible else "仅可见部分"] = {k:farm[k] for k in
            ("plants","ripe","dry","untended","need_shovel","empty_can","water_trip","grid","need_hoe") if k in farm}
    if farm.get("plowing") or bag.get("farm_plow_item") or visible and (farm.get("fields") or 0) >= 2:
        result["耕地机"] = "开垦中" if farm.get("plowing") else ("已携带" if bag.get("farm_plow_item") else "双田已见")
        return result
    recipes = obs.get("recipes") or {}
    recipe = recipes.get("farm_plow_item") or {}
    if recipe.get("supported") and recipe.get("ingredients"):
        missing = materials(recipe, recipes, bag)
        result["如需开田"] = {"耕作者再做一台缺": dict(missing)}
    return result


def garden_review(obs, peer=None, *, peers=()):
    """Both planners see the same milestones. Only the actor sees its legal moves."""
    from team_capabilities.camp.buddy_camp import materials

    members = [v for v in (obs, peer, *peers) if v and v.get("buddy")]
    if not members:
        return {}
    # Wickerbottom can operate the birdcage. Fall back to a confirmed plot capability.
    farmer = next((v for v in members if v["buddy"].get("prefab") == "wickerbottom"), None)
    if not farmer:
        farmer = next((v for v in members if "farm_plot" in (v.get("capabilities") or ())), None)
    if not farmer:
        return {}
    other = next((v for v in members if v is not farmer), {})
    actor = farmer["buddy"]
    sheet = farmer.get("farm") or {}
    world = farmer.get("world") or {}
    day = world.get("day") or 0
    # A valid field option may be just outside the smaller cage scan radius.
    near = sheet.get("near_home") is True
    visible = "fields" in sheet and (near or any(
        v.get("id") and v.get("action", "").startswith("farm_")
        for v in sheet.get("options") or ()))
    if "field_view" in sheet:
        visible = sheet["field_view"] == "full"
    legal = "farm_plot" in (farmer.get("capabilities") or ())
    inv = Counter(actor.get("inventory") or {})
    carried, bank, chest = stock(farmer, sheet)
    verified = sheet.get("verified") if isinstance(sheet.get("verified"), dict) else {}
    sown = verified.get("sown") if isinstance(verified.get("sown"), dict) else {}
    harvest = verified.get("harvest") if isinstance(verified.get("harvest"), dict) else {}
    seed_loot = verified.get("seed_loot") if isinstance(verified.get("seed_loot"), dict) else {}
    specialty_sown = verified.get("specialty_sown") if isinstance(verified.get("specialty_sown"), dict) else {}
    seeds = carried + bank
    crops = {name: seeds[name + "_seeds"] for name in BREEDS}
    at_hand = {name: inv[name] for name in BREEDS if inv[name]}
    peer_bag = Counter()
    for v in members:
        if v is not farmer:
            peer_bag.update(v["buddy"].get("inventory") or {})
    team_items = {k: n for k, n in peer_bag.items() if k in SEEDS or k in
                  (*BREEDS, "ice", "cutreeds", "silk", "papyrus", "log", "boards",
                   "rope", "cutgrass", "flint", "goldnugget", "twigs", "poop", "spoiled_food")}
    field = sheet.get("fields", 0)
    standing = sheet.get("plants", 0) + sheet.get("ripe", 0)
    last_seen_plants = (verified.get("last_seen_plants") or 0) + (verified.get("last_seen_ripe") or 0)
    last_seen_counts = verified.get("last_seen_counts") if isinstance(verified.get("last_seen_counts"), dict) else {}
    first = sum(sown.values()) >= 4 or (visible and standing >= 4) or (not visible and last_seen_plants >= 4)
    cage = sheet.get("cage")
    raised = verified.get("replanted") if isinstance(verified.get("replanted"), dict) else {}
    care = {k: sheet[k] for k in ("dry", "untended", "need_shovel", "need_hammer",
            "hazardous_weed", "empty_can", "water_trip", "site_blocked") if sheet.get(k)}
    tile = sheet.get("tile") or {}
    if tile.get("weeds_or_rot"):
        care["杂草或腐败"] = tile["weeds_or_rot"]
    nutrients = tile.get("nutrients") or ()
    demand = tile.get("demand") or ()
    if demand:
        short = {label: want - have for label, want, have in
                 zip(("催长", "堆肥", "粪肥"), demand, nutrients) if want > have}
        if len(nutrients) < len(demand):
            care["养分"] = "待复查"
        elif short:
            care["养分缺口"] = short
    cared = any(verified.get(k) for k in ("farm_tend", "farm_water", "farm_feed"))
    # A dispatched action, a random sprout and a fed bird prove none of the later steps.
    home = (farmer.get("places") or {}).get("home") or {}
    inspected = bool(visible and field and (standing or harvest) and cared and not care)
    checked_away = bool(not visible and field and cared and home.get("anchor_id")
                         and day >= 6 and verified.get("care_day") == day)
    checks = [
        (2, "确认营地", bool(home.get("anchor_id"))),
        (2, "备四粒种", sum(seeds.values()) + sum(sown.values()) >= 4 or first),
        (3, "耕地落成", field > 0),
        (4, "播下四株", first),
        (6, "照料与水肥复查", inspected or checked_away),
        (8, "首收进包", bool(harvest)),
        (8, "捕鸟入笼", cage == "occupied"),
        (10, "番茄或芦笋定向留种", any(crops[k] or raised.get(k + "_seeds") for k in STINGER_CROPS)),
        (10, "番茄或芦笋复种", any(raised.get(k + "_seeds") for k in STINGER_CROPS)),
    ]
    missing = [f"D{due} {name}" for due, name, done in checks if not done and day >= due]
    existing_saved_seeds = {
        name: crops[name] or raised.get(name + "_seeds", 0) or seed_loot.get(name + "_seeds", 0)
        for name in BREEDS
        if crops[name] or raised.get(name + "_seeds") or seed_loot.get(name + "_seeds")
    }
    existing_replanted = {
        name: raised.get(name + "_seeds", 0)
        or specialty_sown.get(name + "_seeds", 0)
        or sown.get(name + "_seeds", 0)
        for name in BREEDS
        if raised.get(name + "_seeds") or specialty_sown.get(name + "_seeds") or sown.get(name + "_seeds")
    }
    observed_counts = (tile.get("counts") if isinstance(tile.get("counts"), dict) and visible else last_seen_counts) or {}
    observed_family = (tile.get("family") if isinstance(tile.get("family"), dict) and visible else {}) or {}
    multi_crop = {}
    family_crop = {}
    for name in BREEDS:
        standing_n = int(observed_counts.get(name) or 0)
        next_pool = standing_n + int(crops[name] or 0)
        if standing_n >= 2 or next_pool >= 2:
            multi_crop[name] = {"在田或上次可见": standing_n, "可播专种": int(crops[name] or 0)}
        if int(observed_family.get(name) or 0) >= 4 or standing_n >= 4:
            family_crop[name] = max(int(observed_family.get(name) or 0), standing_n)
    potato_n = int(observed_counts.get("potato") or 0) + int(crops["potato"] or 0)
    garlic_n = int(observed_counts.get("garlic") or 0) + int(crops["garlic"] or 0)
    if potato_n >= 2 and garlic_n >= 1:
        mash_track = "已具备土豆(>=2)与大蒜(>=1)扩繁基础，可逐步衔接奶油土豆泥(+33理智)"
    elif potato_n == 1:
        mash_track = "目前仅1株/1粒土豆，收获后优先留种扩株，暂勿指望单茬凑齐2颗做土豆泥"
    else:
        mash_track = "待首收或扩种土豆与大蒜"
    stinger_seeded = any(crops[k] or raised.get(k + "_seeds") for k in STINGER_CROPS)
    stinger_replanted = any(raised.get(k + "_seeds") for k in STINGER_CROPS)
    variety_tracks = {
        "首收已核实": dict(harvest),
        "已有品种留种": existing_saved_seeds,
        "已有品种复种": existing_replanted,
        "同种扩种": {
            "多株扩繁(>=2)": multi_crop,
            "成组家族(>=4)": family_crop,
            "土豆泥路线": mash_track,
        },
        "番茄或芦笋专项": {
            "定向留种": stinger_seeded,
            "复种": stinger_replanted,
            "说明": "蔬菜鸡尾酒专项路线，与土豆/南瓜/大蒜等已有品种扩繁分列核对",
        },
    }
    if cage != "occupied":
        variety_tracks["无鸟笼留种说明"] = "无鸟笼时照常靠作物留种与扩株，具备材料后再建鸟笼定向换种"

    history_facts = []
    if home.get("anchor_id"):
        history_facts.append("已确认营地")
    if field > 0:
        history_facts.append(f"已开田({field}块)")
    if first:
        history_facts.append("已核实首播>=4株")
    if cared:
        history_facts.append("已有照料/浇水/补肥实绩")
    if harvest:
        history_facts.append(f"已首收({','.join(sorted(harvest))})")
    if existing_saved_seeds:
        history_facts.append(f"已有品种留种({','.join(sorted(existing_saved_seeds))})")
    if existing_replanted:
        history_facts.append(f"已有品种复种({','.join(sorted(existing_replanted))})")
    if multi_crop:
        history_facts.append(f"同种扩种({','.join(sorted(multi_crop))})")
    if cage == "occupied" or verified.get("last_seen_cage") == "occupied":
        history_facts.append("已核实捕鸟入笼")

    pending_recheck = []
    if not home.get("anchor_id") or not legal:
        pending_recheck.append("重载或未锚定时需先重认营地与建筑(set_home)")
    if not visible:
        pending_recheck.append("当前离田，水肥/照料/熟果与在田株数待返营复查(不否定历史实绩)")
    if not near:
        pending_recheck.append("未近营地8格，鸟笼与种子箱状态待近营复查")
    if visible and "养分" in care:
        pending_recheck.append("当前田块养分数据待复查")

    evidence_split = {
        "当前可见性": (
            "近营田边可见" if near
            else ("田边可见(鸟笼待近营复查)" if visible
                  else ("未核实营地或重载待重认" if not home.get("anchor_id") or not legal
                        else "离田不可见(仅当前未见，不否定历史实绩)"))
        ),
        "同存档已核实实绩": history_facts,
        "当前田边眼前缺口": care if visible else "离田未见，返营后复查",
        "离田或重载待复查项": pending_recheck,
        "存档边界": (
            "已沿用同世界同营地存档实绩" if verified.get("restored_from_save")
            else "本次载入同营地实绩(回档或新图不混用)"
        ),
    }

    result = {
        "耕作角色": actor.get("prefab"), "到期未核实": missing,
        "下个检查": next((f"D{d} {name}" for d, name, done in checks if not done), "核对下一茬和库存"),
        "品种路线验收": variety_tracks,
        "证据区分": evidence_split,
        "地块": field if "fields" in sheet else "待核实",
        "随身种子": dict(carried), "种子箱": dict(bank) if chest else "未核实",
        "可换种原料": at_hand, "队友另持未交接": team_items,
        "本次载入同营地实绩": verified,
        "鸟笼": cage or "待近营复查", "捕鸟器": sheet.get("trap_state") or
            ("未见" if cage else "未核实"), "活鸟在手": sheet.get("bird_held"),
        "笼旁掉落待拾": sheet.get("bird_drops") or {},
    }
    if sheet.get("grid"):
        result["九宫格整地"] = sheet["grid"]
        result["播种条件"] = "逐田清杂、铲除旧散坑、锄齐九格再播，已种格计入占位。旧田有偏位作物待收后重整。不猜地块编号。"
    if visible:
        patrol = stage_review(sheet, SEASONS.get((farmer.get("world") or {}).get("season")))
        if patrol:
            result["逐田巡查"] = patrol
        checks = sheet.get("giant_checks") or []
        if checks:
            result["巨大化逐株"] = checks[:20]
        # A harvested vegetable, a seed on the ground and a sown plant are
        # distinct. Count only proven portable seeds towards the next sowing.
        breeding = {}
        for name, target in (("potato", 8), ("tomato", 8), ("pumpkin", 8), ("garlic", 4)):
            group = [v for v in checks if v.get("crop") == name]
            seed = name + "_seeds"
            available = seeds[seed]
            breeding[name] = {"可播": available, "同伴另持": peer_bag.get(seed, 0),
                              "已见生长": len(group), "可独立播四缺": max(0, 4-available),
                              "已见家族达标": sum(v.get("family", 0) >= 4 for v in group),
                              "整批双田缺种": max(0, target-available)}
        result["育种"] = breeding
        result["育种阶段"] = ("同种成组复播，逐株照料" if any(
            v["可播"] >= 4 or v["已见家族达标"] for v in breeding.values())
            else "先照料首茬收专种，成熟即收，有笼鸟用富余菜换种")
        result["催熟"] = ("仅试种田，可评估园艺书和理智成本" if sheet.get("trial_only")
                         else "可选自然长冲巨大，或整批催熟换产量。书会取消作用范围内受影响作物的巨大资格")
        result.update(在田=standing, 成熟待收=sheet.get("ripe", 0), 照料缺口=care)
    if sheet.get("visitors"):
        result["耕作者附近生物与果实"] = sheet["visitors"]
    if checked_away:
        result["当天田检"] = "今日已在田边核实水肥与照料，离营后未复查。"
    if not legal:
        result["复查"] = "核对自家建筑和 set_home，重载后重认建筑；未收到 farm_plot 时不可猜地块。"
    elif not near:
        result["复查"] = ("田边可按当前选项操作，鸟笼另待近营复查。" if visible else
                        "返营近看田块与鸟笼，野外未见不算失败。")
    if not home.get("anchor_id"):
        result["营地"] = "尚未核实营地锚点"
    else:
        result["营地"] = {k:v for k,v in home.items() if k in ("prefab", "x", "z")}
    recipes = farmer.get("recipes") or {}
    needed = {}
    for name in TOOLS:
        if (name == "farm_plow_item" and (field >= 2 or sheet.get("plowing"))
                or name in ("birdcage", "papyrus") and cage in ("empty","occupied","mutant")
                or name == "birdtrap" and (sheet.get("bird_trap") or sheet.get("bird_held") or cage == "occupied")):
            continue
        rec = recipes.get(name) or {}
        if rec.get("supported") is not True:
            continue
        if inv[name]:
            needed[name] = "已携带"
        else:
            needed[name] = {"状态": "就绪" if rec.get("ready") else rec.get("reason", "待核实"),
                            "缺料": dict(materials(rec, recipes, inv))}
    result["单件按耕作者库存试算"] = needed
    if farmer is obs and legal and visible:
        plan = field_plan(farmer, other) if "养分" not in care else {}
        result["田间建议"] = {k: plan[k] for k in ("下一步", "种子交接", "优先播种", "补肥来源",
            "田况", "策略", "配种布局", "养分净偏差", "留种缺口", "补工具", "水源") if k in plan}
        options = sheet.get("options") or ()
        result["捕鸟育种可选"] = [
            {"事项": BIRD[k], "plot_id": v["id"]} for k in BIRD for v in options
            if v.get("action") == k and v.get("id")]
    return result
