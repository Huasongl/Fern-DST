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

def pond_trip_cost(pos, site, home):
    """Straight-line baseline. The return leg is owed even without a hunt."""
    if not (point(pos) and point(site) and point(home)):
        return None
    travel = (dist(pos, site) + dist(site, home)) / 3
    total = (travel + 20) * 75 / 480
    extra = total - dist(pos, home) / 3 * 75 / 480
    return total, extra


def speculative_detour(mark, pos, home, ratio):
    """Don't let a low-reserve solo hunter chain stale scouting waypoints."""
    if ratio >= .5 or mark.get("recent_frogs"):
        return False
    if not mark.get("remembered") and mark.get("kind") not in POIS:
        return False
    return dist(mark, pos) > 24 or (point(home) and dist(mark, home) > max(40, dist(pos, home)))

def live_ponds(o):
    """Use the same current, local ponds for scouting and native casts."""
    world=(o.get("world") or {}).get("world_id")
    pos=(o.get("buddy") or {}).get("position")
    for p in (o.get("fishing") or {}).get("ponds") or ():
        if (point(p) and p.get("fish_left")!=0 and p.get("prefab","pond")=="pond" and not (p.get("frozen") or p.get("unsafe"))
                and p.get("world_id",world)==world and type(p.get("guid")) is int and p["guid"]>0
                and dist(pos,p)<=12 and 0<=p.get("distance",99)<=12):
            yield p

def visible_trap_holes(o):
    """Use only current, reachable burrows within the mod's deployment radius."""
    b = o.get("buddy") or {}
    if (not (b.get("inventory") or {}).get("trap")
            or "deploy_structure_item" not in (o.get("capabilities") or ())):
        return
    for hole in (o.get("camp_work") or {}).get("rabbit_holes") or ():
        if not isinstance(hole, dict):
            continue
        guid = hole.get("guid")
        if (type(guid) is int and guid > 0 and guid not in (o.get("_team_claimed_guids") or ())
                and not hole.get("occupied") and not hole.get("collapsed")
                and dist(b.get("position"), hole) <= 15):
            yield hole


def _pond_due_at_start(task, world, shores):
    """Pond timers are fractional days rounded to four decimals by HuntBoard."""
    at = task.get("start_at")
    day, now = world.get("day"), world.get("time")
    if (not isinstance(at, dict) or type(at.get("day")) is not int or at.get("phase") != "day"
            or type(day) is not int or at["day"] <= day or type(now) not in (int, float)
            or not 0 <= now < 1 or task.get("timing_error")):
        return False
    until_dawn = round(at["day"] - day - now, 4)
    return any(type(m.get("frog_recheck_days")) in (int, float)
               and 0 < m["frog_recheck_days"] <= until_dawn for m in shores)


def check_hunting_trip(plan,row):
    """Validate model-proposed detours, not user orders, trap checks or spoken lines."""
    control=row.get("interaction") or {}
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    if (b.get("prefab")!="wathgrithr" or control.get("mode")!="autonomous"
            or control.get("instruction") or control.get("messages")):return
    marks=(row.get("household") or {}).get("hunt_marks") or ()
    for task in plan.get("tasks") or ():
        target=task.get("target") or {}
        kind=target.get("type")
        label=(str(task.get("id",""))+" "+str(task.get("title",""))).lower()
        if kind=="attack" and guard_needs_protein(row):
            prey=next((e for e in o.get("enemies") or ()
                       if e.get("guid") and e["guid"]==target.get("target_guid")), {})
            if ((prey.get("prefab") or target.get("prefab")) in {"crow","robin","robin_winter","canary"}
                    and not prey.get("targeting_buddy") and not prey.get("targeting_owner")
                    and not prey.get("asleep") and not prey.get("frozen")):
                raise ValueError("Do not chase flying birds for emergency food. Pick up meat, check traps or hunt reachable ground prey.")
        if (kind=="drop_item" and ("mole" in label or "鼹鼠" in label) and guard_needs_protein(row)
                and b.get("hunger",0)<=.25*(b.get("hunger_max") or 120)):
            raise ValueError("No bait detours while starving. Prioritize available meat and verified prey.")
        if kind=="move_to" and point(target) and ("mole" in label or "鼹鼠" in label):
            if dist(target,b.get("position"))>8:
                raise ValueError("Do not travel to mole burrows. Take nearby prey or follow a recent frog report.")
        if kind=="attack" and target.get("prefab")=="rabbit":
            if not any(e.get("prefab")=="rabbit" and dist(e,b.get("position"))<=2
                       for e in o.get("enemies") or ()):
                raise ValueError("Only strike rabbits already within reach. Seek ore and close food.")
        if kind!="move_to" or not point(target):continue
        if ("rabbit" in label or "兔" in label) and not ("trap" in label or "陷阱" in label):
            if (dist(target,b.get("position"))>2
                    and not any(dist(target,h) < .01 for h in visible_trap_holes(o))):
                raise ValueError("Do not travel to old rabbit sightings. Prospect or take nearby food.")
        if any(k in label for k in ("pond","frog","蛙","池塘")):
            shores=[m for m in marks if m.get("kind") in ("frog","pond") and dist(m,target)<=18]
            if (shores and all(m.get("frog_recheck_days") for m in shores)
                    and not _pond_due_at_start(task, o.get("world") or {}, shores)):
                raise ValueError("Frogs are not due here. Pick another route.")


