"""Wigfrid equipment, compatible rest opportunities and their prerequisites."""
from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.perception.safety import _number as num, danger
from team_capabilities.expedition.loose_items import loose_supply
from team_capabilities.survival.buddy_evening import spectator, light


def guard_rest(row, slot, restricted):
    """Use assigned beds at night. Wilson can build without waiting for guard equipment."""
    from team_capabilities.camp.buddy_foundation import _distance,_placement_target,site_threat
    from team_capabilities.perception.buddy_household import planning_sites,lost_site
    o=row["observation"]
    b=o["buddy"]
    w=o["world"]
    places=o.get("places") or {}
    home=places.get("home") or row.get("camp_portal")
    pos=b.get("position")
    hh=row.get("household") or {}
    own=(hh.get("members") or {}).get(slot) or {}
    caps=set(o.get("capabilities") or ())
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    tents=[s for s in planning_sites(o,hh) if s.get("prefab")=="tent" and _distance(s,home)<=16]
    if tents:
        from team_capabilities.survival.buddy_evening import ready_to_sleep,sleep_need
        if "sleep_in_tent" in restricted or not ready_to_sleep(row,slot):return
        _,seconds=sleep_need(b)
        seat=hh.get("tent_assignments",{}).get(slot)
        if "tent_assignments" in hh and not seat:return
        if not seconds:return
        reachable=[s for s in tents if s.get("status","observed")=="observed" and
                   type(s.get("guid")) is int and s["guid"]>0 and (not seat or s["guid"]==seat) and _distance(s,pos)<=8]
        if reachable:
            tent=min(reachable,key=lambda s:_distance(s,pos))
            return dict(type="sleep_in_tent",prefab="tent",target_guid=tent["guid"],
                        min_hunger_ratio=.48,max_duration_s=seconds)
        return
    # Construction still requires a stable count of shared materials.
    if (_distance(pos,home)>10 or not own.get("verified") or own.get("jobs") or hh.get("transfers")
            or not hh.get("world_id") or hh["world_id"]!=w.get("world_id") or site_threat(o)
            or (o.get("perception") or {}).get("hazards") or o.get("enemies")
            or not num(b.get("hunger_max")) or b["hunger_max"]<=0
            or not num(b.get("hunger")) or b["hunger"]<.60*b["hunger_max"]):return
    manager=slot=="buddy2" and b.get("prefab")=="wilson"
    if (not (manager or b.get("prefab")=="wathgrithr") or w.get("phase")!="day" or not places.get("home") or not hh.get("complete")
            or "place" not in caps or "structure" in restricted
            or any(j.get("kind")=="structure" for m in hh["members"].values() for j in m.get("jobs",()))
            or (not lost_site(row,"tent",home,16) and any(
                (t.get("target") or {}).get("prefab")=="tent" and t.get("status")=="done" for t in tasks))):
        return
    inv=b.get("inventory") or {}
    gear=set(inv)|{g.get("prefab") for g in o.get("equipment") or () if g.get("usable")}
    if not manager and not {"spear_wathgrithr","wathgrithrhat"}<=gear:return
    recipe=(o.get("recipes") or {}).get("tent") or {}
    if not (recipe.get("supported") and recipe.get("placement") and recipe.get("product")=="tent"):return
    def supplied(r):
        return r.get("ready") and (r.get("buffered") or (r.get("ingredients") and all(
            inv.get(i["prefab"],0)>=(own.get("reserved") or {}).get(i["prefab"],0)+i["count"]
            for i in r["ingredients"])))
    tackle=row.get("_reserve_rod_silk") or {}
    if tackle and not recipe.get("buffered") and any(
            inv.get(p,0)<n+tackle.get(p,0) for p,n in (("silk",6),("twigs",4))):return
    if supplied(recipe):return _placement_target("tent",home,pos,tasks,o)
    rope=(o.get("recipes") or {}).get("rope") or {}
    if (inv.get("silk",0)>=6 and inv.get("twigs",0)>=4 and inv.get("rope",0)<3 and inv.get("cutgrass",0)>=5
            and "inventory" not in restricted and "craft" not in restricted and "craft" in caps
            and rope.get("supported") and rope.get("product")=="rope" and supplied(rope)):
        return dict(type="inventory",prefab="rope",recipe_id="rope",count=inv.get("rope",0)+1)


