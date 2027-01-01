"""One bounded, locally renewable job for an otherwise idle autonomous teammate."""
from collections import Counter

BEARINGS = {"buddy1":"east","buddy2":"north","buddy3":"west","buddy4":"south"}
DONE = {"done","expired","failed","cancelled"}
FOOD = ("berries_juicy","berries","carrot")
MEAT = ("smallmeat","meat","froglegs","drumstick")

def rabbit_trap(row, caps):
    """Use a carried grass trap only at a nearby open hole observed this tick."""
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.perception.safety import danger
    o = row["observation"]
    b, w = o["buddy"], o["world"]
    if (not {"move","deploy_structure_item"} <= caps or not (b.get("inventory") or {}).get("trap")
            or w.get("season") == "spring" or w.get("phase") not in ("day","dusk")
            or (w.get("seconds_until_next_phase") or 0) < 15
            or not b.get("hunger_max") or b.get("hunger",0) < .30*b["hunger_max"]
            or b.get("health",0) <= .35*b.get("health_max",1)
            or b.get("sanity",0) <= .25*b.get("sanity_max",1)
            or b.get("freezing") or b.get("overheating") or o.get("escape") or o.get("guarding")
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or danger(o) or (o.get("perception") or {}).get("hazards")
            or row.get("active_task_id") or (o.get("action") or {}).get("status")=="running"
            or (row.get("interaction") or {}).get("messages") or (row.get("interaction") or {}).get("instruction")):
        return
    pos = b.get("position")
    holes = (o.get("camp_work") or {}).get("rabbit_holes") or ()
    for hole in sorted(holes,key=lambda h:_distance(pos,h)):
        if (hole.get("guid") in (o.get("_team_claimed_guids") or ())
                or _distance(pos,hole)>15 or hole.get("occupied") or hole.get("collapsed")):
            continue
        target = dict(type="deploy_structure_item",prefab="trap",x=hole["x"],z=hole["z"])
        if not any(t.get("target")==target and t.get("status") in ("failed","blocked","expired")
                   for t in (row.get("current_task_board") or {}).get("tasks") or ()):
            return target


