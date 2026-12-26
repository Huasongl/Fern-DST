"""Shared, ephemeral hunting reports. A sighting can authorize a route, never a blind hit."""
import math
from team_capabilities.perception.frog_risk import frog_rain

QUARRY={"frog","spider"}
POND_HUNT=QUARRY|{"pond","spiderden"}
GUARD_KIT={"wathgrithrhat","spear_wathgrithr"}
GAME=QUARRY|{"tallbird"}
SMALL_GAME={"rabbit","perd"}
POIS={"pond","spiderden","tallbirdnest"}
HUNT_DROPS=("meat","smallmeat","froglegs","drumstick")
MEAT=HUNT_DROPS+("pondfish","fishmeat_small")
COOKED=("meatballs","talleggs","frogglebunwich","cookedmeat","cookedsmallmeat","froglegs_cooked","drumstick_cooked","meat_dried","smallmeat_dried",
        "perogies","baconeggs","bonestew","honeyham","honeynuggets","fishmeat_small_cooked")
RATIONS=MEAT+COOKED
def point(p):
    return isinstance(p,dict) and all(type(p.get(k)) in (int,float) and math.isfinite(p[k]) for k in ("x","z"))

def dist(a,b):
    return math.hypot(a["x"]-b["x"],a["z"]-b["z"]) if point(a) and point(b) else math.inf

def live_ponds(o):
    """Use the same current, local ponds for scouting and native casts."""
    world=(o.get("world") or {}).get("world_id")
    pos=(o.get("buddy") or {}).get("position")
    for p in (o.get("fishing") or {}).get("ponds") or ():
        if (point(p) and p.get("fish_left")!=0 and p.get("prefab","pond")=="pond" and not (p.get("frozen") or p.get("unsafe"))
                and p.get("world_id",world)==world and type(p.get("guid")) is int and p["guid"]>0
                and dist(pos,p)<=12 and 0<=p.get("distance",99)<=12):
            yield p

