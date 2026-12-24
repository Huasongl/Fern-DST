"""One observed construction step, never a speculative chain of placement commands."""
import math
import re
from team_capabilities.camp.buddy_camp import PORTALS, materials, ratios, LIMIT
from team_capabilities.perception.buddy_household import planning_sites, lost_site, _valid

ANCHORS = ("researchlab", "researchlab2", "firepit", "treasurechest")
FINISHED = {"done","cancelled","failed","expired","interrupted"}


def survival_goal(row):
    ctrl = row.get("interaction") or {}
    board = row.get("current_task_board") or {}
    goal = (ctrl.get("goal") or board.get("goal") or "").strip().lower()
    return (ctrl.get("enabled") and ctrl.get("mode") == "autonomous"
            and not ctrl.get("messages") and not board.get("residence_constraint")
            and (goal == "survive" or any(w in goal for w in ("生存","建家","扎营","经营","过冬","科学机器")))
            and not any(w in goal for w in ("不要","别","禁止","停止","暂停","只跟","不建","不造","等我","不动","只采","只种","等玩家")))


def _point(p):
    return isinstance(p,dict) and all(type(p.get(k)) in (int,float) and math.isfinite(p[k]) for k in ("x","z"))


def _distance(a,b):
    if not _point(a) or not _point(b):
        return math.inf
    return math.hypot(a["x"]-b["x"],a["z"]-b["z"])


def _is_placement_failure(task, prefab):
    if not isinstance(task, dict) or not prefab:
        return False
    g = task.get("target") or {}
    if g.get("type") != "structure" or g.get("prefab") != prefab:
        return False
    status = task.get("status")
    reason = str(task.get("blocked_reason") or task.get("reason") or "")
    if "no_safe_placement_site" in reason:
        return status in ("failed", "blocked", "expired", "interrupted")
    return status == "failed"


def _placement_key(target):
    if not isinstance(target, dict) or not _point(target):
        return None
    r = target.get("radius", 6)
    if type(r) not in (int, float) or not math.isfinite(r):
        return None
    return (round(float(target["x"]), 2), round(float(target["z"]), 2), round(float(r), 2))


def _placement_candidates(prefab, center, pos):
    cx, cz = center["x"], center["z"]
    cands = [
        dict(type="structure", prefab=prefab, recipe_id=prefab, x=cx, z=cz, radius=6),
        dict(type="structure", prefab=prefab, recipe_id=prefab, x=cx, z=cz, radius=8),
    ]
    if _point(pos):
        dx, dz = pos["x"] - cx, pos["z"] - cz
        dist = math.hypot(dx, dz)
        ux, uz = (dx / dist, dz / dist) if dist > 1e-6 else (1.0, 0.0)
    else:
        ux, uz = 1.0, 0.0
    # Executor (companion_tasks.py) & Lua (jev_companion_actions.lua) enforce 2 <= radius <= 8
    # and require (x, z) within 12 units of buddy. Offset 4.0 units from camp with radius=8
    # extends effective placement reach up to 12 units while staying valid for both layers.
    for ox, oz in ((ux, uz), (-uz, ux), (uz, -ux), (-ux, -uz)):
        tx, tz = round(cx + 4.0 * ox, 2), round(cz + 4.0 * oz, 2)
        if not _point(pos) or _distance({"x": tx, "z": tz}, pos) <= 10.0:
            cands.append(dict(type="structure", prefab=prefab, recipe_id=prefab, x=tx, z=tz, radius=8))
    return cands


def _placement_target(prefab, center, pos, tasks, o=None):
    cands = _placement_candidates(prefab, center, pos)
    failed = [t for t in (tasks or []) if _is_placement_failure(t, prefab)]
    start = len(failed)
    if start == 0 and isinstance(o, dict):
        for key in ("last_action_result", "action"):
            res = o.get(key)
            if (isinstance(res, dict) and res.get("status") == "failed"
                    and "no_safe_placement_site" in str(res.get("reason") or "")):
                start = 1
                break
    else:
        for t in failed:
            g = t.get("target") or {}
            r = g.get("radius", 6)
            if _point(g) and _distance(g, center) >= 2.0:
                start = max(start, 3)
            elif type(r) in (int, float) and r >= 8:
                start = max(start, 2)
    tried = {
        _placement_key(t.get("target"))
        for t in (tasks or [])
        if (t.get("target") or {}).get("type") == "structure"
        and (t.get("target") or {}).get("prefab") == prefab
    }
    tried.discard(None)
    for cand in cands[start:]:
        if _placement_key(cand) not in tried:
            return cand
    return None


