"""Elect one portal fire tender or complete one nearby companion's torch kit."""
from team_capabilities.camp.buddy_camp import PORTALS, materials
from team_capabilities.execution.buddy_craft_guard import _at_lit_pit
from team_capabilities.survival.buddy_evening import LIGHTS, spectator, torch_reserve, light
from team_capabilities.survival.buddy_fire import ready_pit, hot, fire_hint
from team_capabilities.camp.buddy_foundation import _placement_target, _distance, survival_goal
from team_capabilities.perception.buddy_household import _counts
from team_capabilities.camp.buddy_supply import expedition_risk

FIRE = {'firepit','campfire'}
CLOSED = {'done','failed','expired'}

def idle(row,k):
    o=row.get('observation') or {}
    b=o.get('buddy') or {}; w=o.get('world') or {}
    c=row.get('interaction') or {}; hh=row.get('household') or {}
    me=(hh.get('members') or {}).get(k) or {}
    board=row.get('current_task_board') or {}
    return (o.get('bound') and o.get('buddy_id',k)==k and b and not b.get('dead') and not hot(o)
            and not c.get('instruction') and not c.get('messages') and c.get('enabled')
            and w.get('world_id') and hh.get('world_id')==w['world_id'] and me.get('verified')
            and w.get('season') in ('autumn','winter') and 1<=w.get('day',0)<=30
            and not row.get('paused') and row.get('ready') and not row.get('active_task_id')
            and not me.get('jobs') and not hh.get('transfers') and not board.get('residence_constraint')
            and all(t.get('status') in CLOSED for t in board.get('tasks') or ())
            and (o.get('action') or {}).get('status')!='running'
            and survival_goal(row) and spectator(row) and not expedition_risk(o))

def budget(r,k):
    m=r['household']['members'][k]
    return _counts(r['observation']['buddy'].get('inventory'))-_counts(m.get('reserved'))

def _finish_kit(crew, obs, phase):
    """Complete the recipient's recipe in one handoff, without travelling."""
    offers = []
    for dst, o in obs.items():
        b = o['buddy']
        recipe = (o.get('recipes') or {}).get('torch') or {}
        if (o['world'].get('phase') != phase or b.get('freezing') or _at_lit_pit(o)
                or torch_reserve(o) >= .85 or any(g.get('usable') and g.get('prefab') in LIGHTS - {'torch'}
                                                  for g in o.get('equipment') or ())
                or 'craft' not in o.get('capabilities', ()) or not recipe.get('supported')
                or recipe.get('product') != 'torch' or recipe.get('placement') or recipe.get('buffered')
                or max(len(b.get('items') or ()), len(b.get('inventory') or {})) >= 12):
            continue
        need = materials(recipe, o['recipes'], budget(crew[dst], dst))
        if len(need) != 1:
            continue
        product, count = next(iter(need.items()))
        if product not in ('twigs', 'cutgrass') or count not in (1, 2):
            continue
        for src, other in obs.items():
            if (src == dst or other['world'].get('phase') != phase or torch_reserve(other) < .9
                    or 'give_buddy' not in other.get('capabilities', ())
                    or other['buddy'].get('freezing') or (phase == 'night' and not any(
                        g.get('equipped') and g.get('usable') and g.get('prefab') in LIGHTS
                        for g in other.get('equipment') or ()))):
                continue
            distance = _distance(b.get('position'), other['buddy'].get('position'))
            available = _counts(crew[src]['household']['members'][src].get('available'))
            if (distance <= 3 and available[product] >= count
                    and budget(crew[src], src)[product] >= count + 2):
                offers.append((torch_reserve(o), distance, src, dst, product, count))
    if not offers:
        return {}
    _, _, src, dst, product, count = min(offers)
    return {src:dict(type='give_buddy', target_buddy_id=dst, prefab=product, count=count)}