def gold_regions(row):
    world = (row["observation"].get("world") or {}).get("world_id")
    from team_capabilities.combat.buddy_hunts import point, dist
    return [s for s in row.get("gold_regions") or () if point(s)
            and world and s.get("world_id")==world
            and not any(dist(s,p)<16 for p in row.get("_checked_ore",()))]


def gold_leg(row):
    """Short approach to a verified ore deposit, never to an animal sighting."""
    from team_capabilities.combat.buddy_hunts import dist, point
    o=row["observation"]
    b,w=o["buddy"],o["world"]
    hh=row.get("household") or {}
    pos=b.get("position")
    if not point(pos) or not w.get("world_id") or hh.get("world_id")!=w["world_id"]:return
    budget=w.get("seconds_until_next_phase",0)-55
    if not row.get("_independent_cook"):
        budget=min(budget,(b.get("hunger",0)-.35*b.get("hunger_max",150))/.2)
    hazards=[p for p in hh.get("hunt_marks",()) if point(p) and
             p.get("kind") not in {"rabbit","perd","pond","frog"}]
    sites=[s for s in hh.get("gold_sites") or () if point(s)]
    # Scout only the near edge of a reported quarry. A nest is never counted
    # as ore, and the same 18-unit stand-off applies to the bird and its nest.
    if row.get("_independent_cook") and not sites:
        sites=[m for m in hazards if m.get("kind")=="tallbirdnest"]
    regions=gold_regions(row) if row.get("_independent_cook") else []
    for site in sorted(sites,key=lambda s:dist(pos,s))+regions:
        d=dist(pos,site)
        if not 15<d<=min(330,3*budget):continue
        if site in regions and d>min(96,3*(budget-12)):continue
        dx,dz=site["x"]-pos["x"],site["z"]-pos["z"]
        # Never cross a known threat. Recheck each local leg; approach only
        # the near edge when the sighting is on the far side of the deposit.
        step=d-6
        for h in hazards:
            along=((h["x"]-pos["x"])*dx+(h["z"]-pos["z"])*dz)/d
            side=abs((h["x"]-pos["x"])*dz-(h["z"]-pos["z"])*dx)/d
            if 0<=along<=d+18 and side<18:step=min(step,along-18)
        if step==d-6:
            from team_capabilities.expedition.buddy_quarry import approach_deposit
            return approach_deposit(o,site,48)
        if step>=8:
            step=min(step,48)
            return dict(type="move_to",x=round(pos["x"]+dx*step/d,2),
                        z=round(pos["z"]+dz*step/d,2))


def opening_spear(row):
    """Only prioritize personal gear during a safe, provisioned opening."""
    o=row["observation"]
    b,w=o["buddy"],o["world"]
    return (row.get("_independent_cook") and b.get("prefab")=="wathgrithr"
            and w.get("day")==1 and w.get("season")=="autumn"
            and w.get("phase") in ("day","dusk")
            and b.get("health",0)>=.65*(b.get("health_max") or 200)
            and not (b.get("inventory") or {}).get("spear_wathgrithr")
            and not any(g.get("usable") and g.get("prefab")=="spear_wathgrithr"
                        for g in o.get("equipment") or ()) and light(o))