def site_threat(o):
    # Passive resource animals occur in the same scan as hostile targets.
    return any(e.get("prefab") not in ("grassgekko","rabbit","butterfly")
               or e.get("hostile") is not False or e.get("targeting_buddy")
               or e.get("targeting_owner") for e in o.get("enemies") or ())


def can_work_at_cap(row,slot):
    """Only unlock a stationary foundation step at a verified home site."""
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    cap,hp,base=b.get("health_cap"),b.get("health"),b.get("health_max")
    if not all(type(x) in (int,float) and math.isfinite(x) for x in (cap,hp,base)):
        return False
    hh=row.get("household") or {}
    center=(o.get("places") or {}).get("home") or row.get("camp_portal")
    r=ratios(o)
    return (30<=cap<base and hp>=cap and not b.get("dead") and not b.get("freezing")
            and not b.get("overheating") and not o.get("escape") and not site_threat(o)
            and not (o.get("perception") or {}).get("hazards") and _point(center)
            and _distance(b.get("position"),center)<=8 and (o.get("world") or {}).get("phase")=="day"
            and r.get("hunger",0)>=.6 and r.get("sanity",0)>.35
            and hh.get("alerts",{}).get(slot) in (None,"先保命回血"))


def starter_material(row, slot, *, search=True):
    """One small, revalidated job before the first permanent fire or lab."""
    from team_capabilities.survival.buddy_evening import light, spectator
    from team_capabilities.camp.buddy_supply import supply_hint
    from team_capabilities.perception.buddy_household import _valid, _counts
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    world=o.get("world") or {}
    hh=row.get("household") or {}
    own=hh.get("members",{}).get(slot) or {}
    places=o.get("places") or {}
    portal=row.get("camp_portal") or {}
    left=world.get("seconds_until_next_phase")
    ctrl=row.get("interaction") or {}
    if (not survival_goal(row) or not spectator(row) or ctrl.get("instruction")
            or not any(w in (ctrl.get("goal") or "") for w in ("建家","扎营","过冬","建设营地"))
            or (places.get("home") and places["home"].get("prefab") not in PORTALS) or not _point(portal) or portal.get("prefab") not in PORTALS
            or not o.get("bound") or not light(o) or b.get("dead") or b.get("freezing") or b.get("overheating")
            or world.get("phase")!="day" or not _valid(left) or left<60
            or not own.get("verified") or own.get("jobs") or hh.get("transfers")
            or not hh.get("world_id") or hh["world_id"]!=world.get("world_id")
            or row.get("active_task_id") or o.get("escape") or site_threat(o)
            or (o.get("perception") or {}).get("hazards")
            or any(t.get("status") not in FINISHED for t in (row.get("current_task_board") or {}).get("tasks") or [])):
        return
    if any(v.get("prefab") in ANCHORS and v.get("status") in ("observed","unconfirmed")
           and _distance(v,portal)<=14 for v in planning_sites(o,hh)):
        return
    r=ratios(o)
    if r.get("hunger",0)<=.5 or r.get("sanity",0)<=.35:return
    alert=hh.get("alerts",{}).get(slot)
    at_cap=can_work_at_cap(row,slot)
    if (alert or r.get("health",0)<=.45) and not at_cap:return
    # Preserve tool/food commitments. Keep emergency logs and spare torch ingredients.
    inv=_counts(b.get("inventory"))
    free=_counts(own.get("available"))
    if at_cap:
        if "keep" not in own or "reserved" not in own:return
        free=(inv & _counts(own.get("stock")))-_counts(own["keep"])-_counts(own["reserved"])
    recipes=o.get("recipes") or {}
    need={}
    for building in ("firepit","researchlab"):
        recipe=recipes.get(building) or {}
        if not (recipe.get("supported") and recipe.get("placement") and recipe.get("product")==building
                and (recipe.get("ingredients") or recipe.get("buffered"))):continue
        costs=materials(recipe,recipes,free)
        if not costs:
            d=_distance(b.get("position"),portal)
            if 9<d<=80 and "move" in (o.get("capabilities") or []) and left>=90 and not at_cap:
                return dict(type="move_to",x=portal["x"],z=portal["z"],arrival_radius=4)
            return
        for k in ("log","rocks","goldnugget"):
            if costs[k]:need[k]=costs[k]
    if not need:return
    # Local tool recipes require real loose flint and twigs in excess of the reserve.
    # When a matching tree/rock isn't visible yet, look for these ingredients first.
    blocked=set(row.get("unsafe_products",()))|set(hh.get("blocked",{}).get(slot,()))
    need={k:n for k,n in need.items() if k not in blocked}
    if not need:return
    # Pick up a tree's or boulder's confirmed drops together before walking
    # away for ingredients of some other tool. No unobserved yield is assumed.
    for p in ("goldnugget","rocks","log"):
        if p not in need:continue
        loose={i["guid"] for i in o.get("nearby") or () if i.get("kind")=="pickup"
               and i.get("product")==p and i.get("guid") and _valid(i.get("distance"))
               and 0<=i["distance"]<=9}
        if loose and "collect" in (o.get("capabilities") or ()) and inv[p]<100:
            return dict(type="inventory",prefab=p,count=inv[p]+min(4,len(loose),need[p],100-inv[p]),
                        allow_search=False)
    can_work={w for e in o.get("equipment") or () if e.get("usable") and e.get("guid")
              and not own.get("reserved",{}).get(e.get("prefab")) for w in e.get("tools") or ()}
    jobs=[(p,"CHOP" if p=="log" else "MINE") for p in need]
    equipped={p:need[p] for p,w in jobs if w in can_work}
    if equipped:
        need=equipped
    tool,work=("axe","CHOP") if "log" in need else ("pickaxe","MINE")
    if work not in can_work and not inv[tool]:
        recipe=recipes.get(tool) or {}
        if recipe.get("supported") and recipe.get("product")==tool and recipe.get("ingredients"):
            gap=materials(recipe,recipes,free)
            if gap and set(gap)<={"twigs","flint"}:
                need={k:gap[k] for k in ("flint","twigs") if gap[k]}
    need={k:n for k,n in need.items() if k not in blocked}
    if not need:return
    hint=supply_hint(row,need,slot=slot).get("候选动作")
    if not hint or hint.get("prefab") in blocked:return
    if hint["type"]=="explore":
        if not search or at_cap or left<100:return
        products=[k for k in hint.get("stop_on_products",[]) if k not in blocked]
        if not products:return
        if equipped and len(products)==1 and inv[products[0]]<100:
            p=products[0]
            hint=dict(type="inventory",prefab=p,count=inv[p]+1,allow_search=True)
        else:
            hint=dict(hint,cells=4,stop_on_products=products)
    if any(t.get("status") in ("failed","expired") and t.get("target")==hint
           for t in (row.get("current_task_board") or {}).get("tasks") or []):return
    return hint