def hearth(rows):
    crew={k:r for k,r in rows.items() if k in ('buddy2','buddy3','buddy1','buddy4') and idle(r,k)}
    if not crew:return {}
    obs={k:r['observation'] for k,r in crew.items()}
    if len({o['world']['world_id'] for o in obs.values()})!=1:return {}
    ref=next(iter(obs.values()))
    w=ref['world'];phase=w.get('phase');left=w.get('seconds_until_next_phase') or 0
    if phase not in ('day','dusk','night'):return {}
    home=next((h for o in obs.values() if (h:=(o.get('places') or {}).get('home') or {}).get('prefab') in PORTALS),None)
    if not home:return _finish_kit(crew, obs, phase)
    rank=('buddy2','buddy3','buddy1','buddy4')
    near=[k for k in rank if k in crew and _distance(obs[k]['buddy'].get('position'),home)<=8]
    occupied=False
    for r in rows.values():
        o=r.get('observation') or {}
        if (o.get('world') or {}).get('world_id')!=w['world_id']:continue
        if any(t.get('status') not in CLOSED and
               ((t.get('target') or {}).get('prefab') in FIRE or (t.get('target') or {}).get('type')=='refuel')
               for t in (r.get('current_task_board') or {}).get('tasks') or ()):return {}
        occupied |= any(v.get('prefab') in FIRE and v.get('status')!='missing' and _distance(home,v)<=13
                        for v in (o.get('places') or {}).get('buildings') or ())
        occupied |= any(_distance(home,v)<=13 for v in (r.get('household') or {}).get('firepits') or ())
    late=phase=='night' or phase=='dusk' and left<=20
    for k in near:
        r=crew[k];o=obs[k];b=o['buddy'];free=budget(r,k)
        action=fire_hint(r,k).get('候选动作')
        if action and action['type']=='refuel':return {k:action}
        for pit in (o.get('refueling') or {}).get('targets') or ():
            if pit.get('prefab') not in FIRE or pit.get('distance',99)>6:continue
            occupied=True
            if (not late or not free['log'] or 'refuel' not in o.get('capabilities',())
                    or not str(pit.get('building_id','')).startswith('building:')):continue
            pct=pit.get('fuel_percent')
            if pit.get('lit') is False or type(pct) in (float,int) and 0<=pct<.25:
                return {k:dict(type='refuel',building_id=pit['building_id'],fuel_prefab='log',count=1)}
    if occupied:return _finish_kit(crew, obs, phase)
    # The builder's own emergency logs are available to light her own camp.
    for kind in ('firepit','campfire'):
        if kind=='campfire' and not late:break
        for k in near:
            o=obs[k];b=o['buddy'];free=budget(crew[k],k)
            recipes=o.get('recipes') or {};recipe=recipes.get(kind) or {}
            if 'place' not in o.get('capabilities',()):continue
            if kind=='firepit':
                if not ready_pit(o,free):continue
            else:
                if not (recipe.get('supported') and recipe.get('placement') and recipe.get('ready')
                        and recipe.get('product')==kind and (recipe.get('ingredients') or recipe.get('buffered'))
                        and not materials(recipe,recipes,free)):continue
                if not any(not light(obs[s]) or torch_reserve(obs[s])<.80 for s in near):continue
            task=_placement_target(kind,home,b.get('position'),(crew[k].get('current_task_board') or {}).get('tasks'),o)
            if task:return {k:task}
    aid = _finish_kit(crew, obs, phase)
    if aid:return aid
    # Pool only idle neighbours' unreserved materials. Leave each donor a torch kit.
    for dst in near:
        o=obs[dst]
        if 'place' not in o.get('capabilities',()):continue
        bag=budget(crew[dst],dst)
        kind='campfire' if late else 'firepit'
        recipe=(o.get('recipes') or {}).get(kind) or {}
        if not recipe.get('supported') or not recipe.get('ingredients'):continue
        need=materials(recipe,o['recipes'],bag)
        if not bag['log'] and not bag['rocks'] and dst!='buddy2':continue
        for p in ('rocks','log','cutgrass'):
            if not need.get(p):continue
            for src in near:
                if (src==dst or 'give_buddy' not in obs[src].get('capabilities',())
                        or _distance(o['buddy'].get('position'),obs[src]['buddy'].get('position'))>4):continue
                keep=2 if p=='cutgrass' and torch_reserve(obs[src])<.85 else 0
                if budget(crew[src],src)[p]>keep:
                    return {src:dict(type='give_buddy',prefab=p,count=1,target_buddy_id=dst)}
        break
    # Bring materials back once camp needs a fire, even before science is available.
    if 'buddy2' in crew and 'buddy2' not in near and phase in ('day','dusk'):
        o=obs['buddy2'];b=o['buddy'];free=budget(crew['buddy2'],'buddy2')
        base=(o.get('places') or {}).get('home') or {}
        d=_distance(b.get('position'),base)
        if (base.get('id') and 'home' in o.get('capabilities',()) and light(o)
                and b.get('hunger',0)>.40*b.get('hunger_max',1) and left>d/3+12
                and (ready_pit(o,free) or (phase=='dusk' and w['day']>=2 and free['log']>=2 and free['cutgrass']>=3))):
            return {'buddy2':dict(type='return_home',home_id=base['id'])}
    return {}
