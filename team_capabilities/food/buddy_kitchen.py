"""Read-only kitchen hints and per-pot local dispatch."""
from collections import Counter

from team_capabilities.perception.buddy_household import ACTIVE, _counts, _valid
from common.camp_work import SAFE_MEALS, harvest_error, target_error, validate_target


def _empty(pot):
    return (pot.get("contents_known") is True and pot.get("phase") in ("open", "closed")
            and not pot.get("items") and not pot.get("product"))


def _free(obs, own, *, personal=False):
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled

    bag = _counts(obs["buddy"].get("inventory"))
    free = bag - _counts(own.get("reserved")) if personal else bag & _counts(own.get("available"))
    for item in obs.get("foods") or ():
        if not item.get("container_guid") and _is_food_stale_or_spoiled(item):
            free.pop(item.get("prefab"), None)
    return free


def _solo_cook(row):
    from team_capabilities.runtime.buddy_config import is_wendy_host
    return (is_wendy_host(row,"buddy1") and (row.get("observation") or {}).get("buddy_id")=="buddy1"
            and set((row.get("household") or {}).get("members") or {})==
                ({"buddy1","buddy2"} if row.get("_duo_kitchen") else {"buddy1"}))


def _cook_slot(row):
    if _solo_cook(row):
        return "buddy1"
    slot = (row.get("observation") or {}).get("buddy_id")
    if (row.get("_independent_cook") and slot in ("buddy1", "buddy2", "buddy3", "buddy4")
            and set((row.get("household") or {}).get("members") or {}) == {"buddy1","buddy2","buddy3","buddy4"}):
        return slot
    return "buddy2"


def pot_observations(row, slot, restricted=()):
    """Expose per-pot choices to the planner without dispatching them."""
    obs = row.get("observation") or {}
    work = obs.get("camp_work") or {}
    if not work.get("available") or "cook_meal" not in (obs.get("capabilities") or ()):
        return []
    taken = set(row.get("_claimed_pots") or ())
    for peer, member in ((row.get("household") or {}).get("members") or {}).items():
        if peer != slot:
            taken.update(job.get("building_id") for job in member.get("jobs") or ()
                         if job.get("kind") in {"cook_meal", "harvest_meal"})
    fixtures = {p["building_id"]: p for p in work.get("fixtures") or ()
                if p.get("prefab") == "cookpot" and p.get("building_id")}
    pots = []
    for building in (obs.get("places") or {}).get("buildings") or ():
        bid = building.get("id")
        if not bid or building.get("prefab") != "cookpot" or building.get("status") == "missing":
            continue
        pot = fixtures.get(bid) or {}
        phase = pot.get("phase", "未在视野内")
        item = dict(building_id=bid, 状态=phase, 已到锅边=bool(building.get("arrived")))
        pots.append(item)
        if building.get("status") == "unavailable" or phase == "burnt":
            item["提示"] = "锅不可用"
        elif not pot:
            item["提示"] = "用 visit_building 回访，再核对锅况"
        elif phase == "ready":
            product = pot.get("product")
            item["成品"] = product
            if bid in taken or None in taken:
                item["提示"] = "同伴已认领，先核实"
            elif harvest_error(pot, product):
                item["提示"] = "成品未知或暂不支持"
            elif not {"cook_meal", "harvest_meal"}.intersection(restricted):
                item["可取餐"] = dict(type="harvest_meal", building_id=bid, product=product)
                item["提示"] = "可独立取餐，入包再吃。别用 inventory 到野外搜菜，别重复投料。"
        elif phase == "unavailable":
            item["提示"] = "烹煮中或暂不可用，稍后复查"
        elif pot.get("contents_known"):
            item["提示"] = "已有食材，核对配方" if pot.get("items") else "空锅，可核对配方"
    return pots


def reserved_pots(row):
    taken=set(row.get("_claimed_pots") or ())
    for member in (row.get("household") or {}).get("members",{}).values():
        for job in member.get("jobs") or ():
            if job.get("kind") in {"cook_meal", "harvest_meal"}:
                taken.add(job.get("building_id"))
    # A legacy job without an identity is not proof that any pot is free.
    return taken