def foundation_hint(row, slot="buddy2", *, onsite=False):
    """Budget includes emergency reserves already deducted by the household."""
    o = row.get("observation") or {}
    b, world = o.get("buddy") or {}, o.get("world") or {}
    hh = row.get("household") or {}
    own = hh.get("members",{}).get(slot) or {}
    if onsite:
        from team_capabilities.execution.buddy_autonomy import camp_window
        center = (o.get("places") or {}).get("home") or row.get("camp_portal")
        if (not camp_window(row,center) or hh.get("transfers") or own.get("jobs")
                or hh.get("alerts",{}).get(slot) not in (None,"先保命回血","先解决口粮","避开影怪，优先恢复理智")):
            return {}
    if (not own.get("verified") or not hh.get("world_id") or hh["world_id"] != world.get("world_id")
            or (not onsite and slot in hh.get("alerts",{}) and not can_work_at_cap(row,slot))
            or b.get("dead") or row.get("is_self") or o.get("is_self")
            or o.get("escape") or (not onsite and site_threat(o)) or (o.get("perception") or {}).get("hazards")):
        return {}
    places = o.get("places") or {}
    center = places.get("home") or row.get("camp_portal")
    if not _point(center) or (not places.get("home") and center.get("prefab") not in PORTALS):
        return {"下一步":"先定位出生门，未核实前不放置建筑"}
    pos = b.get("position")
    nearby = [v for v in planning_sites(o,hh) if _distance(v,center)<=14
              and v.get("prefab") in ANCHORS and v.get("status") in ("observed","unconfirmed")]
    seen = [v for v in nearby if v.get("status")=="observed"]
    caps = set(o.get("capabilities") or [])
    tasks = (row.get("current_task_board") or {}).get("tasks") or []
    for t in tasks:
        g=t.get("target") or {}
        if _is_placement_failure(t, "researchlab"):
            continue
        if t.get("status") not in FINISHED and (g.get("type")=="set_home" or
                g.get("type")=="structure" and g.get("prefab") in ANCHORS):
            return {"下一步":"核对已有建造或设家任务的回执，暂不重复提交"}
    if seen and not places.get("home"):
        anchor=min(seen,key=lambda v:_distance(pos,v))
        hint={"下一步":"用已确认的常驻建筑设家","建筑":anchor["prefab"]}
        if ("home" in caps and re.fullmatch(r"building:\d+", str(anchor.get("id")))
                and _distance(pos,anchor)<=10 and (anchor.get("arrived") or "visit_building" in caps)):
            hint["候选动作"]=dict(type="set_home",anchor_id=anchor["id"])
        return hint
    if any(v["prefab"] in ("researchlab","researchlab2") for v in seen):
        return {}
    if any(v["status"]=="unconfirmed" and (not places.get("home") or v["prefab"] in ANCHORS[:2]) for v in nearby):
        return {"下一步":"先到营地核实已有建筑，不重复建造"}
    if not lost_site(row,"researchlab",center) and any(t.get("status")=="done" and (t.get("target") or {}).get("prefab")=="researchlab"
           and t["target"].get("type")=="structure" for t in tasks):
        return {"下一步":"放置已有回执，等待建筑重新可见后设家"}
    recipes = o.get("recipes") or {}
    lab=recipes.get("researchlab") or {}
    if not (lab.get("supported") and lab.get("placement") and lab.get("product")=="researchlab"
            and (lab.get("ingredients") or lab.get("buffered"))):
        return {"下一步":"核实当局科学机器配方与放置能力"}
    available=own["available"]
    if ((onsite or not available and can_work_at_cap(row,slot)) and not hh.get("transfers")
            and not own.get("jobs") and "keep" in own and "reserved" in own):
        # Emergency inventory is not transferable. For an on-site lab only,
        # count confirmed local materials net of lighting and commitments.
        from collections import Counter
        available=(Counter(own.get("stock",{})) & Counter(b.get("inventory") or {}))
        keep=Counter(own["keep"])
        # A known usable light covers the two emergency logs for this one
        # placement only. No extra stock is exposed to gifts or other jobs.
        if onsite and any(e.get("usable") and e.get("prefab") in ("torch","lantern","minerhat")
                          and _valid(e.get("fuel_percent")) and .5<=e["fuel_percent"]<=1
                          for e in o.get("equipment") or ()):
            keep.pop("log",None)
        available-=keep
        available-=Counter(own["reserved"])
    missing=dict(materials(lab,recipes,available))
    if missing:
        return {"下一步":"先补科学机器用料，保留照明材料","本人缺料":missing}
    if _distance(pos,center)>10:
        return {"下一步":"先安全返回营地，禁止远程放置"}
    if not lab.get("ready") or "place" not in caps:
        return {"下一步":"材料账已齐，等待游戏确认可放置"}
    action = _placement_target("researchlab", center, pos, tasks, o)
    if not action:
        return {"下一步":"营地周边暂无安全建筑空地，先清理障碍或更换选址"}
    return {"下一步":"在营地放置一台科学机器，建成后再设家",
            "候选动作":action}


