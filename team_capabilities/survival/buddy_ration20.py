"""One observed food action per actor. Never allocate a player's food."""
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.perception.buddy_household import _counts, _valid, inventory_room, transfer_busy
from team_capabilities.combat.buddy_hunts import COOKED, MEAT, RATIONS, dist
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
from team_capabilities.camp.buddy_supply import camp_work_risk, expedition_risk


def _plants(o):
    from team_capabilities.execution.buddy_forage import choose
    foods=[f for f in o.get("foods") or () if f.get("prefab") not in RATIONS]
    return choose(dict(o, foods=foods), [], False, allow_forage=False)


def keep_meat(row):
    """Allow emergency use when the donor has no safe alternative."""
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    h=row.get("household") or {}
    guard=(h.get("members") or {}).get("buddy4") or {}
    if (not guard.get("verified") or guard.get("dead") or not h.get("world_id")
            or h["world_id"]!=(o.get("world") or {}).get("world_id")
            or b.get("prefab")=="wathgrithr" or b.get("dead") or row.get("is_self")
            or o.get("is_self") or not b.get("hunger_max")):
        return False
    stock=_counts(guard.get("stock"))
    portions=sum(stock[p] for p in RATIONS)
    if not portions:
        return bool(b.get("hunger",0)>.35*b["hunger_max"] or _plants(o))
    # A single raw handoff still leaves the guard without a second meal.
    return portions<2 and b.get("hunger",0)>.55*b["hunger_max"] and not any(stock[p] for p in COOKED)


def _idle(row,slot,world,*,lit_camp=False, alongside_refuel=False):
    from team_capabilities.execution.buddy_forage import lit_here
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    h=row.get("household") or {}
    m=(h.get("members") or {}).get(slot) or {}
    def later_fire(job):
        return (alongside_refuel and job.get("status") == "scheduled"
                and (job.get("kind") or (job.get("target") or {}).get("type")) == "refuel")
    return (world and world==w.get("world_id")==h.get("world_id") and m.get("verified")
            and all(later_fire(j) for j in m.get("jobs") or ())
            and not transfer_busy(h, slot) and row.get("ready") and not row.get("paused")
            and not row.get("active_task_id") and not (row.get("interaction") or {}).get("instruction")
            and row.get("review_reason") not in ("return_at_risk","return_deadline_missed")
            and survival_goal(row) and spectator(row) and o.get("bound") and not b.get("dead")
            and not b.get("freezing") and not camp_work_risk(row)
            and (o.get("action") or {}).get("status")!="running"
            and _valid(b.get("hunger")) and _valid(b.get("hunger_max")) and b["hunger_max"]>0
            and (w.get("phase")=="day" or w.get("phase")=="dusk" and light(o) or lit_here(o) or lit_camp)
            and all(t.get("status") in ("done","expired","failed") or later_fire(t)
                    for t in (row.get("current_task_board") or {}).get("tasks") or ()))


def _roasting_step(o,bag,*,camp_fire=None):
    """Approach a positively identified lit fire. Recheck the flame before eating."""
    w=o["world"]
    if ("move" not in (o.get("capabilities") or ()) or (not camp_fire and (
            w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<20))
            or "eat" not in (o.get("capabilities") or ())
            or not any(bag[p] for p in MEAT)):
        return
    foods=[f for f in o.get("foods") or () if f.get("prefab") in MEAT and bag[f["prefab"]]
           and not f.get("container_guid") and f.get("count",1)>0 and not _is_food_stale_or_spoiled(f)]
    if not foods:return
    pos=o["buddy"].get("position")
    pits={p["id"]:p for p in (o.get("places") or {}).get("buildings") or ()
          if p.get("id") and p.get("status")=="observed"}
    paths=[]
    for fire in (o.get("refueling") or {}).get("targets") or ():
        p=pits.get(fire.get("building_id"))
        if (not p or (camp_fire and p!=camp_fire) or not fire.get("lit") or fire.get("prefab") not in ("campfire","firepit")
                or fire["prefab"]!=p.get("prefab") or not _valid(fire.get("distance"))
                or not 3<fire["distance"]<=15 or abs(dist(pos,p)-fire["distance"])>1):
            continue
        paths.append(p)
    if paths:
        p=min(paths,key=lambda x:dist(pos,x))
        return dict(type="move_to",x=p["x"],z=p["z"],arrival_radius=2)


