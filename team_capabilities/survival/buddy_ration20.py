"""One observed food action per actor. Never allocate a player's food."""
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.perception.buddy_household import _counts, _valid
from team_capabilities.combat.buddy_hunts import COOKED, MEAT, RATIONS, dist
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
from team_capabilities.camp.buddy_supply import expedition_risk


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
    return bool(guard.get("verified") and not any((guard.get("stock") or {}).get(p) for p in RATIONS)
                and h.get("world_id") and h["world_id"]==(o.get("world") or {}).get("world_id")
                and b.get("prefab")!="wathgrithr" and not b.get("dead") and not row.get("is_self")
                and not o.get("is_self") and b.get("hunger_max")
                and (b.get("hunger",0)>.35*b["hunger_max"] or _plants(o)))


def _idle(row,slot,world):
    from team_capabilities.execution.buddy_forage import lit_here
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    h=row.get("household") or {}
    m=(h.get("members") or {}).get(slot) or {}
    return (world and world==w.get("world_id")==h.get("world_id") and m.get("verified")
            and not m.get("jobs") and not h.get("transfers") and row.get("ready") and not row.get("paused")
            and not row.get("active_task_id") and not (row.get("interaction") or {}).get("instruction")
            and row.get("review_reason") not in ("return_at_risk","return_deadline_missed")
            and survival_goal(row) and spectator(row) and o.get("bound") and not b.get("dead")
            and not b.get("freezing") and not b.get("overheating") and not expedition_risk(o)
            and (o.get("action") or {}).get("status")!="running"
            and _valid(b.get("hunger")) and _valid(b.get("hunger_max")) and b["hunger_max"]>0
            and (w.get("phase")=="day" or w.get("phase")=="dusk" and light(o) or lit_here(o))
            and all(t.get("status") in ("done","expired","failed")
                    for t in (row.get("current_task_board") or {}).get("tasks") or ()))


def _roasting_step(o,bag):
    """Approach a positively identified lit fire. Recheck the flame before eating."""
    w=o["world"]
    if ("move" not in (o.get("capabilities") or ()) or w.get("phase") not in ("day","dusk")
            or (w.get("seconds_until_next_phase") or 0)<20 or "eat" not in (o.get("capabilities") or ())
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
        if (not p or not fire.get("lit") or fire.get("prefab") not in ("campfire","firepit")
                or fire["prefab"]!=p.get("prefab") or not _valid(fire.get("distance"))
                or not 3<fire["distance"]<=15 or abs(dist(pos,p)-fire["distance"])>1):
            continue
        paths.append(p)
    if paths:
        p=min(paths,key=lambda x:dist(pos,x))
        return dict(type="move_to",x=p["x"],z=p["z"],arrival_radius=2)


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
    meet=[]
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
            if ("buddy4" in ready and d<=5 and "give_buddy" in o.get("capabilities",())
                    and max(len(g.get("inventory") or {}),len(g.get("items") or []))<12
                    and g["hunger"]<.85*g["hunger_max"] and ratio>.50):
                offers.append((meat in MEAT,d,slot,meat))
            elif ("buddy4" in ready and not raw and g["hunger"]<=.5*g["hunger_max"]
                    and ratio>.5 and 5<d<=32 and w.get("phase")=="day"
                    and (w.get("seconds_until_next_phase") or 0)>30+d/2
                    and "give_buddy" in o.get("capabilities",()) and "move" in o.get("capabilities",())
                    and (d<=18 or "search" in o["capabilities"]) and not bag["goldnugget"]
                    and max(len(g.get("inventory") or {}),len(g.get("items") or []))<12
                    and not (row.get("current_task_board") or {}).get("residence_constraint")
                    and not any(r.get("interaction",{}).get("messages") for r in (row,ready["buddy4"]))
                    and not any((r["observation"].get("perception") or {}).get("hazards")
                                for r in (row,ready["buddy4"]))):
                # Approach only. The next snapshot must still prove proximity,
                # ownership and need before any native give can be scheduled.
                meet.append((meat in MEAT,d,slot))
            elif ratio>.50 and meat in MEAT and not bag["goldnugget"]:
                home=(o.get("places") or {}).get("home") or {}
                distance=dist(home,b.get("position"))
                if (home.get("id") and distance>8 and light(o) and "home" in o.get("capabilities",())
                        and w.get("phase") in ("day","dusk")
                        and (w.get("seconds_until_next_phase") or 0)>25+distance/3):
                    orders.setdefault(slot,dict(type="return_home",home_id=home["id"]))
        if (w.get("phase") in ("day","dusk") and (w.get("seconds_until_next_phase") or 0)>20
                and not bag["goldnugget"] and max(len(bag),len(b.get("items") or []))<12
                and sum(bag[p] for p in choices)<2):
            radius=4 if meat or ratio<=.50 and slot!="buddy4" else 12 if w["phase"]=="day" else 6
            take=loose_supply(row,dict.fromkeys(choices,2),radius=radius)
            if take:
                item=min((i for i in o["nearby"] if i.get("product")==take["prefab"]),key=lambda i:i["distance"])
                if (item.get("can_take") is not False and not _is_food_stale_or_spoiled(item)
                        and item["guid"] not in (o.get("_team_claimed_guids") or ())):
                    pickups.append((slot!="buddy4",item["distance"],slot,take))
    if offers:
        _,_,sender,p=min(offers)
        orders[sender]=dict(type="give_buddy",target_buddy_id="buddy4",prefab=p,count=1)
    elif meet and not any(not item[0] for item in pickups):
        _,_,sender=min(meet)
        pos=g["position"]
        orders.setdefault(sender,dict(type="move_to",x=pos["x"],z=pos["z"],arrival_radius=2))
    elif pickups:
        _,_,slot,take=min(pickups)
        if (orders.get(slot) or {}).get("type")!="eat":orders[slot]=take
    return orders