def _kitchen_step(row,slot,confirmed_task):
    # Start the first meal only against a single empty pot in this camp,
    # immediately following our own successful placement of that pot.
    o=row["observation"]
    places=o.get("places") or {}
    home=places.get("home")
    solo=(slot=="buddy1" and o.get("host_manager") is True and o["buddy"].get("prefab")=="wendy")
    if (slot!="buddy2" and not solo) or not home or _distance(home,o["buddy"].get("position"))>10:
        return
    nearby=[v for v in planning_sites(o,row.get("household"))
            if v.get("status") in ("observed","unconfirmed") and _distance(home,v)<=14]
    pots=[v for v in nearby if v.get("prefab")=="cookpot"]
    if not any(v.get("prefab") in ANCHORS[:2] and v.get("status")=="observed" for v in nearby):
        return
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    if pots:
        if len(pots)!=1 or not confirmed_task or pots[0].get("status")!="observed":
            return
        if not pots[0].get("arrived") and "visit_building" not in o.get("capabilities",[]):
            return
        placed=next(((t.get("target") or {}) for t in tasks
                     if t.get("id")==confirmed_task and t.get("status")=="done"),{})
        if (placed.get("type")!="structure" or placed.get("prefab")!="cookpot" or
                _distance(placed,pots[0])>placed.get("radius",0)):
            return
        from team_capabilities.food.buddy_kitchen import kitchen_hint
        action=kitchen_hint(row).get("可做")
        if action and action.get("building_id")==pots[0].get("id"):
            return action
        return
    if any((t.get("target") or {}).get("prefab")=="cookpot" and not _is_placement_failure(t, "cookpot")
           and not (t.get("status")=="done" and lost_site(row,"cookpot",home)) for t in tasks):
        return
    recipe=(o.get("recipes") or {}).get("cookpot") or {}
    if (recipe.get("supported") and recipe.get("ready") and recipe.get("product")=="cookpot"
            and recipe.get("placement") and "place" in o.get("capabilities",[])
            and (recipe.get("ingredients") or recipe.get("buffered"))
            and not materials(recipe,o["recipes"],row["household"]["members"][slot]["available"])):
        return _placement_target("cookpot", home, o["buddy"].get("position"), tasks, o)


