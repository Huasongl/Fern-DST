"""Per-world strategic observations. No game commands or model I/O here."""
from collections import Counter, defaultdict
from math import hypot, isfinite, floor
import json

from team_capabilities.perception.buddy_household import _counts, _refresh_sites
from team_capabilities.perception.safety import immediate_risk

SLOTS = ('buddy1','buddy2','buddy3','buddy4')
JOBS = ('mine','log','cutgrass','twigs','hunt','fish','silk','camp','charcoal','scout','deliver','local')
TOOLS = ('pickaxe','goldenpickaxe','axe','torch','fishingrod','spear_wathgrithr','wathgrithrhat','hambat')
RAW = ('log','rocks','goldnugget','twigs','cutgrass','flint','silk','charcoal','pigskin','monstermeat','ice')
# Conservative food equivalents for a planning estimate only. Do not count
# raw monster meat, remote supplies or a promised meal as ready to eat.
MEALS = dict(meatballs=62.5,talleggs=150,frogglebunwich=37.5,bonestew=150,perogies=37.5,cookedmeat=25,
             froglegs_cooked=12.5,cookedsmallmeat=12.5,fishmeat_small_cooked=12.5,
             meat=25,smallmeat=12.5,froglegs=12.5,pondfish=12.5,fishmeat_small=12.5)
PLANTS = dict(vegstinger=25,salsa=25,mashedpotatoes=37.5,berries=9.375,berries_cooked=12.5,carrot=12.5,carrot_cooked=12.5)
TYPES = dict(rock2='goldnugget',rock1='rocks',rock_flintless='rocks',evergreen='log',
             deciduoustree='log',grass='cutgrass',sapling='twigs',spiderden='spiderden',
             pond='pond',frog='frog',tallbird='tallbird',tallbirdnest='tallbirdnest',spider='spider')
ANCHORS = {'researchlab','researchlab2','tent','treasurechest','cookpot','firepit','icebox','meatrack'}
BUDGET = 6200


def project_needs(places, stock, reserve, has_rod, rows):
    """One shared bill. Spend carried intermediate parts only once across pending projects."""
    from team_capabilities.camp.buddy_camp import materials
    from team_capabilities.camp.buddy_production_shift import OPENING, PARTS
    targets = ["researchlab","cookpot","firepit","researchlab2","tent"]
    if "researchlab2" in places:
        targets.remove("researchlab")
    buffered = {p for r in rows.values() for p,rec in (r["observation"].get("recipes") or {}).items()
                if isinstance(rec,dict) and rec.get("buffered") and not (r["observation"].get("buddy") or {}).get("dead")}
    costs = dict(OPENING, tent={"silk":6,"twigs":4,"rope":3})
    pending = [p for p in targets if p not in places and p not in buffered]
    parts = {p:dict(supported=True,ingredients=[dict(prefab=k,count=n) for k,n in c.items()])
             for p,c in dict(PARTS,rope={"cutgrass":3}).items()}
    items = [dict(prefab=k,count=n) for p in pending for k,n in costs[p].items()]
    items.append(dict(prefab="goldnugget",count=reserve))
    if not has_rod:
        items.append(dict(prefab="silk",count=2))
    gap = materials(dict(ingredients=items),parts,stock)
    return {p:gap[p] for p in ("goldnugget","log","charcoal","rocks","silk","twigs","cutgrass")}


def position(p):
    if isinstance(p,dict):
        p=p.get('position') or p
        if isinstance(p,dict) and all(type(p.get(k)) in (float,int) and isfinite(p[k]) for k in ('x','z')):
            return p['x'],p['z']


def compact(x):
    return json.dumps(x,separators=(',',':'),ensure_ascii=False)


def food_days(b, bag):
    from common.game_rules import ROAST_ONLY_MEATS
    kinds = MEALS if b.get('prefab')=='wathgrithr' else {**MEALS,**PLANTS}
    return round(((b.get('hunger') or 0)+sum(bag[k]*n for k,n in kinds.items() if k not in ROAST_ONLY_MEATS))/75,2)


def enriched_context(row):
    brief = row.get('_strategy') or {}
    locations = []
    for site in brief.get('areas',()):
        for kind,count in site['items'].items():
            locations.append(dict(category=kind,position=dict(x=site['x'],z=site['z']),count=count))
    return dict(target_resource=brief.get('resource'), explore_landmarks=locations)


