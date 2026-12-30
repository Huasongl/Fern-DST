"""Smallholding policy. Derive a recommendation only from current native options."""
from collections import Counter

# Seasons, nutrient draw at each transition (growth, compost, manure), water tier.
CROPS = {
    'carrot': ('aws',(4,0,0),1), 'potato': ('aws',(0,0,4),1),
    'tomato': ('asu',(2,2,0),3), 'corn': ('asu',(0,4,0),1),
    'asparagus': ('ws',(0,4,0),1), 'eggplant': ('as',(0,0,4),2),
    'pumpkin': ('aw',(4,0,0),2), 'watermelon': ('su',(0,2,2),3),
    'dragonfruit': ('su',(0,0,8),2), 'durian': ('s',(0,8,0),1),
    'garlic': ('awsu',(0,8,0),1), 'onion': ('asu',(8,0,0),2),
    'pepper': ('au',(0,0,8),1), 'pomegranate': ('su',(8,0,0),2)
}
SEASONS={'autumn':'a','winter':'w','spring':'s','summer':'u'}
NEXT={'a':'w','w':'s','s':'u','u':'a'}
SEEDS={'seeds':'random', **{k+'_seeds':k for k in CROPS}}
SOURCES=(('spoiled_fish_small','spoiled_fish','soil_amender','soil_amender_fermented','glommerfuel'),
         ('spoiled_food','compost','rottenegg','glommerfuel'),
         ('poop','guano','fertilizer','glommerfuel'))

def stock(o,field):
    bag=Counter({k:n for k,n in (o['buddy'].get('inventory') or {}).items() if k in SEEDS and n>0})
    uid=field.get('seed_bin')
    candidates=[c for c in o.get('containers') or () if c.get('guid')==uid]
    chest=None
    if (type(uid) is int and 0<uid<2**53 and uid!=field.get('supplies_bin')
            and field.get('has_seed_bin',True) is True and len(candidates)==1):
        c=candidates[0]
        items=c.get('items')
        if (c.get('prefab')=='treasurechest' and c.get('contents_known') is True and c.get('items_complete') is True
                and not any(c.get(k) for k in ('busy','busy_openers','opener_count','reason'))
                and (isinstance(items,list) or items=={} and c.get('slot_count')==c.get('free_slots'))
                and all(isinstance(v,dict) and v.get('prefab') in SEEDS and type(v.get('count')) is int
                        and v['count']>0 for v in items)):
            chest=c
    bank=Counter()
    if chest:
        for item in chest.get('items',[]):bank[item['prefab']]+=item['count']
    return bag,bank,chest

def balance(names):
    net=[0,0,0]
    for crop,num in names.items():
        if crop not in CROPS:continue
        draw=CROPS[crop][1]
        restore=sum(draw)//draw.count(0)
        for i,n in enumerate(draw):net[i]+=num*(n or -restore)
    return sum(abs(n) for n in net)

