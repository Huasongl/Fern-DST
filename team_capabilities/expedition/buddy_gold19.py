"""Short-lived, world-local dispatch of the first science machine's mining work."""
from team_capabilities.survival.buddy_evening import light, torch_reserve
from team_capabilities.expedition.buddy_detour20 import loose_material
from team_capabilities.camp.buddy_foundation import _distance
from team_capabilities.perception.buddy_household import ACTIVE, KEEP, _counts, _valid, team_world
from team_capabilities.camp.buddy_camp import materials
from team_capabilities.expedition.buddy_gather import safe_mining_window, safe_window
from team_capabilities.camp.buddy_supply import opening_safe, needs_lab, expedition_risk, PACK_WARNING, needs_guard_pick

PICK = ('pickaxe','goldenpickaxe')
ORDER = ('buddy3','buddy1','buddy2','buddy4')


def has_pick(o):
    return any(i.get('usable') and i.get('guid') and 'MINE' in (i.get('tools') or ())
               for i in o.get('equipment') or ())


def valid_tool(row,slot):
    o=row['observation']
    m=row['household']['members'][slot]
    # Tools are often excluded from the household's free consumables.
    return ((o['buddy'].get('inventory') or {}).get('pickaxe') and
            not (m.get('reserved') or {}).get('pickaxe') and not (m.get('keep') or {}).get('pickaxe')
            and any(i.get('prefab')=='pickaxe' and i.get('usable') and i.get('equipped') is False
                    and 'MINE' in (i.get('tools') or ()) for i in o.get('equipment') or ()))


def idle(row,k,dead=(),*,solo_host=False):
    return (opening_safe(row,k,until=float('inf'),confirmed_dead=dead,solo_host=solo_host) and not row.get('interaction',{}).get('messages')
            and row.get('review_reason') not in ('return_at_risk','return_deadline_missed')
            and not row.get('is_self') and not row['observation'].get('is_self')
            and 'goldnugget' not in (row.get('unsafe_products') or ())
            and row['observation']['world'].get('phase') in ('day','dusk')
            and (row['observation']['world'].get('seconds_until_next_phase') or 0)>=15)


def science_safe(row, *, stack_limit=14, min_food=.50, guard_trip=False):
    """Safe-area mining allows lower HP than combat and counts carried rations."""
    o = row['observation']
    b = o.get('buddy') or {}
    hp, base = b.get('health'), b.get('health_max')
    if not all(_valid(v) and v>0 for v in (hp,base,b.get('sanity'),
                                            b.get('sanity_max'),b.get('hunger_max'))):
        return False
    if not _valid(b.get("hunger")) or b["hunger"]<0 or (not guard_trip and b["hunger"]==0):
        return False
    return safe_mining_window(row,stack_limit=stack_limit,min_food=min_food,guard_trip=guard_trip) and not expedition_risk(o)


