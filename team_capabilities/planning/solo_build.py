"""Shared building guidance for individual planners. No experiment logs or world state."""

from collections import Counter


def skill_root(base):
    # Only trust the paired game's copy when it matches the local, reviewed guides.
    from pathlib import Path
    relative = Path("mods/team_capabilities/skills/play-dst")
    local = base / ".agents/skills/play-dst"
    if not (local / "SKILL.md").is_file():
        local = base / "Fern-DST" / relative
    try:
        game = Path((base / "autostart/game.txt").read_text(encoding="utf-8-sig").strip())
        installed = game / relative
        files = ["SKILL.md", "references/wendy.md", "references/wendy-camp.md", "references/wickerbottom.md",
                 "references/wathgrithr.md"]
        if game.is_absolute() and all((installed / name).read_bytes() == (local / name).read_bytes()
                                      for name in files):
            return installed
    except OSError:
        pass
    return local


def common_guide(skill):
    """One set of field lessons for every planner, including unfamiliar characters."""
    body = (skill / "SKILL.md").read_text(encoding="utf-8-sig")
    start = body.index("## 每次派单")
    return body[start:body.index("## 暂停复盘", start)].strip() + "\n\n" + body[body.index("## 营地的耕作复盘"):].strip()


def role_guide(skill, role):
    if role not in {"wendy", "wathgrithr", "wickerbottom"}:
        return ""
    refs = skill / "references"
    names = [role] + (["wendy-camp"] if role == "wendy" else [])
    return "\n".join((refs / (name + ".md")).read_text(encoding="utf-8-sig") for name in names)


def solo_guide(skill, role):
    character = role_guide(skill, role)
    if not character:
        raise ValueError("Unknown role")
    return common_guide(skill) + "\n" + character


def _budget(obs, tasks, stock):
    """Price one hypothetical basket. Do not reserve items or create work."""
    from team_capabilities.camp.buddy_camp import material_balance, materials

    recipes = obs.get("recipes") or {}
    known = {b.get("prefab") for b in (obs.get("places") or {}).get("buildings") or ()
             if b.get("status") not in ("missing", "unavailable")}
    known.update(b.get("prefab") for b in obs.get("structures") or ())
    planned = Counter()
    for task in tasks:
        target = task.get("target") or {}
        if (task.get("status") not in ("done", "failed", "cancelled", "expired")
                and target.get("type") == "structure" and target.get("prefab")):
            planned[target["prefab"]] += 1
    scenario = planned.copy()
    pot = recipes.get("cookpot") or {}
    if "cookpot" not in known and pot.get("supported"):
        scenario.setdefault("cookpot", 1)
        if (not known.intersection({"researchlab", "researchlab2"})
                and not any(pot.get(k) for k in ("known", "can_prototype", "buffered", "ready"))
                and not scenario["researchlab2"]):
            scenario.setdefault("researchlab", 1)
    bill, priced = [], {}
    for key, count in scenario.items():
        recipe = recipes.get(key) or {}
        if not recipe.get("supported") or not (recipe.get("ingredients") or recipe.get("buffered")):
            continue
        priced[key] = count
        remaining = count - int(bool(recipe.get("buffered")))
        if remaining and recipe.get("ingredients"):
            bill.extend(dict(prefab=i["prefab"], count=i["count"] * remaining)
                        for i in recipe["ingredients"])
    if not priced:
        return {}, Counter(stock)
    missing, free = material_balance({"ingredients": bill}, recipes, stock)
    summary = {"若一起建": priced, "其中已排队": {k:planned[k] for k in priced if planned[k]},
               "合计还缺": dict(missing)}
    torch = recipes.get("torch") or {}
    if torch.get("supported") and torch.get("ingredients"):
        summary["若另备一支火把总缺口"] = dict(materials(
            {"ingredients": bill + torch["ingredients"]}, recipes, stock))
    return summary, free