class Survey:
    def __init__(self):
        self.sites={}
        self.unsafe={}
        self.previous_day=None
        self.previous_stock=None
        self.balance={}
        self.visits={}
        self.day_notes={}
        self.last_bags={}
        self.bird_areas={}
        self.historical_mines=set()
        self.mine_landings={}
        self.checked_mines=set()
        self.building_memory={}
        self.building_world=None

    def mineral_scouts(self):
        """Previously seen land, never a claim that an ore node still exists."""
        return [dict(id='%d,%d'%zone,x=x,z=z) for zone,(x,z) in self.mine_landings.items()
                if zone not in self.unsafe and zone not in self.checked_mines]

    def read(self, o, tick):
        loc=position(o.get('buddy'))
        if not loc:return
        area=tuple(floor(n/32) for n in loc)
        self.visits[area]=tick
        if o.get('work_targets_complete') is True:
            for zone,(x,z) in self.mine_landings.items():
                if hypot(loc[0]-x,loc[1]-z)<=10:
                    self.checked_mines.add(zone)
        seen=set()
        for key,items in [('nearby',o.get('nearby')),('work_targets',o.get('work_targets')),
                          ('pois',(o.get('perception') or {}).get('pois')),('enemies',o.get('enemies'))]:
            for t in items or ():
                p=position(t)
                if not p:continue
                zone=tuple(floor(n/32) for n in p)
                if t.get('prefab')=='tallbird' and t.get('health')!=0:
                    self.bird_areas[zone]=tick
                    self.unsafe[zone]=tick+45
                elif t.get('hostile') or t.get('targeting_buddy'):
                    self.unsafe[zone]=max(self.unsafe.get(zone,0),tick+30)
                kind=TYPES.get(t.get('prefab'),t.get('product'))
                if kind not in TYPES.values() and kind not in ('berries','carrot','flint','silk','charcoal'):continue
                ident=(kind,tuple(round(n) for n in p) if key=='pois' else
                       t.get('guid') or tuple(round(n) for n in p))
                if t.get('remaining')==0:
                    self.sites.pop(ident,None)
                    continue
                if t.get('can_take') is False:continue
                seen.add(ident)
                self.sites[ident]=(zone,p,tick,key)
        for h in (o.get('perception') or {}).get('hazards') or ():
            p=position(h)
            if p:
                z=tuple(floor(n/32) for n in p)
                self.unsafe[z]=max(self.unsafe.get(z,0),tick+30)
        for guid,(zone,p,at,key) in list(self.sites.items()):
            if guid in seen:continue
            complete={'nearby':'resources_complete','work_targets':'work_targets_complete'}.get(key)
            if complete and o.get(complete) is True and hypot(loc[0]-p[0],loc[1]-p[1])<=7:
                del self.sites[guid]

    def resource_sites(self, kind, claimed=()):
        """Uncompressed hints for local routing only. No authority to harvest."""
        for (resource,guid),(zone,(x,z),stamp,source) in self.sites.items():
            if (resource!=kind or source not in ('nearby','work_targets') or zone in self.unsafe
                    or guid in claimed):continue
            yield dict(id='%d,%d'%zone,x=x,z=z,at=stamp,work=source=='work_targets')

    def summary(self, rows, tick, jobs):
        day=next((r['observation']['world']['day'] for r in rows.values()
                  if (r['observation'].get('world') or {}).get('day') is not None),None)
        if day!=self.previous_day:self.day_notes.clear()
        def note(slot,kind,subject):
            self.day_notes[slot,kind,subject]=dict(by=slot,event=kind,item=subject)
        actors,places,points={},{},{}
        # Strategic ownership is distinct from being close enough to interact.
        world_ids={(r['observation'].get('world') or {}).get('world_id') for r in rows.values()}
        world_ids.discard(None)
        if len(world_ids)==1:
            world=next(iter(world_ids))
            if self.building_world!=world or (day is not None and self.previous_day is not None and day<self.previous_day):
                self.building_memory.clear()
                self.building_world=world
            reports=[]
            for r in rows.values():
                hh=r.get('household') or {}
                o=r['observation']
                if (o.get('world') or {}).get('world_id')!=world:continue
                if hh.get('world_id')==world:
                    reports.append(dict(places=dict(buildings=hh.get('mapped_buildings') or [])))
                reports.append(o)
            for site in _refresh_sites(self.building_memory,reports):
                if site['prefab'] in ANCHORS and site['status']=='unconfirmed':
                    places[site['prefab']]=1
        stock=Counter()
        ranks={}
        for slot,row in rows.items():
            o=row['observation']
            b=o.get('buddy') or {}
            self.read(o,tick)
            w=o.get('world') or {}
            hh=row.get('household') or {}
            for k in (hh.get('buildings') or ()) if hh.get('world_id') in (None,w.get('world_id')) else ():
                if k in ANCHORS:places[k]=1
            for site in (o.get('places') or {}).get('buildings') or ():
                if site.get('prefab') in ANCHORS and site.get('status')=='observed':places[site['prefab']]=1
            bag=_counts(b.get('inventory'))
            if b.get('dead') or not o.get('bound'):
                actors[slot]={'offline':True}
                continue
            stock.update(bag)
            if w.get('phase') in ('day','dusk'):
                old=self.last_bags.get(slot)
                if old is not None:
                    for item in ('goldnugget','silk','froglegs','pondfish','meat','smallmeat','spear_wathgrithr','wathgrithrhat'):
                        if bag[item]>old[item]:note(slot,'received',item)
                threat=(o.get('escape') or {}).get('threat_prefab')
                if threat in ('frog','tallbird','spider','hound','killerbee'):note(slot,'evaded',threat)
                for poi in (o.get('perception') or {}).get('pois') or ():
                    if poi.get('prefab') in ('pond','tallbirdnest','spiderden'):note(slot,'saw',poi['prefab'])
            self.last_bags[slot]=bag
            pct=[int(100*(b.get(k) or 0)/max(1,b.get(k+'_max') or 1)) for k in ('health','hunger','sanity')]
            points[slot]=position(b)
            tasks=(row.get('current_task_board') or {}).get('tasks') or ()
            busy=next(((t.get('target') or {}).get('type') for t in tasks if t.get('status') in ('ready','in_progress')),None)
            tools={i.get('prefab') for i in o.get('equipment') or () if i.get('usable')}
            actors[slot]=dict(role=b.get('prefab'),hp_food_san=pct,food_days=food_days(b,bag),
                              area='%d,%d'%tuple(floor(v/32) for v in points[slot]) if points[slot] else None,
                              alert=immediate_risk(o),tools=[k for k in TOOLS if bag[k] or k in tools],
                              busy=busy,job=jobs.get(slot),bag={k:bag[k] for k in (*RAW,*MEALS,*PLANTS) if bag[k]},
                              blocked=row.get('review_reason') in ('search_or_prerequisite_blocked','return_deadline_missed'))
        self.unsafe={z:end for z,end in self.unsafe.items() if tick<end}
        # A temporary change of roster or day does not make seen ground new.
        # The world reset drops this table. Keep it bounded for long expeditions.
        if len(self.visits)>4096:
            self.visits=dict(sorted(self.visits.items(),key=lambda item:-item[1])[:4096])
        # Keep fixed landmarks and unworked veins through ordinary foraging churn.
        def keep(site):
            (kind,_),(_,_,at,src)=site
            permanent=kind in ('pond','tallbirdnest') and src=='pois'
            vein=kind=='goldnugget' and src=='work_targets'
            if tick<at or (not permanent and tick-at>=(45 if src=='enemies' else 1600 if vein else 720)):return 0
            return 3 if permanent else 2 if vein else 1
        retained=sorted(((keep(kv),kv) for kv in self.sites.items()),
                        key=lambda pair:(pair[0],pair[1][1][2]),reverse=True)
        self.sites=dict(kv for priority,kv in retained[:512] if priority)
        zones=defaultdict(Counter)
        for (k,_),(z,p,at,_) in self.sites.items():
            zones[z][k]+=1
            if z not in ranks or ranks[z][0]<at:ranks[z]=(at,p)
        areas=[]
        for z,items in zones.items():
            at,(x,y)=ranks[z]
            important=('goldnugget','pond','tallbirdnest','spiderden')
            kinds=sorted(items,key=lambda k:(k not in important,-items[k],k))
            areas.append(dict(id='%d,%d'%z,x=round(x),z=round(y),items={k:items[k] for k in kinds[:6]},
                              age=int((tick-at)//15)*15,risk=z in self.unsafe,
                              distance={s:round(hypot(x-p[0],y-p[1])) for s,p in points.items() if p}))
        areas.sort(key=lambda a:(-sum(a['items'].values())-8*len(set(a['items'])&{'goldnugget','pond','spiderden','tallbird'}),a['age']))
        # Keep a representative of each useful resource even when fourteen
        # denser areas or the prompt budget would hide every known mine.
        priority=[]
        for kind in ('goldnugget','log','pond','spiderden','tallbirdnest','carrot','berries'):
            candidates=[a for a in areas if kind in a['items']]
            if not candidates:continue
            pick=min(candidates,key=lambda a:(a['risk'],a['age']//120,-a['items'][kind],
                                              min(a['distance'].values(),default=9999)))
            if pick not in priority:priority.append(pick)
        areas=priority+[a for a in areas if a not in priority]
        self.bird_areas={z:t for z,t in self.bird_areas.items() if 0<=tick-t<480}
        if self.previous_day!=day:
            if self.previous_stock is not None:
                self.balance={k:stock[k]-self.previous_stock[k] for k in (*RAW,*MEALS) if stock[k]!=self.previous_stock[k]}
            self.previous_day,self.previous_stock=day,stock.copy()
        reserve=2*sum(k not in actor.get('tools',()) for actor in actors.values()
                      if actor.get('role')=='wathgrithr' for k in ('spear_wathgrithr','wathgrithrhat'))
        from team_capabilities.camp.squad_garden import nursery_progress
        needs=project_needs(places,stock,reserve,any('fishingrod' in a.get('tools',()) for a in actors.values()),rows)
        # Attribute short-lived sightings without sending the full map or precise enemy positions.
        reports=next(((r.get('household') or {}).get('hunt_marks') for r in rows.values()
                      if (r.get('household') or {}).get('hunt_marks')), ())
        sightings=[]
        for mark in reports:
            if (isinstance(mark,dict) and mark.get('kind') in TYPES and mark.get('by') in SLOTS
                    and type(mark.get('age')) is int and 0<=mark['age']<120 and position(mark)):
                area='%d,%d'%tuple(floor(n/32) for n in position(mark))
                sightings.append(dict(by=mark['by'],kind=mark['kind'],age=mark['age'],area=area))
                if len(sightings)==4:break
        return dict(day=day,phase=w.get('phase'),season=w.get('season'),actors=actors,areas=areas[:14],
                    historical_mines=['%d,%d'%z for z in sorted(self.historical_mines)
                                      if z not in self.unsafe and z not in self.checked_mines
                                      and not zones.get(z,{}).get('goldnugget')][:6],
                    sightings=sightings,day_notes=list(self.day_notes.values())[-8:],
                    possible_nest_areas=['%d,%d'%z for z in sorted(self.bird_areas,key=self.bird_areas.get,reverse=True)[:4]],
                    buildings=sorted(places),nursery=nursery_progress(rows),needs=needs,guard_gold=reserve,net_carried_last_day=self.balance,
                    carried={k:stock[k] for k in (*RAW,*MEALS,*PLANTS) if stock[k]},visited=len(self.visits))


def event_key(s):
    return (s['day'],s['season'],tuple((k,a.get('offline'),a.get('alert'),a.get('blocked'),
              a.get('food_days',1)<.5) for k,a in sorted(s['actors'].items())),
            tuple(sorted({p for z in s['areas'] if not z['risk'] for p in z['items']
                          if p in ('goldnugget','pond','spiderden','tallbird')})),
            tuple(s['buildings']),s['guard_gold']==0,
            tuple(k for k,v in sorted(s.get('needs',{}).items()) if v>0),
            any('fishingrod' in a.get('tools',()) for a in s['actors'].values()))


def payload(state, previous):
    data={k:v for k,v in state.items() if k!='areas'}
    data['actors']=dict(state['actors'])
    data['mode']='changes' if previous else 'baseline'
    # Always retain urgent facts. Deltas refer to the last accepted model turn.
    known={a['id']:a for a in (previous or {}).get('areas',())}
    data['removed']=sorted(set(known)-{a['id'] for a in state['areas']})
    data['areas']=[]
    if previous:
        for k,a in data['actors'].items():
            prior=previous['actors'].get(k,{})
            data['actors'][k]={n:v for n,v in a.items() if n in ('alert','busy','job','blocked','hp_food_san','food_days') or prior.get(n)!=v}
    for a in state['areas']:
        old=known.get(a['id'])
        if (old and all(old[k]==a[k] for k in ('items','risk')) and abs(old['age']-a['age'])<60
                and not any(abs(old['distance'].get(s,-999)-d)>=32 for s,d in a['distance'].items())):continue
        data['areas'].append(a)
    while len(compact(data))>BUDGET and data['areas']:data['areas'].pop()
    if len(compact(data))>BUDGET:raise ValueError('strategy budget')
    return data


def normalize(raw, state):
    choices=raw.get('jobs') if isinstance(raw,dict) else None
    if not isinstance(choices,dict) or set(choices)!=set(state['actors']):raise ValueError('team roster')
    out={}
    for slot,choice in choices.items():
        if not isinstance(choice,dict) or choice.get('job') not in JOBS:raise ValueError('mission')
        area=choice.get('area')
        if area not in {a['id'] for a in state['areas'] if not a['risk']}:area=None
        if choice['job']=='fish' and 'fishingrod' not in state['actors'][slot].get('tools',()):
            out[slot]=dict(job='local',area=None)
        else:
            out[slot]=dict(job=choice['job'],area=area)
    return out