def needs_extra_pot(row, free):
    """Expand only for actual concurrent demand and surplus, never to meet a fixed count."""
    obs=row["observation"]
    work=obs.get("camp_work") or {}
    world=obs.get("world") or {}
    home=(obs.get("places") or {}).get("home") or {}
    from team_capabilities.camp.buddy_foundation import _distance
    pots=[p for p in (obs.get("places") or {}).get("buildings") or ()
          if p.get("prefab")=="cookpot" and _distance(p,home)<=14 and p.get("status")!="missing"]
    taken=reserved_pots(row)
    if (not pots or None in taken or work.get("available") is not True or row.get("_peer_building_pot")
            or world.get("phase")!="day" or not home.get("id")
            or any(p.get("status")!="observed" or p.get("id") not in taken for p in pots)):
        return False
    # Use only carried stock beyond existing commitments and emergency light.
    cost=Counter(cutstone=3,twigs=6,charcoal=6)
    if cost-free or sum(free[f] for f in SAFE_MEALS)>=2:
        return False
    spare=free-cost
    if world.get("season")!="winter" and (spare["cutstone"]<1 or spare["twigs"]<2 or spare["charcoal"]<2):
        return False
    own=row["household"]["members"][_cook_slot(row)]
    spare &= _free(obs,own)
    for dish in work.get("meals") or ():
        ingredients=dish.get("ingredients") or ()
        if (dish.get("product") in SAFE_MEALS and len(ingredients)==4
                and not Counter(ingredients)-spare):
            return True
    return False


def expand_squad_kitchen(row, slot, denied):
    from team_capabilities.camp.buddy_camp_steward import _allowed, _idle
    from team_capabilities.camp.buddy_camp_dispatch import camp_constraint
    from team_capabilities.camp.solo_kitchen import _expansion_site
    o = row["observation"]
    r = (o.get("recipes") or {}).get("cookpot") or {}
    home = (o.get("places") or {}).get("home")
    if (not home or not r.get("placement") or not r.get("ready") or not r.get("supported")
            or "structure" in denied or "place" not in o.get("capabilities",())
            or not _idle(row,slot,o["world"].get("world_id"),camp_work=True)):
        return
    own = row["household"]["members"][slot]
    free = _counts(own.get("available")) & _counts(o["buddy"].get("inventory"))
    if not needs_extra_pot(row,free):
        return
    target = _expansion_site(row,home,o["places"]["buildings"],
                             dict(type="structure",recipe_id="cookpot",prefab="cookpot"))
    if target and _allowed(row,target,denied) and camp_constraint(row,slot,target):
        return target


