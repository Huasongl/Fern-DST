"""Local decisions for Fern. Never invent an action, ingredient or position."""
from collections import Counter
from team_capabilities.food.buddy_fields import field_plan
from team_capabilities.perception.buddy_household import planning_sites
import math
from common.camp_work import SAFE_MEALS, pending_food, seed_snack_limit
from common.game_rules import SAFE_FOOD_PREFABS
from common.gather_chain import PACKS, ground_pack

LIMIT = {'health':.45, 'hunger':.50, 'sanity':.35}
PREP = {'boards','cutstone','transistor','rope','papyrus'}
PORTALS = {'multiplayer_portal','multiplayer_portal_moonrock'}
FIRE = {'campfire','firepit'}
WARM_HATS = {'winterhat','beefalohat','earmuffshat'}
HEAD_ARMOR = {'wathgrithrhat','footballhat'}
STRONG_WEAPONS = {'spear_wathgrithr','hambat','tentaclespike'}
DEFAULT_PEER_NAMES = {'buddy1':'肥鱼','buddy2':'小克','buddy3':'阿吉','buddy4':'小妮'}

def solo_pot_priority(o, household):
    from team_capabilities.runtime.buddy_config import is_wendy_host
    w = o.get("world") or {}
    hh = household or {}
    return (set(hh.get("members") or {}) == {"buddy1"} and hh.get("complete")
            and w.get("world_id") and w["world_id"] == hh.get("world_id")
            and w.get("season") == "autumn" and (w.get("day") or 1) < 15
            and (w.get("remaining_days_in_season",20) or 0) > 6
            and is_wendy_host({"observation":o}, "buddy1"))


def _owned_items(obs):
    if not isinstance(obs,dict):return set()
    b=obs.get('buddy') or {}
    inv=b.get('inventory') or {}
    equip=set()
    for e in (obs.get('equipment') or []):
        if isinstance(e,dict) and e.get('prefab'):equip.add(e['prefab'])
        elif isinstance(e,str) and e:equip.add(e)
    owned={k for k,v in inv.items() if isinstance(v,(int,float)) and v>0} if isinstance(inv,dict) else set()
    return owned|equip

def _member_label(slot,obs,cfg=None,members=None):
    if isinstance(obs,dict):
        live=obs.get('buddy_name') or (obs.get('buddy') or {}).get('name')
        if isinstance(live,str) and live.strip():return live.strip()
    if cfg is not None:
        from team_capabilities.runtime.buddy_config import buddy_name
        name=buddy_name(slot,cfg,members)
        if name and name!=slot:return name
    return DEFAULT_PEER_NAMES.get(slot,str(slot))
def ratios(o):
    b=o.get('buddy') or {}
    return {k:b[k]/b[k+'_max'] for k in LIMIT
            if type(b.get(k)) in (float,int) and type(b.get(k+'_max')) in (float,int)
            and b[k+'_max']>0}

def needs_shelter(actors):
    """A living sleeper in trouble moves the first tent ahead of optional projects."""
    for actor in actors:
        b=actor.get('buddy') or {}
        if b.get('dead') or b.get('prefab')=='wickerbottom':
            continue
        stats=ratios(actor)
        if min(stats.get('sanity',1),stats.get('health',1))<=.45:
            return True
    return False

def reserved(tasks, obs=None):
    out=set()
    for t in tasks:
        if t.get('status') in ('done','failed','expired','cancelled'):continue
        g=t.get('target') or {}
        if obs is not None and g.get('type') == 'cook_meal':
            continue
        if g.get('type') in {'give_owner','give_buddy','deposit','drop_item','drop_item_stack','cook_load','cook_meal'}:
            out.update(g.get('ingredients') or [])
            out.update((g.get('prefab'),g.get('product')))
    if obs is not None:
        bag = (obs.get("buddy") or {}).get("inventory") or {}
        out.update(k for k,n in pending_food(obs,tasks).items() if bag.get(k,0)<=n)
    return out

def seed_allowed(o):
    # One emergency bite, only when even the best non-seed option is unavailable.
    if ratios(o).get('hunger',1)>seed_snack_limit(o):return False
    return not any(f.get('prefab') not in ('seeds','seeds_cooked') and
        f.get('hunger_delta',0)>0 and f.get('health_delta',-1)>=0 and
        f.get('sanity_delta',-1)>=0 and f.get('count',1)>0 for f in (o.get('foods') or []))

def remedy(o,tasks,household=None):
    r=ratios(o)
    need=sorted((k for k in r if r[k]<=LIMIT[k]),key=lambda k:r[k])
    caps=o.get('capabilities') or []
    blocked=reserved(tasks,o)
    if household and need:
        from team_capabilities.survival.buddy_triage import unsafe_carried
        blocked.update(unsafe_carried(o))
    # Use the existing character-specific advice only for genuine crises.
    # Keep the prior hunger-first choice during starvation.
    if household and ("health" in need or "sanity" in need) and r.get("hunger",0)>.15:
        from team_capabilities.survival.buddy_sanity_health import evaluate_medical_and_sanity
        from team_capabilities.survival.buddy_triage import triage
        medical=evaluate_medical_and_sanity(o,household=household)
        immediate=triage(o,tasks,medical)
        if immediate:return immediate
        # Retain only confirmed doses in the legacy fallback during triage.
        inv=(o.get("buddy") or {}).get("inventory") or {}
        if isinstance(inv,dict):
            for item in (o.get("healers") or []):
                if not inv.get(item.get("prefab")):blocked.add(item.get("prefab"))
    for k in need:
        if k=='health' and 'heal' in caps:
            for h in o.get('healers') or []:
                if h.get('health_delta',0)>0 and h.get('prefab') and h['prefab'] not in blocked:
                    return dict(type='heal',prefab=h['prefab'],count=1)
        if 'eat' not in caps:continue
        candidates=[]
        for f in o.get('foods') or []:
            name=f.get('prefab')
            if name in ('seeds','seeds_cooked') and not seed_allowed(o):continue
            if name in blocked or name not in set(SAFE_FOOD_PREFABS)|SAFE_MEALS|{'meat_dried','smallmeat_dried','cactus_meat_cooked','cookedgreen_cap','potato_cooked','tomato','tomato_cooked','corn','corn_cooked','pumpkin','pumpkin_cooked','eggplant_cooked','dragonfruit','dragonfruit_cooked','watermelon','watermelon_cooked','asparagus_cooked'}:continue
            if f.get('count',1)<1 or not all(isinstance(f.get(i+'_delta'),(int,float)) and f[i+'_delta']>=0 for i in LIMIT):continue
            if f[k+'_delta']>0:candidates.append(f)
        if candidates:
            if k=='hunger':
                b=o.get('buddy') or {}
                deficit=max(0.0,b.get('hunger_max',0)-b.get('hunger',0))
                fit=[f for f in candidates if f['hunger_delta']<=deficit]
                near=[f for f in candidates if f['hunger_delta']<=deficit+12.5]
                if fit:f=max(fit,key=lambda f:(f['hunger_delta'],sum(f[j+'_delta'] for j in need)))
                elif near:f=min(near,key=lambda f:(f['hunger_delta'],-sum(f[j+'_delta'] for j in need)))
                else:f=min(candidates,key=lambda f:(f['hunger_delta'],-sum(f[j+'_delta'] for j in need)))
            else:
                f=max(candidates,key=lambda f:(f[k+'_delta'],sum(f[j+'_delta'] for j in need)))
            return dict(type='eat',prefab=f['prefab'],count=1)

