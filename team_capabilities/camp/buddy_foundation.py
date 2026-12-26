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


def camp_anchor(o, household=None, portal=None):
    """Resolve camp center: explicit home > any built permanent anchor > portal."""
    places = (o or {}).get("places") or {}
    home = places.get("home")
    if _point(home):
        return home
    sites = [
        v for v in planning_sites(o or {}, household)
        if v.get("prefab") in ANCHORS
        and v.get("status") in ("observed", "unconfirmed")
        and _point(v)
    ]
    if sites:
        ref = portal if _point(portal) else ((o or {}).get("buddy") or {}).get("position")
        return min(
            sites,
            key=lambda v: (
                ANCHORS.index(v["prefab"]),
                0 if v.get("status") == "observed" else 1,
                _distance(v, ref) if _point(ref) else 0.0,
            ),
        )
    if _point(portal):
        return portal
    return None


_HAZARD_POIS = {
    "spiderden": (24.0, "附近有蜘蛛巢"),
    "spiderden_2": (24.0, "附近有蜘蛛巢"),
    "spiderden_3": (24.0, "附近有三级蜘蛛巢"),
    "wasphive": (28.0, "附近有杀人蜂巢"),
    "houndmound": (28.0, "附近有猎犬丘"),
    "walrus_camp": (28.0, "附近有海象巢"),
    "tallbirdnest": (28.0, "附近有高脚鸟巢"),
    "tentacle": (24.0, "附近有沼泽触手"),
    "mermhouse": (24.0, "附近有鱼人房"),
    "mermhead": (24.0, "附近有沼泽危险源"),
    "pond": (16.0, "青蛙池塘过近"),
    "pond_mos": (16.0, "沼泽池塘过近"),
}
_GOOD_ROOMS = frozenset({
    "plain", "bareplain", "savanna", "clearing", "bggrass",
    "start", "deciduous", "flowerpatch", "meadow",
})