def meal_plan(row, restricted, supply=None):
    """Return (target, shortage) against this frame only. Shortages never authorize cooking."""
    from team_capabilities.camp.buddy_camp import ratios
    from team_capabilities.camp.buddy_foundation import site_threat
    from team_capabilities.combat.buddy_hunts import COOKED, RATIONS, dist
    from team_capabilities.survival.buddy_ration20 import _idle

    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    w = o.get("world") or {}
    places = o.get("places") or {}
    home = places.get("home") or {}
    work = o.get("camp_work") or {}
    h = row.get("household") or {}
    members = h.get("members") or {}
    solo = _solo_cook(row)
    slot = _cook_slot(row)
    own = members.get(slot) or {}
    personal = (slot=="buddy4" and row.get("_independent_cook") and b.get("prefab")=="wathgrithr"
                and not supply and not any((b.get("inventory") or {}).get(p) for p in COOKED)
                and not row.get("_kitchen_diner"))
    warning = (h.get("alerts") or {}).get(slot)
    independent = row.get("_independent_cook") and slot in ("buddy1","buddy2","buddy3") and not solo
    minimum = .2 if personal else .25 if independent else .4 if solo else .60
    if (o.get("buddy_id") != slot or (slot=="buddy2" and b.get("prefab") not in ("wilson", "wickerbottom"))
            or row.get("is_self") or o.get("is_self") or "cook_meal" in restricted
            or work.get("available") is not True or "cook_meal" not in (o.get("capabilities") or ())
            or dist(home,b.get("position")) > 10 or not home.get("id")
            or (warning and not ((personal or independent) and warning=="先解决口粮"))
            or site_threat(o) or o.get("escape")
            or not _idle(row,slot,w.get("world_id")) or b["hunger"] < minimum*b["hunger_max"]
            or None in reserved_pots(row)):
        return
    # After a successful harvest the *empty* fixture is reusable. A failed or
    # interrupted board cannot serve as evidence that a previous pot is safe.
    for t in (row.get("current_task_board") or {}).get("tasks") or ():
        if (t.get("target") or {}).get("type") == "cook_meal" and t.get("status") != "done":
            return
    bag = _counts(b.get("inventory"))
    if sum(bag[p] for p in SAFE_MEALS) >= 2 or row.get("_kitchen_need") == "stocked":
        return
    fixtures = {f.get("building_id"):f for f in work.get("fixtures") or ()
                if f.get("prefab") == "cookpot"}
    taken = reserved_pots(row)
    usable = [p for p in places.get("buildings") or ()
              if p.get("prefab") == "cookpot" and p.get("status") == "observed"
              and p.get("id") and p["id"] not in taken and _empty(fixtures.get(p["id"],{}))
              and dist(p,home) <= 14 and (p.get("arrived") or "visit_building" in o["capabilities"])]
    if not usable:
        return
    bid = min(usable, key=lambda p:(dist(p,b["position"]),p["id"]))["id"]
    # Hunger alerts freeze shareable stock, not the cook's own uncommitted ingredients.
    free = _free(o,own,personal=personal or independent)
    guard = members.get("buddy4") or {}
    need = "guard" if personal else row.get("_kitchen_need")
    if not need:
        if guard.get("verified") and not any((guard.get("stock") or {}).get(p) for p in RATIONS):
            need = "guard"
        elif ratios(o).get("health",1) < .70:
            need = "health"
    from team_capabilities.food.meal_value import meal_rank
    diner = b if personal else row.get("_kitchen_diner") or (guard if need in ("guard","guard_health","urgent_guard") else b)
    options = []
    supplied = _counts(supply)
    available = free.keys() | supplied.keys()
    left = w.get("seconds_until_next_phase")
    for recipe in work.get("meals") or ():
        product = recipe.get("product")
        if product not in SAFE_MEALS:
            continue
        seconds = recipe.get("cook_seconds", 40)
        if not _valid(seconds) or not _valid(left) or seconds < 0 or left < seconds+15:
            continue
        # Leave a margin for staging, harvest and eating. Never wait on a
        # slow recipe when hungry enough to need a quick roast instead.
        if (personal or independent) and b["hunger"] <= .2*(seconds+30):
            continue
        try:
            # Most advertised variants need at least one item we do not have.
            items = recipe.get("ingredients")
            if not isinstance(items, list) or len(items) != 4 or any(p not in available for p in items):
                continue
            target = dict(type="cook_meal", **validate_target(dict(
                type="cook_meal",building_id=bid,product=product,ingredients=items)))
        except (KeyError, TypeError, ValueError):
            continue
        ingredients = Counter(target["ingredients"])
        missing = ingredients - free
        if missing - supplied:
            continue
        # Favor ingredients already in hand, then use a single monster meat
        # before spending a guard's normal meat. Only real mod recipes qualify.
        if need == "urgent_guard" and any(ingredients[p] for p in RATIONS):
            continue
        if ingredients["monstermeat"] > 1:
            continue
        rank = meal_rank(product, target["ingredients"], diner, need, sum(missing.values()))
        if rank is None:
            continue
        options.append((rank,target,missing))
    if options:
        _,target,missing = min(options,key=lambda option:option[0])
        if not target_error(target,o):
            return target,missing


def idle_meal(row, slot, restricted):
    if slot == _cook_slot(row):
        plan = meal_plan(row, restricted)
        if plan and not plan[1]:
            return plan[0]