def _meal_options(obs, tasks, stock):
    """A shopping estimate based on the live catalog, never an executable command."""
    from team_capabilities.camp.buddy_camp import reserved
    from team_capabilities.food.buddy_recipes_planner import predict_crockpot_dish
    from team_capabilities.food.meal_value import meal_rank

    work = obs.get("camp_work") or {}
    if not work.get("available") or "cook_meal" not in (obs.get("capabilities") or ()):
        return []
    from common.camp_work import pending_food
    free = stock.copy()
    free -= pending_food(obs, tasks)
    for item in reserved(tasks, obs):
        free.pop(item, None)
    options = {}
    for recipe in work.get("meals") or ():
        items, product = recipe.get("ingredients"), recipe.get("product")
        if not isinstance(items, list) or len(items) != 4 or not all(isinstance(i,str) for i in items):
            continue
        missing = Counter(items) - free
        n = sum(missing.values())
        if n == 4:
            continue
        try:
            dish = predict_crockpot_dish(items)
        except ValueError:
            continue
        if dish["product"] != product or dish["ambiguous"] or not dish["camp_work_safe"]:
            continue
        rank = meal_rank(product, items, obs["buddy"], missing=n)
        if rank is None or (product in options and options[product][0] <= rank):
            continue
        options[product] = (rank, dict(菜品=product, 食材=dict(Counter(items)), 还缺=dict(missing),
                                       基础饱食=dish["hunger"], 基础回血=dish["health"], 基础理智=dish["sanity"]))
    return [row for _,row in sorted(options.values(), key=lambda pair: pair[0])[:3]]


def _wendy_facts(facts, obs, tasks, stock, board):
    from common.camp_work import pending_food
    from team_capabilities.planning.wendy_outlook import outlook
    facts["出门核对"] = outlook(obs, board)
    actor = obs["buddy"]
    farm = obs.get("farm") or {}
    work = obs.get("camp_work") or {}
    held = pending_food(obs,tasks)
    if held:
        facts["已计划入锅（扣除已装）"] = dict(held)
        facts["仍缺锅料"] = dict(held - Counter(stock))
    perishable = [f for f in obs.get("foods") or () if f.get("freshness") and not f.get("container_guid")]
    if perishable:
        perishable.sort(key=lambda f: (f.get("freshness_ratio") if isinstance(f.get("freshness_ratio"),(int,float))
                                       else {"spoiled":0,"stale":0.4}.get(f["freshness"],1)))
        facts["随身易腐（先列余量低的堆）"] = [
            {k:f[k] for k in ("prefab","count","freshness","freshness_ratio") if k in f}
            for f in perishable[:10]]
    if "free_slots" in actor:
        facts["主物品栏空位"] = actor["free_slots"]
    if "pack_free_slots" in actor:
        facts["背包空位"] = actor["pack_free_slots"]
    if obs.get("set_aside"):
        facts["刚放下（暂不顺捡）"] = [{k:r.get(k) for k in ("product","x","z")}
                                   for r in obs["set_aside"][:6]]
    if farm.get("solo_storage"):
        mine = set(farm.get("supplies_bins") or ())
        facts["自己建的箱子"] = {"登记":farm.get("solo_bin_count"),
                              "附近可见":[{k:c[k] for k in ("guid","free_slots","x","z") if k in c}
                                       for c in obs.get("containers") or () if c.get("guid") in mine]}
    if "inventory" in actor:
        facts["随身过冬物资（不含箱子）"] = {k:stock.get(k,0) for k in (
            "log","torch","heatrock","winterhat","beefalohat","earmuffshat","meatballs","bonestew")}
    if work.get("available"):
        from common.camp_work import loaded
        pots = []
        for fixture in work.get("fixtures") or ():
            if fixture.get("prefab") != "cookpot":
                continue
            pot = {k:fixture[k] for k in ("building_id","phase","product","contents_known") if k in fixture}
            if fixture.get("contents_known"):
                pot["已装"] = dict(loaded(fixture))
            pots.append(pot)
        facts["当前锅况"] = pots
        facts["取餐"] = "cook_meal 已含取餐，交接或进食直接依赖它。只有现成的熟菜无人取时才单独用 harvest_meal。"