def field_plan(o,peer):
    f=o.get('farm') or {}
    if not f:return {}
    w=o.get('world') or {}
    season=SEASONS.get(w.get('season'),'?')
    left=w.get('remaining_days_in_season')
    soon=isinstance(left,(float,int)) and left<=3
    tile=f.get('tile') or {}
    bag,bank,chest=stock(o,f)
    nutrients=tile.get('nutrients') or [0,0,0]
    count=Counter(tile.get('counts') or {})
    family=Counter(tile.get('family') or {})
    plants=f.get('plants',0)
    n=f.get('fields',int(bool(f.get('has_field'))))
    def safe(b):
        return bool(b and not b.get('dead') and b.get('hunger_max') and
                    b.get('hunger',0)>=.5*b['hunger_max'] and
                    all(b.get(k,0)>.25*b[k+'_max'] for k in ('sanity','health') if b.get(k+'_max')))
    def usable(seed):
        if seed=='seeds':return True
        seasons=CROPS[SEEDS[seed]][0]
        return season in seasons and (not soon or NEXT.get(season) in seasons)
    viable=sum(v for seed,v in bag.items() if usable(seed))
    demand=tile.get('demand') or [0,0,0]
    missing=[i for i,v in enumerate(demand) if nutrients[i]<v]
    # Start small. Open a second patch only when the first is being maintained.
    ready=(not soon and not missing and not f.get('plowing') and not f.get('dry') and
           not f.get('untended') and not tile.get('weeds_or_rot') and not tile.get('giants') and
           safe(o['buddy']) and safe(peer.get('buddy')) and not o.get('enemies') and
           w.get('phase')=='day' and plants>=6 and viable>=4 and not f.get('empty_mounds'))
    target=2 if n>=2 or (n==1 and ready) else 1
    reserve=4*target
    plan={'当前田块':n,'目标田块':target,'在田生长':plants,'随身种子':dict(bag),
          '专箱可核实':dict(bank) if chest else '未确认','留种目标':reserve,
          '留种缺口':max(0,reserve-sum(v for k,v in (bag+bank).items() if usable(k)))}
    if n>=1 and not ready:plan['策略']='先种满并照料现有田，暂不扩建'
    if tile:
        plan['田况']={'待照料':f.get('untended',0),'缺水株数':f.get('dry',0),
                    '杂草或腐败待查':tile.get('weeds_or_rot',0),'同类邻株':dict(family)}
        if tile.get('giants'):plan['巨大作物待处理']=tile['giants']
        plan['田况']['养分现有和本轮需求']={k:[nutrients[i],demand[i]] for i,k in enumerate(('催长','堆肥','粪肥'))}
        if missing:plan['补肥来源']={('催长','堆肥','粪肥')[i]:SOURCES[i] for i in missing}
    pair = ('tomato','potato')
    on_tile = tile.get('plants',0)
    breeding = o['buddy'].get('prefab') == 'wickerbottom'
    paired = (n and season in ('a','s') and not soon and on_tile == sum(count[c] for c in pair)
              and all(count[c] <= 4 and count[c]+bag[c+'_seeds']+bank[c+'_seeds'] >= 4 for c in pair))
    trio = {"potato": 4, "pumpkin": 4, "garlic": 2}
    mixed = (not f.get('grid') and n == 2 and season in ('a','w') and not (soon and season == 'w')
             and all(v <= trio.get(k, 0) for k,v in count.items())
             and all(count[k]+bag[k+'_seeds']+bank[k+'_seeds'] >= v for k,v in trio.items()))
    band = None if f.get('grid') else f.get('suggested_crop')
    if mixed or band in trio:
        paired = False
        plan['策略']='相邻两田各四土豆四南瓜两蒜，蒜靠交界，同类成组，逐株复查'
    elif paired:
        plan['策略']='同块田番茄和土豆各四株，留一空位，靠水肥照料，禁用园艺书催熟'
    elif breeding:
        plan['策略']='优先适季番茄和土豆，缺种先播普通种子筛选。冬留番茄种，夏留土豆种。'
    focus = None
    if breeding and not paired and not mixed and band not in trio:
        candidates = [k for k in trio if usable(k+'_seeds') and bag[k+'_seeds'] and family[k]<4]
        if candidates:
            focus = min(candidates, key=lambda k: (max(0, 4-family[k]-bag[k+'_seeds']), -family[k]))
            plan['策略']='专种集中复播，优先凑齐半径四内同种四株；普通种另做试种'
    def rank(seed):
        crop=SEEDS[seed]
        if seed=='seeds':return (1,0,0,0,0,0,0,seed)
        seasons,draw,water=CROPS[crop]
        # Prefer seasonal seeds which can reach four nearby siblings. For two
        # groups of four, balance nutrients on this tile, not over the camp.
        deficit=sum(max(0,v-nutrients[i]) for i,v in enumerate(draw))
        return (0 if season in seasons else 2,
                int(soon and NEXT.get(season) not in seasons),
                int(family[crop]>=4),int(family[crop]+bag[seed]<4),
                deficit,balance(count+Counter({crop:1})),
                water if not tile.get('water_ready') else 0,seed)
    opts=f.get('options') or []
    def get(kind):return next((r for r in opts if r.get('action')==kind),None)
    pick=(get('farm_gather') or get('farm_pick') or get('farm_split') or get('farm_water')
          or get('farm_fill') or get('farm_feed') or get('farm_weed') or get('farm_level') or get('farm_tend'))
    if f.get('empty_can') and not get('farm_fill'):
        plan['水源']='家附近没有可用淡水，暂缓浇水，不反复造壶或去海边'
    if f.get('hazardous_weed'):plan['避险']='绕开危险杂草，不靠近硬挖'
    tools=[name for flag,name in [('need_hammer','hammer'),('need_shovel','shovel'),('need_hoe','farm_hoe')] if f.get(flag)]
    if f.get('grid'):
        plan['整地']=f['grid']
        if not pick:pick=get('farm_till')
    if tools:plan['补工具']=tools
    if not pick and w.get('phase')=='day' and not o.get('enemies') and 'equip' in o.get('capabilities',[]):
        if not any(t.get('equipped') and t.get('prefab') in ('torch','lantern') for t in o.get('equipment',[])):
            for name in tools:
                if any(t.get('prefab')==name and t.get('usable',True) and not t.get('equipped') for t in o.get('equipment',[])):
                    plan['下一步']=dict(type='equip',prefab=name)
                    break
    sow=[v for v in opts if v.get('action')=='farm_sow' and v.get('seed') in SEEDS and bag[v['seed']]>0 and usable(v['seed'])]
    def priority(seed):
        crop=SEEDS[seed]
        if mixed or band in trio:
            return (crop!=band, count[crop]>=trio.get(crop,0), rank(seed))
        if focus:
            return (crop!=focus,rank(seed))
        return (0 if crop in pair else 1 if seed=='seeds' else 2,
                count[crop],rank(seed)) if breeding or paired else rank(seed)
    if paired:
        sow=[r for r in sow if SEEDS[r['seed']] in pair and count[SEEDS[r['seed']]]<4]
    # Establish a first group before reserving stock. Keep four per planted
    # tile, including verified bank stock. A new field can spend its first four.
    bank_viable=sum(v for k,v in bank.items() if usable(k))
    spare_to_sow=plants<4*n or viable+bank_viable>4*n
    if paired:
        spare_to_sow=on_tile<8
    elif breeding and (bag['seeds'] or bank['seeds']) and on_tile < 8:
        spare_to_sow=True
    if mixed or band in trio or focus:
        spare_to_sow = on_tile < 10
    if not spare_to_sow:plan['留种']='保留下茬，不为填满最后几个位置用光种子'
    if not pick and sow and spare_to_sow and tile.get('plants',0)<10:
        pick=min(sow,key=lambda row:priority(row['seed']))
        plan['优先播种']=pick['seed']
    if not pick and n<target and not f.get('plowing'):pick=get('farm_plow')
    if not pick and viable and spare_to_sow and on_tile<10:pick=get('farm_till')
    if not f.get('grid') and breeding and not pick and n and spare_to_sow and viable and not f.get('empty_mounds') and not f.get('hoe_equipped') and not f.get('plowing'):
        if any(t.get('prefab')=='farm_hoe' and t.get('usable',True) for t in o.get('equipment') or ()):
            plan.setdefault('下一步',dict(type='equip',prefab='farm_hoe'))
    if not pick and opts and all('action' not in item for item in opts):pick=opts[0]
    if pick and '下一步' not in plan:plan['下一步']={'type':'farm_plot','plot_id':pick['id']}
    if chest and 'storage' in (o.get('capabilities') or []):
        withdraw=[k for k in bank if usable(k) and (not paired or SEEDS[k] in pair and count[SEEDS[k]]<4)]
        if (viable==0 or paired and not sow) and withdraw and n and plants<8*n and spare_to_sow and not f.get('plowing') and (breeding or f.get('empty_mounds') or f.get('hoe_equipped')):
            k=min(withdraw,key=priority)
            plan['种子交接']=dict(type='withdraw',prefab=k,count=min(4,bank[k]),container_guid=chest['guid'])
        elif not pick and chest.get('free_slots',0)>0:
            for k,v in sorted(bag.items()):
                spare=v if not usable(k) else min(v,viable-4)
                if spare>0:
                    plan['种子交接']=dict(type='deposit',prefab=k,count=min(40,spare),container_guid=chest['guid'])
                    break
    return plan
