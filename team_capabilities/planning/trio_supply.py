"""Trio field logistics. Historical sightings are scouting hints, never action targets."""
from team_capabilities.combat.buddy_hunts import COOKED, RATIONS, dist, point, route
from team_capabilities.perception.buddy_household import _qty, _valid, inventory_room
from team_capabilities.planning.wathgrithr_outlook import WATHGRITHR_HELMS, WATHGRITHR_WEAPONS, _gear
from team_capabilities.survival.buddy_evening import light
from team_capabilities.planning.field_value import _nearest, personal_options


def _above(b, key, ratio):
    value, maximum = b.get(key), b.get(key + "_max")
    return _valid(value) and _valid(maximum) and maximum > 0 and ratio*maximum <= value <= maximum


def _prepared(obs):
    b = obs["buddy"]
    gear = {g["prefab"] for g in _gear(obs) if g.get("usable") and not g.get("耐久低")}
    hunting = b.get("prefab") == "wathgrithr"
    return (not obs.get("escape") and not obs.get("guarding")
            and not b.get("freezing") and not b.get("overheating") and light(obs)
            and _above(b, "health", .65) and _above(b, "sanity", .25 if hunting else .45)
            and _above(b, "hunger", .30 if hunting else .45)
            and inventory_room(b, "meat") and bool(gear.intersection(WATHGRITHR_HELMS))
            and bool(gear.intersection(WATHGRITHR_WEAPONS)))


def supply_route(row, restricted=()):
    """Use measured supplies and a conservative round-trip budget to rank options."""
    obs = row.get("observation") or {}
    b = obs.get("buddy") or {}
    world = obs.get("world") or {}
    inv = b.get("inventory") or {}
    board = row.get("current_task_board") or {}
    if (not obs.get("bound") or b.get("dead") or not world.get("world_id")
            or row.get("paused") or board.get("residence_constraint")
            or (row.get("interaction") or {}).get("instruction")):
        return
    role = b.get("prefab")
    result = {}
    held = (obs.get("camp_work") or {}).get("rabbit_meal") or {}
    if (inv.get("rabbit") and "prepare_rabbit" not in restricted and "prepare_rabbit" in (obs.get("capabilities") or ())
            and type(held.get("guid")) is int and held["guid"] > 0):
        if held.get("ready") is True:
            result["随身活兔"] = {"候选": {"type": "prepare_rabbit", "target_guid": held["guid"]},
                               "条件": "缺肉且无预留时处理，确认小肉入包再安排烹饪"}
        elif role == "wathgrithr":
            result["随身活兔"] = "不可保证小肉，近身交给理智充足的温蒂复查，别追人"
        else:
            result["随身活兔"] = "不可保证小肉，先恢复理智再复查"
    if role == "wickerbottom":
        result["厨房"] = "先保自己口粮、农田和厨房进度，有余粮就近分。大肉或单份怪物肉加三冰做肉丸；小肉、蛙腿加三冰是炖兔子。留胡萝卜配高脚鸟蛋。"
        bell = obs.get("beefalo_hunt") or {}
        if ("beefalo_bell" in restricted or "beefalo_bell" not in (obs.get("capabilities") or ())
                or not bell.get("bell_guid")
                or bell.get("other_bond") or bell.get("following")):
            return result
    if role not in ("wendy", "wathgrithr", "wickerbottom"):
        return result
    if role == "wathgrithr":
        result["狩猎目标"] = (
            "比较整趟净收益。装备齐、退路通时可从两三只高脚鸟的外围拉开一只，按多只攻势走位，勿冲进中心。"
            "零散青蛙顺手救急，有配菜可下锅。旧池塘、蛛巢只算线索，没见猎物就比较附近替代肉源与返程成本。"
            "自己的陷阱有收获时再查收，已布设的洞口不用重复投放或原地等兔子。")
        from team_capabilities.survival.trio_meals import provision_return
        if "return_home" not in restricted and (delivery := provision_return(row)):
            result["趁早返营"] = delivery
            result["补给"] = "有食材就趁早回锅边加工，优先利用附近活火。低理智别靠连续生吃叶肉续命。"
            return result
    stock = sum(_qty(inv.get(p)) for p in RATIONS)
    if _qty(inv.get("meat")) or _qty(inv.get("tallbirdegg")) or stock >= 2:
        result["带回"] = "先捡齐眼前安全掉落，带回锅边加工留餐，避免连续追猎。"
        return result
    pos = b.get("position")
    if role == "wendy":
        result["补给"] = ("在安全蛛巢外围让姐姐协助取怪物肉和蛛丝，避开触手，先自给再顺路带肉。"
                        if obs.get("sister_summoned") and (obs.get("sister_ready") or obs.get("sister_active"))
                        and _above(b, "hunger", .4) and world.get("phase") == "day"
                        and not obs.get("escape") and not (obs.get("perception") or {}).get("hazards")
                        else "先补自己的口粮，近处查陷阱或钓鱼，不追着队友送餐。")
        return result
    home = (obs.get("places") or {}).get("home") or row.get("camp_portal")
    left = world.get("seconds_until_next_phase")
    sight = obs.get("perception") or {}
    # Use the existing hunting validator for a live suggestion. Ordinary camp-work
    # reflexes must never auto-attack a bird or bypass the risk check.
    enemies = obs.get("enemies") or ()
    if (role == "wathgrithr" and world.get("phase") == "day" and _valid(left)
            and left > 60 + dist(pos, home)/3 and _prepared(obs)
            and not any(e.get("targeting_buddy") or e.get("targeting_owner") for e in enemies)
            and any(e.get("prefab") == "tallbird" for e in enemies)):
        step = route(dict(row, _independent_cook=True, _trio_hunter=True), "buddy4", restricted)
        if (step and step["type"] == "attack" and any(e.get("prefab") == "tallbird"
                and e.get("guid") == step.get("target_guid") for e in enemies)):
            result["现场候选"] = dict(step, min_health_ratio=.50)
            result["补给"] = "先确认退路和穿戴，险情或增援就退，战后先捡肉，安全时取蛋。"
            return result
    danger = any(e.get("targeting_buddy") or e.get("targeting_owner") or e.get("hostile") for e in enemies)
    if (not point(pos) or not point(home) or world.get("phase") != "day" or not _valid(left)
            or world.get("issnowing") or danger or sight.get("hazards") or not _prepared(obs)):
        result["补给"] = "先脱险、补餐和恢复理智，查近处安全掉落、已捕获的陷阱或可就地加工的食材。不要远征或反复追草蜥蜴。"
        return result
    notes = (board.get("world_map") or {}).get("field_notes") or ()
    destinations = ("beefalo",) if role == "wickerbottom" else ("tallbirdnest", "beefalo")
    for kind in destinations:
        site = _nearest(notes, pos, kind)
        if not site:
            continue
        if kind == "beefalo" and role != "wickerbottom":
            result["牛群"] = "有历史记录，等有牛铃和牵牛权限再考虑。"
            continue
        distance = dist(pos, site)
        # Allow for detours, confirming the target, looting, and the return before dusk.
        if left < 60 + (distance + dist(site, home))/3:
            continue
        if max(distance, dist(site, home)) > 45 and not any(_qty(inv.get(p)) for p in COOKED):
            result["先备路粮"] = "矿区或牛群较远，先拿一份熟肉食再出发。"
            continue
        result["优先复查地标"] = site
        result["补给"] = ("分段去矿区，现场先确认退路、穿盔持武器。先从外围引鸟，围堵或混怪就撤，"
                       "安全时收大肉和蛋，有镐顺采冰。无猎物或时间不够就返营。"
                       if kind == "tallbirdnest" else
                       "先确认无主、可用牛铃和安全退路，单独引离牛群，别在群里开战。")
        return result
    result["补给"] = "比较实际可得食物和绕路成本。零散青蛙、兔子、草蜥蜴可顺手取，专程出发先比较有副产物的猎场。补好装备和路粮再出发。"
    return result