def winter_facts(obs):
    """Read live evidence only. Never promise an item from an uninspected trap or another pack."""
    from team_capabilities.planning.wendy_outlook import fields
    from team_capabilities.combat.buddy_hunts import visible_trap_holes
    work = obs.get("camp_work") or {}
    stock = obs["buddy"].get("inventory") or {}
    thermal = obs.get("thermal") or {}
    caps = obs.get("capabilities") or ()
    recipes = obs.get("recipes") or {}
    gear = obs.get("equipment") or ()
    fuel = [i["fuel_percent"] for i in gear if i.get("prefab") == "torch" and i.get("usable")
            and isinstance(i.get("fuel_percent"), (int, float))]
    result = {
        "能否返程": {"火把余量": fuel, "另做一支还差": {k:max(0, 2-stock.get(k, 0)) for k in ("twigs", "cutgrass")},
                  "猪皮帽": [fields(i, "guid equipped armor_percent") for i in gear if i.get("prefab")=="footballhat"],
                  "可用针线包": stock.get("sewing_kit", 0),
                  "暖石待修或替换": any(isinstance(s.get("durability"), (int,float)) and s["durability"] < .25
                                       for s in thermal.get("stones") or ()),
                  "近处可回火": [fields(t, "building_id distance fuel_percent")
                                  for t in (obs.get("refueling") or {}).get("targets") or ()
                                  if t.get("lit") and not t.get("is_cold")]},
        "穿戴保暖值": thermal.get("winter_insulation"),
        "暖石": thermal.get("stones") or [],
        "随身活兔": stock.get("rabbit", 0),
        "随身陷阱": stock.get("trap", 0),
        "可布设洞口": [fields(h, "guid x z distance") for h in visible_trap_holes(obs)][:4],
        "本人陷阱待核收获": [fields(t, "guid x z ready") for t in work.get("rabbit_traps") or ()][:8],
        "可见钟表怪": [fields(e, "prefab guid distance x z") for e in obs.get("enemies") or ()
                    if e.get("prefab") in {"knight","bishop","rook","knight_nightmare","bishop_nightmare","rook_nightmare"}][:6],
        "可拾齿轮": [fields(e, "guid distance x z") for e in obs.get("nearby") or ()
                  if e.get("kind") == "pickup" and e.get("can_take") and e.get("product") == "gears"][:4],
    }
    if "recipes" in caps:
        result["尚未观测可用query_recipe"] = [k for k in ("icebox","meatrack","trap","earmuffshat","winterhat","sewing_kit")
                                                if k not in recipes]
    if result["可布设洞口"]:
        result["草陷阱用法"] = "用 deploy_structure_item，prefab=trap，x,z 取当前洞口坐标。会自动靠近，放完继续觅食。"
    return result


def unreserved_stock(obs, tasks):
    """Subtract the same promises for meal, recovery and travel estimates."""
    from common.camp_work import pending_food
    stock = Counter(obs["buddy"].get("inventory") or {})
    held = pending_food(obs, tasks)
    for task in tasks:
        if task.get("status") in {"done", "failed", "expired", "cancelled", "canceled"}:
            continue
        target = task.get("target") or {}
        if target.get("type") in {"give_owner", "give_buddy", "deposit", "drop_item", "drop_item_stack"}:
            key = target.get("prefab")
            held[key] += target.get("count") or (stock[key] if target["type"] == "drop_item_stack" else 1)
    return stock - held