def _fire_supplies(row, bag, missing, restricted):
    """Use one short survival task at a time. Re-scan loose logs before chopping."""
    from team_capabilities.expedition.loose_items import loose_supply
    from team_capabilities.camp.solo_kitchen import _tool
    o = row["observation"]
    b = o["buddy"]
    caps = (set(o["capabilities"]) | {"inventory"}) - set(restricted)
    if (b.get("prefab") != "wathgrithr" or not b.get("hunger_max")
            or b.get("free_slots") == 0
            or not {"collect", "inventory"} <= caps or o.get("escape")):
        return
    # cooking_step has already checked for observed local fires. The
    # portal alone cannot roast meat, even when standing beside it.
    if (o["world"].get("seconds_until_next_phase") or 0) < 50:
        return
    have = _counts(b.get("inventory"))
    targets = {p:have[p]+missing[p] for p in ("log","cutgrass") if missing[p]}
    pickup = loose_supply(row,targets,12)
    if pickup:
        return pickup
    if not {"move","search"} <= caps:
        return
    if missing["log"] and not any(i.get("usable") and "CHOP" in (i.get("tools") or ())
                                  for i in o.get("equipment") or ()):
        tool = _tool(row,"axe",bag,caps)
        if tool and not tool.get("recipe_id"):
            # One axe now, not a full reserve of spare torch materials.
            tool["count"] = have[tool["prefab"]] + 1
        return tool
    for p,count in targets.items():
        if p=="log" and not {"equip","work"} <= caps:
            continue
        if p not in (row.get("unsafe_products") or ()):
            return dict(type="inventory",prefab=p,count=count,allow_search=True)


def replenish_fire_kit(row, restricted):
    """One short resupply between field meals. Never build a speculative fire."""
    from team_capabilities.camp.buddy_camp import materials
    o=row["observation"]
    b,w=o["buddy"],o["world"]
    member=((row.get("household") or {}).get("members") or {}).get("buddy4") or {}
    rec=(o.get("recipes") or {}).get("campfire") or {}
    if (b.get("prefab")!="wathgrithr" or not member.get("verified") or o.get("is_self")
            or not _valid(b.get("hunger")) or not _valid(b.get("hunger_max"))
            or b["hunger"] <= .50*b["hunger_max"]
            or w.get("phase") not in ("day","dusk") or not light(o) or expedition_risk(o)
            or (w.get("seconds_until_next_phase") or 0)<65
            or not (rec.get("supported") and rec.get("placement") and rec.get("ingredients"))
            or rec.get("buffered") or "place" not in o["capabilities"]
            or {"place","structure"}.intersection(restricted)
            or any((b.get("inventory") or {}).get(p) for p in RATIONS)):
        return
    free=_counts(b.get("inventory"))-_counts(member.get("reserved"))
    missing=materials(rec,o["recipes"],free)
    if missing:
        return _fire_supplies(row,free,missing,restricted)


