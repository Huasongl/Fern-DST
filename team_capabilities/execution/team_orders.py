"""Turn a mission into a candidate for the existing Fern task board."""
from math import hypot

from team_capabilities.perception.buddy_strategy import position
from team_capabilities.perception.safety import immediate_risk
from team_capabilities.planning.buddy_campaign import allowed

FIELD_TITLES = frozenset(("持续采集", "区域探路", "团队送货", "沿途交金"))


def route(director, slot, row, now, restricted, used=None):
    """Only route to a remembered area. Actual targets require fresh scans."""
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.expedition.buddy_gather import safe_window
    from team_capabilities.camp.buddy_supply import expedition_risk
    info=row.get('_strategy') or {}
    o=row['observation']
    if (not info or info['job'] in ('camp','local','deliver','hunt','fish','silk','charcoal')
            or not allowed(row) or not row.get('ready') or row.get('active_task_id')
            or 'move' not in o.get('capabilities',()) or 'move_to' in restricted or 'move' in restricted
            or not safe_window(row) or not light(o) or expedition_risk(o)
            or (o.get('world') or {}).get('phase')!='day' or not position(o['buddy'])):return
    x,z=position(o['buddy'])
    limit=min(320,3*((o['world'].get('seconds_until_next_phase') or 0)-50))
    if info['job']=='scout':
        sites=[a for a in info['areas'] if a['id']==info.get('area') and not a['risk'] and a['age']<240]
    else:
        product=info['resource']
        if (product in (o.get('_team_claimed_products') or ()) or product in (row.get('unsafe_products') or ())
                or {'inventory','collect'} & set(restricted)):return
        tools={t for item in o.get('equipment') or () if item.get('usable') for t in item.get('tools') or ()}
        sites=[p for p in director.survey.resource_sites(product,o.get('_team_claimed_guids') or ())
               if not p['work'] or (('MINE' if product=='goldnugget' else 'CHOP') in tools
                  and not {'work','equip'} & set(restricted))]
    last=director.last_leg.get(slot)
    choices=[]
    for site in sites:
        d=hypot(site['x']-x,site['z']-z)
        if info.get('charcoal_home'):
            hx,hz=info['charcoal_home']
            back=hypot(site['x']-hx,site['z']-hz)
            if (not site.get("work") or back<34 or
                    back+d>3*(o['world']['seconds_until_next_phase']-90)):continue
        if not 14<d<=limit or used and site['id'] in used:continue
        if last and last[0]==site['id'] and d>=last[1]-2 and now-last[2]<60:continue
        choices.append((site,d))
    if not choices:return
    site,d=min(choices,key=lambda v:(v[0]['id']!=info.get('area'),v[1],-v[0].get('at',0)))
    director.last_leg[slot]=(site['id'],d,now)
    if used is not None:used.add(site['id'])
    # Let the executor choose each land leg. A point interpolated along the
    # straight line to this site can easily be in the ocean.
    return dict(type='move_to',x=round(site['x'],2),z=round(site['z'],2),arrival_radius=4)


def charcoal_scout(director, slot, row, now, restricted, used):
    """Walk to a previously observed timber patch. Only camp dispatch may ignite."""
    o=row["observation"]
    if (slot!="buddy3" or o["buddy"].get("prefab")!="winona"
            or o["world"].get("season")!="autumn" or o["world"].get("israining")
            or o["world"].get("seconds_until_next_phase",0)<110
            or {"work","equip","collect"} & set(restricted)
            or not (o.get("perception") or {}).get("cell_size")):return
    gear=[v for v in o.get("equipment") or () if v.get("usable")]
    if (not any("CHOP" in (v.get("tools") or ()) for v in gear)
            or not any(v.get("prefab")=="torch" and (v.get("fuel_percent") or 0)>=.35 for v in gear)
            or any(t.get("status") in ("ignitable","burnt","burning")
                   for t in (o.get("camp_work") or {}).get("trees") or ())):return
    home=position((o.get("places") or {}).get("home"))
    if not home:return
    leg=route(director,slot,dict(row,_strategy=dict(job="log",resource="log",charcoal_home=home)),now,restricted,used)
    if leg:
        # Stop outside the ignition exclusion radius. The executor still
        # checks the final cell and all terrain legs before movement.
        x,z=position(o["buddy"])
        d=hypot(x-leg["x"],z-leg["z"])
        for axis,start in (("x",x),("z",z)):
            leg[axis]=round(leg[axis]+(start-leg[axis])*6.5/d,2)
        leg["arrival_radius"]=2.5
        return leg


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
        if row.get("_independent_cook"):
            from team_capabilities.combat.buddy_hunts import science_deferral
            if science_deferral(row):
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
    from team_capabilities.expedition.buddy_gather import safe_window,available,project_limit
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
        gathering=info['job'] in ('mine','log','twigs','cutgrass')
        if (r.get('active_task_id') or r.get('paused') or immediate_risk(o,gathering=gathering)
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
                leg=charcoal_scout(client.director,slot,r,now,deny,used)
                if leg:
                    client.offers[slot]=('区域探路',leg)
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
            limit=project_limit(r,job,bag[job])
            if bag[job]<limit and job not in (o.get('_team_claimed_products') or ()):
                client.offers[slot]=('持续采集',dict(type='inventory',prefab=job,count=limit,allow_search=False))
                continue
        if job=='mine' and not has_pick(o):
            # The opening handoff retires once science is online. A lost or
            # exhausted tool still needs a real recipe and unreserved inputs.
            from team_capabilities.expedition.buddy_gold19 import mining_step
            hh=r.get('household') or {}
            member=(hh.get('members') or {}).get(slot) or {}
            if (member.get('verified') and hh.get('world_id') and
                    hh['world_id']==o['world'].get('world_id') and 'craft' not in deny
                    and 'inventory' not in deny and 'pickaxe' not in (member.get('reserved') or {})
                    and any(info.get('needs',{}).get(k,0)>0 for k in ('rocks','goldnugget'))):
                step=mining_step(r,slot,(caps|{'inventory'})-deny,'goldnugget')
                if step and step[1]['prefab'] not in (o.get('_team_claimed_products') or ()):
                    client.offers[slot]=('持续采集',step[1])
            continue
        if job=='mine' and any(mineable(o)):continue
        if job in ('mine','log','cutgrass','twigs') or info.get('area') and info['area'] not in used:
            if job in ('log','twigs','cutgrass') and bag[job]>=project_limit(r,job,bag[job]):continue
            leg=route(client.director,slot,r,now,deny,used)
            if leg:
                client.offers[slot]=('区域探路',leg)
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