def scout_defaults(raw, members):
    """Default short blind food probes only when the planner gave no budget."""
    from team_capabilities.survival.trio_meals import GARDEN
    assignments = raw.get("assignments") if isinstance(raw, dict) else None
    if not isinstance(assignments, dict):
        return False
    changed = False
    forage = set(GARDEN + RATIONS + ("plantmeat", "monstermeat", "acorn"))
    for slot, plan in assignments.items():
        row = members.get(slot) or {}
        ctrl = row.get("interaction") or {}
        if (not isinstance(plan, dict) or not isinstance(plan.get("tasks"), list)
                or ctrl.get("mode") != "autonomous" or ctrl.get("messages") or ctrl.get("instruction")
                or row.get("paused") or not (row.get("observation") or {}).get("bound")):
            continue
        for task in plan["tasks"]:
            if (not isinstance(task, dict) or task.get("type") not in ("inventory", "explore")
                    or task.get("allow_search") is False or any(k in task for k in
                    ("pickup_guid", "source_prefabs", "recipe_id", "at", "start_at", "stop_on_pois",
                     "search_budget_seconds", "search_budget_distance"))):
                continue
            foods = [task.get("prefab")] if task["type"] == "inventory" else task.get("stop_on_products")
            if isinstance(foods, list) and foods and all(isinstance(p, str) and p in forage for p in foods):
                task.update(search_budget_seconds=25, search_budget_distance=64)
                changed = True
    return changed