class HuntBoard:
    def __init__(self):
        self.world=None
        self.seen={}
        self.visited={}
        self.pond_windows={}

    def update(self,world,rows,now):
        if not world or world!=self.world:
            self.world=world
            self.seen.clear()
            self.visited.clear()
            self.pond_windows.clear()
        if not world:return []
        self.visited={key:t for key,t in self.visited.items() if 0<=now-t<50}
        current={}
        clock=None
        for slot,row in rows.items():
            o=row.get("observation") or {}
            if not o.get("bound") or (o.get("buddy") or {}).get("dead") or (o.get("world") or {}).get("world_id")!=world:continue
            w=o["world"]
            if isinstance(w.get("day"), (int,float)) and isinstance(w.get("time"), (int,float)):
                observed_day=w["day"]+w["time"]
                clock=max(clock or observed_day,observed_day)
                duration=sum((w.get("phase_duration_seconds") or {}).values()) or 480
                for p in (o.get("perception") or {}).get("pois") or ():
                    if p.get("prefab")!="pond" or not point(p) or "frogs_out" not in p:continue
                    key=("pond",int(p["x"]//12),int(p["z"]//12))
                    if p.get("frogs_out",0)>0 and not p.get("frozen"):
                        self.pond_windows.pop(key,None)
                        continue
                    # Re-scout after the next event. Regen alone does not promise a frog.
                    delay=p.get("spawn_seconds" if p.get("frogs_in") else "regen_seconds")
                    if p.get("frozen") or not p.get("spawning"):
                        delay=duration*(1-w["time"])
                    self.pond_windows[key]=(observed_day,observed_day+max(1,delay if isinstance(delay,(int,float)) else 30)/duration)
            # A fishing scan can see a shore missed by the general POI scan.
            # Only refresh the short-lived mark from a real local observation.
            ponds=[dict(p,prefab="pond") for p in live_ponds(o)]
            for e in [*(o.get("enemies") or ()),*((o.get("perception") or {}).get("pois") or ()),*ponds]:
                if not point(e):continue
                kind=e.get("prefab")
                if e.get("world_id",world)!=world or e.get("frozen") or e.get("unsafe"):continue
                if kind not in GAME|POIS|SMALL_GAME and not e.get("hostile"):continue
                if not isinstance(kind,str) or e.get("health")==0:continue
                # One report per species and small area. No persistent cross-world coordinates.
                key=(kind,int(e["x"]//12),int(e["z"]//12))
                # Keep separate birds even when two share a map cell. Reports of
                # the same bird from several scouts still collapse to one mark.
                if kind=="tallbird" and type(e.get("guid")) is int:
                    key=(kind,e["guid"])
                if (kind in ("pond","spiderden") and (o.get("sister_ready") or
                        (o["buddy"].get("prefab")=="wathgrithr" and
                         GUARD_KIT<={i.get("prefab") for i in o.get("equipment") or () if i.get("usable")}))
                        and (o.get("world") or {}).get("phase")=="day"
                        and dist((o.get("buddy") or {}).get("position"),e)<=10):
                    # Only the site hint cools down. Fresh animals are never suppressed.
                    self.visited[key]=now
                current[key]=(now,dict(kind=kind,x=round(e["x"],1),z=round(e["z"],1),by=slot))
        self.seen.update(current)
        live=[(k,v) for k,v in self.seen.items() if 0<=now-v[0]<(120 if k[0] in POIS else 8 if k[0] in SMALL_GAME else 35)]
        self.seen=dict(sorted(live,key=lambda kv:-kv[1][0])[:24])
        marks=[dict(m,age=int(now-t)) for key,(t,m) in self.seen.items() if key not in self.visited]
        # Reuse Fern's world graph beyond the live sighting window. A known
        # bank or nest only suggests a scouting destination, never a target.
        known=set(self.seen)|set(self.visited)
        for row in rows.values():
            for p in row.get("hunting_sites") or ():
                if (not point(p) or p.get("world_id")!=world or p.get("kind") not in ("pond","tallbirdnest")):
                    continue
                key=(p["kind"],int(p["x"]//12),int(p["z"]//12))
                if key in known:continue
                known.add(key)
                marks.append(dict(kind=p["kind"],x=p["x"],z=p["z"],age=120,remembered=True))
        if clock is not None:
            self.pond_windows={k:v for k,v in self.pond_windows.items() if v[0]-.01 <= clock < v[1]}
            for mark in marks:
                wait=self.pond_windows.get((mark["kind"],int(mark["x"]//12),int(mark["z"]//12)))
                if wait:mark["frog_recheck_days"]=round(wait[1]-clock,4)
        return marks

def share(rows):
    """Deliver surplus to a hungry teammate or the cook. Never bounce food between hunters."""
    requests=[]
    for k,row in rows.items():
        o=row.get("observation") or {};b=o.get("buddy") or {}
        h=row.get("household") or {};member=(h.get("members") or {}).get(k,{})
        home=(o.get("places") or {}).get("home") or row.get("camp_portal")
        if (not member.get("verified") or member.get("jobs") or not o.get("bound") or b.get("dead")
                or not b.get("hunger_max") or dist(home,b.get("position"))>9 or not row.get("ready")
                or row.get("is_self") or o.get("is_self") or row.get("paused") or row.get("active_task_id")
                or (row.get("interaction") or {}).get("instruction") or not (row.get("interaction") or {}).get("enabled")
                or (row.get("interaction") or {}).get("mode")!="autonomous" or o.get("escape")
                or (o.get("world") or {}).get("phase") not in ("day","dusk")):continue
        requests.append((k,b,member,o))
    offers={}
    for k,b,m,o in requests:
        if b.get("prefab") not in ("wendy","wathgrithr") or "give_buddy" not in o.get("capabilities",()):continue
        free=m.get("available") or {}
        if not free:continue
        for dst,d,dm,obs in requests:
            if k==dst or dist(b["position"],d["position"])>3 or len(dm.get("stock") or {})>=12:continue
            guard=d.get("prefab")=="wathgrithr"
            if not guard and dst!="buddy2":continue
            if rows[k]["household"].get("transfers") or obs.get("world",{}).get("world_id")!=o.get("world",{}).get("world_id"):continue
            if guard and (d["hunger"]>.70*d["hunger_max"] or any(dm["stock"].get(p) for p in RATIONS)):continue
            for p in (*COOKED,*MEAT,"monstermeat"):
                if guard and p=="monstermeat":continue
                if not guard and p not in (*MEAT,"monstermeat"):continue
                if p=="monstermeat" and not (rows[k].get("_strategy") or known_pot(rows[k].get("household") or {})):continue
                # If there is no explicit personal reserve, retain a portion for the hunter.
                reserve=RATIONS if b["prefab"]=="wathgrithr" else RATIONS+("carrot","berries","berries_juicy")
                keep=1 if p in RATIONS and not any((m.get("keep") or {}).get(n) for n in reserve) else 0
                amount=min(1 if guard else 4,free.get(p,0)-keep)
                if amount>0:
                    offers[(not guard,k)]=dict(type="give_buddy",target_buddy_id=dst,prefab=p,count=amount)
                    break
    if offers:
        key=min(offers)
        return {key[1]:offers[key]}
    return {}

def _guard_bearing(perception,pos,attempt):
    """Prefer a reachable savanna edge on the first leg. Rotate after a miss."""
    bearings=["south","se","sw","east","west","north"]
    if attempt==0:
        tile=(perception.get("tile_ids") or {}).get("SAVANNA")
        size=perception.get("cell_size")
        if type(tile) is int and type(size) in (int,float) and 0<size<=20:
            edges={(c["gx"]*size,c["gz"]*size) for c in perception.get("cells") or ()
                   if c.get("land") and c.get("tile")==tile
                   and all(type(c.get(k)) is int for k in ("gx","gz"))}
            options=[p for p in perception.get("points") or () if point(p)
                     and (p["x"],p["z"]) in edges and 8<=dist(p,pos)<=20]
            if options:
                p=max(options,key=lambda v:(dist(v,pos),-v["z"]))
                dx,dz=p["x"]-pos["x"],p["z"]-pos["z"]
                return ("east","ne","north","nw","west","sw","south","se")[round(math.atan2(dz,dx)*4/math.pi)%8]
    return bearings[attempt]


def known_pot(hh):
    return "cookpot" in hh.get("buildings",[]) or bool((hh.get("camp_counts") or {}).get("cookpot"))


def guard_needs_protein(row):
    """Use only this hunter's supplies, not the team's distant meat."""
    b = (row.get("observation") or {}).get("buddy") or {}
    return (b.get("prefab") == "wathgrithr" and not b.get("dead")
            and not any((b.get("inventory") or {}).get(p) for p in RATIONS))


def science_deferral(row):
    """Local response to a proposed chore, not a veto on a model or player board."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    if b.get("dead") or (row.get("interaction") or {}).get("instruction"):
        return
    for task in (row.get("current_task_board") or {}).get("tasks") or ():
        target = task.get("target") or {}
        if (task.get("status") not in {"done","cancelled","failed","expired","blocked"}
                and target.get("type") == "structure" and target.get("prefab") == "researchlab"):
            return  # already accepted by this actor
    if b.get("prefab") != "wathgrithr":
        return
    gear = {i.get("prefab") for i in o.get("equipment") or () if i.get("usable")}
    inventory = b.get("inventory") or {}
    gear.update(p for p in GUARD_KIT if inventory.get(p))
    if not GUARD_KIT <= gear:
        return "先备战矛和战盔"
    if guard_needs_protein(row) or (b.get("hunger") or 0) < .50 * (b.get("hunger_max") or 120):
        return "先补肉食"


def guard_short(row):
    """Only the autonomous guard may give up a discretionary patrol."""
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    c=row.get("interaction") or {}
    return bool(b.get("prefab")=="wathgrithr" and o.get("bound") and not b.get("dead")
                and c.get("enabled") and not c.get("instruction") and not c.get("messages")
                and spectator(row) and survival_goal(row)
                and b.get("hunger_max") and b.get("health_max")
                and (b.get("health",0)<=.35*b["health_max"]
                     or b.get("hunger",0)<=.5*b["hunger_max"] and not any(
                         (b.get("inventory") or {}).get(p) for p in COOKED)))


def optional_watch(task):
    if any(task.get(k) for k in ("at","deadline","start_at","end_at","depends_on","team_depends_on","depends_on_team")):
        return False
    kind=(task.get("target") or {}).get("type")
    name=(task.get("id","")+" "+task.get("title","")).lower()
    if any(t in name for t in ("escape","retreat","flee","撤退","脱险","避险","躲避","逃离")):
        return False
    return kind in ("stay","defend_owner") or (kind in ("move_to","stay_home","attack")
            and any(t in name for t in ("watch","patrol","guard","hound","驻守","巡逻","警戒","追击","守卫")))


def field_food(row,slot,restricted):
    """Collect a real stack or approach a recent sighting for a separate fresh scan."""
    from team_capabilities.survival.buddy_evening import light,spectator
    from team_capabilities.perception.safety import danger,safe_pick
    from team_capabilities.camp.buddy_foundation import survival_goal
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    o=row["observation"]; b=o["buddy"]; w=o.get("world") or {}
    hh=row.get("household") or {}; member=(hh.get("members") or {}).get(slot) or {}
    pos=b.get("position"); c=row.get("interaction") or {}
    guard=slot=="buddy4" and guard_short(row)
    wendy=(slot=="buddy1" and b.get("prefab")=="wendy" and b.get("health",0)>=30
           and b.get("hunger",0)>.35*b.get("hunger_max",150))
    if (not (guard or wendy) or not member.get("verified") or member.get("jobs") or not w.get("world_id")
            or hh.get("world_id")!=w["world_id"] or not point(pos) or not o.get("bound")
            or not row.get("ready") or row.get("paused") or row.get("active_task_id")
            or c.get("instruction") or c.get("messages") or not spectator(row) or not survival_goal(row)
            or b.get("dead") or danger(o) or (o.get("action") or {}).get("status")=="running"
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<30
            or (w["phase"]=="dusk" and (not light(o) or w["seconds_until_next_phase"]<55))
            or {"inventory","collect"}.intersection(restricted) or "collect" not in o.get("capabilities",())):
        return
    bag=b.get("inventory") or {}
    if guard and any(bag.get(p) for p in COOKED):return
    hurt=(b.get("health") or 0)<=.35*(b.get("health_max") or 200)
    missing=wendy and not (bag.get("abigail_flower") or o.get("sister_summoned") or o.get("sister_ready"))
    wanted=list(COOKED+MEAT) if not any(bag.get(p) for p in RATIONS) else []
    if missing:wanted.insert(0,"abigail_flower")
    # After a spider fight secure the first rod's silk, even with a partial stack.
    if (wendy and row.get("_guard_needs_meat") and bag.get("silk",0)<2
            and not bag.get("fishingrod") and not (o.get("fishing") or {}).get("rod")):
        wanted.append("silk")
    avoid=set(row.get("unsafe_products") or ())|set(o.get("_team_claimed_products") or ())
    avoid.update(member.get("reserved") or ())
    choices=[]
    for item in o.get("nearby") or ():
        p,g=item.get("product"),item.get("guid")
        if (p not in wanted or p in avoid or type(g) is not int or g<=0
                or g in (o.get("_team_claimed_guids") or ()) or item.get("kind")!="pickup"
                or item.get("prefab")!=p or item.get("can_take") is not True
                or any(item.get(k) for k in ("owner","owner_guid","private","reserved","container_guid"))
                or _is_food_stale_or_spoiled(item) or not 0<=item.get("distance",99)<=15
                or dist(item,pos)>15.1 or not safe_pick(o,item)):
            continue
        if wendy and b["health"]<40 and (p!="abigail_flower" or item["distance"]>5):continue
        if wendy and b["hunger"]<=.5*b.get("hunger_max",150) and item["distance"]>8:continue
        choices.append((2 if p=="silk" else int(p in MEAT),item["distance"],g,p))
    if choices:
        _,_,g,p=min(choices)
        return dict(type="inventory",prefab=p,count=bag.get(p,0)+1,pickup_guid=g,allow_search=False)
    if wendy and (b["health"]<40 or b["hunger"]<=.5*b.get("hunger_max",150)):return
    if ("move" not in o.get("capabilities",()) or "move_to" in restricted
            or (o.get("perception") or {}).get("hazards") or not light(o)):
        return
    sources=((row.get("current_task_board") or {}).get("search_memory") or {}).get("sources") or ()
    marks=[m for m in sources if m.get("product") in wanted and m.get("product") not in avoid
           and m.get("prefab")==m["product"] and not m.get("work") and m.get("available_when_seen") is True
           and 0<=m.get("age_seconds",99)<=20 and 15<dist(pos,m)<=18]
    if marks:
        m=min(marks,key=lambda m:dist(pos,m))
        return dict(type="move_to",x=m["x"],z=m["z"],arrival_radius=3)
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    if guard and hurt and 6<dist(home,pos)<=18:
        return dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=2)


def sister_window(row):
    """Lua owns CASTSUMMON and target selection. Leave one short idle window."""
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    from team_capabilities.perception.safety import danger
    o=row["observation"]; b=o["buddy"]; w=o.get("world") or {}
    c=row["interaction"]; board=row.get("current_task_board") or {}
    if (b.get("prefab")!="wendy" or b.get("dead") or not o.get("bound")
            or not spectator(row) or not survival_goal(row) or c.get("instruction") or c.get("messages")
            or row.get("paused") or row.get("active_task_id") or danger(o) or board.get("residence_constraint")
            or (o.get("action") or {}).get("status")=="running" or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or any(t.get("status") not in ("done","failed","expired","cancelled") for t in board.get("tasks") or ())
            or b.get("health",0)<45 or b.get("hunger",0)<=.5*b.get("hunger_max",150)
            or w.get("phase")!="day" or w.get("season")!="autumn" or (w.get("seconds_until_next_phase") or 0)<60
            or any(i.get("product") in RATIONS for i in o.get("nearby") or ())):
        return
    if o.get("sister_summoned") is False and (b.get("inventory") or {}).get("abigail_flower"):
        return "summon",3
    if (o.get("sister_ready") and o.get("sister_target") in QUARRY
            and not any(e.get("hostile") and e.get("prefab") not in ("frog","spider") for e in o.get("enemies") or ())):
        return "hunt",5


def guard_loot(row,restricted):
    """Bind a loose drop or a server-verified clear nest to its current GUID."""
    from team_capabilities.perception.safety import danger,safe_pick
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    o=row["observation"]; b=o["buddy"]; bag=b.get("inventory") or {}
    if (danger(o) or len(bag)>=12 or "collect" not in o.get("capabilities",())
            or {"inventory","collect"}.intersection(restricted)):return
    products=("froglegs","drumstick","smallmeat","meat","silk","monstermeat","spidergland","tallbirdegg")
    choices=[]
    for item in o.get("nearby") or ():
        p=item.get("product");g=item.get("guid")
        nest=p=="tallbirdegg" and item.get("kind")=="pick" and item.get("prefab")=="tallbirdnest"
        if nest and ((o.get("world") or {}).get("phase")!="day"
                     or any(e.get("prefab")=="tallbird" and e.get("health",1)>0 for e in o.get("enemies") or ())):
            continue
        if (p not in products or not (nest or item.get("prefab")==p and item.get("kind")=="pickup")
                or item.get("can_take") is not True or type(g) is not int or g<=0
                or any(item.get(k) for k in ("owner","owner_guid","private","reserved","container_guid"))
                or p in (row.get("unsafe_products") or ()) or p in (o.get("_team_claimed_products") or ())
                or g in (o.get("_team_claimed_guids") or ()) or _is_food_stale_or_spoiled(item)
                or not 0<=item.get("distance",99)<=10 or dist(item,b.get("position"))>10.1
                or not safe_pick(o,item)):continue
        choices.append((products.index(p),item["distance"],g,p))
    if choices:
        _,_,guid,p=min(choices)
        return dict(type="inventory",prefab=p,count=bag.get(p,0)+1,pickup_guid=guid,allow_search=False)


def guard_quarry(o,local,tried,restricted):
    # A single live target per order. Do not pull a crowd or attack a nest.
    if not local or len({e.get("prefab") for e in local})!=1:return
    kind=local[0].get("prefab")
    if kind=="frog" and o["buddy"].get("prefab")=="wathgrithr":
        if frog_rain(o):return
    elif len(local)>2:return
    if kind not in QUARRY:return
    if any(h.get("prefab")!=kind for h in (o.get("perception") or {}).get("hazards") or ()):return
    pos=o["buddy"]["position"]
    targets=[e for e in local if type(e.get("guid")) is int and e["guid"]>0 and e["guid"] not in tried
             and e.get("health",0)>0 and not e.get("follower") and not e.get("leader")
             and 0<=e.get("distance",99)<=20 and dist(pos,e)<=20.1]
    if targets:
        prey=min(targets,key=lambda e:e["distance"])
        d=dist(pos,prey)
        if d>16:
            # Only approach the edge of visibility. Require a fresh scan before fighting.
            if "move" in o.get("capabilities",()) and "move_to" not in restricted:
                return dict(type="move_to",x=round(prey["x"]+(pos["x"]-prey["x"])*12/d,2),
                            z=round(prey["z"]+(pos["z"]-prey["z"])*12/d,2),arrival_radius=2)
            return
        return dict(type="attack",target_guid=prey["guid"],min_health_ratio=.5)


def route(row,slot,restricted,scouted=False,returned=None,*,attempt=0,tried=(),silk_run=False):
    from team_capabilities.survival.buddy_evening import light,spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    o=row["observation"];b=o["buddy"];w=o.get("world") or {};hh=row.get("household") or {}
    who=b.get("prefab")
    if who not in ("wendy","wathgrithr") or "hunt_marks" not in hh:return
    member=(hh.get("members") or {}).get(slot,{})
    pos=b.get("position");caps=set(o.get("capabilities") or ())
    if (not member.get("verified") or member.get("jobs") or hh.get("transfers") or not w.get("world_id") or hh.get("world_id")!=w.get("world_id")
            or not o.get("bound") or o.get("is_self") or row.get("is_self") or b.get("dead") or not point(pos)
            or not row.get("ready") or row.get("paused") or row.get("active_task_id")
            or (row.get("interaction") or {}).get("instruction") or not spectator(row) or not survival_goal(row)
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or o.get("escape") or b.get("freezing") or b.get("overheating") or (o.get("action") or {}).get("status")=="running"
            or w.get("season")!="autumn" or w.get("day",0)<1 or w.get("phase") not in ("day","dusk")
            or not light(o)):return
    left=w.get("seconds_until_next_phase") or 0
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    distance=dist(pos,home)
    if not math.isfinite(distance):return
    inv=b.get("inventory") or {}
    guard=who=="wathgrithr"
    if silk_run and (guard or not o.get("sister_ready") or o.get("sister_target")
                     or (row.get("interaction") or {}).get("messages") or w.get("israining")):
        return
    if guard and (b.get("health") or 0)<=.35*(b.get("health_max") or 200):return
    guard_stock=(hh.get("members") or {}).get("buddy4") or {}
    need_legs=(not guard and guard_stock.get("verified")
               and not any((guard_stock.get("stock") or {}).get(p) for p in RATIONS))
    if guard:
        if (row.get("interaction") or {}).get("messages"):return
        loot=guard_loot(row,restricted)
        if loot:return loot
    strategy=row.get("_strategy") or {}
    cargo=MEAT+("monstermeat",) if strategy or known_pot(hh) else MEAT
    if guard or "combat" in caps and not {"attack","equip"}.intersection(restricted):
        cargo+=("tallbirdegg",)
    load=sum(inv.get(p,0) for p in cargo)
    # Healthy hunter stays on a productive shore. Do not hoard when a
    # meat-only teammate is running out or the return window is closing.
    continue_hunt=(strategy.get("job") in ("hunt","fish","silk") and load<5
        and (guard or strategy.get("guard_days",0)>.4 or not any(inv.get(p) for p in MEAT))
        and w.get("phase")=="day" and left>70+distance/3 and len(inv)<12
        and b.get("hunger",0)>.55*(b.get("hunger_max") or 150)
        and b.get("health",0)>.50*(b.get("health_max") or 150)
        and b.get("sanity",0)>.35*(b.get("sanity_max") or 120)
        and not w.get("israining") and not w.get("issnowing"))
    # Independent carriers bring leftovers on their own return, not on a
    # separate courier mission. Cooking and their own hunger still apply.
    if not guard and row.get("_independent_cook") and load and not silk_run:
        return
    if (guard and row.get("_independent_cook") and load and science_deferral(row)
            and b.get("hunger",0)>=.50*(b.get("hunger_max") or 120)
            and w.get("phase")=="day" and left>70+distance/3):
        return  # keep the meal on hand while completing field equipment
    if not continue_hunt and any(inv.get(p,0)>(returned or {}).get(p,0) for p in cargo):
        if distance>8 and b.get("hunger",0)>20 and home.get("id") and left>10+distance/3 and "home" in caps and "return_home" not in restricted:
            return dict(type="return_home",home_id=home["id"])
        return
    if (w["phase"]!="day" or left<55 or not b.get("hunger_max")
            or w.get("issnowing")
            or any(x.get("targeting_buddy") or x.get("targeting_owner") for x in o.get("enemies") or [])):return
    ratio=b.get("hunger",0)/b["hunger_max"]
    gear={g["prefab"] for g in o.get("equipment") or () if g.get("usable") and g.get("prefab")}
    combat=guard and "combat" in caps and not {"attack","equip","work"}.intersection(restricted)
    equipped=combat and "equip" in caps and GUARD_KIT<=gear and (b.get("health") or 0)>=.65*(b.get("health_max") or 200)
    short=ratio<.50 or left<90
    armed=equipped and not short
    wendy_weapons={"spear","hambat","tentaclespike","batbat","nightsword","glasscutter","ruins_bat",
                   "axe","goldenaxe","pickaxe","goldenpickaxe"}
    wendy_bird=(not guard and b.get("prefab")=="wendy" and left>=55
                and "combat" in caps and not {"attack","equip"}.intersection(restricted)
                and o.get("sister_summoned") and (o.get("sister_ready") or o.get("sister_active"))
                and bool(gear.intersection(wendy_weapons))
                and (b.get("health") or 0)>=.65*(b.get("health_max") or 150)
                and ratio>=.35)
    local=[e for e in o.get("enemies") or () if e.get("health",1)>0 and (e.get("hostile") or e.get("prefab") in GAME)]
    # Clear an immediately visible lone Tallbird (e.g. guarding quarry gold) even when
    # Abigail is already engaging it, bag has 12-14 stacks, or hunger is 35%-50%:
    # killing it yields 2x big meat + tallbirdegg and clears safe mining access.
    if (wendy_bird and len(local)==1 and local[0].get("prefab")=="tallbird"
            and (len(inv)<15 or any(inv.get(p) for p in ("meat","tallbirdegg")))):
        bird=local[0]
        if (type(bird.get("guid")) is int and bird["guid"]>0 and bird.get("health",0)>0
                and not bird.get("leader") and not bird.get("follower")
                and 0<=bird.get("distance",99)<=20 and dist(bird,pos)<=20.1
                and not any(h.get("prefab") not in ("tallbird","tallbirdnest") for h in (o.get("perception") or {}).get("hazards") or [])):
            d=dist(bird,pos)
            if d>16 or bird["distance"]>16:
                if d>16 and "move" in caps and "move_to" not in restricted:
                    return dict(type="move_to",x=round(bird["x"]+(pos["x"]-bird["x"])*12/d,2),
                                z=round(bird["z"]+(pos["z"]-bird["z"])*12/d,2),arrival_radius=2)
                return
            return dict(type="attack",target_guid=bird["guid"],min_health_ratio=.45)
    # A short daylight approach brings Abigail within her native 10-unit range.
    # No speculative trip, no mixed fights, and never spend the last hunger reserve.
    if (not guard and not silk_run and .25 < ratio <= .55 and o.get("sister_ready")
            and not o.get("sister_target") and "move" in caps and "move_to" not in restricted
            and b.get("health",0) >= .5*(b.get("health_max") or 150)
            and (b.get("free_slots") if b.get("free_slots") is not None else 15-len(inv)) > 0
            and not any(inv.get(p) for p in RATIONS)
            and not (row.get("interaction") or {}).get("messages")
            and all(e.get("prefab")=="frog" and point(e) for e in local)
            and all(h.get("prefab")=="frog" for h in (o.get("perception") or {}).get("hazards") or [])):
        frogs=local or [m for m in hh["hunt_marks"] if m.get("kind")=="frog" and m["age"]<8 and point(m)]
        if frogs:
            prey=min(frogs,key=lambda p:dist(p,pos))
            d=dist(prey,pos)
            if 10<d<=20:
                return dict(type="move_to",x=round(prey["x"]+(pos["x"]-prey["x"])*8/d,2),
                            z=round(prey["z"]+(pos["z"]-prey["z"])*8/d,2),arrival_radius=1)
    if len(inv)>=12:return
    critical = guard and ratio <= .25
    if critical and (not guard_needs_protein(row) or (b.get("health") or 0)<.65*b["health_max"]):
        return
    if not guard and ratio<.50:return
    shortage=row.get("_guard_needs_meat") and need_legs
    # Aggressive stance does not imply an active fight. While supplying a
    # hungry guard the native sister can follow Wendy to the next shoreline.
    if not guard and (not o.get("sister_ready") or o.get("sister_target")
                      or o.get("sister_active") and not (shortage or silk_run)):return
    if not silk_run and (not guard or any(inv.get(p) for p in RATIONS)) and sum((hh.get("stock") or {}).get(p,0) for p in RATIONS)>=8:return
    if local:
        # Resolve one visible pond target per observation, independent of flock size.
        if combat and "equip" in caps and all(e.get("prefab")=="frog" for e in local):
            if frog_rain(o) or b.get("health",0) < .65*(b.get("health_max") or 200):return
            spear=gear.intersection({"spear","spear_wathgrithr","hambat"})
            if not spear and not gear.intersection({"axe","goldenaxe","pickaxe","goldenpickaxe"}):return
            if critical or not spear:
                local=[e for e in local if e.get("distance",99)<=10 and dist(e,pos)<=10.1]
            return guard_quarry(o,local,tried,restricted)
        if critical:return  # No new long approach with an empty stomach.
        if equipped and local[0].get("prefab") in QUARRY:
            return guard_quarry(o,local,tried,restricted)
        if (not guard and "move" in caps and "move_to" not in restricted
                and len({e.get("prefab") for e in local})==1
                and all(e.get("prefab") in ("frog","spider") and point(e) for e in local)
                and all(h.get("prefab") in ("frog","spider","spiderden") for h in (o.get("perception") or {}).get("hazards") or [])):
            prey=min(local,key=lambda e:dist(e,pos))
            d=dist(prey,pos)
            if 10<d<=20:
                return dict(type="move_to",x=round(prey["x"]+(pos["x"]-prey["x"])*7/d,2),
                            z=round(prey["z"]+(pos["z"]-prey["z"])*7/d,2),arrival_radius=2)
        bird=local[0]
        if ((armed or wendy_bird) and len(local)==1 and bird.get("prefab")=="tallbird"
                and type(bird.get("guid")) is int and bird["guid"]>0 and bird.get("health",0)>0
                and not bird.get("leader") and not bird.get("follower")
                and 0<=bird.get("distance",99)<=20 and dist(bird,pos)<=20.1
                and not any(h.get("prefab") not in ("tallbird","tallbirdnest") for h in (o.get("perception") or {}).get("hazards") or [])):
            d=dist(bird,pos)
            if d>16 or bird["distance"]>16:
                if d>16 and "move" in caps and "move_to" not in restricted:
                    return dict(type="move_to",x=round(bird["x"]+(pos["x"]-bird["x"])*12/d,2),
                                z=round(bird["z"]+(pos["z"]-bird["z"])*12/d,2),arrival_radius=2)
                return
            return dict(type="attack",target_guid=bird["guid"],min_health_ratio=.45)
        return
    if (o.get("perception") or {}).get("hazards"):return
    # Only hunt nearby wild rabbits or gobblers seen by this actor. Never chase a stale
    # report or swing a lit torch. Keep the guard free for defence after a miss.
    if (combat and len(tried)<2 and (b.get("health") or 0)>=.55*(b.get("health_max") or 200)
            and not any(i.get("equipped") and i.get("prefab")=="torch" for i in o.get("equipment") or ())):
        rabbits=[e for e in o.get("enemies") or () if e.get("prefab") in SMALL_GAME
                 and type(e.get("guid")) is int and e["guid"]>0 and e["guid"] not in tried
                 and (e.get("health") or 0)>0 and not e.get("leader") and not e.get("follower")
                 and 0<=e.get("distance",99)<=8 and dist(e,pos)<=8]
        if rabbits:
            return dict(type="attack",target_guid=min(rabbits,key=lambda e:e["distance"])["guid"],min_health_ratio=.50)
        if "move" in caps and "move_to" not in restricted:
            if critical:return
            # Local prey beyond striking distance may not yet be on the team board.
            visible=[e for e in o.get("enemies") or () if e.get("prefab") in SMALL_GAME
                     and type(e.get("guid")) is int and e["guid"]>0 and e["guid"] not in tried
                     and (e.get("health") or 0)>0 and not e.get("leader") and not e.get("follower")
                     and 8<e.get("distance",99)<=18 and 8<dist(e,pos)<=18]
            near=[m for m in hh["hunt_marks"] if m["kind"] in SMALL_GAME and m["age"]<8 and m.get("by")!=slot
                  and 8<dist(m,pos)<=(32 if "search" in caps and not short else 18)
                  ]
            near=[m for m in visible+near if dist(m,pos)+dist(m,home)<3*(left-20)
                  and not any(x["kind"] not in SMALL_GAME and dist(m,x)<18 for x in hh["hunt_marks"])]
            if near:
                m=min(near,key=lambda p:dist(p,pos))
                return dict(type="move_to",x=m["x"],z=m["z"],arrival_radius=3)

    if critical:return
    types=POND_HUNT|{"tallbird","tallbirdnest"} if (armed or wendy_bird) else POND_HUNT
    if silk_run:
        types={"spider","spiderden"}
    light_hunt = (guard and not equipped and guard_needs_protein(row) and combat and "equip" in caps
                  and (b.get("health") or 0)>=.65*b["health_max"]
                  and gear.intersection({"spear","spear_wathgrithr","hambat","axe","goldenaxe","pickaxe","goldenpickaxe"}))
    if (not guard or equipped or light_hunt) and "move" in caps and "move_to" not in restricted:
        candidates=[]
        for m in hh["hunt_marks"]:
            if m["kind"] not in types or m.get("frog_recheck_days"):continue
            if light_hunt and m["kind"] not in ("pond","frog"):continue
            d=dist(m,pos)
            # A half-fed hunter can cover a short known route before starving.
            # A pond on cooldown and an unconfirmed distant bird are not food.
            reach=20 if short else 100
            if (short and guard and row.get("_independent_cook") and guard_needs_protein(row)
                    and m["kind"] in ("frog","pond") and left>=90):
                reach=min(100, max(20, 3*(b["hunger"]/.2-65)))
            if d<=(16 if guard else 10) or d>reach or (d>20 and "search" not in caps):continue
            if d+dist(m,home)>3*(left-55):continue
            family=POND_HUNT if m["kind"] in POND_HUNT else {"tallbird","tallbirdnest"}
            if any(not x.get("remembered") and x["kind"] not in family|SMALL_GAME and dist(m,x)<18 for x in hh["hunt_marks"]):continue
            # Silk is useful, but a spider is not a source of edible frog legs.
            rank=int((guard or need_legs) and m["kind"] not in ("frog","pond"))
            if (guard or wendy_bird) and m["kind"] not in POND_HUNT:
                # A recent single sighting beats a speculative pond visit.
                # A nest alone never authorizes combat or harvesting.
                if any(x is not m and x["kind"]=="tallbird" and dist(m,x)<18 for x in hh["hunt_marks"]):continue
                rank=-1 if m["kind"]=="tallbird" and m["age"]<8 else 2
                if armed and row.get("_independent_cook") and guard_needs_protein(row) and ratio>=.6:
                    rank=-3 if m["kind"]=="tallbird" and m["age"]<8 else -1
            if (armed and m["kind"]=="frog" and m["age"]<8
                    and sum((hh.get("stock") or {}).get(p,0) for p in RATIONS)<4):
                rank=-2  # Reliable edible drops before a much longer tallbird fight.
            candidates.append((rank,d+(16 if m["kind"] in POIS else 0)+m["age"]*.3,m,d))
        if candidates:
            _,_,m,d=min(candidates,key=lambda item:item[:2])
            stop=12 if guard else 7
            return dict(type="move_to",x=round(m["x"]+(pos["x"]-m["x"])*stop/d,2),
                        z=round(m["z"]+(pos["z"]-m["z"])*stop/d,2),arrival_radius=2)
    # A guard may already be far out when she finishes her first torch.
    # Budget the trip in daylight. Unarmed scouts still look for loose meat.
    limit=6 if (guard or shortage) and not short else 3
    radius=220 if guard else 120
    if (not scouted and 0<=attempt<limit and distance<=min(radius,3*(left-35))
            and "search" in caps and "explore" not in restricted and (o.get("perception") or {}).get("points")):
        # A visible, exhausted site would complete an explore task without a step.
        visible={m.get("prefab") for m in (o.get("perception") or {}).get("pois") or ()}
        sites=["pond","spiderden"] if not guard or equipped else []
        if light_hunt and row.get("_independent_cook"):
            sites=["pond"]
        if silk_run:
            sites=["spiderden"]
        if armed or wendy_bird:sites.append("tallbirdnest")
        # Keep both discovery stops when scouting unexplored ground.
        stops=[p for p in sites if p not in visible]
        direction=_guard_bearing(o["perception"],pos,attempt) if guard else ("east","ne","se","north","west","south")[attempt]
        products=[*HUNT_DROPS,"cookedmeat","cookedsmallmeat"] if guard else list(HUNT_DROPS)
        if silk_run:
            products=["silk"]
        return dict(type="explore",cells=4 if short or guard else 8,direction=direction,
                    **({"stop_on_pois":stops} if stops else {}),stop_on_products=products)