def _score_point(pt, o, world_map=None):
    """Score one candidate camp coordinate using only observed terrain, POIs and enemies."""
    from team_capabilities.camp.buddy_supply import enemy_risk_level
    avoid = []
    bonuses = []
    score = 50
    perc = (o or {}).get("perception") or {}
    wm = world_map if isinstance(world_map, dict) else {}

    # 1. Nearby terrain cells (land ratio & biome)
    cells = list(perc.get("cells") or ())
    cell_size = perc.get("cell_size") if _valid(perc.get("cell_size")) and perc.get("cell_size") > 0 else 4
    near_land = 0
    near_total = 0
    tile_ids = perc.get("tile_ids") or {}
    marsh_id = tile_ids.get("MARSH")
    good_tile_ids = {tile_ids.get(k) for k in ("SAVANNA", "GRASS", "DECIDUOUS", "ROAD") if tile_ids.get(k) is not None}
    saw_marsh = False
    saw_good_terrain = False
    for c in cells:
        if not isinstance(c, dict):
            continue
        cx = c.get("x") if _valid(c.get("x")) else (c["gx"] * cell_size if _valid(c.get("gx")) else None)
        cz = c.get("z") if _valid(c.get("z")) else (c["gz"] * cell_size if _valid(c.get("gz")) else None)
        if cx is None or cz is None:
            continue
        d = math.hypot(cx - pt["x"], cz - pt["z"])
        if d <= 16.0:
            near_total += 1
            if c.get("land") is not False:
                near_land += 1
            room = str(c.get("room_type") or "").lower()
            tile = c.get("tile")
            if d <= 8.0 and ("marsh" in room or "swamp" in room or (marsh_id is not None and tile == marsh_id)):
                saw_marsh = True
            if d <= 10.0 and (room in _GOOD_ROOMS or (tile is not None and tile in good_tile_ids)):
                saw_good_terrain = True

    land_ratio = (near_land / near_total) if near_total >= 8 else None
    if land_ratio is not None:
        if land_ratio < 0.85:
            avoid.append(f"贴海空地不足(16格内陆地仅{int(round(land_ratio * 100))}%)")
            score -= 40
        elif land_ratio >= 0.95:
            bonuses.append("开阔陆地")
            score += 30
        else:
            bonuses.append("平地充足")
            score += 15
    if saw_marsh:
        avoid.append("沼泽地形不适合安家")
        score -= 45
    elif saw_good_terrain:
        bonuses.append("适宜平地地形")
        score += 15

    # 2. Observed POIs & hazards
    pois = list(perc.get("pois") or ())
    if isinstance(wm.get("pois"), list):
        pois.extend(wm["pois"])
    seen_avoid = set(avoid)
    seen_bonus = set(bonuses)
    for p in pois:
        if not _point(p):
            continue
        prefab = p.get("prefab") or ""
        d = _distance(pt, p)
        if prefab in _HAZARD_POIS:
            limit, label = _HAZARD_POIS[prefab]
            if d <= limit and label not in seen_avoid:
                avoid.append(label)
                seen_avoid.add(label)
                score -= 35
        elif prefab == "wormhole" and 8.0 <= d <= 60.0 and "近虫洞枢纽" not in seen_bonus:
            bonuses.append("近虫洞枢纽")
            seen_bonus.add("近虫洞枢纽")
            score += 12
        elif prefab == "beefalo" and 18.0 <= d <= 60.0 and "近牛群草原" not in seen_bonus:
            bonuses.append("近牛群草原")
            seen_bonus.add("近牛群草原")
            score += 12
        elif prefab == "beefalo" and d < 12.0 and "牛群过近(春季发情风险)" not in seen_avoid:
            avoid.append("牛群过近(春季发情风险)")
            seen_avoid.add("牛群过近(春季发情风险)")
            score -= 20
        elif prefab in ("pigking", "pighouse") and 20.0 <= d <= 60.0 and "近猪村/猪王" not in seen_bonus:
            bonuses.append("近猪村/猪王")
            seen_bonus.add("近猪村/猪王")
            score += 10
        elif prefab == "rabbithole" and 10.0 <= d <= 45.0 and "近兔洞" not in seen_bonus:
            bonuses.append("近兔洞")
            seen_bonus.add("近兔洞")
            score += 8
        elif prefab in PORTALS:
            if 4.0 <= d <= 24.0 and "近出生门便于集合" not in seen_bonus:
                bonuses.append("近出生门便于集合")
                seen_bonus.add("近出生门便于集合")
                score += 10

    for h in perc.get("hazards") or ():
        if _point(h) and _distance(pt, h) <= 18.0:
            if "周边存在危险区" not in seen_avoid:
                avoid.append("周边存在危险区")
                seen_avoid.add("周边存在危险区")
                score -= 35
    for e in (o or {}).get("enemies") or ():
        if enemy_risk_level(e) in ("critical", "hostile"):
            d = _distance(pt, e) if _point(e) else e.get("distance")
            if _valid(d) and d <= 16.0:
                if "周边有敌对生物" not in seen_avoid:
                    avoid.append("周边有敌对生物")
                    seen_avoid.add("周边有敌对生物")
                    score -= 35
                break

    return dict(suitable=not avoid, score=score, avoid=avoid, bonuses=bonuses, land_ratio=land_ratio)