def menu(o,tasks):
    work=o.get('camp_work') or {}
    if not work.get('available') or 'cook_meal' not in (o.get('capabilities') or []):return {}
    inv=Counter(o['buddy'].get('inventory') or {})
    inv -= pending_food(o,tasks)
    for name in reserved(tasks,o):inv.pop(name,None)
    pots={b['id'] for b in (o.get('places') or {}).get('buildings',[]) if b.get('prefab')=='cookpot' and b.get('status')=='observed'}
    pot=next((p for p in work.get('fixtures',[]) if p.get('building_id') in pots and p.get('contents_known') and not p.get('items') and p.get('phase') in ('open','closed')),None)
    if not pot:return {}
    from team_capabilities.food.meal_value import meal_rank
    from common.camp_work import validate_target
    opts=[]
    for m in work.get('meals') or []:
        prod,items=m['product'],m['ingredients']
        # Do not turn four nutritious carrots into a lower-yield vegetable dish.
        if prod=='ratatouille':continue
        if prod not in SAFE_MEALS or prod=='taffy' or len(items)!=4:continue
        missing=Counter(items)-inv
        if missing["ice"] or missing["tomato"]:
            continue
        try:
            validate_target(dict(type="cook_meal",building_id=pot["building_id"],product=prod,ingredients=items))
        except ValueError:
            continue
        n=sum(missing.values())
        rank=meal_rank(prod,items,o["buddy"],missing=n)
        if rank is not None:
            opts.append((n,rank,prod,items,dict(missing)))
    if not opts:return {}
    n,_,prod,items,missing=min(opts)
    if n:return {'候选菜':prod,'还缺':missing}
    return {'可做':dict(type='cook_meal',building_id=pot['building_id'],product=prod,ingredients=items)}

def materials(recipe,recipes,stock):
    return material_balance(recipe, recipes, stock)[0]

def material_balance(recipe,recipes,stock):
    """Return missing and unused stock from one shared bill of materials."""
    have=Counter(stock)
    need=Counter()
    def use(item,n,depth):
        used=min(n,have[item])
        have[item]-=used
        n-=used
        if n<=0:return
        r=recipes.get(item) or {}
        if depth>0 and item in PREP and r.get('supported') and r.get('ingredients'):
            for ing in r['ingredients']:
                use(ing['prefab'],ing['count']*math.ceil(n/max(1,r.get('output_count',1))),depth-1)
        else:need[item]+=n
    if not recipe.get('buffered'):
        for ing in recipe.get('ingredients') or []:use(ing['prefab'],ing['count'],3)
    return need, +have

