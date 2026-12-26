"""Camp heat policy. Keep an unlit permanent pit and relight it on demand."""
import re
from team_capabilities.camp.buddy_camp import PORTALS, materials
from team_capabilities.camp.buddy_foundation import _distance, _point, survival_goal, FINISHED, site_threat, can_work_at_cap
from team_capabilities.perception.buddy_household import _valid, _qty, planning_sites
from team_capabilities.survival.buddy_evening import light


def hot(o):
    b=o.get("buddy") or {}
    t=b.get("temperature")
    return b.get("overheating") or (_valid(t) and t>=65)


def ready_pit(o,budget):
    recipes=o.get("recipes") or {}
    r=recipes.get("firepit") or {}
    return bool("place" in (o.get("capabilities") or []) and r.get("ready") and r.get("supported")
                and r.get("placement") and r.get("product")=="firepit"
                and (r.get("ingredients") or r.get("buffered")) and not materials(r,recipes,budget))


def emergency(o,nearby,budget):
    """Daylight without a torch is not a reason to spend wood on disposable fires."""
    w=o.get("world") or {}
    b=o.get("buddy") or {}
    if hot(o) or {"firepit","campfire"}.intersection(nearby) or ready_pit(o,budget):
        return False
    return bool(b.get("freezing") or (w.get("phase") in ("dusk","night") and not light(o)))


def fire_hint(row,slot,*,roasting=False):
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    hh=row.get("household") or {}
    own=hh.get("members",{}).get(slot) or {}
    places=o.get("places") or {}
    center=places.get("home") or row.get("camp_portal")
    if (not _point(center) or (not places.get("home") and center.get("prefab") not in PORTALS)
            or not own.get("verified") or not hh.get("world_id") or w.get("world_id")!=hh["world_id"]
            or b.get("dead") or hot(o) or o.get("is_self") or row.get("is_self")
            or o.get("escape") or site_threat(o) or (o.get("perception") or {}).get("hazards")):
        return {}
    for m in hh["members"].values():
        if any(j["kind"]=="refuel" or j["kind"]=="structure" and j.get("prefab") in ("firepit","campfire")
               for j in m.get("jobs",())):
            return {"状态":"已有生火或添柴任务，核对回执"}
    pits=[v for v in planning_sites(o,hh) if v.get("prefab")=="firepit"
          and v.get("status") in ("observed","unconfirmed") and _distance(v,center)<=14]
    here=_distance(center,b.get("position"))<=10
    phase=w.get("phase")
    left=w.get("seconds_until_next_phase")
    if pits:
        pit=min(pits,key=lambda p:(p["status"]!="observed",_distance(p,b.get("position"))))
        bid=pit.get("id")
        fuel=next((v for v in (o.get("refueling") or {}).get("targets") or []
                   if v.get("building_id")==bid),{})
        if pit.get("status")!="observed" or not re.fullmatch(r"building:\d+",str(bid)) or not fuel:
            return {"状态":"先核实已有石火坑及燃料，不重复建"}
        if not (b.get("freezing") or phase=="night" or (phase=="dusk" and _valid(left) and left<=18)
                or roasting and phase in ("day","dusk") and fuel.get("lit") is False):
            return {"状态":"保留石火坑，黄昏无需提前点火过夜，临夜(≤18秒)或需烤食/取暖再添柴"}
        pct=fuel.get("fuel_percent")
        if (_valid(pct) and not 0<=pct<.25) or (not _valid(pct) and fuel.get("lit") is not False):
            return {"状态":"暂不添柴，核对火势"}
        if not here or not pit.get("arrived") or "refuel" not in (o.get("capabilities") or []):
            return {"状态":"安全时靠近原石火坑核实火势，不远程添柴"}
        # Lighting is a legitimate use of the owner's emergency logs, never of promises.
        if _qty((b.get("inventory") or {}).get("log"))<=_qty(own.get("reserved",{}).get("log")):
            return {"状态":"火坑缺柴，先备木头，照明不足先用火把","本人缺料":{"log":1}}
        return {"状态":"复用原石火坑，一次添一根木头后复查",
                "候选动作":dict(type="refuel",building_id=bid,fuel_prefab="log",count=1)}
    if any(_distance(v,center)<=14 for v in hh.get("firepits",[])):
        return {"状态":"先和队友核实已发现石火坑的位置"}
    r=(o.get("recipes") or {}).get("firepit") or {}
    if not (r.get("supported") and r.get("placement") and r.get("product")=="firepit"
            and (r.get("ingredients") or r.get("buffered"))):
        return {}
    budget=own.get("available",{})
    if (not budget and not hh.get("transfers") and not own.get("jobs") and "keep" in own
            and "reserved" in own and can_work_at_cap(row,slot)):
        from team_capabilities.perception.buddy_household import _counts
        budget=(_counts(own.get("stock")) & _counts(b.get("inventory")))-_counts(own["keep"])-_counts(own["reserved"])
    need=materials(r,o["recipes"],budget)
    if need:
        return {"状态":"分批备料建常驻石火坑，临时营火只救急","本人缺料":dict(need)}
    if (here and ready_pit(o,budget) and phase in ("day","dusk") and _valid(left) and left>=30
            and w.get("season")!="summer"):
        return {"状态":"营地建一座常驻石火坑，确认后复用",
                "候选动作":dict(type="structure",prefab="firepit",recipe_id="firepit",
                              x=center["x"],z=center["z"],radius=6)}
    return {"状态":"核实安全选址、季节和石火坑配方"}