def first_guard(row, slot, restricted):
    """Prepare while safe. Actual interception runs on the game server."""
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    control=row.get("interaction") or {}
    caps=set(o.get("capabilities") or ())
    board=row.get("current_task_board") or {}
    from team_capabilities.combat.buddy_hunts import guard_needs_protein
    hunting=bool(row.get("_independent_cook") and guard_needs_protein(row) and w.get("phase")=="day")
    if (b.get("prefab") in (None,"wickerbottom") or b.get("dead") or not o.get("bound")
            or row.get("paused") or not row.get("ready")
            or (b.get("prefab")!="wathgrithr" and w.get("phase")=="day" and not (slot=="buddy2" and b.get("prefab")=="wilson"))
            or not control.get("enabled") or not spectator(row) or not survival_goal(row)
            or control.get("messages") or control.get("instruction") or board.get("residence_constraint")
            or row.get("active_task_id") or (o.get("action") or {}).get("status")=="running"
            or w.get("phase") not in ("day","dusk","night") or (w.get("seconds_until_next_phase") or 0)<15
            or b.get("freezing") or b.get("overheating") or (o.get("perception") or {}).get("hazards")
            or not num(b.get("health")) or not num(b.get("health_max")) or b["health_max"]<=0
            or not num(b.get("hunger")) or b["hunger"]<0 or (b["hunger"]<20 and not hunting)):
        return
    gear=[g for g in o.get("equipment") or () if g.get("usable")]
    if danger(o) or any(e.get("hostile") and (e.get("distance") or 0)<=16 for e in o.get("enemies") or ()):return
    weapon=any(g.get("prefab")=="spear_wathgrithr" for g in gear)
    armor=any(g.get("prefab")=="wathgrithrhat" for g in gear)
    rest=guard_rest(row,slot,restricted)
    if rest:return rest
    if (b.get("prefab")!="wathgrithr" or w.get("phase") not in ("day","dusk") or w.get("season")!="autumn" or o.get("escape")
            or (w.get("day") or 99)>20 or b["health"]<40
            or "inventory" in restricted or "craft" in restricted or "craft" not in caps):
        return
    hh=row.get("household") or {}
    member=(hh.get("members") or {}).get(slot) or {}
    if not member.get("verified") or member.get("jobs") or any(
            slot in (t.get("sender"), t.get("recipient")) for t in hh.get("transfers") or ()):return
    inv=b.get("inventory") or {}
    reserved=member.get("reserved") or {}
    needs={}
    from team_capabilities.camp.buddy_supply import save_first_gold
    keep_gold=save_first_gold(o,hh.get("members",{}))
    if row.get("_independent_cook") or (row.get("_strategy") or {}).get("guard_gold",0)>0:
        keep_gold=False
    # Never spend the spear's gold on a ready helmet while gathering flint.
    if not (weapon or inv.get("spear_wathgrithr")):name="spear_wathgrithr"
    elif not (armor or inv.get("wathgrithrhat")):name="wathgrithrhat"
    elif (row.get("_strategy") and not inv.get("hambat") and not any(g.get("prefab")=="hambat" for g in gear)
          and b["hunger"] >= .65*(b.get("hunger_max") or 150)
          and inv.get("meat",0) - reserved.get("meat",0) >= 3
          and ((o.get("recipes") or {}).get("hambat") or {}).get("ready")):
        name="hambat"
    else:return
    recipe=(o.get("recipes") or {}).get(name) or {}
    if not recipe.get("supported") or recipe.get("product")!=name or not recipe.get("ingredients"):return
    for ingredient in recipe["ingredients"]:
        p=ingredient["prefab"]
        reserve=reserved.get(p,0)
        if p=="twigs" and not light(o):reserve+=2
        if p=="goldnugget" and keep_gold:reserve+=1
        needs[p]=needs.get(p,reserve)+ingredient["count"]
    if w["phase"]=="dusk" and (not row.get("_independent_cook") or not light(o) or name=="hambat"):
        return
    if recipe.get("ready") and all(inv.get(p,0)>=n for p,n in needs.items()):
        return dict(type="inventory",prefab=name,recipe_id=name,count=1)
    from team_capabilities.combat.buddy_hunts import RATIONS
    from team_capabilities.expedition.buddy_gold19 import mining_step, has_pick
    low=b["hunger"]<=.5*(b.get("hunger_max") or 120)
    hungry_without_meat=low and not any(inv.get(p) for p in RATIONS)
    # After a field meal the campfire may have used the last logs. A lit
    # day trip for spear gold only needs the pick and reliable lighting.
    needs_gold=(row.get("_independent_cook") and name=="spear_wathgrithr"
                and inv.get("goldnugget",0)<needs.get("goldnugget",0))
    spear_gold=needs_gold and has_pick(o)
    prospect=(spear_gold and b["hunger"]>=40 and w["seconds_until_next_phase"]>=120
              and (hh.get("gold_sites") or (inv.get("log",0)>=2 and inv.get("cutgrass",0)>=3)
                   or all(inv.get(p,0)>=n for p,n in needs.items() if p!="goldnugget")))
    # Below the scouting threshold use confirmed ore only, rechecking
    # the food and daylight budget at every stop.
    finish=spear_gold and w["seconds_until_next_phase"]>=55
    need_pick=needs_gold and not spear_gold
    mapped=bool(hh.get("gold_sites") or gold_regions(row) or any(
        t.get("prefab")=="rock2" for t in o.get("work_targets") or ()))
    prepare_pick=need_pick and ((hunting and mapped) or (not hungry_without_meat and b["hunger"]>=40))
    craft_pick=need_pick and hungry_without_meat and ((o.get("recipes") or {}).get("pickaxe") or {}).get("ready")
    opening=name=="spear_wathgrithr" and opening_spear(row)
    # Once gold is secured, don't spend the last twig on a speculative axe.
    # A short, lit search can still finish during dusk without going home.
    finish_spear=(name=="spear_wathgrithr" and row.get("_independent_cook") and light(o)
                  and w["phase"]=="day" and (hunting or b["hunger"]>=25))
    if ((opening or finish_spear) and not needs_gold and w["seconds_until_next_phase"]>=40
            and not w.get("israining") and not w.get("issnowing")
            and {"collect","search","move"} <= caps-set(restricted)
            and not row.get("_urgent_offers")):
        from team_capabilities.camp.buddy_supply import expedition_risk
        if not expedition_risk(o):
            for p in ("twigs","flint"):
                if inv.get(p,0)<needs.get(p,0) and p not in (row.get("unsafe_products") or ()):
                    return dict(type="inventory",prefab=p,count=needs[p],allow_search=True)
    if w["phase"]!="day" or name=="hambat":return
    can_mine=b["hunger"]>=50 or finish or prepare_pick or craft_pick
    if not (can_mine or hungry_without_meat):return
    if not needs or "collect" in restricted or "collect" not in caps:return
    from team_capabilities.camp.buddy_supply import expedition_risk
    if expedition_risk(o):return
    missing={p:needs[p] for p in ("goldnugget","rocks","flint","twigs") if needs.get(p,0)>inv.get(p,0)}
    loose=loose_supply(row,missing,10) if not (craft_pick and mapped) else None
    if loose:return loose
    if not can_mine or not missing or not light(o):return
    if low and not (spear_gold or prepare_pick or craft_pick):return
    allowed=(caps|{"inventory"})-set(restricted)
    # Reuse the science miner's pickaxe recipe, local vein check and terrain search.
    # Mine one drop at a time so newly acquired materials can unlock a recipe immediately.
    for product in ("goldnugget","rocks"):
        if product not in missing:continue
        if finish and not prospect and b["hunger"]<50 and product!="goldnugget":continue
        spear_trip=bool((spear_gold or prepare_pick or craft_pick) and product=="goldnugget")
        step=mining_step(row,slot,allowed,product,guard_trip=spear_trip,
                         min_food=16/(b.get("hunger_max") or 120) if spear_trip else .40 if low else .50)
        if step:
            target=step[1]
            if ((opening or hunting) and prepare_pick and target.get("prefab")=="flint"
                    and target.get("allow_search") and "move_to" not in restricted
                    and not any(t.get("prefab")=="rock2" for t in o.get("work_targets") or ())):
                # Scout for loose flint along the way to the first reported deposit.
                leg=gold_leg(row)
                if leg:return leg
            if (product=="goldnugget" and target.get("source_prefabs") and target.get("allow_search")
                    and "move_to" not in restricted and hh.get("world_id")==w.get("world_id")
                    and (not low or prospect or finish and (hh.get("gold_sites") or gold_regions(row)))):
                leg=gold_leg(row)
                if leg:return leg
            # Keep bounded approaches to mapped sites, never start a blind trek without food.
            if low and target.get("allow_search") and (hungry_without_meat or not (prospect or prepare_pick)):
                if not (hunting and prepare_pick and mapped and target.get("prefab") in {"flint","twigs"}):return
            return target
    if low:return
    if ({"search","move"}<=allowed and w["seconds_until_next_phase"]>=65
            and (has_pick(o) or not {"goldnugget","rocks"}.intersection(missing))):
        for p in ("flint","twigs"):
            if p in missing and p not in (row.get("unsafe_products") or ()):
                return dict(type="inventory",prefab=p,count=missing[p],allow_search=True)
