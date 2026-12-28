"""One autonomous bulk gathering goal per actor. Store product names, never stale GUIDs."""
from collections import Counter
from uuid import uuid4
from team_capabilities.perception.safety import recovered_at_cap

# Vanilla stack sizes. Gold for the first science machine is an exact prerequisite.
STACK = {"cutgrass":40,"twigs":40,"flint":40,"log":20,"rocks":40}
# Before science the host needs a torch reserve, both basic tools and
# enough logs for the lab plus emergency heat. Do not chase whole stacks.
SOLO_START = {"cutgrass":5,"twigs":6,"flint":3,"log":6,"rocks":6}
SOLO_KITCHEN = dict(SOLO_START, twigs=8, rocks=9)
FINISHED = {"done","expired","failed","cancelled"}
PREFIX = "bulk_"


def project_limit(row, product, have):
    """Bound a local refill by the next construction shortage and yield for reassessment."""
    queue = (row.get("_goal_queue") or {}).get("建造") or {}
    if not queue:
        return STACK[product]
    gaps = [g["单项目估缺"][product] for g in queue.values()
            if g.get("状态")=="备料" and (g.get("单项目估缺") or {}).get(product,0)>0]
    if gaps:
        return min(STACK[product],have+min(4,gaps[0]))
    # Leave direct kit and survival requests intact. Incidental pickups do not
    # authorize an expedition for a full stack or a second team stockpile.
    return min(SOLO_START[product],have+2)


def first_gold_shift(row):
    """Opening duty in a verified four-buddy world, independent of the current job."""
    from team_capabilities.camp.buddy_supply import needs_lab
    o = row.get("observation") or {}
    w = o.get("world") or {}
    hh = row.get("household") or {}
    return (w.get("season") == "autumn" and 1 <= (w.get("day") or 0) <= 5
            and bool(w.get("world_id")) and hh.get("world_id") == w["world_id"]
            and set(hh.get("members") or {}) == {"buddy1","buddy2","buddy3","buddy4"}
            and (hh["members"].get("buddy3") or {}).get("verified")
            and not (hh.get("stock") or {}).get("goldnugget")
            and not ((o.get("buddy") or {}).get("inventory") or {}).get("goldnugget")
            and row.get("_mapped_lab") != w["world_id"]
            and not {"researchlab","researchlab2"}.intersection(hh.get("buildings") or ())
            and needs_lab(o))


def visible_first_gold(row, slot, restricted):
    """Let the existing pickup planner handle a safe drop between native actions."""
    from team_capabilities.expedition.buddy_detour20 import loose_material
    from team_capabilities.perception.safety import safe_pick
    o = row["observation"]
    if (slot == "buddy4" or not first_gold_shift(row)
            or "collect" not in o.get("capabilities", ()) or {"inventory","collect"}.intersection(restricted)
            or row.get("active_task_id") or (o.get("action") or {}).get("status") == "running"):
        return False
    hh = row["household"]
    for d,target in loose_material(row,slot,Counter(o["buddy"].get("inventory") or {}),hh.get("stock") or {}):
        if target["prefab"] == "goldnugget":
            return any(i.get("product")=="goldnugget" and i.get("distance")==d and safe_pick(o,i)
                       for i in o.get("nearby") or ())
    return False


def safe_work_health(b):
    """Low-health safe-area gathering/mining floor (combat keeps stricter thresholds)."""
    from team_capabilities.perception.buddy_household import _valid
    hp, base = b.get("health"), b.get("health_max")
    if not (_valid(hp) and _valid(base) and base > 0 and hp > 0):
        return False
    if recovered_at_cap(b):
        return True
    return hp >= 35 and hp > 0.30 * base


def safe_window(row, *, stack_limit=14):
    o = row["observation"]
    b,w = o["buddy"],o.get("world") or {}
    if (w.get("phase") not in ("day","dusk") or (w.get("phase")=="dusk" and w.get("seconds_until_next_phase",0)<45)
            or b.get("dead") or b.get("freezing") or b.get("overheating")
            or not 10 < b.get("temperature",30) < 60 or len(b.get("inventory") or {})>=stack_limit
            or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or row.get("_urgent_offers")):
        return False
    return ((recovered_at_cap(b) or b.get("health",0)>.45*b.get("health_max",1))
            and b.get("hunger",0)>.5*b.get("hunger_max",1)
            and b.get("sanity",0)>.35*b.get("sanity_max",1))