def idle_foundation(row,slot,confirmed_task=None):
    """Only autonomous, idle, well lit and local. No cancellation of planner work."""
    o=row.get("observation") or {}
    world=o.get("world") or {}
    if (not survival_goal(row) or not o.get("bound") or world.get("phase")!="day"
            or (not isinstance(o.get("structures"),list) and o.get("structures")!={}) or row.get("is_self") or o.get("is_self")
            or (world.get("seconds_until_next_phase") or 0)<75 or row.get("active_task_id")
            or (o.get("action") or {}).get("status")=="running"):
        return
    r=ratios(o)
    if (any(r.get(k,0)<=v for k,v in LIMIT.items()) and not can_work_at_cap(row,slot)) or r["hunger"]<.6:
        return
    hh=row.get("household") or {}
    if hh.get("transfers") or not hh.get("complete"):
        return
    if any(j["kind"] in ("structure","set_home") for m in hh["members"].values() for j in m.get("jobs",())):
        return
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    if any(t.get("status") not in FINISHED and not _is_placement_failure(t, (t.get("target") or {}).get("prefab")) for t in tasks):
        return
    if (site_threat(o) or (o.get("perception") or {}).get("hazards") or o.get("escape")
            or (slot in hh.get("alerts",{}) and not can_work_at_cap(row,slot)) or hh.get("world_id")!=world.get("world_id")
            or not hh.get("members",{}).get(slot,{}).get("verified")):
        return
    stage=foundation_hint(row,slot)
    target=stage.get("候选动作") if stage else _kitchen_step(row,slot,confirmed_task)
    if not target or any(t.get("target")==target for t in tasks):
        return
    return target
