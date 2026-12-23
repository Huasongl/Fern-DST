"""Per-world strategic observations. No game commands or model I/O here."""
from collections import Counter, defaultdict
from math import hypot, isfinite, floor
import json

from team_capabilities.perception.buddy_household import _counts
from team_capabilities.perception.safety import immediate_risk

SLOTS = ('buddy1','buddy2','buddy3','buddy4')
JOBS = ('mine','log','cutgrass','twigs','hunt','fish','silk','camp','charcoal','scout','deliver','local')
ROLES = dict(zip(SLOTS, ('silk','camp','mine','hunt')))
TOOLS = ('pickaxe','goldenpickaxe','axe','torch','fishingrod','spear_wathgrithr','wathgrithrhat','hambat')
RAW = ('log','rocks','goldnugget','twigs','cutgrass','flint','silk','charcoal','pigskin','monstermeat','ice')
# Conservative food equivalents for a planning estimate only. Do not count
# raw monster meat, remote supplies or a promised meal as ready to eat.
MEALS = dict(meatballs=62.5,bonestew=150,perogies=37.5,cookedmeat=25,
             froglegs_cooked=12.5,cookedsmallmeat=12.5,fishmeat_small_cooked=12.5,
             meat=25,smallmeat=12.5,froglegs=12.5,pondfish=12.5,fishmeat_small=12.5)
PLANTS = dict(berries=9.375,berries_cooked=12.5,carrot=12.5,carrot_cooked=12.5)
TYPES = dict(rock2='goldnugget',rock1='rocks',rock_flintless='rocks',evergreen='log',
             deciduoustree='log',grass='cutgrass',sapling='twigs',spiderden='spiderden',
             pond='pond',frog='frog',tallbird='tallbird',tallbirdnest='tallbirdnest',spider='spider')
ANCHORS = {'researchlab','researchlab2','tent','treasurechest','cookpot','firepit','icebox','meatrack'}
BUDGET = 6200


def position(p):
    if isinstance(p,dict):
        p=p.get('position') or p
        if isinstance(p,dict) and all(type(p.get(k)) in (float,int) and isfinite(p[k]) for k in ('x','z')):
            return p['x'],p['z']


def compact(x):
    return json.dumps(x,separators=(',',':'),ensure_ascii=False)