def cooking_step(row,slot,restricted):
    """Reach a fire, refuel, or make a single field fire for a hungry hunter."""
    from team_capabilities.execution.buddy_forage import choose
    from team_capabilities.survival.buddy_fire import hot
    from team_capabilities.camp.buddy_foundation import _placement_target, _point
    from team_capabilities.camp.buddy_camp import materials
    from team_capabilities.perception.safety import by_fire
    o=row["observation"];b=o["buddy"];w=o.get("world") or {}
    member=((row.get("household") or {}).get("members") or {}).get(slot) or {}
    bag=_counts(b.get("inventory"))-_counts(member.get("reserved"))
    if (not member.get("verified") or o.get("is_self") or not _point(b.get("position"))
            or "eat" not in o.get("capabilities",()) or "eat" in restricted
            or w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<25
            or not any(f.get("prefab") in MEAT and bag[f["prefab"]] and f.get("count",1)>0
                       and not f.get("container_guid") and not _is_food_stale_or_spoiled(f)
                       for f in o.get("foods") or ())
            or by_fire(o) or hot(o) or expedition_risk(o)
            or choose(o,[],False,allow_forage=False)):return
    approach=_roasting_step(o,bag)
    if approach:return approach
    fires=[f for f in (o.get("refueling") or {}).get("targets") or ()
           if f.get("prefab") in ("campfire","firepit") and _valid(f.get("distance")) and f["distance"]<=15]
    for f in sorted(fires,key=lambda fire:fire["distance"]):
        if (not f.get("lit") and f.get("building_id") and 3<f["distance"]<=15 and bag["log"]
                and {"refuel","move"}<=set(o.get("capabilities") or ())
                and not {"refuel","move","move_to"}.intersection(restricted)):
            for site in (o.get("places") or {}).get("buildings") or ():
                if (site.get("id")==f["building_id"] and site.get("status")=="observed"
                        and site.get("prefab")==f["prefab"] and _point(site)
                        and abs(dist(b["position"],site)-f["distance"])<=1):
                    return dict(type="move_to",x=site["x"],z=site["z"],arrival_radius=2)
        if (not f.get("lit") and f.get("building_id") and f["distance"]<=3 and bag["log"]
                and "refuel" in o.get("capabilities",()) and any(v.get("id")==f["building_id"]
                    and v.get("arrived") and v.get("status")=="observed"
                    for v in (o.get("places") or {}).get("buildings") or ())):
            return dict(type="refuel",building_id=f["building_id"],fuel_prefab="log",count=1)
    rec=(o.get("recipes") or {}).get("campfire") or {}
    if not fires and row.get("_check_placed_fire") and any(
            t.get("status")=="done" and (t.get("target") or {}).get("prefab")=="campfire"
            for t in (row.get("current_task_board") or {}).get("tasks") or ()):
        # Lua still requires a real cooker within three units, even if the
        # scan omitted the just-built fire. Never fall back to raw eating.
        for f in o.get("foods") or ():
            p=f.get("prefab")
            if p in MEAT and bag[p] and not f.get("container_guid") and not _is_food_stale_or_spoiled(f):
                return dict(type="eat",prefab=p,count=1)
    if (fires or row.get("_no_field_fire") or "place" not in o.get("capabilities",())
            or {"structure","place"} & set(restricted)
            or any(v.get("prefab") in ("campfire","firepit") and v.get("status")=="observed"
                   and (not _point(v) or dist(b["position"],v)<=15)
                   for v in (o.get("places") or {}).get("buildings") or ())
            or any((t.get("target") or {}).get("prefab")=="campfire" and t.get("status") not in ("expired","failed")
                   for t in (row.get("current_task_board") or {}).get("tasks") or ())
            or not (rec.get("supported") and rec.get("placement")
                    and rec.get("product")=="campfire" and (rec.get("ingredients") or rec.get("buffered")))):return
    missing = materials(rec,o["recipes"],bag)
    if missing:
        return _fire_supplies(row,bag,missing,restricted)
    if not rec.get("ready"):return
    from team_capabilities.runtime.buddy_config import is_wendy_host
    if (is_wendy_host(row,slot) and set(row["household"]["members"])=={slot}
            and not light(o) and not rec.get("buffered") and b["hunger"]>.2*b["hunger_max"]):
        # A routine roast must not spend the last torch kit.
        reserve = _counts({"cutgrass":2,"twigs":2})
        if not reserve<=bag or materials(rec,o["recipes"],bag-reserve):return
    task=_placement_target("campfire",b["position"],b["position"],[],o)
    if task:task["radius"]=3
    return task