def _free_rations(obs, tasks, *, free=None):
    """Carried portions only. A pending handoff is not a second person's meal."""
    from team_capabilities.perception.buddy_household import safe_ration
    if free is None:
        free = unreserved_stock(obs, tasks)
    left = free.copy()
    portions = Counter()
    hunger = 0
    stable = [0., 0.]
    urgent = Counter()
    recovery = []
    seen = set()
    for food in obs.get("foods") or ():
        key, guid = food.get("prefab"), food.get("guid")
        if not safe_ration(food) or not left[key] or (guid is not None and guid in seen):
            continue
        count = min(left[key], food.get("count", 1))
        if count <= 0:
            continue
        if guid is not None:
            seen.add(guid)
        left[key] -= count
        portions[key] += count
        hunger += count * food["hunger_delta"]
        if food.get("sanity_delta", 0)>0:
            recovery.append({"食物":key, "单份恢复":food["sanity_delta"]})
        days = food.get("base_fresh_days")
        if isinstance(days, (int,float)) and days >= 0:
            if days < 1:
                urgent[key] += count
            for idx in (0,1):
                if days >= idx+1:
                    stable[idx] += count * food["hunger_delta"]
    return {"基础腐败速率估算": {"一天后仍新鲜的饱食":round(stable[0],1),
                             "两天后仍新鲜的饱食":round(stable[1],1),
                             "优先吃":dict(urgent), "说明":"两数不可相加，未计未知保质期、温度和湿度变化"},
            "即食回理智":recovery[:6], "未分配即食": dict(portions), "可补饱食": round(hunger, 1),
            "另留种子": {k: n for k, n in free.items() if k == "seeds" or k.endswith("_seeds")}}


def serving_facts(obs, tasks=()):
    """Separate carried food effects from potential cooked yields."""
    stock = obs["buddy"].get("inventory") or {}
    from team_capabilities.perception.buddy_household import _valid, safe_ration
    from team_capabilities.planning.wendy_outlook import fields
    actor = obs["buddy"]
    food = _free_rations(obs, tasks)
    now, cap = actor.get("hunger"), actor.get("hunger_max")
    if _valid(now) and _valid(cap) and cap > 0:
        # Advisory points only. A full belly is not a packed return meal.
        top_up = max(0, cap / 2 - now)
        reserve = cap / 4
        food["备餐估算"] = {"补到半饱": round(top_up, 1), "另留路粮": round(reserve, 1),
                           "缺口": round(max(0, top_up + reserve - food["可补饱食"]), 1)}
    if stock.get("acorn"):
        recipe = (obs.get("recipes") or {}).get("campfire") or {}
        fires = [f["distance"] for f in (obs.get("refueling") or {}).get("targets") or ()
                 if f.get("lit") and not f.get("is_cold") and f.get("prefab") in ("campfire","firepit")
                 and _valid(f.get("distance")) and f["distance"] >= 0]
        food["烤食条件"] = {"最近已燃火距离": min(fires, default=None),
                          "营火可造": bool("place" in (obs.get("capabilities") or ())
                                       and recipe.get("supported") and recipe.get("placement") and recipe.get("ready")),
                          "可烤桦栗果": bool(obs.get("can_roast_acorn") and not obs.get("is_self"))}
    return {
        **food,
        "现状无负收益": [fields(f, "prefab count freshness hunger_delta health_delta sanity_delta")
                      for f in obs.get("foods") or () if safe_ration(f) and stock.get(f["prefab"])][:6],
        "原料另计": {k:stock[k] for k in ("froglegs","monstermeat","meat","smallmeat","ice","green_cap","blue_cap","acorn")
                      if stock.get(k)},
        **({"桦栗果": "不可生吃，有可用营火时可逐颗烤食，留意已预留的锅料"}
           if stock.get("acorn") and obs.get("can_roast_acorn") and not obs.get("is_self") else {}),
        "附近已燃火源": [fields(t, "building_id distance fuel_percent")
                         for t in (obs.get("refueling") or {}).get("targets") or ()
                         if t.get("lit") and not t.get("is_cold")][:3],
    }