def seek_warmth(row,slot,restricted):
    """Only dispatch a reachable source of heat, never a speculative trip."""
    from team_capabilities.survival.buddy_evening import spectator
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    t=b.get("temperature")
    caps=set(o.get("capabilities") or [])
    hh=row.get("household") or {}
    own=hh.get("members",{}).get(slot) or {}
    if (not _valid(t) or t>10 or hot(o) or b.get("dead") or not survival_goal(row)
            or not spectator(row) or not o.get("bound") or not own.get("verified")
            or not hh.get("world_id") or hh["world_id"]!=(o.get("world") or {}).get("world_id")
            or (row.get("interaction") or {}).get("instruction")
            or o.get("escape") or site_threat(o) or (o.get("perception") or {}).get("hazards")
            or hh.get("transfers") or own.get("reserved") or own.get("jobs")
            or "thermal" not in caps or set(restricted)&{"thermal_comfort","equip","inventory","refuel","structure"}):
        return
    pits=[v for v in (o.get("places") or {}).get("buildings") or []
          if v.get("prefab") in ("firepit","campfire") and v.get("status")=="observed"
          and (v.get("arrived") or _distance(v,b.get("position"))<=15)]
    night=(o.get("world") or {}).get("phase")=="night"
    if pits:
        # Only the closest live heat source matters. A stale campfire is not heat.
        fuels={v.get("building_id"):v for v in (o.get("refueling") or {}).get("targets") or []}
        if any(fuels.get(p.get("id"),{}).get("lit") for p in pits):
            pits=[min((p for p in pits if fuels.get(p.get("id"),{}).get("lit")),
                      key=lambda p:_distance(p,b.get("position")))]
        for pit in pits:
            if (pit.get("status")!="observed" or not pit.get("id")
                    or not pit.get("arrived") and ("visit_building" not in caps or "visit_building" in restricted
                        or _distance(pit,b.get("position"))>15 or (night and not light(o)))):
                return
            if not fuels.get(pit["id"],{}).get("lit"):
                if "refuel" not in caps:return
                fuel=("log","pinecone","acorn","twiggy_nut","charcoal","twigs","cutgrass")
                if not any(_qty((b.get("inventory") or {}).get(p)) for p in fuel):
                    # Revivals drop the inventory. At a confirmed cold home pit
                    # recover one visible drop, then recheck heat and supplies.
                    home=(o.get("places") or {}).get("home") or {}
                    home_pit=(home.get("anchor_id")==pit["id"] or
                              home.get("prefab") in PORTALS and _distance(home,pit)<=14)
                    if (len(pits)!=1 or not home_pit
                            or _distance(pit,b.get("position"))>8
                            or fuels.get(pit["id"],{}).get("lit") is not False
                            or (o.get("world") or {}).get("phase")!="day"
                            or (o["world"].get("seconds_until_next_phase") or 0)<15
                            or "collect" not in caps or (row.get("current_task_board") or {}).get("residence_constraint")):
                        return
                    from team_capabilities.expedition.loose_items import loose_supply
                    return loose_supply(row,dict.fromkeys(fuel,1),radius=6)
    else:
        if night and not light(o):return
        if "place" not in caps or not _point(b.get("position")):return
        if any(j.get("kind") in ("structure","thermal_comfort")
               for member in hh.get("members",{}).values() for j in member.get("jobs",[])):return
        available=False
        for p in ("firepit","campfire"):
            recipe=(o.get("recipes") or {}).get(p) or {}
            if (recipe.get("ready") and recipe.get("supported") and recipe.get("placement")
                    and recipe.get("product")==p and (recipe.get("ingredients") or recipe.get("buffered"))
                    and not materials(recipe,o["recipes"],b.get("inventory") or {})):
                available=True
                break
        if not available:return
    return dict(type="thermal_comfort",min_temp=20,max_temp=55)


def tend_unlit_home(row,slot,*,roasting=False):
    """One log at an extinguished, reached home pit. No construction or travel."""
    from team_capabilities.survival.buddy_evening import spectator
    o=row.get("observation") or {}
    home=(o.get("places") or {}).get("home") or {}
    hh=row.get("household") or {}
    if (not _point(home) or not survival_goal(row) or not spectator(row)
            or not o.get("bound") or (row.get("interaction") or {}).get("instruction")
            or hh.get("transfers") or (hh.get("members",{}).get(slot) or {}).get("jobs")):
        return
    action=fire_hint(row,slot,roasting=roasting).get("候选动作")
    if action and action["type"]=="refuel" and any(
            f.get("building_id")==action["building_id"] and f.get("lit") is False
            for f in (o.get("refueling") or {}).get("targets") or []):
        return action


def idle_fire(row,slot):
    o=row.get("observation") or {}
    hh=row.get("household") or {}
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    if (not survival_goal(row) or not o.get("bound") or not hh.get("complete") or hh.get("transfers")
            or (slot in hh.get("alerts",{}) and not can_work_at_cap(row,slot)) or any(t.get("status") not in FINISHED for t in tasks)
            or any(j["kind"] in ("structure","set_home") for m in hh["members"].values() for j in m.get("jobs",[]))
            or (not isinstance(o.get("structures"),list) and o.get("structures")!={})):
        return
    action=fire_hint(row,slot).get("候选动作")
    if not action:
        return
    if action["type"]=="structure" and any((t.get("target") or {}).get("prefab")=="firepit" for t in tasks):
        return
    if any(t.get("target")==action and t.get("status") in ("failed","expired") for t in tasks):
        return
    return action
