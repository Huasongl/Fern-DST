"""Turn a mission into a candidate for the existing Fern task board."""
from math import hypot

from team_capabilities.perception.buddy_strategy import position
from team_capabilities.perception.safety import immediate_risk
from team_capabilities.planning.buddy_campaign import allowed

FIELD_TITLES = frozenset(("持续采集", "区域探路", "团队送货", "沿途交金"))


def route(director, slot, row, now, restricted):
    """Only route to a remembered area. Actual targets require fresh scans."""
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.expedition.buddy_gather import safe_window
    from team_capabilities.camp.buddy_supply import expedition_risk
    info=row.get('_strategy') or {}
    o=row['observation']
    if (not info.get('area') or info['job'] in ('camp','local','deliver','hunt','fish','silk','charcoal')
            or not allowed(row) or not row.get('ready') or row.get('active_task_id')
            or 'move' not in o.get('capabilities',()) or 'move_to' in restricted or 'move' in restricted
            or not safe_window(row) or not light(o) or expedition_risk(o)
            or (o.get('world') or {}).get('phase')!='day' or not position(o['buddy'])):return
    site=next((z for z in info['areas'] if z['id']==info['area'] and not z['risk'] and z['age']<240),None)
    if not site or info['job']!='scout' and info['resource'] not in site['items']:return
    x,z=position(o['buddy'])
    dx,dz=site['x']-x,site['z']-z
    d=hypot(dx,dz)
    if d<14 or d>min(240,3*((o['world'].get('seconds_until_next_phase') or 0)-50)):return
    last=director.last_leg.get(slot)
    if last and last[0]==site['id'] and d>=last[1]-2 and now-last[2]<60:return
    director.last_leg[slot]=(site['id'],d,now)
    f=min(48/d,1)
    return dict(type='move_to',x=round(x+dx*f,2),z=round(z+dz*f,2))


def select_miner(rows, excluded):
    from team_capabilities.expedition.buddy_gold19 import has_pick, idle, science_safe
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.expedition.buddy_quarry import mineable
    if not any(r.get('_strategy') for r in rows.values()):return 'buddy3'
    ranks=[]
    for slot,r in rows.items():
        job=(r.get('_strategy') or {}).get('job')
        if not job or slot in excluded or job in ('camp','charcoal','deliver','fish','silk'):continue
        o=r['observation']
        if not has_pick(o) or not light(o) or not idle(r,slot) or not science_safe(r):continue
        targets=list(mineable(o))
        if job!='mine' and (not targets or job=='hunt' and not r['_strategy'].get('guard_gold')):continue
        ranks.append((not targets,job!='mine',not any(t['prefab']=='rock2' for t in targets),
                      min((t['distance'] for t in targets),default=999),slot))
    return min(ranks)[-1] if ranks else None


def _mine_handoff(offers, rows, busy, limits):
    """A passing courier takes one free nugget. Never move stock on a promise."""
    from team_capabilities.camp.buddy_supply import opening_safe, needs_lab
    from team_capabilities.expedition.buddy_gold19 import science_safe
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.perception.buddy_household import _counts

    manager = (rows.get("buddy2") or {}).get("observation") or {}
    if not manager or not needs_lab(manager, rows['buddy2'].get('household')):
        return
    if _counts((manager.get("buddy") or {}).get("inventory"))["goldnugget"]:
        return
    candidates = {}
    for slot, row in rows.items():
        job = (row.get("_strategy") or {}).get("job")
        if job not in ("mine", "deliver") or slot in busy or not allowed(row):
            continue
        o = row["observation"]
        if (not opening_safe(row, slot, until=5) or not light(o) or not science_safe(row)
                or o["world"].get("phase") != "day" or o["world"].get("seconds_until_next_phase", 0)<70):
            continue
        bag = _counts(o["buddy"].get("inventory"))
        pos = position(o["buddy"])
        if not pos or max(len(bag), len(o["buddy"].get("items") or ()))>=12:
            continue
        if job == "deliver":
            if slot in offers or bag["goldnugget"] or "return_home" in limits.get(slot, ()):
                continue
            if "home" not in o.get("capabilities", ()) or not (o.get("places") or {}).get("home"):
                continue
        else:
            prior = offers.get(slot)
            if prior and (prior[0] != "矿区连采" or prior[1].get("type") != "inventory"):
                continue
            if "give_buddy" in limits.get(slot, ()) or "give_buddy" not in o.get("capabilities", ()):
                continue
            member = row["household"]["members"][slot]
            reserved = _counts(member.get("reserved"))["goldnugget"]
            if slot == "buddy4":
                reserved = max(reserved, row["_strategy"].get("guard_gold", 0))
            if bag["goldnugget"]<=reserved:
                continue
        candidates.setdefault(job, []).append((slot, pos))
    for sender, (x, z) in candidates.get("mine", ()):
        for courier, (a, b) in candidates.get("deliver", ()):
            if hypot(x-a, z-b) <= 3:
                offers[sender] = ("沿途交金", dict(type="give_buddy", target_buddy_id=courier,
                                                 prefab="goldnugget", count=1))
                return