def base_plan(o,other,board,portal=None,*,budget=None,peer_budget=None,skip=(),all_peers=None,household=None,world_map=None):
    from team_capabilities.camp.buddy_foundation import ANCHORS, camp_anchor, evaluate_camp_site
    places=o.get('places') or {}
    b=o.get('buddy') or {}
    home=places.get('home') or {}
    world=o.get('world') or {}
    day=world.get('day') if isinstance(world.get('day'),(int,float)) else 1
    rem=world.get('remaining_days_in_season') if isinstance(world.get('remaining_days_in_season'),(int,float)) else 20
    late=world.get('season')=='winter' or (world.get('season')=='autumn' and (rem<=6 or day>=15))
    center=camp_anchor(o,household,portal)
    if not center:return {'选址':'先找出生门地标，顺路备木、金、石，未确认坐标不要放置'}
    x,z=center['x'],center['z']
    status={'家附近':[x,z]}
    nearby_list=[p for p in planning_sites(o,household)
                 if all(isinstance(p.get(k),(int,float)) for k in ('x','z'))
                 and math.hypot(p['x']-x,p['z']-z)<=14]
    nearby={p['prefab']:p for p in sorted(nearby_list,key=lambda i:i.get('status')=='observed')}
    observed_counts=Counter(p['prefab'] for p in nearby_list if p.get('status')=='observed')
    nearby_counts=Counter(p['prefab'] for p in nearby_list)
    all_labs=[p for p in planning_sites(o,household)
              if p.get('prefab') in ('researchlab','researchlab2')
              and p.get('status') in ('observed','unconfirmed')
              and p.get('id') and all(isinstance(p.get(k),(int,float)) for k in ('x','z'))]
    if all_labs:
        lab_desc='、'.join(
            f"{p['prefab']}({p['id']} @ [{round(p['x'],1)},{round(p['z'],1)}])"
            for p in all_labs[:3]
        )
        status['已有科技']=f"已建有{lab_desc}；解锁配方优先用 visit_building 回去使用，除非确需建分基地，否则不必重复建造"
    if not home:
        anchor=next((nearby[p] for p in ('researchlab','researchlab2','firepit','treasurechest')
                     if p in nearby and nearby[p].get('status')=='observed' and nearby[p].get('id')),None)
        if anchor and 'home' in (o.get('capabilities') or []):
            status['先设家']={'type':'set_home','anchor_id':anchor['id']}
        elif center.get('prefab') in ANCHORS:
            status['回营设家']={
                '建筑':center['prefab'],
                'id':center.get('id'),
                '坐标':[round(x,1),round(z,1)],
                '说明':'野外已有常驻建筑，可认作营地中心；返回核实后直接 set_home，勿重复建第二台',
            }
        else:
            site_eval=evaluate_camp_site(o,portal=portal,world_map=world_map)
            if site_eval:
                status['选址评估']=site_eval
    recipes=o.get('recipes') or {}
    inv=b.get('inventory') or {}
    peer=(other.get('buddy') or {}).get('inventory') or {} if isinstance(other,dict) else {}
    alive_peers=[]
    if all_peers is None:
        if isinstance(other,dict) and other and not (other.get('buddy') or {}).get('dead'):
            alive_peers.append(('buddy1',_member_label('buddy1',other),other))
    elif isinstance(all_peers,dict):
        for slot,raw_peer in all_peers.items():
            pobs=raw_peer.get('observation') if isinstance(raw_peer,dict) and isinstance(raw_peer.get('observation'),dict) else raw_peer
            if isinstance(pobs,dict) and pobs and not (pobs.get('buddy') or {}).get('dead'):
                alive_peers.append((slot,_member_label(slot,pobs),pobs))
    team_size=1+len(alive_peers)
    missing_heatrock_peers=[(slot,label) for slot,label,pobs in alive_peers if 'heatrock' not in _owned_items(pobs)]
    missing_warmhat_peers=[(slot,label) for slot,label,pobs in alive_peers if not (_owned_items(pobs)&WARM_HATS)]
    struct_caps={'cookpot':2,'meatrack':3} if team_size>=3 else {}
    field=o.get('farm') or {}
    growing=field_plan(o,other)
    if growing:status['种植计划']=growing
    equip={e.get('prefab') for e in (o.get('equipment') or []) if e.get('equipped')}
    plan=['researchlab','shovel','farm','cookpot','researchlab2','tent','treasurechest','meatrack','heatrock','winterhat']
    # Healthy crews preparing for winter must keep silk for warm clothing.
    if late or (world.get('season')=='autumn' and rem<=10):
        plan.remove('tent')
        plan.append('tent')
    if team_size>=3:
        if nearby_counts['cookpot']==1:
            plan.remove('cookpot')
            plan.insert(plan.index('researchlab2')+1,'cookpot')
        if 'researchlab2' in nearby and day>=6:
            plan.insert(plan.index('meatrack'),'birdcage')
    any_peer_gears=peer.get('gears',0)>0 or any(
        ((pobs.get('buddy') or {}).get('inventory') or {}).get('gears',0)>0 for _,_,pobs in alive_peers
    )
    if inv.get('gears',0)>0 or any_peer_gears:
        plan.insert(plan.index('meatrack'),'icebox')
    status['外出装备']='平时背背包，优先头盔。木甲仅在缺头盔且确需战斗时考虑，勿为穿甲扔下背包。'
    solo = solo_pot_priority(o, household)
    trio_kitchen = (not late and team_size == 3 and world.get("season") == "autumn"
                    and {b.get("prefab"), *((p.get("buddy") or {}).get("prefab") for _,_,p in alive_peers)}
                    == {"wickerbottom", "wendy", "wathgrithr"})
    first_pot = (solo or trio_kitchen) and 'cookpot' not in nearby and bool({'researchlab','researchlab2'} & nearby.keys())
    if not _owned_items(o) & PACKS:
        if solo and ground_pack(o):
            status['外出装备']='背包已落地，安全时先脱下木甲，捡回背包并确认穿戴，不要重做。'
        else:
            plan.insert(plan.index('shovel'),'backpack')
    if not _owned_items(o) & HEAD_ARMOR and inv.get('pigskin') and b.get('prefab')!='wathgrithr':
        plan.insert(plan.index('meatrack'),'footballhat')
    if day>=6 or o.get('enemies'):
        if 'spear' not in equip and 'hambat' not in equip and not inv.get('spear') and not inv.get('hambat'):
            plan.insert(plan.index('meatrack'),'spear')
    if home and 'has_field' in field and not field.get('plowing'):
        if not field['has_field'] or growing['目标田块']>growing['当前田块']:plan.insert(2,'farm_plow_item')
        elif field.get('need_hoe') or (not field.get('grid') and not field.get('empty_mounds') and field.get('plants',0)<9*growing['当前田块']):plan.insert(2,'farm_hoe')
        if field.get('dry') and 'premiumwateringcan' not in equip and not inv.get('premiumwateringcan'):plan.insert(2,'wateringcan')
    if field.get('need_hammer'):plan.insert(1,'hammer')
    if late:plan=['firepit','researchlab','researchlab2','heatrock','earmuffshat','winterhat','sewing_kit']+plan
    if not late and 'tent' not in nearby and needs_shelter([o,*(a for _,_,a in alive_peers)]):
        plan=[n for n in plan if n not in ('researchlab2','tent')]
        start=plan.index('researchlab')+1
        plan[start:start]=['researchlab2','tent']
        status['恢复理智']='二本后优先首顶帐篷，集中6蛛丝、4树枝和3绳，保留照明草'
    from team_capabilities.survival.buddy_fire import emergency, ready_pit
    free=inv if budget is None else budget
    plan.insert(0 if late or ready_pit(o,free) else 1,'firepit')
    if first_pot and 'cookpot' in plan:
        plan.remove('cookpot')
        plan.insert(plan.index('firepit')+1,'cookpot')
    if emergency(o,nearby,free):
        plan.insert(0,'campfire')
    active={t['target'].get('prefab') for t in board if t.get('status') in ('in_progress','ready','maintaining') and t.get('target',{}).get('type')=='structure'}
    options=[]
    for idx,name in enumerate(dict.fromkeys(plan)):
        if name=='farm':
            if growing.get('下一步'):
                status['农田']=growing['下一步']
            elif growing.get('种子交接'):
                status['农田']=growing['种子交接']
            elif growing.get('补工具'):status['农田']='白天安全时备好并装备'+growing['补工具'][0]
            elif growing.get('水源'):status['农田']=growing['水源']
            elif growing.get('留种'):status['农田']=growing['留种']
            elif field.get('site_blocked'):status['农田']='此处没有合法空地，白天沿家边换一侧复查，暂时做移栽或备餐，不重造机器'
            elif field.get('plowing'):status['农田']='机器已放，待确认农田，先做别的'
            elif field.get('has_field'):
                status['农田']='备种子，缺土堆先装备锄头，近家查农田'
            elif 'has_field' in field:status['农田']='准备园艺耕作机，在家附近寻找可开垦空地'
            else:status['农田']='先移栽，确认家园和当前可用农田能力'
            continue
        for_peer_winter=False
        winter_missing_peers=[]
        if late and name=='heatrock' and missing_heatrock_peers and int(inv.get('heatrock',0))<1+len(missing_heatrock_peers):
            for_peer_winter=int(inv.get('heatrock',0))>=1
            if for_peer_winter:winter_missing_peers=missing_heatrock_peers
        elif late and name in ('winterhat','earmuffshat') and missing_warmhat_peers:
            owned_warm=sum(int(inv.get(h,0)) for h in WARM_HATS)+sum(1 for h in WARM_HATS if h in equip)
            if owned_warm<1+len(missing_warmhat_peers):
                for_peer_winter=owned_warm>=1
                if for_peer_winter:winter_missing_peers=missing_warmhat_peers
        cap=struct_caps.get(name,1)
        if not for_peer_winter:
            if name in equip or name in skip:continue
            if name in active:
                status['已安排']=name
                continue
            if name in nearby:
                if observed_counts[name]==nearby_counts[name] and nearby_counts[name]<cap:
                    pass
                else:
                    if observed_counts[name]<cap or (cap==1 and nearby[name]['status']=='unconfirmed'):
                        status.setdefault('待核实',[]).append(name)
                    continue
            if inv.get(name) or (name=='researchlab' and 'researchlab2' in nearby):continue
        else:
            if name in skip:continue
        r=recipes.get(name)
        if not r or not r.get('supported') or r.get('product')!=name:continue
        needed=materials(r,recipes,inv if budget is None else budget)
        offer={k:min(n,peer.get(k,0)-{'cutgrass':5,'twigs':2,'log':2}.get(k,0)) for k,n in needed.items()}
        if peer_budget is not None:
            offer={k:min(n,peer_budget.get(k,0)) for k,n in needed.items()}
        offer={k:v for k,v in offer.items() if v>0}
        missing=needed-Counter(offer)
        rare=bool(set(missing)&{'charcoal','silk','gears','beefalowool','rabbit','transistor'})
        locked=r.get('reason')=='technology_or_unlock_required'
        opt={'项目':name,'小克还缺':dict(needed),'肥鱼可交接上限':offer,'仍需采集':dict(missing)}
        if for_peer_winter:
            names='、'.join(label for _,label in winter_missing_peers)
            opt['全队备冬']=f'为队友({names})补造，做成后 give_buddy 交接'
            if len(winter_missing_peers)==1:
                opt['双人备冬']=f'为队友{names}补造第2份，做成后通过 give_buddy 交接'
        if cap>1 and nearby_counts[name]>=1:
            opt['多人扩建']=f'{team_size}人小队扩建第{nearby_counts[name]+1}座(目标{cap}座)'
        if locked:opt['科技']='先到合适的科技站或补前置'
        if first_pot and name == 'cookpot' and 'charcoal' in missing:
            rare = False
            opt['提示']='优先捡炭、砍焦树。缺炭就带斧和火把找林地，点火由本地检查，按入包量续做。'
        elif rare:opt['提示']='仅采安全可得材料，木炭只捡或砍已烧焦的树，缺料暂缓'
        if r.get('ready') and (budget is None or not needed):
            if r.get('placement') and 'place' in o.get('capabilities',[]):
                pos=b.get('position') or {}
                if math.hypot(pos.get('x',1e6)-x,pos.get('z',1e6)-z)<=10:
                    opt['候选动作']=dict(type='structure',recipe_id=name,prefab=name,x=x,z=z,radius=6)
                else:opt['提示']='先安全返回选址点，不能远程建造'
            elif not r.get('placement'):
                target_count=(int(inv.get(name,0))+1) if for_peer_winter else 1
                opt['候选动作']=dict(type='inventory',prefab=name,recipe_id=name,count=target_count)
        options.append((int(rare or locked),idx,opt))
    status['按序推进']= [op for _,_,op in sorted(options)[:3]]
    status['暂缓']=[op['项目'] for delay,_,op in options if delay][:5]
    free_slots=b.get('free_slots')
    if isinstance(free_slots,int) and free_slots<=1 and all(isinstance(p.get(k),(int,float)) for p in (b.get('position') or {}, center) for k in ('x','z')) and math.hypot(b['position']['x']-x,b['position']['z']-z)<=12:
        status['满包整理']='保留金子、背包、施工原料、照明与当前工具。富余材料优先存箱，必要时在营地放下低价值杂物。'
    return status