def expedition_facts(members, household):
    """Available surplus is a possible handoff, never a recipient's inventory."""
    from team_capabilities.camp.buddy_camp import materials
    from team_capabilities.food.buddy_fields import SEEDS
    facts = {}
    for slot, row in members.items():
        obs = row.get("observation") or {}
        actor = obs.get("buddy") or {}
        if not actor:
            continue
        bag = actor.get("inventory") or {}
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        food = serving_facts(obs, tasks)
        entry = {k: food[k] for k in ("未分配即食", "可补饱食", "原料另计", "备餐估算", "烤食条件") if k in food}
        entry["随身种子"] = {k:n for k,n in bag.items() if k in SEEDS and n}
        entry["装备"] = [{k:e[k] for k in ("prefab","equipped","armor_percent","uses_percent") if k in e}
                           for e in obs.get("equipment") or () if e.get("prefab") and not e.get("container_guid")]
        account = ((household or {}).get("members") or {}).get(slot) or {}
        if account.get("verified") is True and not (actor.get("dead") or actor.get("is_ghost")):
            entry["可交余料"] = dict(Counter(account.get("available") or {}) & Counter(bag))
        facts[slot] = entry
    from team_capabilities.planning.food_handoff import meal_offers, spare_for_peer
    for slot, entry in facts.items():
        if item := spare_for_peer(slot, members):
            entry["为断粮队友留一份"] = item
        actor = members[slot]["observation"]["buddy"]
        if (actor.get("hunger_max") and actor.get("hunger") is not None
                and actor["hunger"] <= .20*actor["hunger_max"]):
            entry["先补餐"] = "先吃或收成熟菜，安全搜食被追就换方向和食源，别等队友。先不照料或播种。"
        if offers := meal_offers(slot, members, facts, household):
            entry["近身即食候选"] = offers
        obs = members[slot]["observation"]
        recipes = obs.get("recipes") or {}
        bag = obs["buddy"].get("inventory") or {}
        for item in ("farm_plow_item","farm_hoe","shovel","pickaxe","hammer","footballhat",
                     "spear","hambat","beef_bell","cookpot"):
            recipe = recipes.get(item) or {}
            if bag.get(item) or not recipe.get("supported") or recipe.get("buffered") or not recipe.get("ingredients"):
                continue
            missing = Counter(materials(recipe, recipes, bag))
            for donor, supply in facts.items():
                if donor == slot or not missing:
                    continue
                overlap = missing & Counter(supply.get("可交余料") or {})
                if overlap:
                    entry.setdefault("单件可补未交接", {}).setdefault(item, {})[donor] = dict(overlap)
                    missing -= overlap
    return facts