def safe_mining_window(row, *, stack_limit=14, min_food=.50, guard_trip=False):
    """Safe-area mining/gathering window: separates passive work from combat and counts carried rations."""
    from team_capabilities.camp.buddy_supply import hunger_ready
    o = row["observation"]
    b, w = o["buddy"], o.get("world") or {}
    if (w.get("phase") not in ("day", "dusk")
            or (w.get("phase") == "dusk" and w.get("seconds_until_next_phase", 0) < 45)
            or b.get("dead") or b.get("freezing") or b.get("overheating")
            or not 10 < b.get("temperature", 30) < 60 or len(b.get("inventory") or {}) >= stack_limit
            or row.get("review_reason") in ("return_at_risk", "return_deadline_missed")
            or row.get("_urgent_offers")):
        return False
    # Safe spear preparation already passed first_guard's health and threat checks.
    # Do not apply the general worker percentage to a revived Wigfrid a second time.
    revived = (guard_trip and row.get("_independent_cook") and b.get("prefab")=="wathgrithr"
               and w.get("phase")=="day" and b.get("health",0)>=40)
    from team_capabilities.combat.buddy_hunts import guard_needs_protein
    return ((revived or safe_work_health(b))
            and ((revived and guard_needs_protein(row)) or hunger_ready(o, min_food, min_raw=0.35, row=row))
            and b.get("sanity", 0) > 0.35 * b.get("sanity_max", 1))


def available(row,restricted):
    from team_capabilities.perception.safety import safe_pick
    o=row["observation"]
    caps=set(o.get("capabilities") or ())-set(restricted)
    if "collect" not in caps or "inventory" in restricted:return {}
    skip=set(row.get("unsafe_products") or ())
    busy=set(o.get("_team_claimed_guids") or ())
    choices={}
    def add(p,item):
        d=item.get("distance",999)
        if (p in STACK and p not in skip and item.get("guid") and item["guid"] not in busy
                and item.get("can_take") is not False and 0<=d<=15 and safe_pick(o,item)):
            choices[p]=min(d,choices.get(p,999))
    for item in o.get("nearby") or ():
        add(item.get("product"),item)
    if {"work","equip"}<=caps:
        tools={a for tool in o.get("equipment") or () if tool.get("usable") for a in tool.get("tools") or ()}
        for item in o.get("work_targets") or ():
            op=item.get("work")
            if op not in tools or item.get("remaining",1)<=0:continue
            if op=="CHOP" and "log" in item.get("products",()):add("log",item)
            if op=="MINE" and "rocks" in item.get("products",()):add("rocks",item)
    return choices


