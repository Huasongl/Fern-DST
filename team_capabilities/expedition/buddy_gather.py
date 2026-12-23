"""One autonomous bulk gathering goal per actor. Store product names, never stale GUIDs."""
from collections import Counter
from uuid import uuid4

# Vanilla stack sizes. Gold for the first science machine is an exact prerequisite.
STACK = {"cutgrass":40,"twigs":40,"flint":40,"log":20,"rocks":40}
FINISHED = {"done","expired","failed","cancelled"}
PREFIX = "bulk_"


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


def safe_window(row):
    o = row["observation"]
    b,w = o["buddy"],o.get("world") or {}
    if (w.get("phase") not in ("day","dusk") or (w.get("phase")=="dusk" and w.get("seconds_until_next_phase",0)<45)
            or b.get("dead") or b.get("freezing") or b.get("overheating")
            or not 10 < b.get("temperature",30) < 60 or len(b.get("inventory") or {})>=14
            or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or row.get("_urgent_offers")):
        return False
    return all(b.get(k,0)>fraction*b.get(k+"_max",1)
               for k,fraction in (("health",.45),("hunger",.5),("sanity",.35)))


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
        order=sorted(opts,key=lambda p:(p in reserved,p!=preferred,opts[p],p))
        for p in order:
            if p not in self.queue and bag[p]<STACK[p]:self.queue.append(p)
        # The same task can resume beyond the last visible patch. Never search
        # on the strength of a stale GUID. The executor chooses the next frontier.
        can_search="search" in o["capabilities"] and "search" not in restricted
        if "inventory" in restricted or "collect" in restricted or "collect" not in o["capabilities"]:return
        resume=self.queue[0] if self.queue else None
        candidates=[p for p in self.queue if self.retry.get(p,0)<=now and bag[p]<STACK[p]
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
        p=next((p for p in candidates if p not in reserved),next(iter(candidates),None))
        if not p:return
        self.queue.remove(p)
        self.queue.insert(0,p)
        target=dict(type="inventory",prefab=p,count=STACK[p],
                    allow_search="search" in o["capabilities"] and "search" not in restricted)
        return dict(id=PREFIX+uuid4().hex[:12],title="整组采集",focus=True,priority=1,
                    search_budget_seconds=50,search_budget_distance=140,target=target)
