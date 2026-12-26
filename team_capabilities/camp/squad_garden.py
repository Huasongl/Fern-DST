"""Shared nursery: local, idle-only collection and a single native block at a time."""
from team_capabilities.camp.buddy_foundation import _distance, _point, site_threat
from team_capabilities.camp.buddy_stockpile import supplies_chest
from team_capabilities.camp.buddy_warehouse import _stock
from team_capabilities.camp.solo_nursery import ROOTS, _counts, _failed, _sufficient, safe_pick
from team_capabilities.survival.buddy_evening import light


def propose(row,slot,denied,claimed,planting):
    from team_capabilities.combat.buddy_hunts import science_deferral
    from team_capabilities.camp.solo_kitchen import _deposit, _withdraw
    o=row["observation"]
    b,w=o["buddy"],o["world"]
    home=(o.get("places") or {}).get("home")
    hh=row["household"]
    if (not _point(home) or not _point(b.get("position")) or not _sufficient(o) or site_threat(o)
            or science_deferral(row) or w.get("season") not in ("autumn","spring")
            or (hh.get("alerts") or {}).get(slot) or (row.get("interaction") or {}).get("messages")
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or (w.get("seconds_until_next_phase") or 0)<15):
        return
    bag=_counts(b.get("inventory"))
    free=bag-_counts(hh["members"][slot].get("reserved"))
    caps=set(o.get("capabilities") or ())-set(denied)
    blocked=set(row.get("unsafe_products") or ())|set(o.get("_team_claimed_products") or ())
    slots=b.get("free_slots")
    if not isinstance(slots,int):
        slots=max(0,15-len(bag))
    pos=b["position"]
    night=w["phase"]=="night"
    if _distance(home,pos)<=8:
        if planting or "deploy" not in caps:
            return
        data=(o.get("farm") or {}).get("nursery") or {}
        site=data.get("site") or {}
        p=site.get("prefab")
        n=site.get("remaining",4)
        if (data.get("full") and p in ROOTS and p not in blocked and type(n)==int and 1<=n<=4
                and free[p]>=n and 7<=_distance(home,site)<=12 and safe_pick(o,site)):
            # The native executor counts actual deployments. Lua recomputes
            # the open square and checks path lighting for each new plant.
            job=dict(type="deploy",prefab=p,count=n,x=home["x"],z=home["z"],radius=12)
            if not _failed(row,job):
                return job
        if night or "storage" not in caps:
            return
        box=supplies_chest(o)
        if not box:
            return
        stock=_stock(box)
        for p in ROOTS:
            if p in blocked or free[p]>=4:
                continue
            if stock[p]+free[p]>=4 and "withdraw" not in denied:
                return _withdraw([box],{p:4-free[p]},blocked,bag,slots)
            if free[p] and "deposit" not in denied:
                return _deposit([box],{p:free[p]})
        return
    if (night or w["phase"]=="dusk" and not light(o) or slots<3 or "inventory" in denied
            or not {"work","equip","collect"}<=caps
            or not any(i.get("usable") and "DIG" in (i.get("tools") or ()) for i in o.get("equipment") or ())):
        return
    claimed=claimed | set(o.get("_team_claimed_guids") or ())
    for t in sorted(o.get("work_targets") or (),key=lambda t:_distance(pos,t)):
        p="dug_"+str(t.get("prefab"))
        if (p not in ROOTS or p in blocked or p not in (t.get("products") or ()) or not t.get("guid")
                or t["guid"] in claimed or t.get("work")!="DIG" or not t.get("wild_ready")
                or _distance(pos,t)>7 or _distance(home,t)<=12 or not safe_pick(o,t)):
            continue
        job=dict(type="inventory",prefab=p,count=bag[p]+1,dig_guid=t["guid"],
                 source_prefabs=[t["prefab"]],allow_search=False)
        if not _failed(row,job):
            return job


def orders(rows,views,occupied,limits):
    active=[t.get("target") or {} for row in rows.values()
            for t in (row.get("current_task_board") or {}).get("tasks") or ()
            if t.get("status") not in ("failed","expired","cancelled","done","blocked")]
    claimed={t.get("dig_guid") for t in active}
    planting=any(t.get("type")=="deploy" for t in active)
    out={}
    for slot in sorted(views.keys()-occupied):
        if (rows[slot].get("current_task_board") or {}).get("residence_constraint"):
            continue
        job=propose(views[slot],slot,limits[slot],claimed,planting)
        if job:
            out[slot]=job
            claimed.add(job.get("dig_guid"))
            planting=planting or job["type"]=="deploy"
    return out