class GatherQueue:
    def __init__(self):
        self.queue=[]
        self.retry={}
        self.active=None
        self.stalled=None
        self.empty_since=None

    def observe(self,row,now):
        bag=row["observation"]["buddy"].get("inventory") or {}
        tasks=(row.get("current_task_board") or {}).get("tasks") or []
        task=next((t for t in tasks if t.get("id")==self.active),None)
        if task and task.get("status") not in FINISHED:
            if task.get("status")=="blocked":
                if self.stalled is None:self.stalled=now
            else:self.stalled=None
            return task
        if task and self.queue:
            p=self.queue[0]
            if task.get("status")=="done" or bag.get(p,0)>=STACK[p]:
                self.queue.pop(0)
            else:self.defer(p,now)
        self.active=None
        self.stalled=None
        self.empty_since=None
        self.queue[:]=[p for p in self.queue if bag.get(p,0)<STACK[p]]

    def depleted(self,row,product,restricted,now):
        """Switch only at a native action boundary after repeated complete observations."""
        o=row["observation"]
        if o.get("resources_complete") is not True or (
                product in ("log","rocks") and o.get("work_targets_complete") is not True):
            self.empty_since=None
            return False
        opts=available(row,restricted)
        bag=o["buddy"].get("inventory") or {}
        if product in opts or not any(d<=9 and bag.get(p,0)<STACK[p] and self.retry.get(p,0)<=now
                                     for p,d in opts.items()):
            self.empty_since=None
            return False
        if self.empty_since is None:self.empty_since=now
        return (now-self.empty_since>=3 and not row.get("active_task_id")
                and (o.get("action") or {}).get("status")!="running")

    def defer(self,p,now):
        # A depleted or unreachable patch must not immobilize the party.
        self.retry[p]=now+25
        if p in self.queue:
            self.queue.remove(p)
            self.queue.append(p)

    def offer(self,row,slot,restricted,now,preferred=None,reserved=()):
        from team_capabilities.survival.buddy_evening import light,spectator
        from team_capabilities.camp.buddy_foundation import survival_goal
        from team_capabilities.perception.safety import danger
        o=row["observation"]
        b=o["buddy"]
        board=row.get("current_task_board") or {}
        if (not safe_window(row) or not survival_goal(row) or not spectator(row)
                or row["interaction"].get("instruction") or row.get("active_task_id")
                or (o.get("action") or {}).get("status")=="running" or danger(o)
                or any(t.get("status") not in FINISHED for t in board.get("tasks") or ())
                or not light(o) or b.get("dead") or o["world"].get("season")!="autumn"):
            return
        bag=Counter(b.get("inventory") or {})
        opening=first_gold_shift(row)
        from team_capabilities.runtime.buddy_config import is_wendy_host
        from team_capabilities.camp.buddy_supply import needs_lab
        hh=row.get("household") or {}
        solo_start=(is_wendy_host(row,slot) and set(hh.get("members") or {})=={slot}
                    and hh.get("world_id")==o["world"].get("world_id") and needs_lab(o,hh))
        limits=SOLO_START if solo_start else STACK
        if not solo_start and slot=="buddy1" and is_wendy_host(row,slot):
            from team_capabilities.camp.solo_kitchen import stage
            if stage(row)=="build":
                # Keep incidental gathering local until the first pot is built.
                solo_start=True
                limits=SOLO_KITCHEN
        mission=(row.get("_strategy") or {}).get("job")
        if mission in ("hunt","fish","silk","deliver","camp","charcoal"):
            return
        if mission in STACK:
            preferred=mission
        if opening and ((slot=="buddy3" and mission not in STACK) or visible_first_gold(row,slot,restricted)):
            # Ordinary single pickups remain available. Never turn the miner's
            # tool supplies or a nearby gold drop into a forty-item detour.
            return
        opts=available(row,restricted)
        if opening and (preferred=="flint" or ("flint" in opts and bag["flint"]<2)):
            # Let a one-step tool supply request through unchanged.
            return
        # Preserve committed work. Pick a distinct first material when possible.
        if solo_start:
            # Do not stretch a local pickup into a frontier search. Only
            # dedicated tool/mineral jobs should lead the host out of sight.
            self.queue.clear()
        order=sorted(opts,key=lambda p:(p in reserved,solo_start and p not in ("flint","twigs"),p!=preferred,opts[p],p))
        for p in order:
            if p not in self.queue and bag[p]<limits[p]:self.queue.append(p)
        # The same task can resume beyond the last visible patch. Never search
        # on the strength of a stale GUID. The executor chooses the next frontier.
        can_search=not solo_start and "search" in o["capabilities"] and "search" not in restricted
        if "inventory" in restricted or "collect" in restricted or "collect" not in o["capabilities"]:return
        resume=self.queue[0] if self.queue else None
        candidates=[p for p in self.queue if self.retry.get(p,0)<=now and bag[p]<limits[p]
                    and not (opening and p=="flint")
                    and p not in (row.get("unsafe_products") or ())
                    and (p in opts or (can_search and p==resume and bag[p] and p in {"cutgrass","twigs","flint"}))]
        # Prefer different products, but only an actual claimed GUID is exclusive.
        # A deferred stack outside sight must not draw us past a fresh patch.
        local=[p for p in candidates if p in opts]
        if local:
            candidates=local
        if mission in candidates:
            candidates=[mission]
        from team_capabilities.camp.buddy_production_shift import surplus
        candidates=[p for p in candidates if not surplus(row,p)]
        building = not solo_start and (row.get("_goal_queue") or {}).get("建造")
        if building:
            candidates=[p for p in candidates if p in opts and project_limit(row,p,bag[p])>bag[p]]
            needed={p for g in building.values() if g.get("状态")=="备料" for p in g.get("单项目估缺",{})}
            candidates=[p for p in candidates if p in needed] or candidates
        p=next((p for p in candidates if p not in reserved),next(iter(candidates),None))
        if not p:return
        self.queue.remove(p)
        self.queue.insert(0,p)
        count=limits[p]
        if building:
            count=project_limit(row,p,bag[p])
            can_search=False
        target=dict(type="inventory",prefab=p,count=count,allow_search=can_search)
        if not solo_start and count<STACK[p]:
            return dict(id=PREFIX+uuid4().hex[:12],title="建家短采",focus=True,priority=1,target=target)
        return dict(id=PREFIX+uuid4().hex[:12],title="开局小批采集" if solo_start else "整组采集",focus=True,priority=1,
                    search_budget_seconds=50,search_budget_distance=140,target=target)