def evaluate_camp_site(o, *, portal=None, world_map=None):
    """Advisory camp-site evaluation before placing the first permanent anchor."""
    b = (o or {}).get("buddy") or {}
    pos = b.get("position")
    if not _point(pos):
        return None
    world = (o or {}).get("world") or {}
    day = world.get("day") if _valid(world.get("day")) else 1
    cur = _score_point(pos, o, world_map=world_map)
    out = {
        "当前位置适合安家": cur["suitable"],
        "当前评分": cur["score"],
    }
    if cur["avoid"]:
        out["避雷原因"] = cur["avoid"]
    if cur["bonuses"]:
        out["加分项"] = cur["bonuses"]

    alt = None
    if _point(portal) and _distance(pos, portal) > 12.0:
        p_eval = _score_point(portal, o, world_map=world_map)
        if p_eval["suitable"] and (not cur["suitable"] or p_eval["score"] >= cur["score"] + 15):
            alt = {
                "名称": "出生门旁开阔地",
                "坐标": [round(portal["x"], 1), round(portal["z"], 1)],
                "评分": p_eval["score"],
                **({"加分项": p_eval["bonuses"]} if p_eval["bonuses"] else {}),
            }
            out["备选点"] = alt

    if cur["suitable"]:
        msg = "当前位置安全且开阔，适合直接立科学机器并设家"
    elif alt:
        msg = f"当前位置不宜永久安家({'、'.join(cur['avoid'])})，建议挪到开阔安全陆地或备选点({alt['名称']})"
    else:
        msg = f"当前位置不宜永久安家({'、'.join(cur['avoid'])})，请先往内陆开阔安全处挪步再立一本"
    if day >= 3:
        msg += "；第3天起只要满足安全+开阔陆地即可落子，勿过度挑剔拖延科技"
    out["建议"] = msg
    return out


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
    # Passive resource animals and non-chasing distant frogs occur in the same scan as hostiles.
    from team_capabilities.camp.buddy_supply import enemy_risk_level, passive_frog_safe
    enemies = o.get("enemies") or ()
    has_cautious = False
    for e in enemies:
        level = enemy_risk_level(e)
        if level in ("critical", "hostile"):
            return True
        if level == "cautious":
            has_cautious = True
    return has_cautious and not passive_frog_safe(enemies)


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
           for v in planning_sites(o,hh)):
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
        center = camp_anchor(o, hh, row.get("camp_portal"))
        if (not camp_window(row,center) or hh.get("transfers") or own.get("jobs")
                or hh.get("alerts",{}).get(slot) not in (None,"先保命回血","先解决口粮","避开影怪，优先恢复理智")):
            return {}
    if (not own.get("verified") or not hh.get("world_id") or hh["world_id"] != world.get("world_id")
            or (not onsite and slot in hh.get("alerts",{}) and not can_work_at_cap(row,slot))
            or b.get("dead") or row.get("is_self") or o.get("is_self")
            or o.get("escape") or (not onsite and site_threat(o)) or (o.get("perception") or {}).get("hazards")):
        return {}
    places = o.get("places") or {}
    center = camp_anchor(o, hh, row.get("camp_portal"))
    if not _point(center) or (not places.get("home") and center.get("prefab") not in PORTALS and center.get("prefab") not in ANCHORS):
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
        hint={"下一步":"用已确认的常驻建筑设家","建筑":anchor["prefab"],
              "坐标":[round(anchor["x"],1),round(anchor["z"],1)]}
        if ("home" in caps and re.fullmatch(r"building:\d+", str(anchor.get("id")))
                and _distance(pos,anchor)<=10 and (anchor.get("arrived") or "visit_building" in caps)):
            hint["候选动作"]=dict(type="set_home",anchor_id=anchor["id"])
        return hint
    if any(v["prefab"] in ("researchlab","researchlab2") for v in seen):
        return {}
    if any(v["status"]=="unconfirmed" and (not places.get("home") or v["prefab"] in ANCHORS[:2]) for v in nearby):
        unconfirmed = [v for v in nearby if v["status"]=="unconfirmed"]
        ref = next((v for v in unconfirmed if v.get("prefab") in ("researchlab2","researchlab")), unconfirmed[0] if unconfirmed else center)
        hint = {"下一步":"营地已有常驻建筑（离开视野暂标unconfirmed，并非丢失），可 visit_building 回营核实使用，通常无需重造",
                "建筑":ref.get("prefab"),
                "坐标":[round(ref["x"],1),round(ref["z"],1)]}
        if ref.get("id"):
            hint["id"]=ref["id"]
        return hint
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