def field_orders(client, rows, busy, limits, now):
    """Hints to Forager only. No teleports, reserve changes or direct RPC."""
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.expedition.buddy_gather import safe_window,available
    from team_capabilities.camp.buddy_supply import expedition_risk
    from team_capabilities.expedition.buddy_gold19 import has_pick
    from team_capabilities.expedition.buddy_quarry import mineable
    from team_capabilities.perception.buddy_household import _counts
    used=set()
    _mine_handoff(client.offers, rows, busy, limits)
    for slot,r in rows.items():
        info=r.get('_strategy')
        if not info or slot in busy or not r.get('ready') or not allowed(r):continue
        o=r['observation']
        b=o['buddy']
        if (r.get('active_task_id') or r.get('paused') or immediate_risk(o)
                or not safe_window(r) or not light(o) or expedition_risk(o)
                or (o.get('action') or {}).get('status')=='running'
                or any(t.get('status') not in ('done','failed','expired','cancelled')
                       for t in (r.get('current_task_board') or {}).get('tasks') or ())):continue
        job=info['job']
        caps=set(o.get("capabilities") or ())
        deny=set(limits.get(slot,()))
        home=(o.get('places') or {}).get('home') or r.get('camp_portal') or {}
        back=_distance(b.get('position'),home)
        if back==float('inf'):continue
        slot_offer=client.offers.get(slot)
        if slot_offer and slot_offer[0]=='回收遗物':continue
        bag=_counts(b.get('inventory'))
        if job=='charcoal' and info.get('needs',{}).get('charcoal') and not slot_offer:
            from team_capabilities.camp.buddy_camp_projects import _nearby, _burnt_tree
            if 'collect' in caps and not {'collect','inventory'} & deny:
                pickup=_nearby(r,'charcoal')
                if not pickup and {'work','equip'} <= caps-deny:
                    pickup=_burnt_tree(r,deny)
                if pickup:
                    client.offers[slot]=('持续采集',pickup)
                    continue
        if slot_offer and slot_offer[0]=='首金协作' and slot_offer[1]['type']=='return_home':
            if (slot=='buddy4' and bag['goldnugget']<=info['guard_gold'] and info['guard_gold']
                    and (o.get('world') or {}).get('phase')=='day' and len(bag)<12):
                client.offers.pop(slot)
        if slot in client.offers:continue
        if job=='deliver' and back>8 and 'home' in caps and 'return_home' not in deny and home.get('id'):
            if any(bag[k] for k in ('goldnugget','silk','charcoal','meat','froglegs','monstermeat','pondfish')):
                client.offers[slot]=('团队送货',dict(type='return_home',home_id=home['id']))
                continue
        if job in ('log','twigs','cutgrass') and job in available(r,deny) and len(bag)<12:
            limit=20 if job=='log' else 40
            if bag[job]<limit and job not in (o.get('_team_claimed_products') or ()):
                client.offers[slot]=('持续采集',dict(type='inventory',prefab=job,count=limit,allow_search=False))
                continue
        if job=='mine' and (not has_pick(o) or any(mineable(o))):continue
        if info.get('area') and info['area'] not in used:
            leg=route(client.director,slot,r,now,deny)
            if leg:
                client.offers[slot]=('区域探路',leg)
                used.add(info['area'])
        elif job=='scout' and 'search' in caps and 'explore' not in deny and o['world'].get('phase')=='day':
            pos=position(b)
            if pos and len(bag)<12:
                from math import floor
                directions=[('north',0,-1),('east',1,0),('south',0,1),('west',-1,0)]
                def score(item):
                    k,dx,dz=item
                    z=(floor(pos[0]/32)+dx,floor(pos[1]/32)+dz)
                    return (z in client.director.survey.unsafe,k in used,client.director.survey.visits.get(z,-1))
                name=min(directions,key=score)[0]
                used.add(name)
                client.offers[slot]=('区域探路',dict(type='explore',direction=name,cells=5))