def mining_step(row, slot, caps, product, shortage=1, *, pack_limit=PACK_WARNING, min_food=.50, guard_trip=False):
    """Return a ranked native step, with the actual inventory count as the baseline."""
    from team_capabilities.perception.safety import safe_pick
    o = row['observation']
    b, w = o['buddy'], o['world']
    bag = _counts(b.get('inventory'))
    blocked = set(row.get('unsafe_products') or ())
    member = row['household']['members'][slot]
    reserved = _counts(member.get('reserved'))
    if (not science_safe(row,stack_limit=pack_limit,min_food=min_food,guard_trip=guard_trip) or not {'inventory','collect'} <= caps or product in blocked
            or not light(o) or w.get('israining') or w.get('issnowing')
            or max(len(bag),len(b.get('items') or ())) >= pack_limit):
        return
    home = (o.get('places') or {}).get('home') or row.get('camp_portal')
    left = w['seconds_until_next_phase']
    if w['phase']=='dusk' and left < 40 + _distance(b.get('position'),home)/3:
        return
    if product=='rocks':
        for _,target in loose_material(row,slot,bag,row['household'].get('stock') or {}):
            if target['prefab']==product:
                return 0,target
    if not {'work','equip'} <= caps:
        return
    # A lit first-day hunter can camp in the field. Keep the daylight buffer
    # but don't charge a return trip to the portal on every mining leg.
    field_trip=(guard_trip and row.get('_independent_cook') and b.get('prefab')=='wathgrithr')
    search = (w['phase']=='day' and {'move','search'} <= caps and
              left >= 65 + (0 if field_trip else _distance(b.get('position'),home)/3))
    if has_pick(o):
        if any(reserved[p] for p in PICK):
            return
        sources = ['rock2'] if product == 'goldnugget' else ['rock1','rock2','rock_flintless']
        nearby = any(t.get('guid') and t.get('work')=='MINE' and t.get('prefab') in sources
                     and product in (t.get('products') or ())
                     and _valid(t.get('distance')) and 0<=t['distance']<=15
                     for t in o.get('work_targets') or ())
        if (nearby or search) and 0 < shortage <= 100-bag[product]:
            return (2 if nearby else 7), dict(type='inventory',prefab=product,count=bag[product]+shortage,
                                             source_prefabs=sources,allow_search=not nearby)
        return
    # Recover a dropped pickaxe on the ground first before crafting a replacement.
    claimed_guids = set(o.get('_team_claimed_guids') or ())
    for p in PICK:
        if p in blocked or bag[p]:
            continue
        ground_pick = min(
            (i for i in o.get('nearby') or ()
             if i.get('kind') == 'pickup' and i.get('prefab') == p and i.get('product') == p
             and i.get('guid') and i['guid'] not in claimed_guids and i.get('can_take') is not False
             and _valid(i.get('distance')) and 0 <= i['distance'] <= 12 and safe_pick(o, i)),
            key=lambda i: i['distance'],
            default=None,
        )
        if ground_pick:
            return 1, dict(type='inventory', prefab=p, count=bag[p]+1,
                           allow_search=False, pickup_guid=ground_pick['guid'])
    # If Salvage is already tracking a reachable dropped pickaxe elsewhere, let recovery run first.
    if row.get('_salvage_pickaxe'):
        return
    rec = (o.get('recipes') or {}).get('pickaxe') or {}
    if ('craft' not in caps or 'pickaxe' in blocked or any(bag[p] for p in PICK)
            or not rec.get('supported') or rec.get('product')!='pickaxe' or rec.get('placement')
            or not (rec.get('ingredients') or rec.get('buffered'))):
        return
    free = _counts(member.get('available')) & (bag-reserved)
    if row['household'].get('alerts',{}).get(slot) in ('先保命回血', '先解决口粮'):
        free = (bag & _counts(member.get('stock'))) - reserved - _counts(member.get('keep'))
    if guard_trip and light(o):
        # Personal equipment can spend the owner's unpledged stock.
        free=bag-reserved
    gap = materials(rec,o['recipes'],free)
    if not gap and rec.get('ready'):
        return 8, dict(type='inventory',prefab='pickaxe',count=1,recipe_id='pickaxe')
    if set(gap) <= {'flint','twigs'}:
        for p in ('flint','twigs'):
            if not gap[p] or p in blocked:
                continue
            nearby = any(i.get('product')==p and i.get('guid') and i.get('can_take') is not False
                         and i.get('kind') in ('pickup','pick') and _valid(i.get('distance'))
                         and 0<=i['distance']<=12 for i in o.get('nearby') or ())
            count = bag[p]+gap[p]+(0 if guard_trip else max(0,KEEP.get(p,0)-bag[p]))
            if (nearby or search) and count<=100:
                return (9 if nearby else 10), dict(type='inventory',prefab=p,count=count,allow_search=not nearby)


def mining_active(row):
    for t in (row.get('current_task_board') or {}).get('tasks') or ():
        target = t.get('target') or {}
        if (t.get('status') in ACTIVE | {'running','queued','active'}
                and (t.get('title') in ('首金协作','矿区连采')
                     or target.get('type')=='explore' and 'goldnugget' in (target.get('stop_on_products') or ())
                     or target.get('type')=='inventory'
                     and target.get('prefab') in ('goldnugget','pickaxe'))):
            return True
    return False