def food_days(b, bag):
    kinds = MEALS if b.get('prefab')=='wathgrithr' else {**MEALS,**PLANTS}
    return round(((b.get('hunger') or 0)+sum(bag[k]*n for k,n in kinds.items()))/75,2)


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

    def read(self, o, tick):
        loc=position(o.get('buddy'))
        if not loc:return
        area=tuple(floor(n/32) for n in loc)
        self.visits[area]=tick
        seen=set()
        for key,items in [('nearby',o.get('nearby')),('work_targets',o.get('work_targets')),
                          ('pois',(o.get('perception') or {}).get('pois')),('enemies',o.get('enemies'))]:
            for t in items or ():
                p=position(t)
                if not p:continue
                zone=tuple(floor(n/32) for n in p)
                if t.get('hostile') or t.get('targeting_buddy'):
                    self.unsafe[zone]=tick+30
                kind=TYPES.get(t.get('prefab'),t.get('product'))
                if kind not in TYPES.values() and kind not in ('berries','carrot','flint','silk','charcoal'):continue
                if t.get('remaining')==0 or t.get('can_take') is False:continue
                ident=(kind,t.get('guid') or tuple(round(n) for n in p))
                seen.add(ident)
                self.sites[ident]=(zone,p,tick,key)
        for h in (o.get('perception') or {}).get('hazards') or ():
            p=position(h)
            if p:self.unsafe[tuple(floor(n/32) for n in p)]=tick+30
        for guid,(zone,p,at,key) in list(self.sites.items()):
            if guid in seen:continue
            complete={'nearby':'resources_complete','work_targets':'work_targets_complete'}.get(key)
            if complete and o.get(complete) is True and hypot(loc[0]-p[0],loc[1]-p[1])<=7:
                del self.sites[guid]

    def summary(self, rows, tick, jobs):
        actors,places,points={},{},{}
        stock=Counter()
        ranks={}
        for slot,row in rows.items():
            o=row['observation']
            b=o.get('buddy') or {}
            self.read(o,tick)
            w=o.get('world') or {}
            hh=row.get('household') or {}
            for k in hh.get('buildings') or ():
                if k in ANCHORS:places[k]=1
            for site in (o.get('places') or {}).get('buildings') or ():
                if site.get('prefab') in ANCHORS and site.get('status')=='observed':places[site['prefab']]=1
            bag=_counts(b.get('inventory'))
            if b.get('dead') or not o.get('bound'):
                actors[slot]={'offline':True}
                continue
            stock.update(bag)
            pct=[int(100*(b.get(k) or 0)/max(1,b.get(k+'_max') or 1)) for k in ('health','hunger','sanity')]
            points[slot]=position(b)
            tasks=(row.get('current_task_board') or {}).get('tasks') or ()
            busy=next(((t.get('target') or {}).get('type') for t in tasks if t.get('status') in ('ready','in_progress')),None)
            tools={i.get('prefab') for i in o.get('equipment') or () if i.get('usable')}
            actors[slot]=dict(role=b.get('prefab'),hp_food_san=pct,food_days=food_days(b,bag),
                              alert=immediate_risk(o),tools=[k for k in TOOLS if bag[k] or k in tools],
                              busy=busy,job=jobs.get(slot),bag={k:bag[k] for k in (*RAW,*MEALS,*PLANTS) if bag[k]},
                              blocked=row.get('review_reason') in ('search_or_prerequisite_blocked','return_deadline_missed'))
        self.unsafe={z:end for z,end in self.unsafe.items() if tick<end}
        self.visits={z:t for z,t in self.visits.items() if 0<=tick-t<960}
        self.sites=dict(sorted(((k,v) for k,v in self.sites.items() if 0<=tick-v[2]<
                        (45 if v[3]=='enemies' else 720)),key=lambda x:-x[1][2])[:512])
        zones=defaultdict(Counter)
        for (k,_),(z,p,at,_) in self.sites.items():
            zones[z][k]+=1
            ranks.setdefault(z,(at,p))
        areas=[]
        for z,items in zones.items():
            at,(x,y)=ranks[z]
            areas.append(dict(id='%d,%d'%z,x=round(x),z=round(y),items=dict(items.most_common(6)),
                              age=int((tick-at)//15)*15,risk=z in self.unsafe,
                              distance={s:round(hypot(x-p[0],y-p[1])) for s,p in points.items() if p}))
        areas.sort(key=lambda a:(-sum(a['items'].values())-8*len(set(a['items'])&{'goldnugget','pond','spiderden','tallbird'}),a['age']))
        day=w.get('day')
        if self.previous_day!=day:
            if self.previous_stock is not None:
                self.balance={k:stock[k]-self.previous_stock[k] for k in (*RAW,*MEALS) if stock[k]!=self.previous_stock[k]}
            self.previous_day,self.previous_stock=day,stock.copy()
        kit=actors.get('buddy4',{}).get('tools',[])
        reserve=2*sum(k not in kit for k in ('spear_wathgrithr','wathgrithrhat'))
        needs={'goldnugget':max(0,20-stock['goldnugget']),'log':max(0,40-stock['log']),
               'charcoal':0 if 'cookpot' in places else max(0,6-stock['charcoal']),
               'silk':max(0,(0 if stock['fishingrod'] else 2)+(0 if 'tent' in places else 6)-stock['silk'])}
        return dict(day=day,phase=w.get('phase'),season=w.get('season'),actors=actors,areas=areas[:14],
                    buildings=sorted(places),needs=needs,guard_gold=reserve,net_carried_last_day=self.balance,
                    carried={k:stock[k] for k in (*RAW,*MEALS,*PLANTS) if stock[k]},visited=len(self.visits))


def event_key(s):
    return (s['day'],s['season'],tuple((k,a.get('offline'),a.get('alert'),a.get('blocked'),
              a.get('food_days',1)<.5) for k,a in sorted(s['actors'].items())),
            tuple(sorted({p for z in s['areas'] if not z['risk'] for p in z['items']
                          if p in ('goldnugget','pond','spiderden','tallbird')})),
            'cookpot' in s['buildings'],s['guard_gold']==0)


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
        if old and all(old[k]==a[k] for k in ('items','risk')) and abs(old['age']-a['age'])<60:continue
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
        out[slot]=dict(job=choice['job'],area=area)
    return out