def site_key(kind,p):
    # Adjacent ponds can have completely different spawn timers.
    if kind=="pond":return (kind,round(p["x"],1),round(p["z"],1))
    return (kind,int(p["x"]//12),int(p["z"]//12))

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
                    key=site_key("pond",p)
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
                key=site_key(kind,e)
                # Keep separate birds even when two share a map cell. Reports of
                # the same bird from several scouts still collapse to one mark.
                if kind=="tallbird" and type(e.get("guid")) is int:
                    key=(kind,e["guid"])
                if (kind=="pond" and o["buddy"].get("prefab")=="wathgrithr"
                        and dist(o["buddy"].get("position"),e)<=16):
                    self.visited[key]=now
                if (kind in ("pond","spiderden") and (o.get("sister_ready") or
                        (o["buddy"].get("prefab")=="wathgrithr" and
                         GUARD_KIT<={i.get("prefab") for i in o.get("equipment") or () if i.get("usable")}))
                        and (o.get("world") or {}).get("phase")=="day"
                        and dist((o.get("buddy") or {}).get("position"),e)<=10):
                    # Only the site hint cools down. Fresh animals are never suppressed.
                    self.visited[key]=now
                mark=dict(kind=kind,x=round(e["x"],1),z=round(e["z"],1),by=slot)
                if kind=="pond":
                    # The fishing view lacks childspawner data. Do not let it
                    # overwrite a contemporaneous native positive sighting.
                    previous=current.get(key) or self.seen.get(key)
                    if e.get("frogs_out",0)>0:
                        mark["frogs_seen_at"]=now
                    elif "frogs_out" not in e and previous and "frogs_seen_at" in previous[1]:
                        mark["frogs_seen_at"]=previous[1]["frogs_seen_at"]
                current[key]=(now,mark)
        self.seen.update(current)
        live=[(k,v) for k,v in self.seen.items() if 0<=now-v[0]<(120 if k[0] in POIS else 8 if k[0] in SMALL_GAME else 35)]
        self.seen=dict(sorted(live,key=lambda kv:-kv[1][0])[:24])
        marks=[dict(m,age=int(now-t)) for key,(t,m) in self.seen.items()
               if key not in self.visited or key in self.pond_windows]
        # Reuse Fern's world graph beyond the live sighting window. A known
        # bank or nest only suggests a scouting destination, never a target.
        known=set(self.seen)|set(self.visited)
        for row in rows.values():
            for p in row.get("hunting_sites") or ():
                if (not point(p) or p.get("world_id")!=world or p.get("kind") not in ("pond","tallbirdnest")):
                    continue
                key=site_key(p["kind"],p)
                if key in known:continue
                known.add(key)
                marks.append(dict(kind=p["kind"],x=p["x"],z=p["z"],age=120,remembered=True))
        if clock is not None:
            self.pond_windows={k:v for k,v in self.pond_windows.items() if v[0]-.01 <= clock < v[1]}
            for mark in marks:
                wait=self.pond_windows.get(site_key(mark["kind"],mark))
                if wait:mark["frog_recheck_days"]=max(.0001,round(wait[1]-clock,4))
        frogs=[m for m in marks if m["kind"]=="frog" and m["age"]<20]
        for m in marks:
            seen_at=m.pop("frogs_seen_at",None)
            if m["kind"]!="pond" or m.get("frog_recheck_days"):continue
            if ((seen_at is not None and 0<=now-seen_at<35) or
                    any(dist(m,f)<=12 for f in frogs)):
                m["recent_frogs"]=True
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
    missing=wendy and not bag.get("abigail_flower") and (
        (o.get("sister_commands") or {}).get("reason")=="flower_missing"
        or not (o.get("sister_summoned") or o.get("sister_ready")))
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
    hunger_floor = .30 if row.get("_guard_short") and b.get("health", 0) >= 80 else .50
    if (b.get("prefab")!="wendy" or b.get("dead") or not o.get("bound")
            or not spectator(row) or not survival_goal(row) or c.get("instruction") or c.get("messages")
            or row.get("paused") or row.get("active_task_id") or danger(o) or board.get("residence_constraint")
            or (o.get("action") or {}).get("status")=="running" or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or any(t.get("status") not in ("done","failed","expired","cancelled") for t in board.get("tasks") or ())
            or b.get("health",0)<45 or b.get("hunger",0)<=hunger_floor*b.get("hunger_max",150)
            or w.get("phase")!="day" or w.get("season")!="autumn" or (w.get("seconds_until_next_phase") or 0)<60
            or any(i.get("product") in RATIONS for i in o.get("nearby") or ())):
        return
    if o.get("sister_summoned") is False and (b.get("inventory") or {}).get("abigail_flower"):
        return "summon",3
    if (o.get("sister_ready") and o.get("sister_target") in QUARRY
            and not any(e.get("hostile") and e.get("prefab") not in ("frog","spider") for e in o.get("enemies") or ())):
        return "hunt",5


def _hunt_room(buddy, product=None):
    """Aggregate prefab count includes backpack and gear. Prefer observed free slots."""
    from team_capabilities.perception.buddy_household import inventory_room
    return inventory_room(buddy, product)


def guard_loot(row,restricted):
    """Bind a loose drop or a server-verified clear nest to its current GUID."""
    from team_capabilities.perception.safety import danger,safe_pick
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    o=row["observation"]; b=o["buddy"]; bag=b.get("inventory") or {}
    if (danger(o) or "collect" not in o.get("capabilities",())
            or {"inventory","collect"}.intersection(restricted)):return
    products=("meat","froglegs","drumstick","smallmeat","silk","monstermeat","spidergland","tallbirdegg")
    choices=[]
    for item in o.get("nearby") or ():
        p=item.get("product");g=item.get("guid")
        nest=p=="tallbirdegg" and item.get("kind")=="pick" and item.get("prefab")=="tallbirdnest"
        if nest and (item.get("nest_lure") or (o.get("world") or {}).get("phase")!="day"
                     or any(e.get("prefab")=="tallbird" and e.get("health",1)>0 for e in o.get("enemies") or ())):
            continue
        if (p not in products or not _hunt_room(b,p) or not (nest or item.get("prefab")==p and item.get("kind")=="pickup")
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


def blocked_hunt_step(row, live, restricted, previous=()):
    """One local step around an obstructed bank, leaving the planner's hunt intact."""
    from team_capabilities.perception.safety import danger
    o=row["observation"]
    b=o["buddy"]
    pos=b.get("position")
    if (not point(pos) or danger(o) or o.get("escape") or b.get("dead")
            or b.get("freezing") or b.get("overheating") or frog_rain(o)
            or any((b.get("inventory") or {}).get(p) for p in RATIONS)):
        return
    targets=[t["target"] for t in live]
    if not all(t.get("type") in {"move_to","return_home","visit_building","explore","attack","inventory","eat"}
               for t in targets):
        return
    loot=guard_loot(row,restricted)
    if (loot and loot["prefab"] in MEAT
            and all(t.get("pickup_guid") != loot["pickup_guid"] for t in targets)):
        return loot
    dest=next((t for t in targets if t["type"]=="move_to" and point(t)),None)
    grid=o.get("perception") or {}
    if (not dest or dist(pos,dest)<6 or grid.get("cell_size")!=4 or grid.get("hazards")
            or "move" not in o.get("capabilities",()) or {"move","move_to"}.intersection(restricted)
            or (b.get("health") or 0)<=.35*(b.get("health_max") or 200)):
        return
    choices=[p for p in grid.get("points") or () if 4<=dist(p,pos)<=16]
    # Near water the native straight-line sampler can return zero legs.
    # Request one orthogonal step on surveyed ground via normal MOVE, never
    # a synthetic search point, diagonal across a corner or a distant jump.
    if not grid.get("points") and grid.get("walkable_points")==0:
        gx,gz=(math.floor(pos[k]/4+.5) for k in ("x","z"))
        land={(c["gx"],c["gz"]) for c in grid.get("cells") or () if c.get("land") is True}
        if (gx,gz) not in land:return
        choices=[dict(x=x*4,z=z*4) for x,z in land if abs(x-gx)+abs(z-gz)==1]
    candidates=[p for p in choices if dist(pos,p)>=3 and all(dist(p,old)>3 for old in previous)]
    if candidates:
        p=min(candidates,key=lambda p:(dist(p,dest),p["x"],p["z"]))
        return dict(type="move_to",x=p["x"],z=p["z"],arrival_radius=2)


# Companion E.arrived completes an ordinary move anywhere within 2.5 units.
# Match that radius only for hunting waypoints, never for precise interactions.
HUNT_ARRIVAL = 2.5


def _close_approach(pos,prey,d):
    # A 7-unit standoff still leaves the entire arrival disk inside 10.
    return dict(type="move_to",arrival_radius=HUNT_ARRIVAL,
                **{k:round(prey[k]+(pos[k]-prey[k])*7/d,2) for k in ("x","z")})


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


def frog_bank(o):
    """Only trust a current, local native spawner. A map marker cannot justify waiting."""
    b=o["buddy"]; w=o["world"]; pos=b.get("position")
    if (w.get("phase")!="day" or w.get("israining") or frog_rain(o)
            or (w.get("seconds_until_next_phase") or 0)<55 or w.get("season")=="winter"
            or (o.get("perception") or {}).get("hazards")
            or any(e.get("hostile") or e.get("prefab") in GAME|SMALL_GAME for e in o.get("enemies") or ())
            or any(e.get("product") in RATIONS for e in o.get("nearby") or ())):
        return
    banks=[]
    for p in (o.get("perception") or {}).get("pois") or ():
        if (p.get("prefab")!="pond" or p.get("frozen") or p.get("unsafe")
                or p.get("world_id",w.get("world_id"))!=w.get("world_id")
                or p.get("spawning") is not True or dist(pos,p)>20):
            continue
        delay=p.get("spawn_seconds")
        if (p.get("frogs_out") or 0)>0:
            seconds=3
        elif ((p.get("frogs_in") or 0)>0 and type(delay) in (float,int) and 0<=delay<=10):
            seconds=delay+2
        else:
            continue
        banks.append((seconds,dist(pos,p),p))
    if banks:return min(banks,key=lambda t:t[:2])


def wait_for_frog(row,restricted,now,windows):
    """Reserve a short idle scan, never an attack. Don't renew on a stalled timer."""
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    from team_capabilities.perception.safety import danger
    o=row["observation"]; b=o["buddy"]; c=row["interaction"]
    if (not row.get("_independent_cook") or not guard_needs_protein(row)
            or not spectator(row) or not survival_goal(row) or not o.get("bound")
            or c.get("instruction") or c.get("messages") or row.get("paused") or row.get("active_task_id")
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or (o.get("action") or {}).get("status")=="running" or danger(o) or o.get("escape")
            or b.get("freezing") or b.get("overheating") or not 0<b.get("hunger",0)<=.35*b.get("hunger_max",120)
            or b.get("health",0)<.65*b.get("health_max",200)
            or not {"combat","equip"}<=set(o.get("capabilities") or ())
            or {"attack","equip","work"}.intersection(restricted)
            or not any(e.get("usable") and e.get("prefab") in {"spear","spear_wathgrithr","hambat","axe","goldenaxe","pickaxe","goldenpickaxe"}
                       for e in o.get("equipment") or ())):
        return False
    bank=frog_bank(o)
    if not bank:return False
    seconds,d,p=bank
    if d>11 or b["hunger"]<.2*(seconds+15):return False
    key=site_key("pond",p)
    for old in list(windows):
        if now-windows[old][0]>=45:del windows[old]
    if key not in windows:
        if windows:return False
        windows[key]=(now,now+seconds)
    return now<windows[key][1]


def meal_bank(o, marks, gear, left, *, trio_home=None):
    """Daylight scouting only. Re-check combat, path and availability after each leg."""
    b=o["buddy"]; pos=b["position"]; bag=b.get("inventory") or {}
    if (frog_rain(o) or o["world"].get("israining") or bag.get("log",0)<2 or bag.get("cutgrass",0)<3
            or not gear.intersection({"spear","spear_wathgrithr","hambat","axe","goldenaxe","pickaxe","goldenpickaxe"})):
        return
    bank=frog_bank(o)
    if bank and bank[1]>11:
        _,d,p=bank
        return _close_approach(pos,p,d)
    # This early branch runs *before* the general detour check in route().
    # Two old map pins are not two productive ponds. Keep all other marks
    # available below for the hazard check, including old spider dens.
    shores=[m for m in marks if m.get("kind")=="pond" and point(m) and not m.get("frog_recheck_days")
            and (trio_home is None or not speculative_detour(m, pos, trio_home,
                                                            b["hunger"]/b["hunger_max"]))]
    choices=[]
    for m in marks:
        frog=m.get("kind")=="frog" and m.get("age",99)<8
        if not frog and m not in shores:continue
        d=dist(m,pos)
        if trio_home is not None and d>36:
            continue  # A transient sighting can vanish before a long approach.
        # Reserve time to verify, engage and roast. Never pursue an isolated stale rumour far away.
        group=any(2<dist(m,p)<=36 for p in shores)
        # A cluster permits a staged approach with a fresh scan every 72 units.
        # Budget four units per second only with enough hunger for the entire trip.
        prepared = group and b["hunger"]/.17 >= d/4+40
        daylight = (4 if prepared else 3)*(left-40)
        if not 16<d<=min(320,daylight,4*(b["hunger"]/.2+b["health"]-.65*b["health_max"]-30)):continue
        fresh=frog or m.get("recent_frogs")
        if not fresh and not group and d>85:continue
        if any(x.get("kind") not in {"pond","frog"}|SMALL_GAME and dist(m,x)<20 for x in marks):continue
        # Do not turn back towards an unconfirmed isolated pond after each
        # scouting leg if a reachable group still fits the food/light budget.
        # A distant spawner report is not a sighting of a live target.
        # Never turn back across the map for it ahead of a reachable cluster.
        single_hint = not (prepared or fresh and (frog or d<=85))
        choices.append((single_hint,d-(60 if fresh else 0)-(24 if group else 0),d,m))
    if choices:
        _,_,d,m=min(choices,key=lambda c:c[:2])
        step=min(72,d-11)/d
        return dict(type="move_to",arrival_radius=HUNT_ARRIVAL,**{k:round(pos[k]+(m[k]-pos[k])*step,2) for k in ("x","z")})


def quarry_pair(rows):
    """Share only a hunting site. Never follow an actor or attack from a report."""
    w, g = rows.get("buddy1") or {}, rows.get("buddy4") or {}
    w.pop("_quarry_hunt",None)
    g.pop("_hunt_edge",None)
    o = w.get("observation") or {}
    b = o.get("buddy") or {}
    go = g.get("observation") or {}
    world = (o.get("world") or {}).get("world_id")
    if not (w.get("_independent_cook") and g.get("_independent_cook") and world
            and (go.get("world") or {}).get("world_id")==world and b.get("prefab")=="wendy"
            and o.get("bound") and not b.get("dead") and guard_short(g) and guard_needs_protein(g)):
        return
    w["_quarry_hunt"]=True
    if not o.get("sister_summoned") or not (o.get("sister_active") or o.get("sister_ready")):
        return
    attacks = {(t.get("target") or {}).get("target_guid")
               for t in (w.get("current_task_board") or {}).get("tasks") or ()
               if t.get("status") in ("ready","in_progress") and (t.get("target") or {}).get("type")=="attack"}
    enemies = [e for e in o.get("enemies") or () if e.get("health",1)>0
               and (e.get("hostile") or e.get("prefab") in GAME)]
    if len(enemies)==1 and enemies[0].get("prefab")=="tallbird":
        bird=enemies[0]
        if (point(bird) and bird.get("guid") and bird["guid"] in attacks
                and dist(b.get("position"),bird)<=16):
            g["_hunt_edge"]=dict(x=bird["x"],z=bird["z"])


def _flock_ready(o):
    b=o["buddy"]
    return (b.get("health",0)>=.65*(b.get("health_max") or 200)
            and b.get("hunger",0)>=.30*(b.get("hunger_max") or 120)
            and b.get("sanity",0)>=.25*(b.get("sanity_max") or 120)
            and GUARD_KIT<={g.get("prefab") for g in o.get("equipment") or () if g.get("usable")})


def _outside_bird(birds, pos):
    """Pick an exposed edge from live contacts only. No attack through a flock."""
    if not 2 <= len(birds) <= 3 or not all(
            e.get("prefab")=="tallbird" and type(e.get("guid")) is int and e["guid"]>0
            and e.get("health",0)>0 and point(e) and not e.get("targeting_owner")
            and not e.get("leader") and not e.get("follower") for e in birds):
        return
    if len({e["guid"] for e in birds}) != len(birds):
        return
    candidates=[]
    for e in birds:
        d=dist(e,pos)
        if d>16 or not 0<=e.get("distance",99)<=16:
            continue
        others=[p for p in birds if p is not e]
        gap=min(dist(e,p) for p in others)
        if gap<1 or any(dist(pos,p)+1<d for p in others):
            continue
        # Prefer routes that leave other beaks behind the target.
        if any((e["x"]-pos["x"])*(p["x"]-pos["x"])+(e["z"]-pos["z"])*(p["z"]-pos["z"])<0
               and dist(p,pos)<6 for p in others):
            continue
        candidates.append((d,-gap,e["guid"],e))
    return min(candidates)[-1] if candidates else None


def route(row,slot,restricted,scouted=False,returned=None,*,attempt=0,tried=(),silk_run=False):
    from team_capabilities.survival.buddy_evening import light,spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    o=row["observation"];b=o["buddy"];w=o.get("world") or {};hh=row.get("household") or {}
    who=b.get("prefab")
    if who not in ("wendy","wathgrithr") or "hunt_marks" not in hh:return
    member=(hh.get("members") or {}).get(slot,{})
    pos=b.get("position");caps=set(o.get("capabilities") or ())
    from team_capabilities.perception.buddy_household import transfer_busy
    if (not member.get("verified") or member.get("jobs") or transfer_busy(hh, slot) or not w.get("world_id") or hh.get("world_id")!=w.get("world_id")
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
    # A planned hunt is separate from protective interception. The ledger
    # can suggest a scouting trip, but only live entities can be attacked.
    spear_hunt=(guard and row.get("_independent_cook") and w["phase"]=="day" and left>=35
                and {"combat","equip"}<=caps and not {"attack","equip","work"}.intersection(restricted)
                and b.get("health",0)>.25*(b.get("health_max") or 200)
                and any(g.get("prefab")=="spear_wathgrithr" and g.get("usable") for g in o.get("equipment") or ())
                and not w.get("issnowing") and not row.get("_urgent_offers"))
    if guard and not spear_hunt and (b.get("health") or 0)<=.35*(b.get("health_max") or 200):return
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
    if spear_hunt:
        # Re-evaluate after the drops actually enter inventory. Reserve time
        # to return, and eat before another fight when the first meal is due.
        second=(2<=inv.get("meat",0)<4 and left>70+distance/3
                and b.get("hunger",0)>.45*(b.get("hunger_max") or 120))
        birds=[e for e in o.get("enemies") or () if e.get("health",1)>0
               and (e.get("hostile") or e.get("prefab") in GAME or e.get("targeting_buddy") or e.get("targeting_owner"))]
        packed = row.get("_trio_hunter") and sum(inv.get(p,0) for p in COOKED)==1
        if (len(birds)>1 and not load and (guard_needs_protein(row) or packed)
                and _flock_ready(o) and left>60+distance/3 and _hunt_room(b)
                and all(h.get("prefab") in ("tallbird","tallbirdnest") for h in (o.get("perception") or {}).get("hazards") or ())):
            edge=_outside_bird(birds,pos)
            if edge:
                return dict(type="attack",target_guid=edge["guid"],min_health_ratio=.50)
        if ((not load and (guard_needs_protein(row) or packed) or second) and len(birds)==1
                and (inv.get("meat") or b.get("free_slots",15-len(inv))>0)
                and all(h.get("prefab") in ("tallbird","tallbirdnest") for h in (o.get("perception") or {}).get("hazards") or ())):
            bird=birds[0]
            if (bird.get("prefab")=="tallbird" and type(bird.get("guid")) is int and bird["guid"]>0
                    and bird.get("health",0)>0 and not bird.get("leader") and not bird.get("follower")
                    and not bird.get("targeting_owner") and 0<=bird.get("distance",99)<=16 and dist(bird,pos)<=16.1):
                return dict(type="attack",target_guid=bird["guid"],min_health_ratio=.25)
        if b["health"]<=.35*(b.get("health_max") or 200):return
    # Healthy hunter stays on a productive shore. Do not hoard when a
    # meat-only teammate is running out or the return window is closing.
    continue_hunt=(strategy.get("job") in ("hunt","fish","silk") and load<5 and not (guard and inv.get("meat",0)>=2)
        and (guard or strategy.get("guard_days",0)>.4 or not any(inv.get(p) for p in MEAT))
        and w.get("phase")=="day" and left>70+distance/3 and _hunt_room(b)
        and b.get("hunger",0)>.55*(b.get("hunger_max") or 150)
        and b.get("health",0)>.50*(b.get("health_max") or 150)
        and b.get("sanity",0)>.35*(b.get("sanity_max") or 120)
        and not w.get("israining") and not w.get("issnowing"))
    # Independent carriers bring leftovers on their own return, not on a
    # separate courier mission. Cooking and their own hunger still apply.
    if not guard and row.get("_independent_cook") and load and not silk_run:
        return
    if (guard and row.get("_independent_cook") and load and inv.get("meat",0)<2 and science_deferral(row)
            and b.get("hunger",0)>=.50*(b.get("hunger_max") or 120)
            and w.get("phase")=="day" and left>70+distance/3):
        return  # keep the meal on hand while completing field equipment
    if not continue_hunt and any(inv.get(p,0)>(returned or {}).get(p,0) for p in cargo):
        if guard and distance>8 and b.get("hunger",0)<=.45*(b.get("hunger_max") or 120):
            from team_capabilities.survival.buddy_ration20 import cooking_step
            if cooking_step(row,slot,restricted):
                return  # survival_step owns the local fire and its bounded search budget
        if distance>8 and b.get("hunger",0)>20 and home.get("id") and left>10+distance/3 and "home" in caps and "return_home" not in restricted:
            return dict(type="return_home",home_id=home["id"])
        return
    # Spend late daylight on an actual nearby frog, not a speculative walk.
    late = w["phase"]!="day" or left<55
    if ((late and not (guard and row.get("_independent_cook") and guard_needs_protein(row)
                       and left >= (30 if w["phase"]=="day" else 55)
                       and not w.get("israining")))
            or not b.get("hunger_max")
            or w.get("issnowing")
            or any(x.get("targeting_buddy") or x.get("targeting_owner") for x in o.get("enemies") or [])):return
    ratio=b.get("hunger",0)/b["hunger_max"]
    gear={g["prefab"] for g in o.get("equipment") or () if g.get("usable") and g.get("prefab")}
    combat=guard and "combat" in caps and not {"attack","equip","work"}.intersection(restricted)
    equipped=combat and "equip" in caps and GUARD_KIT<=gear and (b.get("health") or 0)>=.65*(b.get("health_max") or 200)
    short=ratio<.50 or left<90
    armed=(equipped and not short) or (spear_hunt and not load and guard_needs_protein(row))
    wendy_weapons={"spear","hambat","tentaclespike","batbat","nightsword","glasscutter","ruins_bat",
                   "axe","goldenaxe","pickaxe","goldenpickaxe"}
    wendy_bird=(not guard and b.get("prefab")=="wendy" and left>=55
                and "combat" in caps and not {"attack","equip"}.intersection(restricted)
                and o.get("sister_summoned") and (o.get("sister_ready") or o.get("sister_active"))
                and bool(gear.intersection(wendy_weapons))
                and (b.get("health") or 0)>=.65*(b.get("health_max") or 150)
                and ratio>=.35)
    local=[e for e in o.get("enemies") or () if e.get("health",1)>0 and (e.get("hostile") or e.get("prefab") in GAME)]
    if late and (not local or any(e.get("prefab")!="frog" for e in local)
                 or not any(dist(e,pos)<=10 for e in local)):
        return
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
                return _close_approach(pos,prey,d)
    critical = guard and ratio <= .25
    # With fuel and a free slot, use productive banks before hunger becomes critical.
    staged = (guard and ratio <= .35 and row.get("_independent_cook") and guard_needs_protein(row)
              and b.get("health",0) >= .65*b["health_max"] and w["phase"]=="day"
              and combat and {"move","search","equip"}<=caps and not {"move","move_to","search"}.intersection(restricted))
    if not _hunt_room(b):return
    if critical and not spear_hunt and (not guard_needs_protein(row) or (b.get("health") or 0)<.65*b["health_max"]):
        return
    if not guard and ratio<.50:return
    partner = bool(wendy_bird and row.get("_quarry_hunt") and not silk_run)
    shortage=partner or (row.get("_guard_needs_meat") and need_legs)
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
                if (row.get("_independent_cook") and not any(dist(e,pos)<=10 for e in local)
                        and not any(h.get("prefab")!="frog" for h in (o.get("perception") or {}).get("hazards") or ())
                        and "move" in caps and "move_to" not in restricted):
                    near=[e for e in local if 10<dist(e,pos)<=20 and 0<e.get("distance",99)<=20
                          and e.get("guid") not in tried and not e.get("leader") and not e.get("follower")]
                    if near:
                        prey=min(near,key=lambda e:dist(e,pos))
                        d=dist(prey,pos)
                        return _close_approach(pos,prey,d)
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
                return _close_approach(pos,prey,d)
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
        opportunistic_only=guard and row.get("_independent_cook")
        rabbits=[e for e in o.get("enemies") or () if e.get("prefab") in SMALL_GAME
                 and not (opportunistic_only and e["prefab"]=="rabbit" and dist(e,pos)>2)
                 and type(e.get("guid")) is int and e["guid"]>0 and e["guid"] not in tried
                 and (e.get("health") or 0)>0 and not e.get("leader") and not e.get("follower")
                 and 0<=e.get("distance",99)<=8 and dist(e,pos)<=8]
        if rabbits:
            return dict(type="attack",target_guid=min(rabbits,key=lambda e:e["distance"])["guid"],min_health_ratio=.50)
        if not critical and "move" in caps and "move_to" not in restricted:
            # Local prey beyond striking distance may not yet be on the team board.
            visible=[e for e in o.get("enemies") or () if e.get("prefab") in SMALL_GAME
                     and not (opportunistic_only and e["prefab"]=="rabbit")
                     and type(e.get("guid")) is int and e["guid"]>0 and e["guid"] not in tried
                     and (e.get("health") or 0)>0 and not e.get("leader") and not e.get("follower")
                     and 8<e.get("distance",99)<=18 and 8<dist(e,pos)<=18]
            near=[m for m in hh["hunt_marks"] if m["kind"] in SMALL_GAME and m["age"]<8 and m.get("by")!=slot
                  and not (opportunistic_only and m["kind"]=="rabbit")
                  and 8<dist(m,pos)<=(32 if "search" in caps and not short else 18)
                  ]
            near=[m for m in visible+near if dist(m,pos)+dist(m,home)<3*(left-20)
                  and not any(x["kind"] not in SMALL_GAME and dist(m,x)<18 for x in hh["hunt_marks"])]
            if near:
                m=min(near,key=lambda p:dist(p,pos))
                return dict(type="move_to",x=m["x"],z=m["z"],arrival_radius=3)

    # A short approach to the edge of an active hunt; the next scan must
    # confirm loose meat before picking it up. No waiting or delivery order.
    edge = row.get("_hunt_edge")
    if (guard and edge and guard_needs_protein(row) and left>=70 and "move" in caps
            and not {"move","move_to"}.intersection(restricted) and b["health"]>=.65*b["health_max"]):
        d=dist(pos,edge)
        if 22<d<=min(75,3*(b["hunger"]/.2-30)) and not any(
                x.get("kind") not in SMALL_GAME|{"pond","tallbirdnest","tallbird"}
                and dist(edge,x)<20 for x in hh["hunt_marks"]):
            return dict(type="move_to",x=round(edge["x"]+(pos["x"]-edge["x"])*18/d,2),
                        z=round(edge["z"]+(pos["z"]-edge["z"])*18/d,2),arrival_radius=2)
    if staged and not (spear_hunt and any(m.get("kind") in ("tallbird","tallbirdnest")
                                         and dist(pos,m)<=100 for m in hh["hunt_marks"])):
        bank = meal_bank(o,hh["hunt_marks"],gear,left,trio_home=home if row.get("_trio_hunter") else None)
        if bank:
            return bank
    if critical and not spear_hunt or not _hunt_room(b):
        return
    types=POND_HUNT|{"tallbird","tallbirdnest"} if (armed or wendy_bird) else POND_HUNT
    if silk_run:
        types={"spider","spiderden"}
    light_hunt = (guard and not armed and not equipped and guard_needs_protein(row) and combat and "equip" in caps
                  and (b.get("health") or 0)>=.65*b["health_max"]
                  and gear.intersection({"spear","spear_wathgrithr","hambat","axe","goldenaxe","pickaxe","goldenpickaxe"}))
    if (not guard or armed or equipped or light_hunt) and "move" in caps and "move_to" not in restricted:
        candidates=[]
        for m in hh["hunt_marks"]:
            if m["kind"] not in types or m.get("frog_recheck_days"):continue
            if row.get("_trio_hunter") and speculative_detour(m, pos, home, ratio):
                continue
            if staged and row.get("_trio_hunter") and m["kind"] in ("pond","frog") and dist(pos,m)>36:
                continue
            ready_bank=(guard and row.get("_independent_cook") and m["kind"]=="pond"
                        and guard_needs_protein(row) and short and not frog_rain(o)
                        and not w.get("israining") and left>=150
                        and inv.get("log",0)>=2 and inv.get("cutgrass",0)>=3)
            # A near-home bank is a scouting waypoint, never a remote attack.
            home_bank=ready_bank and dist(m,home)<=100
            if (m["kind"]=="pond" and m.get("remembered") and guard and row.get("_independent_cook")
                    and not home_bank and not m.get("recent_frogs")
                    and not gear.intersection({"spear_wathgrithr","spear","hambat"})
                    and inv.get("goldnugget",0)<2 and gear.intersection({"pickaxe","goldenpickaxe"})
                    and ratio>.35 and left>=120 and inv.get("log",0)>=2 and inv.get("cutgrass",0)>=3):
                continue  # Leave the morning prospecting window to the equipment planner.
            if light_hunt and m["kind"] not in ("pond","frog"):continue
            d=dist(m,pos)
            # A half-fed hunter can cover a short known route before starving.
            # A pond on cooldown and an unconfirmed distant bird are not food.
            reach=20 if short else 100
            if spear_hunt and short and m["kind"] in ("tallbird","tallbirdnest"):
                reach=100
            if partner and m["kind"] in ("tallbird","tallbirdnest") and not short:
                reach=180
            if partner and m["kind"] in POND_HUNT and not m.get("recent_frogs") and m["kind"]!="frog":
                continue
            if (short and guard and row.get("_independent_cook") and guard_needs_protein(row)
                    and m["kind"] in ("frog","pond") and left>=90):
                # An observed bank is worth a daylight approach across two legs.
                # Keep time for a failed search, cooking, and the trip home.
                prepared=(m["kind"]=="pond" and left>=150 and not w.get("israining")
                          and not w.get("frog_rain") and inv.get("log",0)>=2 and inv.get("cutgrass",0)>=3)
                reach=min(200 if prepared else 100, max(20, 3*(b["hunger"]/.2-65)))
            if d<=(16 if guard else 10) or d>reach or (d>20 and "search" not in caps):continue
            if d+(0 if spear_hunt and m["kind"] in ("tallbird","tallbirdnest") else dist(m,home))>3*(left-55):continue
            family=POND_HUNT if m["kind"] in POND_HUNT else {"tallbird","tallbirdnest"}
            if any(not x.get("remembered") and x["kind"] not in family|SMALL_GAME and dist(m,x)<18 for x in hh["hunt_marks"]):continue
            # Silk is useful, but a spider is not a source of edible frog legs.
            rank=int((guard or need_legs) and m["kind"] not in ("frog","pond"))
            if ready_bank and m.get("recent_frogs"):rank=-3
            elif home_bank and m.get("remembered"):rank=-1
            if guard and m["kind"]=="frog" and m["age"]<8:rank=-4
            if (guard or wendy_bird) and m["kind"] not in POND_HUNT:
                # Scout the near rim, then reassess the live flock and escape lane.
                others=[x for x in hh["hunt_marks"] if x is not m and x["kind"]=="tallbird" and dist(m,x)<18]
                if others and not (spear_hunt and _flock_ready(o) and len(others)+(m["kind"]=="tallbird")<=3
                                   and all(dist(m,x)>=1 and dist(x,pos)>=d-1 for x in others)):continue
                rank=-1 if m["kind"]=="tallbird" and m["age"]<8 else 2
                if partner:
                    rank=-5 if m["kind"]=="tallbird" else -2
                if armed and row.get("_independent_cook") and guard_needs_protein(row) and ratio>=.6:
                    rank=-3 if m["kind"]=="tallbird" and m["age"]<8 else -1
                if spear_hunt and armed:
                    rank=-5 if m["kind"]=="tallbird" and m["age"]<8 else -2
            if (armed and m["kind"]=="frog" and m["age"]<8
                    and sum((hh.get("stock") or {}).get(p,0) for p in RATIONS)<4):
                rank=-2  # Reliable edible drops before a much longer tallbird fight.
            candidates.append((rank,d+(16 if m["kind"] in POIS else 0)+m["age"]*.3,m,d))
        if candidates:
            # Compare only feasible alternatives. A stale empty pond should
            # never displace a fresh sighting merely because it is nearer.
            def trip_rank(item):
                rank, travel, mark, distance = item
                if not need_legs and mark["kind"] in ("pond", "frog") and distance > 20:
                    _, extra = pond_trip_cost(pos, mark, home)
                    if mark["kind"] == "pond" and mark.get("remembered") and not mark.get("recent_frogs"):
                        rank += 3
                    if extra >= 12.5 and not any(
                            n["kind"] == "pond" and n.get("recent_frogs") and not n.get("frog_recheck_days")
                            and 2 < dist(mark, n) <= 24 for n in hh["hunt_marks"]):
                        rank += 4
                return rank, travel
            _,_,m,d=min(candidates,key=trip_rank)
            stop=12 if guard or partner else 7
            if d>100:
                stop=d-85  # Re-evaluate the pond and food budget on approach.
            return dict(type="move_to",x=round(m["x"]+(pos["x"]-m["x"])*stop/d,2),
                        z=round(m["z"]+(pos["z"]-m["z"])*stop/d,2),
                        arrival_radius=HUNT_ARRIVAL if m["kind"] in ("pond","frog") else 2)
    # A guard may already be far out when she finishes her first torch.
    # Budget the trip in daylight. Unarmed scouts still look for loose meat.
    limit=6 if (guard or shortage) and not short else 3
    # Wendy may already be out at the quarry. Keep the time-to-home
    # budget even when scouting beyond the normal camp radius.
    radius=220 if guard else (320 if partner and not short else 120)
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
        if partner and not short:
            stops=["tallbirdnest"] if "tallbirdnest" not in visible else []
            ores=[s for s in hh.get("gold_sites") or () if 16<dist(pos,s)<3*(left-55)]
            if ores and attempt<2:
                p=min(ores,key=lambda m:dist(pos,m))
                direction=("east","ne","north","nw","west","sw","south","se")[
                    round(math.atan2(p["z"]-pos["z"],p["x"]-pos["x"])*4/math.pi)%8]
        products=[*HUNT_DROPS,"cookedmeat","cookedsmallmeat"] if guard else list(HUNT_DROPS)
        if silk_run:
            products=["silk"]
        return dict(type="explore",cells=4 if short or guard else 8,direction=direction,
                    **({"stop_on_pois":stops} if stops else {}),stop_on_products=products)