def exchange(rows):
    """Near-field pass only. Never ask the hungry carrier to walk towards a receiver."""
    for src in ('buddy4','buddy1','buddy2','buddy3'):
        r=rows.get(src)
        if not r or not idle(r,src) or not valid_tool(r,src):continue
        o=r['observation']; b=o['buddy']
        if not needs_lab(o) or needs_guard_pick(o) or 'give_buddy' not in o.get('capabilities',()):continue
        if not .20 < b['hunger']/b['hunger_max'] <= .5:continue
        for dst in ORDER[:3]:
            if dst==src or dst not in rows or not idle(rows[dst],dst):continue
            other=rows[dst]['observation']; miner=other['buddy']
            if (other['world']['world_id']!=o['world']['world_id'] or has_pick(other)
                    or any((miner.get('inventory') or {}).get(t) for t in PICK)
                    or not {'work','equip'}<=set(other.get('capabilities') or ())
                    or miner['hunger']<=.50*miner['hunger_max']
                    or miner.get('health',0)<.46*miner.get('health_max',1)
                    or miner.get('sanity',0)<=.35*miner.get('sanity_max',1)
                    or max(len(miner.get('items') or []),len(miner.get('inventory') or {}))>=PACK_WARNING
                    or _distance(b.get('position'),miner.get('position'))>3.8):continue
            return {src:dict(type='give_buddy',prefab='pickaxe',count=1,target_buddy_id=dst)}
    return {}