def kitchen_hint(row):
    """Only a verified, empty pot can lead to a new cook_meal proposal."""
    from team_capabilities.camp.buddy_camp import menu

    obs = row.get("observation") or {}
    buddy = obs.get("buddy") or {}
    hh = row.get("household") or {}
    world = (obs.get("world") or {}).get("world_id")
    solo = _solo_cook(row)
    slot = _cook_slot(row)
    own = (hh.get("members") or {}).get(slot) or {}
    if (not world or hh.get("world_id") != world or not own.get("verified")
            or row.get("is_self") or obs.get("is_self") or buddy.get("dead")
            or (slot=="buddy2" and buddy.get("prefab") not in (None, "wickerbottom", "wilson"))):
        return {}
    alert = (hh.get("alerts") or {}).get(slot)
    if alert or buddy.get("freezing") or buddy.get("overheating"):
        return {"阶段": "先自救", "建议": alert or "先恢复体温"}
    work = obs.get("camp_work") or {}
    if work.get("available") is not True or "cook_meal" not in (obs.get("capabilities") or []):
        return {}
    tasks = (row.get("current_task_board") or {}).get("tasks") or []
    meals = [t for t in tasks if (t.get("target") or {}).get("type") == "cook_meal"]
    active = [t for t in meals if t.get("status") in ACTIVE]
    pots = {b["id"] for b in (obs.get("places") or {}).get("buildings") or []
            if b.get("id") and b.get("prefab") == "cookpot" and b.get("status") == "observed"}
    seen = {p["building_id"]: p for p in work.get("fixtures") or []
            if p.get("building_id") in pots and p.get("prefab") == "cookpot"}
    if active:
        task = next((t for t in active if t.get("id") == row.get("active_task_id")), active[0])
        target = task["target"]
        bid = target.get("building_id")
        pot = seen.get(bid) or {}
        info = {"任务": task.get("id"), "锅": bid}
        if row.get("active_task_id") and row["active_task_id"] == task.get("id"):
            return dict(info, 阶段="等待回执", 建议="保留原任务，等本次动作返回后再判断")
        if not pot or pot.get("phase") == "burnt":
            return dict(info, 阶段="待核实", 建议="复查原锅，不另起一锅")
        if task.get("meal_started"):
            if pot.get("product") and pot["product"] != target.get("product"):
                return dict(info, 阶段="冲突", 建议="成品与任务不同，不取餐")
            if pot.get("phase") == "ready" and pot.get("product") == target.get("product"):
                return dict(info, 阶段="取餐", 建议="沿用原任务取餐，核对回执和背包")
            if pot.get("phase") == "unavailable":
                return dict(info, 阶段="烹煮中", 建议="已有开锅回执，等原锅完成")
            return dict(info, 阶段="待核实", 建议="已开锅，复查原任务与成品")
        if pot.get("phase") not in ("open", "closed") or not pot.get("contents_known"):
            return dict(info, 阶段="待核实", 建议="尚无开锅回执，不接手未确认的菜")
        need = Counter(target.get("ingredients") or [])
        loaded = Counter()
        for item in pot.get("items") or []:
            loaded[item.get("prefab")] += item.get("count", 1)
        if sum(need.values()) != 4 or loaded - need:
            return dict(info, 阶段="冲突", 建议="配料不符，不动锅内物品")
        reserved = next((j["reserved"] for j in own.get("jobs", [])
                         if j.get("id") == task.get("id") and j.get("kind") == "cook_meal"), {})
        missing = need - loaded - Counter(reserved) - Counter(own.get("available") or {})
        if missing:
            return dict(info, 阶段="补料", 建议="只补原锅缺料，保留其他任务用料", 还缺=dict(missing))
        if need - loaded:
            return dict(info, 阶段="装料", 建议="沿用原任务继续装料", 已装=sum(loaded.values()))
        return dict(info, 阶段="开煮", 建议="原任务四份配料已齐，等待开锅回执")

    if meals:
        last = meals[-1]
        if last.get("status") == "done":
            return {"阶段": "取餐已回执", "建议": "按当前背包核实口粮，不重复取餐"}
        return {"阶段": "待核实", "建议": "复查前一锅任务，避免重复派工"}
    if not seen:
        return {"阶段": "未见锅", "建议": "先核实营地锅具"}
    taken = reserved_pots(row)
    empty = [p for p in seen.values() if _empty(p) and None not in taken and p["building_id"] not in taken]
    if not empty:
        return {"阶段": "不可用", "建议": "不动已有食材、未确认归属或正在使用的锅"}
    free = _free(obs, own)
    view = dict(obs, buddy=dict(buddy, inventory=dict(free)), camp_work=dict(work, fixtures=empty))
    choice = menu(view, tasks)
    if "可做" in choice:
        try:
            target = dict(type="cook_meal", **validate_target(choice["可做"]))
            if not target_error(target, view):
                return {"阶段": "空锅", "锅": target["building_id"], "可做": target, "建议": "可安排一锅，等待装料回执"}
        except (KeyError, TypeError, ValueError):
            pass
    return {"阶段": "空锅", "建议": "先核实配方和可调配食材", "还缺": choice.get("还缺", {})}