def _production(row,peer,key,peer_key,hh,jobs):
    # Imported here because the pure production module reuses materials() above.
    from team_capabilities.camp.production_rules import evaluate_production
    own=hh['members'][key]
    obs=row['observation']
    budget=own['available']
    held=Counter((obs.get('buddy') or {}).get('inventory') or {})-Counter(budget)
    # Native readiness covers physical inventory. It cannot see existing promises.
    recipes=obs.get('recipes') or {}
    adjusted={k:({**v,'ready':False} if v.get('ready') and materials(v,recipes,budget) else v)
              for k,v in recipes.items()}
    plan=evaluate_production({**obs,'recipes':adjusted},peer,board=jobs,portal=row.get('camp_portal'),
                             committed_manager=held,household=hh,manager_slot=key,peer_slot=peer_key)
    candidates=plan['next_actions']
    denied=plan['deferred']+plan['blocked']
    skip={x['id'] for x in plan['nodes'] if x['status'] not in ('ready','needs_materials')}
    causes=[x for x in denied if x['reason']!='recipe_unavailable_or_unqueried']
    # Multiple alternatives may compete for a single stack. Expose only one
    # concrete request. Re-evaluate remaining candidates after delivery.
    supply=next((n for n in candidates['forager'] if n.get('kind')=='supply'),None)
    options=[]
    for n in candidates['camp_manager']:
        item={k:n[k] for k in ('id','status','candidate_action') if n.get(k)}
        if item['status']=='needs_materials':
            item.pop('candidate_action',None)
            item['本人缺料']=n.get('missing_materials',{})
        options.append(item)
    diag=plan['diagnostics']
    brief={'可选一步':options,'暂缓及恢复':causes[:4],'备冬':plan['winter_prep']}
    obs_world=obs.get('world') or {}
    if plan['winter_prep'] or obs_world.get('season')=='spring':
        from team_capabilities.survival.buddy_winter import evaluate_winter_plan
        season=evaluate_winter_plan(obs,peer,household=hh,manager_slot=key,peer_slot=peer_key,
                                    peer_disconnected=not bool(peer))
        brief['季节协作']={'阶段':season['phase'],'停止远移栽':season['stop_far_transplant'],
                          '建议半径':season['forage_radius_limit'],'单人补位':bool(season['solo_mode'])}
    if (obs.get('farm') or {}).get('has_field'):
        from team_capabilities.survival.buddy_harvest import evaluate_harvest_cycle
        cycle=evaluate_harvest_cycle(obs,peer,household=hh)
        # This is context, not a second kitchen dispatcher. Keep live pot ownership checks.
        brief['收种参考']={'阶段':cycle['stage_label'],'原因':cycle['reason'],'复查':cycle['recovery']}
    if plan['winter_prep']:
        winter=diag['winter']
        brief['过冬核对']={'存活人数':winter['alive_buddies'],'口粮可撑天数':winter['food_days_remaining'],
                        '随身安全饱食收益':winter['total_hunger_points'] if hh['complete'] else None,
                        '燃料缺口':winter['fuel_shortages'],'保暖缺口':winter['missing_gear'],
                        '已见石火坑':winter['has_firepit']}
    for k in ('seeding','watering','nutrients'):
        item=diag[k]
        brief[k]={field:item[field] for field in ('status','block_reason','resume_condition') if item.get(field)}
    if diag['nutrients'].get('status')=='deficient':
        brief['缺肥来源']=[{k:m[k] for k in ('label','sources','peer_owned','safety_note') if k in m}
                         for m in diag['nutrients'].get('missing',[])][:3]
    busy=any(j['kind'] not in ('follow','stay','stay_home') for j in hh['members'].get(peer_key,{}).get('jobs',()))
    if supply and peer and peer_key not in hh['alerts'] and not hh['transfers'] and not busy:
        brief['候选补给（先核实，非派工）']=supply
    return brief,skip