class FirstGold:
    def __init__(self):
        self.world=None
        self.marks={}
        self.cool={}
        self.holder=None

    def update(self,rows,excluded=(),restrictions=None):
        # Only the four-player arbiter supplies permissions and can replace
        # routine collection between actions. Legacy callers remain opportunistic.
        ongoing = restrictions is not None
        restrictions = restrictions or {}
        dead={k for k,r in rows.items() if ((r.get('observation') or {}).get('buddy') or {}).get('dead')}
        visible={k:r['observation'] for k,r in rows.items() if k in ORDER and
                 k not in dead and (r.get('observation') or {}).get('bound') and (r['observation'].get('world') or {}).get('world_id')}
        world=team_world(r.get('observation') or {} for k,r in rows.items() if k in ORDER)
        if not world:return {}
        if self.world!=world:
            self.__init__()
            self.world=world
        now=max((o.get('sampled_at') or 0 for o in visible.values()),default=0)
        self.marks={g:m for g,m in self.marks.items() if 0<=now-m['t']<=1600}
        self.cool={k:v for k,v in self.cool.items() if v>now}
        for k,o in visible.items():
            b=o.get('buddy') or {}
            if b.get('dead') or not b.get('position'):continue
            seen=set()
            for t in o.get('work_targets') or ():
                g=t.get('guid')
                if not (g and t.get('work')=='MINE' and t.get('prefab')=='rock2'
                        and 'goldnugget' in (t.get('products') or []) and _valid(t.get('x')) and _valid(t.get('z'))):continue
                if t.get('remaining')==0:
                    self.marks.pop(g,None)
                    continue
                seen.add(g)
                self.marks[g]=dict(x=t['x'],z=t['z'],t=now)
                if expedition_risk(o) or 'goldnugget' in (rows[k].get('unsafe_products') or ()):
                    self.cool[g]=now+40
            if o.get('work_targets_complete'):
                for g,m in list(self.marks.items()):
                    if g not in seen and _distance(m,b['position'])<7:self.marks.pop(g,None)
        if len(self.marks)>64:
            self.marks=dict(sorted(self.marks.items(),key=lambda kv:kv[1]['t'])[-64:])
        # Common, bounded coordinates are also visible to the single planner.
        known=[dict(x=round(m['x'],2),z=round(m['z'],2)) for g,m in
               sorted(self.marks.items(),key=lambda item:-item[1]['t']) if g not in self.cool][:4]
        for k in visible:
            hh=rows[k].get("household") or {}
            if hh.get("world_id")==world:
                if known:hh["gold_sites"]=known
                else:hh.pop("gold_sites",None)
        local={k:rows[k] for k in visible if k not in excluded}
        if not local or any(not needs_lab(o) for o in visible.values()):return {}
        # Unavailable inventory of an observed ghost must not block a surviving
        # miner with her own tool. Transfers still require a complete household.
        safe={k:r for k,r in local.items() if idle(r,k,dead)}
        stock=next(((r['household'].get('stock') or {}) for r in safe.values()),{})
        if ongoing:
            # The camp arbiter coordinates the return with food, lumber and
            # handoffs once a healthy carrier has the gold. A reduced health
            # alert can hide it from the transferable inventory projection.
            if stock.get('goldnugget') and any((r['household']['members'][k].get('available') or {}).get('goldnugget')
                                              for k,r in safe.items()):
                return {}
            if any({'researchlab','researchlab2'}.intersection((rows[k].get('household') or {}).get('buildings') or ())
                   or ((o.get('recipes') or {}).get('researchlab') or {}).get('buffered')
                   or any((t.get('target') or {}).get('prefab') in ('researchlab','researchlab2')
                          and t.get('status') in ACTIVE | {'done'} for t in
                          (rows[k].get('current_task_board') or {}).get('tasks') or ())
                   for k,o in visible.items()):
                return {}
            if any(mining_active(rows[k]) and science_safe(rows[k])
                   and not rows[k].get('paused') and not (rows[k].get('interaction') or {}).get('instruction')
                   for k in visible):
                return {}
            safe={k:r for k,r in safe.items() if science_safe(r)
                  and r['household'].get('alerts',{}).get(k) in (None,'先保命回血')}
        # Keep the mining claim, but let idle teammates collect real loose drops.
        busy=False
        if not ongoing and self.holder in local:
            o=visible[self.holder]
            busy=(has_pick(o) and not o['buddy'].get('dead') and
                  any(t.get('status') in ('running','queued','pending','active','ready')
                      and all((t.get('target') or {}).get(p)==v for p,v in self.target.items())
                      for t in (local[self.holder].get('current_task_board') or {}).get('tasks') or []))
        choices=[]
        for rank,k in enumerate(ORDER):
            if k not in safe:continue
            r=safe[k];o=visible[k];b=o['buddy'];w=o['world'];pos=b.get('position')
            inv=_counts(b.get('inventory'))
            caps=(set(o.get('capabilities') or ()) | {'inventory','return_home','move_to'})-set(restrictions.get(k,()))
            ratio=b['hunger']/b['hunger_max']
            if (not pos or ratio<.25 or not ongoing and b.get('health',0)<=.45*b.get('health_max',1)
                    or b.get('sanity',0)<=.35*b.get('sanity_max',1)):continue
            def offer(priority,dist,target):
                if target['type'] not in caps:return
                if any(t.get('target')==target and t.get('status') in ('failed','expired')
                       for t in (r.get('current_task_board') or {}).get('tasks') or []):return
                choices.append((priority,dist+rank*3,k,target))
            home=(o.get('places') or {}).get('home') or r.get('camp_portal')
            left=w['seconds_until_next_phase']
            daylight=w['phase']=='day'
            if not daylight and not light(o):continue
            # Even a full backpack can be brought home. Only scoop the immediate
            # stone pile before leaving, never chase another ore site with gold.
            if inv['goldnugget'] and home and home.get('id') and 'home' in caps and _distance(pos,home)>7:
                offer(1,0,dict(type='return_home',home_id=home['id']))
            if ongoing and (stock.get('goldnugget') or k=='buddy2' and w['day']>=4):continue
            if (max(len(inv),len(b.get('items') or ()))>=PACK_WARNING or 'collect' not in caps
                    or w.get('israining') or w.get('issnowing')):continue
            for d,target in loose_material(r,k,inv,stock):
                p=target['prefab']
                if not daylight and left<35+(_distance(pos,home)+2*d)/3:continue
                if inv['goldnugget']:
                    if p=='rocks' and d<=5 and ratio>.4 and left>40:offer(0,d,target)
                elif p=='goldnugget':
                    offer(0,d,target)
                elif not ongoing and ratio>.40 and (light(o) or daylight and left>=50):
                    offer(3 if p=='flint' and stock.get('flint',0)<2 else 4,d,target)
            if busy or inv['goldnugget'] or ratio<.32 or not light(o):continue
            if not daylight and left<40+_distance(pos,home)/3:continue
            # A distant or unreachable vein must not suppress a local boulder.
            if (not ongoing and k!='buddy4' and ratio>.45 and has_pick(o) and {'work','equip'}<=caps
                    and (w.get('seconds_until_next_phase') or 0)>62
                    and stock.get('rocks',0)<12 and not r['household'].get('firepits')
                    and 'rocks' not in r.get('unsafe_products',())
                    and not any((r['household']['members'][k].get('reserved') or {}).get(p) for p in PICK)):
                for rock in o.get('work_targets') or ():
                    if (rock.get('prefab') in ('rock1','rock_flintless') and rock.get('work')=='MINE'
                            and rock.get('guid') and 'rocks' in (rock.get('products') or [])
                            and _valid(rock.get('distance')) and 0<=rock['distance']<=12):
                        offer(9,rock['distance'],dict(type='inventory',prefab='rocks',count=inv['rocks']+1,
                                                    source_prefabs=[rock['prefab']],allow_search=False))
            if (stock.get('goldnugget') or not {'work','equip','inventory'}<=caps
                    or (w.get('seconds_until_next_phase') or 0)<36):continue
            reserved=r['household']['members'][k].get('reserved') or {}
            if ongoing:
                step=mining_step(r,k,caps,'goldnugget')
                if step and (step[0]!=2 or not self.marks):
                    offer(step[0],0,step[1])
                if not has_pick(o):continue
            if not self.marks:continue
            if not has_pick(o):
                recipe=(o.get('recipes') or {}).get('pickaxe') or {}
                at_vein=any(_distance(pos,m)<=18 and g not in self.cool for g,m in self.marks.items())
                if ((k!='buddy4' or at_vein) and ratio>.50 and 'craft' in caps and recipe.get('ready') and recipe.get('supported')
                        and not any(inv[p] for p in PICK)
                        and all(inv[p]-reserved.get(p,0)>=2 for p in ('twigs','flint'))
                        and not any(has_pick(v) and not v['buddy'].get('dead') and
                            v['buddy'].get('hunger',0)>.5*v['buddy'].get('hunger_max',1) for v in visible.values())):
                    offer(7,0,dict(type='inventory',prefab='pickaxe',count=1,recipe_id='pickaxe'))
                elif (r['household'].get('complete') and k!='buddy4' and ratio>.50 and not any(stock.get(t) for t in PICK)
                      and not any(j.get('prefab')=='pickaxe' for m in r['household']['members'].values() for j in m.get('jobs',()))):
                    # If a vein is already known, pool a missing ingredient with a nearby idle miner.
                    for p in ('flint','twigs'):
                        if inv[p]!=1 or inv['twigs' if p=='flint' else 'flint']<2:continue
                        for donor,peer in safe.items():
                            if donor==k:continue
                            other=peer['observation'];src=other['buddy']
                            if ('give_buddy' not in other.get('capabilities',()) or src['hunger']<=.5*src['hunger_max']
                                    or _distance(src.get('position'),pos)>3.8
                                    or not (r['household']['members'][donor].get('available') or {}).get(p)):continue
                            choices.append((8,rank,donor,dict(type='give_buddy',prefab=p,count=1,target_buddy_id=k)))
                continue
            if any(reserved.get(p) for p in PICK):continue
            offered={v.get('guid') for v in o.get('work_targets') or ()}
            for g,m in self.marks.items():
                if g in self.cool:continue
                d=_distance(pos,m)
                if d<=15.1 and g in offered:
                    offer(2,d,dict(type='inventory',prefab='goldnugget',count=1,
                                   allow_search=False,source_prefabs=['rock2']))
                elif (15<d<=280 and 'move' in caps and (k,g) not in self.cool
                      and (daylight or torch_reserve(o)>=.40)
                      and left>38+(d+_distance(m,home))/3
                      and ratio>=.32+(d+_distance(m,home))/3200):
                    from team_capabilities.expedition.buddy_quarry import approach_deposit
                    offer(6,d,approach_deposit(o,m,78))
        if not ongoing and not busy and not stock.get('goldnugget') and not any(v[0]<=2 for v in choices):
            give=exchange(safe)
            if give:return give
        if not choices:return {}
        _,_,k,target=min(choices,key=lambda v:v[:3])
        if not busy:self.holder,self.target=k,target
        if target['type']=='move_to':
            for g,m in self.marks.items():
                if _distance(m,target)<=7:self.cool[k,g]=now+14
        return {k:target}