def ration(rows):
    from team_capabilities.execution.buddy_forage import choose, loose_supply
    guard=(rows.get("buddy4") or {}).get("observation") or {}
    g=guard.get("buddy") or {}
    world=(guard.get("world") or {}).get("world_id")
    if (g.get("prefab")!="wathgrithr" or g.get("dead") or not guard.get("bound")
            or guard.get("is_self") or rows["buddy4"].get("is_self") or not world):
        return {}
    ready={k:r for k,r in rows.items() if _idle(r,k,world)}
    orders={}
    hungry="buddy4" in ready and g["hunger"]<.85*g["hunger_max"]
    if hungry:
        member=ready["buddy4"]["household"]["members"]["buddy4"]
        own=_counts(g.get("inventory"))-_counts(member.get("reserved"))
        foods=[f for f in guard.get("foods") or () if own[f.get("prefab")] and f.get("prefab") in RATIONS]
        meal=choose(dict(guard,foods=foods),[],False,allow_forage=False)
        if meal and meal["prefab"] in RATIONS:
            return {"buddy4":meal}
        fire=_roasting_step(guard,own)
        if fire:return {"buddy4":fire}
    # Raw meat alone cannot feed the guard if no fire is burning.
    raw=any((g.get("inventory") or {}).get(p) for p in MEAT)
    full=any((g.get("inventory") or {}).get(p) for p in COOKED) or (raw and not hungry)
    choices=COOKED if raw else COOKED+MEAT
    offers=[]
    pickups=[]
    for slot,row in ready.items():
        o=row["observation"]; b=o["buddy"]; w=o["world"]
        bag=_counts(b.get("inventory"))
        ratio=b["hunger"]/b["hunger_max"]
        if slot!="buddy4" and any(bag[p] for p in RATIONS) and ratio<.85:
            plant=_plants(o)
            if plant:orders[slot]=plant
        if full:continue
        if slot!="buddy4" and (ratio<=.35 or ratio<=.50 and _plants(o)):continue
        free=bag-_counts(row["household"]["members"][slot].get("reserved"))
        meat=next((p for p in choices if free[p] and not any(
            _is_food_stale_or_spoiled(f) for f in o.get("foods") or () if f.get("prefab")==p)),None)
        if meat and slot!="buddy4":
            d=dist(b.get("position"),g.get("position"))
            if ("buddy4" in ready and d<=3 and "give_buddy" in o.get("capabilities",())
                    and inventory_room(g,meat)
                    and g["hunger"]<.85*g["hunger_max"] and ratio>.50):
                offers.append((meat in MEAT,d,slot,meat))
        if (w.get("phase") in ("day","dusk") and (w.get("seconds_until_next_phase") or 0)>20
                and not bag["goldnugget"]
                and sum(bag[p] for p in choices)<2):
            radius=4 if meat or ratio<=.50 and slot!="buddy4" else 12 if w["phase"]=="day" else 6
            take=loose_supply(row,{p:2 for p in choices if inventory_room(b,p)},radius=radius)
            if take:
                item=min((i for i in o["nearby"] if i.get("product")==take["prefab"]),key=lambda i:i["distance"])
                if (item.get("can_take") is not False and not _is_food_stale_or_spoiled(item)
                        and item["guid"] not in (o.get("_team_claimed_guids") or ())):
                    pickups.append((slot!="buddy4",item["distance"],slot,take))
    # The fallback roster can still eat or pick up loose food. Never send
    # a courier to the guard, even while the rest of the team reconnects.
    if pickups:
        _,_,slot,take=min(pickups)
        if (orders.get(slot) or {}).get("type")!="eat":orders[slot]=take
    elif offers:
        _,_,sender,p=min(offers)
        orders.setdefault(sender,dict(type="give_buddy",target_buddy_id="buddy4",prefab=p,count=1))
    return orders