def camp_under_threat(o):
    home=(o.get("places") or {}).get("home") or {}
    if not all(isinstance(home.get(k),(int,float)) for k in ("x","z")):return False
    hounds={e["guid"] for e in o.get("enemies") or ()
            if e.get("guid") and e.get("prefab") in ("hound","icehound","firehound","mutatedhound")
            and e.get("hostile") and all(isinstance(e.get(k),(int,float)) for k in ("x","z"))
            and math.hypot(e["x"]-home["x"],e["z"]-home["z"])<=18}
    return len(hounds)>=2


def notes(ctx):
    from team_capabilities.runtime.buddy_config import camp_manager_slots, combat_scout_slots, forager_slots, load_config, transplanter_slots
    from team_capabilities.runtime.buddy_config import for_roster
    cfg=for_roster(load_config(),ctx["members"])
    managers=set(camp_manager_slots(cfg))
    foragers=forager_slots(cfg)
    transplanter_order=transplanter_slots(cfg)
    scout_order=combat_scout_slots(cfg)
    transplanters=set(transplanter_order)
    scouts=set(scout_order)
    result={}
    supply_requests={}
    roster=ctx['members']
    from team_capabilities.camp.buddy_supply import save_first_gold
    initial_gold=any(save_first_gold(row.get("observation") or {},(row.get("household") or {}).get("members",{}))
                     for row in roster.values())
    alive_roster={s:r for s,r in roster.items() if not ((r.get('observation') or {}).get('buddy') or {}).get('dead')}
    alive_count=len(alive_roster)
    has_alive_wathgrithr=any(
        ((r.get('observation') or {}).get('buddy') or {}).get('prefab')=='wathgrithr'
        for r in alive_roster.values()
    )
    from team_capabilities.perception.buddy_experience import reference
    world_ids={((r.get('observation') or {}).get('world') or {}).get('world_id') for r in roster.values()}
    current=next(iter(world_ids)) if len(world_ids)==1 else None
    for key,row in roster.items():
        o=row.get('observation') or {}
        if (o.get('buddy') or {}).get('dead'):continue
        r=ratios(o)
        jobs=(row.get('current_task_board') or {}).get('tasks') or []
        info={'百分比':{k:round(v*100) for k,v in r.items()},'警戒':[k for k in r if r[k]<=LIMIT[k]]}
        if camp_under_threat(o) and (o.get('buddy') or {}).get('prefab')!='wathgrithr':
            info['营地受围']='不要原路折返、交接或捡包，避开犬群找有光热源；安全后再恢复。无甲低血不接战，别引向队友。'
        if row.get('review_reason')=='repeated_enemy_targeting' or any(
                t.get('blocked_reason')=='repeated_enemy_targeting' for t in jobs):
            info['路线受阻']='同一任务已连续遇袭，换安全来源或方向，别重复派往原处。'
        if (o.get('buddy') or {}).get('prefab')=="wendy" and has_alive_wathgrithr:
            info["掩护备料"]="阿比盖尔防守、清近处普通蜘蛛，留巢。安全后拾蛛丝，近处交小妮凑6丝搭帐篷。"
        bed=(row.get("household") or {}).get("tent_assignments",{}).get(key)
        trade=(row.get('household') or {}).get('camp_exchange',{}).get(key)
        if trade:info['营地换料']=trade
        if bed:
            info["帐篷休息"]={"target_guid":bed,"建议":"安全饱食时优先睡分配的帐篷回血回理智，无需先做料理。"}
        info['普通种子只可应急吃一颗']=seed_allowed(o)
        info['口粮优先级']='第1-2天可顺手拔胡萝卜应急；第3天起勿专程远搜胡萝卜(生/熟均仅+12.5饱食，性价比低)。优先捡大肉和蛙腿，蛙腿配3浆果做肉丸。高脚鸟蛋要另查巢和实际入包，按本轮四格配方做苏格兰高鸟蛋。'
        if (o.get('buddy') or {}).get('prefab')=='wendy':
            info['高脚鸟与矿区协同']='矿区金矿旁常见落单高脚鸟，温蒂带阿比盖尔扛伤增伤(持长矛或斧/镐)可直接击杀，捡大肉、另查鸟巢，又清出金矿安全采矿，不必一味绕行。'
        inv_now = (o.get('buddy') or {}).get('inventory') or {}
        slots_left = (o.get('buddy') or {}).get('free_slots')
        if not isinstance(slots_left, int):
            slots_left = max(0, 15 - max(len(inv_now), len((o.get('buddy') or {}).get('items') or ())))
        if slots_left <= 2 or int(inv_now.get('petals') or 0) > 0:
            info['背包腾格']='计入背包空位。余料优先按权限存公箱，农田及田边禁丢物。无骨灰罐或花环需求可吃零散花瓣。野外满包才丢低价值杂物，别马上捡回。'
        aid=remedy(o,jobs,row.get("household"))
        if aid:info['自救']=aid
        hh=row.get('household') or {}
        if not current or current!=hh.get('world_id') or key not in hh.get('members',{}):
            hh={}
        if hh:
            from team_capabilities.perception.buddy_household import advice
            if len(roster) == 1 and key == "buddy1" and not info["警戒"]:
                from team_capabilities.camp.solo_kitchen import pot_reminder
                reminder = pot_reminder(row)
                if reminder:
                    info["起锅备料"] = reminder
            info['家庭经营']=advice(hh,key)
            if row.get("_lab_progress"):
                info['一本进度']=row["_lab_progress"]
            if row.get("_lab_hold"):
                info['一本预留']=row["_lab_hold"]
            if hh.get("hound_field"):
                info["营地犬牙陷阱"]=hh["hound_field"]
            reserve=hh.get('stockpile') or {}
            if reserve:
                info['基础储备']=reserve
                if (key in foragers or key in transplanters) and not hh.get('alerts'):
                    from team_capabilities.camp.buddy_supply import reserve_hint
                    opportunity=reserve_hint(row,key)
                    if opportunity:info['闲时备货']=opportunity
        if key in transplanters:
            winona_note='保持饱食>50维持2倍速建造；冬帽/暖石/雨具掉耐久优先用低成本胶带(sewing_tape: 1蛛丝+3草)修复'
            try:
                from team_capabilities.food.buddy_transplant_planner import evaluate_transplant_plan
                tp=evaluate_transplant_plan(o,team_size=alive_count)
                tp_brief={
                    '职责':'专职移栽草/树苗/浆果丛并施肥、营地造林砍木、挖矿备燃料与外围基建',
                    '阶段':tp.get('stage'),
                    '是否可用铲子':tp.get('has_usable_shovel'),
                    '目标上限':tp.get('targets'),
                    '建议动作':(tp.get('recommended_actions') or tp.get('actions') or [])[:2],
                }
                if tp.get('block_reason') or tp.get('season_block_reason'):
                    tp_brief['暂缓']=tp.get('block_reason') or tp.get('season_block_reason')
                if tp.get('fertilizer_gap'):
                    tp_brief['缺肥']=tp['fertilizer_gap']
                if (o.get('buddy') or {}).get('prefab')=='winona':
                    tp_brief['女工特性']=winona_note
                info['移栽与基建分工']=tp_brief
            except Exception:
                tp_brief={'职责':'专职移栽草/树苗/浆果丛并施肥、砍树挖矿囤燃料'}
                if (o.get('buddy') or {}).get('prefab')=='winona':
                    tp_brief['女工特性']=winona_note
                info['移栽与基建分工']=tp_brief
        if key in scouts:
            scout_brief={
                '职责':'护卫清蜘蛛/猎犬、收集蛛丝/腺体/狗牙与稀缺生态区远采，外围护航并交接余料给小克',
            }
            if (o.get('buddy') or {}).get('prefab')=='wathgrithr':
                scout_brief['饮食限制']='女武神仅吃肉类与肉蛋料理(肉丸/饺子/培根煎蛋/肉干/熟肉)，勿为自己采浆果萝卜当口粮，顺路可带回给小克入锅'
                own_items=_owned_items(o)
                own_inv=(o.get('buddy') or {}).get('inventory') or {}
                own_recipes=o.get('recipes') or {}
                own_caps=set(o.get('capabilities') or ())
                has_battle_spear='spear_wathgrithr' in own_items
                has_battle_hat='wathgrithrhat' in own_items
                scout_brief["职责"]="兼任猎人和护卫。猎犬来袭先拦截，平时自己备战、猎肉，队友供肉兜底。"
                scout_brief["前期猎肉路线"]="备光后做镐找金矿，先战斗长矛(spear_wathgrithr)，再战斗头盔。装备齐全可在矿区外围引高脚鸟，先捡肉再取无守卫的蛋。比较全程收益，少量青蛙顺手打、猎普通蜘蛛取丝和锅料，大群交阿比盖尔。空闲再做草陷阱(trap)。"
                scout_brief["战后休养"]="优先复用帐篷，缺帐篷再收6丝4枝3绳，靠近炼金引擎搭建。安全且饱食≥60%、可回血≥10点时黄昏或有光夜间睡。"
                if not has_battle_hat or not has_battle_spear:
                    rid="wathgrithrhat" if has_battle_spear else "spear_wathgrithr"
                    missing=dict(goldnugget=2,rocks=2) if has_battle_spear else dict(goldnugget=2,twigs=2,flint=2)
                    if initial_gold:missing["goldnugget"]+=1
                    scout_brief["备战缺料"]={k:v-int(own_inv.get(k,0) or 0) for k,v in missing.items() if v>int(own_inv.get(k,0) or 0)}
                    scout_brief["女武神自造神装"]="先0科技战斗长矛(spear_wathgrithr)，有矛再造战斗头盔(wathgrithrhat)。缺燧石先找燧石，别把矛的金用在头盔上。"
                    if initial_gold:
                        scout_brief["女武神自造神装"]+="留首金给小克开一本，余金再做装备。"
                    if ((not initial_gold or int(own_inv.get("goldnugget",0) or 0)>=3)
                            and (own_recipes.get(rid) or {}).get("ready") and "craft" in own_caps):
                        scout_brief["自造神装候选"]=dict(type="inventory",prefab=rid,recipe_id=rid,count=1)
                else:
                    scout_brief["女武神自造神装"]="矛盔已齐，白天血量至少65%时可逐只猎普通蛙或猎一两只普通蜘蛛。白天核对退路和往返消耗，可选两三只高脚鸟的外围目标，错峰躲啄，有其他敌种就撤、不拆巢。先捡肉再取无守卫的蛋，怪物肉只入锅。"
                    if int(own_inv.get("trap",0) or 0)>=1:
                        scout_brief["草陷阱用法"]="白天或黄昏尽早用 deploy_structure_item 把 trap 放到实测空兔洞坐标，放完继续原任务，不守洞。"
                missing_hat=[]
                missing_weapon=[]
                for tslot,trow in alive_roster.items():
                    if tslot==key:continue
                    tobs=trow.get('observation') or {}
                    towned=_owned_items(tobs)
                    tname=_member_label(tslot,tobs,cfg,roster)
                    if not (towned&HEAD_ARMOR):
                        missing_hat.append(tname)
                    if not (towned&STRONG_WEAPONS):
                        missing_weapon.append(tname)
                gear_parts=[]
                if missing_hat:
                    gear_parts.append('缺头盔:'+'、'.join(missing_hat))
                if missing_weapon:
                    gear_parts.append('缺武器:'+'、'.join(missing_weapon))
                if gear_parts:
                    scout_brief['全队神装供给']=(
                        '自身矛盔与帐篷齐备且空闲才为队友造战斗头盔(wathgrithrhat)与战斗长矛(spear_wathgrithr)并用 give_buddy 交接'
                        f"（{'；'.join(gear_parts)}）"
                    )
            info['护卫与远采分工']=scout_brief
        # Early-game multi-buddy orthogonal fan-out (Day 1 for all, Days 2-4 for non-managers):
        # on Day 2+ without a home, keep manager (buddy2) focused on camp sprint instead of wandering north.
        world=o.get('world') or {}
        day_num=world.get('day') if isinstance(world.get('day'),(int,float)) else 1
        places=o.get('places') or {}
        home_mark=places.get('home') or {}
        # The portal alone is a rendezvous, not a built camp.
        # Any already-built permanent firepit/lab in the world counts as a camp anchor
        # even if placed away from the portal before set_home ran.
        portal_home=home_mark.get('prefab') in PORTALS
        built_anchor=any(
            v.get('prefab') in ('firepit','researchlab','researchlab2')
            and v.get('status') in ('observed','unconfirmed')
            for v in planning_sites(o,row.get('household')))
        has_home=(bool(home_mark) and (not portal_home or built_anchor)) or built_anchor
        if (len(roster)>=2 and world.get('phase')=='day' and not info['警戒']
                and (not has_home or day_num<=4)):
            if key in managers and row.get("_lab_progress") and day_num>=2:
                info['建家冲刺']='优先凑齐1金4石4木立科学机器(researchlab)，按一本进度补料，已有补石人时勿重复派单。石火坑用余料，紧急取暖照明优先。'
            elif key in managers and portal_home and day_num>=2:
                info['建家冲刺']=('守出生门家园，补齐缺少的石火坑、科技与储粮，不重复建设' if has_home else
                    '出生门只是回营点。凑1金4石4木立科学机器(researchlab)或12石2木立石火坑(firepit)，门旁留路，保留原家，不再远行探图')
            elif key in managers and not has_home and day_num>=2:
                info['建家冲刺']='第2-4天优先在出生门旁凑齐1金4石4木立科学机器(researchlab)或12石2木立石火坑(firepit)并立即 set_home 设家，勿再远行探图'
            else:
                cardinal={'buddy1':('east','东','顺路觅食与探出生门/浆果萝卜'),
                          'buddy2':('north','北','探营地空地/金矿并准备立一本与石火坑'),
                          'buddy3':('west','西','探草/树苗/林地与石矿，标记移栽源'),
                          'buddy4':('south','南','营地南侧近处取金石和燧石，备战后守营')}
                if key in cardinal:
                    eng_dir,zh_dir,focus_text=cardinal[key]
                    fan_out={'专属方向':zh_dir,'direction':eng_dir,'探图重点':'分区顺收，优先首金开一本。秋季安全有足够火把和口粮可野外过夜，取到首金交小克，营地相遇再换料。'+focus_text}
                    if 'search' in (o.get('capabilities') or []) and (o.get('buddy') or {}).get('prefab')!='wathgrithr':
                        fan_out['候选动作']={'type':'explore','direction':eng_dir,'cells':6}
                    info['前期分向探图']=fan_out
        if key in managers:
            peer_key=next((s for s in foragers if s in roster and s!=key),None)
            def _healthy_peer(slot):
                if not slot or slot==key or slot not in roster:
                    return False
                pobs=(roster[slot].get('observation') or {})
                if (pobs.get('buddy') or {}).get('dead'):
                    return False
                if hh and slot in hh.get('alerts',{}):
                    return False
                if hh and hh.get('members') and not hh['members'].get(slot,{}).get('verified'):
                    return False
                return True
            if not _healthy_peer(peer_key):
                fallback=next((s for s in (*foragers,*transplanter_order,*scout_order) if _healthy_peer(s)),None)
                if fallback:
                    peer_key=fallback
            peer=(roster.get(peer_key) or {}).get('observation') or {}
            if not current or (peer.get('buddy') or {}).get('dead'):
                peer={}
            if hh:
                from team_capabilities.food.buddy_kitchen import kitchen_hint
                info['备餐']=kitchen_hint(row)
                from team_capabilities.camp.buddy_warehouse import warehouse_hint
                warehouse=warehouse_hint(row,key)
                if warehouse:info['营地仓储']=warehouse
            else:
                info['备餐']=menu(o,jobs)
            if has_alive_wathgrithr:
                prep_note=dict(info['备餐']) if isinstance(info.get('备餐'),dict) else {}
                prep_note['女武神肉食优先']='队内有女武神小妮(只吃肉/肉蛋料理)，有肉优先做肉丸/饺子/培根煎蛋并留份交接'
                info['备餐']=prep_note
            own=hh.get('members',{}).get(key,{})
            friend=hh.get('members',{}).get(peer_key,{})
            skip=set()
            if hh and not friend.get('verified'):
                peer={}
            if hh and (key in hh['alerts'] or not own['verified']):
                info['建家']={'暂缓原因':hh['next'][key]}
            else:
                if hh:
                    from team_capabilities.camp.buddy_foundation import foundation_hint
                    from team_capabilities.survival.buddy_fire import fire_hint
                    heat=fire_hint(row,key)
                    if heat:info['营地火源']=heat
                    foundation=foundation_hint(row,key)
                    if foundation:
                        info['常驻营地']=foundation
                    try:
                        info['生产前置'],skip=_production(row,peer,key,peer_key,hh,jobs)
                        supply=info['生产前置'].get('候选补给（先核实，非派工）') or {}
                        if (warehouse.get('候选动作') or {}).get('type')=='withdraw':
                            info['生产前置'].pop('候选补给（先核实，非派工）',None)
                            supply={}
                        if supply.get('id') in ('researchlab','firepit') and supply.get('gather') and peer_key:
                            gather_need=dict(supply['gather'])
                            supply_requests.setdefault(peer_key,(supply['id'],gather_need))
                            if len(gather_need)>=2 and not has_home and day_num>=2:
                                helper_key=next(
                                    (s for s in (*transplanter_order,*scout_order,*foragers)
                                     if s!=peer_key and _healthy_peer(s) and s not in supply_requests),
                                    None,
                                )
                                if helper_key:
                                    miner_pref={k:v for k,v in gather_need.items() if k in ('goldnugget','rocks','flint')}
                                    helper_need=miner_pref if miner_pref and len(miner_pref)<len(gather_need) else gather_need
                                    supply_requests.setdefault(helper_key,(supply['id'],helper_need))
                    except (TypeError,ValueError,KeyError,AttributeError,ArithmeticError):
                        info['生产前置']={'待核实':'本轮观测不全，复查后再派工'}
                all_peers={}
                if current:
                    hh_members=hh.get('members',{}) if hh else {}
                    for pslot,prow in roster.items():
                        if pslot==key:continue
                        if pslot in hh_members and not hh_members[pslot].get('verified'):continue
                        all_peers[pslot]=(prow.get('observation') or {})
                home=base_plan(o,peer,jobs,row.get('camp_portal') if current else None,
                               budget=own.get('available'),peer_budget=friend.get('available'),
                               skip=skip,all_peers=all_peers,household=hh if current else None,
                               world_map=(row.get('current_task_board') or {}).get('world_map'))
                if hh:
                    # The shared supply entry is the only proposed handoff.
                    for option in home.get('按序推进',[]):
                        option.pop('肥鱼可交接上限',None)
                info['建家']=home
        history=reference(current,key)
        if history:info['旧局统计（末位参考）']=history
        result[key]=info
    from team_capabilities.survival.buddy_evening import teamwork
    if current:
        for slot,hint in teamwork(roster).items():
            if slot in result:
                result[slot]['家园协作']=hint
    for slot,(item,need) in supply_requests.items():
        if slot in result and not result[slot]['警戒']:
            from team_capabilities.camp.buddy_supply import supply_hint
            hint=supply_hint(roster[slot],need,slot=slot)
            if hint:
                if hint.get('候选动作'):result[slot].pop('闲时备货',None)
                result[slot]['科学机器备料' if item=='researchlab' else '石火坑备料']=hint
    hh_any=next(
        (r.get('household') for r in roster.values()
         if isinstance(r.get('household'),dict) and r.get('household')
         and (not current or r['household'].get('world_id')==current)),
        {},
    )
    deliveries=dict(hh_any.get('unload_by_slot') or {})
    if 'buddy1' not in deliveries:
        legacy_delivery=(roster.get('buddy1',{}).get('household') or {}).get('unload')
        if legacy_delivery:
            deliveries['buddy1']=legacy_delivery
    if current:
        for sslot,sdelivery in deliveries.items():
            if sdelivery and sslot in result and sslot!='buddy2':
                for field in ('闲时备货','科学机器备料','石火坑备料'):
                    result[sslot].pop(field,None)
                result[sslot]['近家交接']=sdelivery
                receiver=sdelivery.get("target_buddy_id","buddy2")
                if receiver in result:
                    result[receiver]['待收物资']='先核实入包，交接前不计材料，不等玩家'
    for slot,info in result.items():
        avoid=roster[slot].get("unsafe_products")
        if not avoid:continue
        info["暂避最近采集点"]=avoid
        for field in ("闲时备货","科学机器备料","石火坑备料"):
            action=(info.get(field) or {}).get("候选动作") or {}
            if action.get("type")=="inventory" and not action.get("recipe_id") and action.get("prefab") in avoid:
                info.pop(field,None)
    # Proactive meat-support hint for hungry Wathgrithr (小妮) when any teammate carries safe meat/dishes.
    if has_alive_wathgrithr:
        meat_dishes=('meatballs','perogies','baconeggs','bonestew','meat_dried','smallmeat_dried','cookedmeat','cookedsmallmeat')
        raw_meats=('meat','smallmeat','drumstick','froglegs','monstermeat')
        hungry_wath=[]
        for wslot,wrow in alive_roster.items():
            wobs=wrow.get('observation') or {}
            wb=wobs.get('buddy') or {}
            if wb.get('prefab')!='wathgrithr':continue
            wh,wm=wb.get('hunger'),wb.get('hunger_max')
            if isinstance(wh,(int,float)) and isinstance(wm,(int,float)) and wm>0 and wh/wm<=0.65:
                winv=wb.get('inventory') or {}
                if not any(int(winv.get(m,0) or 0)>0 for m in meat_dishes):
                    hungry_wath.append((wslot,_member_label(wslot,wobs,cfg,roster)))
        if hungry_wath:
            target_slot,target_name=hungry_wath[0]
            for sslot,srow in alive_roster.items():
                if sslot==target_slot or sslot not in result:continue
                sinv=((srow.get('observation') or {}).get('buddy') or {}).get('inventory') or {}
                ready_item=next((m for m in meat_dishes if int(sinv.get(m,0) or 0)>0),None)
                if ready_item:
                    result[sslot]['支援女武神肉食']={
                        '目标':target_name,'target_buddy_id':target_slot,'prefab':ready_item,
                        '提示':f'{target_name}(女武神)急缺肉食，安全靠近时用 give_buddy 送出 {ready_item}',
                    }
                elif sslot!='buddy2':
                    raw_item=next((m for m in raw_meats if int(sinv.get(m,0) or 0)>0),None)
                    if raw_item:
                        result[sslot]['支援女武神肉食']={
                            '目标':target_name,'target_buddy_id':'buddy2' if raw_item=='monstermeat' else target_slot,'prefab':raw_item,
                            '提示':f'{target_name}(女武神)急缺肉食，尽快将 {raw_item} 交给小克煮肉丸或烤熟支援',
                        }
        # Teammate gold-nugget support when Wathgrithr still lacks her 0-tech battle spear/helm.
        unarmed_wath=[]
        for wslot,wrow in alive_roster.items():
            wobs=wrow.get('observation') or {}
            wb=wobs.get('buddy') or {}
            if wb.get('prefab')!='wathgrithr':continue
            wowned=_owned_items(wobs)
            if 'spear_wathgrithr' not in wowned or 'wathgrithrhat' not in wowned:
                winv=wb.get('inventory') or {}
                if int(winv.get('goldnugget',0) or 0)<2:
                    unarmed_wath.append((wslot,_member_label(wslot,wobs,cfg,roster)))
        if unarmed_wath:
            wslot,wname=unarmed_wath[0]
            for sslot,srow in alive_roster.items():
                if sslot==wslot or sslot not in result:continue
                sinv=((srow.get('observation') or {}).get('buddy') or {}).get('inventory') or {}
                gold=int(sinv.get('goldnugget',0) or 0)
                keep_gold=1 if sslot in managers or initial_gold else 0
                if gold-keep_gold>=2:
                    result[sslot]['支援女武神造装']={
                        '目标':wname,'target_buddy_id':wslot,'prefab':'goldnugget','count':2,
                        '提示':f'{wname}(女武神)0科技造战斗长矛/头盔缺金，安全靠近时可用 give_buddy 送2块金子助其成装猎肉',
                    }
    try:
        from team_capabilities.planning import buddy_advisor_bridge
        buddy_advisor_bridge.attach_advisor_notes(ctx, result)
    except Exception:
        pass
    return result