def next_job(row,slot,restricted,turn):
    from team_capabilities.perception.safety import danger,safe_pick
    from team_capabilities.survival.buddy_evening import spectator,light
    from team_capabilities.camp.buddy_foundation import survival_goal
    o=row.get("observation") or {}
    c=row.get("interaction") or {}
    b=o.get("buddy") or {}
    board=row.get("current_task_board") or {}
    w=o.get("world") or {}
    tasks=board.get("tasks") or []
    if (slot not in BEARINGS or not row.get("ready") or row.get("paused") or not o.get("bound")
        or not c.get("enabled") or c.get("mode")!="autonomous" or c.get("messages") or c.get("instruction")
        or b.get("dead") or not b or danger(o) or not spectator(row) or not survival_goal(row)
        or row.get("active_task_id") or board.get("residence_constraint")
        or (o.get("action") or {}).get("status")=="running"
        or any(t.get("status") not in DONE for t in tasks)
        or row.get("review_reason") not in (None,"","all_tasks_completed","no_actionable_tasks")
        or w.get("phase") not in ("day","dusk") or (w.get("phase")=="dusk" and (w.get("seconds_until_next_phase") or 0)<45)
        or w.get("season")!="autumn" or b.get("health",0)<=.35*b.get("health_max",1)
        or b.get("sanity",0)<=.25*b.get("sanity_max",1)):
        return
    lit=light(o)
    if w["phase"]=="dusk" and not lit:return
    bag=Counter(b.get("inventory") or {})
    if len(bag)>=14:return
    hungry=b.get("hunger",0)<=.48*b.get("hunger_max",1)
    guard=slot=="buddy4"
    food=MEAT if guard else FOOD
    from team_capabilities.expedition.buddy_gather import first_gold_shift
    miner=slot=="buddy3" and not hungry and lit and first_gold_shift(row)
    if hungry and any(bag[x] for x in food):return
    caps=set(o.get("capabilities") or ())-set(restricted)
    trap=rabbit_trap(row,caps)
    if trap:return "常驻布陷阱",trap
    skip=set(row.get("unsafe_products") or ())|set(o.get("_team_claimed_products") or ())
    busy=set(o.get("_team_claimed_guids") or ())
    def safe(item):
        return (item.get("guid") not in busy and item.get("distance",100)<=15 and safe_pick(o,item))
    def take(p):
        return dict(type="inventory",prefab=p,count=bag[p]+1,allow_search=False)
    # A new order never preempts a running task. Re-evaluate every pickup.
    if "collect" in caps and "inventory" not in restricted:
        priorities=list(food) if hungry else []
        if not lit:priorities.extend(p for p in ("twigs","cutgrass") if bag[p]<2)
        if miner:
            priorities.append("goldnugget")
            if sum(bag[p] for p in food)<2:
                priorities.extend(food)
            priorities.extend(p for p in ("flint","twigs","cutgrass") if bag[p]<2)
            if bag["rocks"]<4:
                priorities.append("rocks")
        elif not hungry:
            priorities+=["goldnugget","log","rocks","flint",*food,"twigs","cutgrass"]
        for p in dict.fromkeys(priorities):
            if p in skip or bag[p]>=dict(log=16,rocks=16,twigs=40,cutgrass=40,flint=5).get(p,5):continue
            nearest=min((x for x in o.get("nearby") or () if x.get("product")==p and x.get("can_take") is not False),
                        key=lambda x:x.get("distance",100),default=None)
            if nearest and safe(nearest):
                return "常驻拾取",take(p)
        if lit and not hungry and not guard and {"work","equip"}<=caps:
            jobs=[("MINE","goldnugget","pickaxe",2),("CHOP","log","axe",16),("MINE","rocks","pickaxe",12)]
            if slot=="buddy3":jobs[1],jobs[2]=jobs[2],jobs[1]
            gear={v["prefab"] for v in o.get("equipment") or () if v.get("usable")}
            for op,p,tool,limit in jobs:
                if miner and op=="CHOP":continue
                if p in skip or bag[p]>=limit or tool not in gear:continue
                source=min((x for x in o.get("work_targets") or () if x.get("work")==op and p in x.get("products",())
                        and x.get("remaining",1)>0 and x.get("prefab")),key=lambda x:x.get("distance",100),default=None)
                if source and safe(source):
                    return ("常驻伐木" if op=="CHOP" else "常驻采矿"),dict(take(p),source_prefabs=[source["prefab"]])
    if ("search" not in caps or "explore" in restricted or (w["phase"]=="dusk" and (w.get("seconds_until_next_phase") or 0)<65) or bag["goldnugget"]):return
    # Visible pickups above still win. Give the planner a turn before another blind leg.
    if guard and row.get("_avoid_blind_search"):
        return
    if (row.get("_lab_short_food") and slot in ("buddy1", "buddy2")
            and b.get("hunger", 0) <= .30 * b.get("hunger_max", 1)):
        # The bounded snack routine already covers emergency scouting. A fresh
        # patrol every tick would keep the actor from ever asking for a new plan.
        return
    dirs=("north","ne","east","se","south","sw","west","nw")
    targets=list(food) if hungry else []
    if not lit:targets.extend(p for p in ("twigs","cutgrass") if bag[p]<2)
    if not targets:
        if slot=="buddy2" and (bag["log"]>=16 or busy):return
        targets=["goldnugget","flint","rocks"] if slot=="buddy3" else list(food)
    if miner:
        # An already visible surplus would finish explore on its first tick.
        targets=["goldnugget"]
        if bag["flint"]<2 and not bag["pickaxe"]:targets.append("flint")
        if bag["rocks"]<4:targets.append("rocks")
        skip.update(i.get("product") for i in o.get("nearby") or ())
    probes=[p for p in targets if p not in skip]
    if probes:
        return "常驻巡采",dict(type="explore",direction=dirs[(dirs.index(BEARINGS[slot])+turn)%8],
                            cells=4,stop_on_products=probes[:6])