def camp_facts(row, *, peer=None, peers=()):
    """Use live recipes and stock before prompt compaction."""
    from team_capabilities.camp.buddy_camp import materials, menu

    obs = row["observation"]
    stock = (obs.get("buddy") or {}).get("inventory") or {}
    recipes = obs.get("recipes") or {}
    projects = {}
    wicker = (obs.get("buddy") or {}).get("prefab") == "wickerbottom"
    wendy = (obs.get("buddy") or {}).get("prefab") == "wendy"
    wigfrid = (obs.get("buddy") or {}).get("prefab") == "wathgrithr"
    extras = ("hammer", "spear", "footballhat", "hambat", "beef_bell", "pickaxe",
              "shovel", "farm_hoe", "wateringcan", "papyrus", "birdtrap", "birdcage",
              "sewing_kit", "treasurechest")
    if wicker:
        extras += ("book_horticulture", "book_horticulture_upgraded", "bookstation")
    if wigfrid:
        from team_capabilities.planning.wathgrithr_outlook import WATHGRITHR_EXCLUSIVE_RECIPES
        extras += WATHGRITHR_EXCLUSIVE_RECIPES + ("battlesong_lunaraligned", "battlesong_shadowaligned")
    for key in ("researchlab", "cookpot", "cutstone", "firepit", "researchlab2",
                "boards", "transistor", "rope", "heatrock", "winterhat", "beefalohat",
                "earmuffshat", "tent", "icebox", "meatrack", "trap", "farm_plow_item",
                "zx_granary_veggie", "zx_granary_meat") + extras:
        if wicker and key == "tent":
            continue
        recipe = recipes.get(key) or {}
        if recipe.get("supported") is not True:
            continue
        entry = {k:recipe[k] for k in ("ready", "known", "can_prototype", "technology", "buffered")
                 if k in recipe and recipe[k] is not None}
        if recipe.get("ingredients") or recipe.get("buffered"):
            entry["配方"] = {i["prefab"]: i["count"] for i in recipe.get("ingredients") or ()}
            entry["折算后还缺"] = dict(materials(recipe, recipes, stock))
        projects[key] = entry
    facts = {"单件配方": projects}
    tree = obs.get("character_skills") or {}
    if tree.get("prefab") and tree["prefab"] == (obs.get("buddy") or {}).get("prefab"):
        facts["技能树"] = {k: tree[k] for k in ("prefab", "available", "active") if k in tree}
    stores = []
    for box in obs.get("containers") or ():
        if not box.get("team_granary") or box.get("prefab") not in ("zx_granary_veggie", "zx_granary_meat"):
            continue
        entry = {"container_guid": box["guid"], "prefab": box["prefab"], "库存": "未知"}
        if box.get("contents_known") and box.get("items_complete"):
            counts = {}
            for item in box.get("items") or ():
                key = item["prefab"]
                counts[key] = counts.get(key, 0) + item["count"]
            entry.update({"库存": counts, "空格": box.get("free_slots")})
        stores.append(entry)
    if stores:
        facts["粮仓"] = stores
    tasks = (row.get("current_task_board") or {}).get("tasks") or []
    if wicker or wendy or wigfrid:
        facts["备冬复查"] = winter_facts(obs)
        facts["随身分餐"] = serving_facts(obs, tasks)
    if wicker or wendy:
        notes = ((row.get("current_task_board") or {}).get("world_map") or {}).get("field_notes") or ()
        moon = obs.get("world") or {}
        loc = [p for p in notes if p.get("prefab") in ("statueglommer", "pigking", "pighouse")]
        if loc or moon.get("isfullmoon") or stock.get("glommerflower"):
            facts["满月访村"] = {
                "当前满月": moon.get("isfullmoon"), "月相": moon.get("moonphase"),
                "雕像": [p for p in loc if p["prefab"]=="statueglommer"],
                "村落线索": [p for p in loc if p["prefab"]!="statueglommer"][:5],
                "已携带": {k: stock[k] for k in ("glommerflower", "glommerfuel", "fruitflyfruit") if stock.get(k)},
                "可采": [p for p in obs.get("nearby") or () if p.get("can_take")
                         and p.get("product") in ("glommerflower", "glommerfuel", "fruitflyfruit")][:5],
            }
        caps = [p for p in notes if p.get("prefab") in {"blue_mushroom", "green_mushroom"}]
        if caps:
            facts["菇点回访（上次目击，采前复查）"] = caps
    if wicker or wendy or wigfrid:
        budget, free = _budget(obs, tasks, stock)
        if budget:
            facts["建设试算"] = budget
        if options := _meal_options(obs, tasks, free):
            facts["备餐估算（扣除试算用料，任选其一）"] = options
            facts["观察到空锅（使用前复核占用）"] = any(
                p.get("prefab") == "cookpot" and p.get("phase") in ("open", "closed")
                and p.get("contents_known") and not p.get("items")
                for p in (obs.get("camp_work") or {}).get("fixtures") or ()
            )
        if wicker:
            from team_capabilities.camp.buddy_warehouse import keeper_moves
            if transfers := keeper_moves(obs):
                facts["本人材料箱（一次一项，完成后重查）"] = transfers
            if obs.get("tree_chase"):
                facts["树精追击"] = dict(obs["tree_chase"], 松果=stock.get("pinecone",0))
            meals = facts["随身分餐"]["即食回理智"]
            for book in (obs.get("library") or {}).get("books") or ():
                cost = book.get("cost")
                if not isinstance(cost, (int,float)) or not book.get("reader") or not book.get("uses"):
                    continue
                facts["园艺书单次试算"] = {"耗理智":cost, "高于读书底线":book.get("above_floor"),
                    "读后吃一份的净变化":[dict(m, 净变化=round(m["单份恢复"]-cost,1)) for m in meals],
                    "可配齐的恢复餐（未计入净变化）":[m["菜品"] for m in options if not m["还缺"] and m["基础理智"]>0]}
                break
    if wicker or wendy:
        garden = (obs.get("farm") or {}).get("nursery")
        if garden:
            survey = {"本次完整扫描": bool(garden.get("full"))}
            if garden.get("full"):
                survey.update(已移栽=garden.get("plants"), 缺肥=garden.get("barren"),
                              成熟=garden.get("ready"), 可施肥目标=garden.get("target"),
                              可栽位置=garden.get("site"))
            if garden.get("visible"):
                survey["视野内移栽（距家20，含内圈，勿相加）"] = garden["visible"]
                survey["完整扫描范围"] = "距家12以内"
            if garden.get("history"):
                survey["本次载入该营地累计"] = garden["history"]
            facts["移栽复查"] = survey
    if wicker:
        from team_capabilities.planning.wickerbottom_outlook import outlook
        facts["出门核对"] = outlook(obs, row.get("current_task_board") or {}, peer or (peers[0] if len(peers)==1 else None))
        if len(peers) > 1:
            meals = facts["出门核对"]["分食与口粮"]
            meals["本人配菜库存"] = meals.pop("单人配菜库存")
        from team_capabilities.planning.autumn_review import review
        facts["秋末复查"] = review(row, facts["随身分餐"], facts["出门核对"]["返营与风控"])
    if wendy:
        _wendy_facts(facts, obs, tasks, stock, row.get("current_task_board") or {})
    if wigfrid:
        from team_capabilities.planning.wathgrithr_outlook import outlook
        facts["出门核对"] = outlook(obs, row.get("current_task_board") or {},
                                    peer or (peers[0] if len(peers) == 1 else None))
    if wicker or wendy or wigfrid:
        work = obs.get("camp_work") or {}
        if work.get("available") or obs.get("charcoal_progress"):
            trail = obs.get("charcoal_progress") or {}
            needed = projects.get("cookpot", {}).get("折算后还缺", {}).get("charcoal")
            facts["制炭复查"] = {
                "在包": stock.get("charcoal", 0),
                "落地": (trail.get("ground") or [])[:8],
                "树况（visible=false仅供回访）": [
                    {k:t[k] for k in ("guid","x","z","status","visible") if k in t}
                    for t in (trail.get("sites") or ())[:12]],
                "眼前树况": dict(Counter(
                    (t.get("unsafe_reason") or "unsafe") if t.get("status") == "unsafe" else t["status"]
                    for t in work.get("trees") or () if t.get("status"))),
            }
            if needed is not None and not any(
                b.get("prefab") == "cookpot" and b.get("status") not in ("missing", "unavailable", "burnt")
                for b in [*(obs.get("structures") or ()), *((obs.get("places") or {}).get("buildings") or ()),
                          *(work.get("fixtures") or ())]):
                facts["制炭复查"]["按随身首锅缺炭"] = needed
    if wicker or wendy:
        from team_capabilities.planning.garden_progress import garden_review
        review = garden_review(obs, peer, peers=peers)
        if review:
            facts["农耕验收"] = review
        farm = obs.get("farm") or {}
        if "farm_plot" in (obs.get("capabilities") or ()):
            field = {k: farm[k] for k in ("near_home","plowing","fields","plants","dry","untended",
                                         "hoe_equipped","hazardous_weed","field_view","need_shovel","need_hoe","grid") if k in farm}
            verified = farm.get("verified") or {}
            if verified.get("last_plots"):
                field["各田最近完整观察（格号从1至9）"] = verified["last_plots"]
            field["专种"] = {k:n for k,n in stock.items() if k.endswith("_seeds")}
            field["options"] = [{k: item[k] for k in ("id","action","material","seed","product","suggested_crop") if k in item}
                                for item in farm.get("options") or () if item.get("id")]
            facts["田间操作"] = field
    if (option := menu(obs, tasks)):
        facts["眼前空锅备选"] = option
    return facts
