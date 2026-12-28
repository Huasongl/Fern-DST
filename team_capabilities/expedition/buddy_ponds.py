"""Local, per-world dispatch for shore visits. Only the game reports actionable GUIDs."""
from dataclasses import dataclass
import time

from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.combat.buddy_hunts import RATIONS, dist, live_ponds, point
from team_capabilities.perception.buddy_household import _counts, team_world
from team_capabilities.camp.buddy_supply import expedition_risk
from team_capabilities.expedition.buddy_water_trip import WaterTrip
from executor.area_reservations import AreaReservations


WATER = "农田取水"
CAST = "池塘钓鱼"
WALK = "前往钓点"
ROD = "制作钓竿"
BACK = "送鱼回营"
KIT = "钓竿交接"
TITLES = frozenset({WATER, CAST, WALK, ROD, BACK, KIT})
FISH = ("pondfish", "fishmeat_small", "fishmeat_small_cooked")
FINAL = {"done", "failed", "expired", "cancelled"}


def _obs(row):
    return row.get("observation") or {}


def _enabled(row):
    o = _obs(row)
    b = o.get("buddy") or {}
    return (o.get("bound") and b.get("guid") and not b.get("dead") and point(b.get("position"))
            and not row.get("paused") and not (row.get("interaction") or {}).get("instruction")
            and spectator(row) and survival_goal(row))


def _tasks(row):
    return (row.get("current_task_board") or {}).get("tasks") or ()


def _ready(slot, row):
    o = _obs(row)
    member = ((row.get("household") or {}).get("members") or {}).get(slot) or {}
    return (row.get("ready") and not row.get("active_task_id") and not member.get("jobs")
            and not (o.get("action") or {}).get("status") == "running"
            and not any(t.get("status") not in FINAL for t in _tasks(row))
            and row.get("review_reason") not in ("return_at_risk", "return_deadline_missed"))


def _permitted(target, blocked):
    return target["type"] not in blocked and not (target.get("recipe_id") and "craft" in blocked)


def _home(row):
    return (_obs(row).get("places") or {}).get("home") or row.get("camp_portal")


def _stock(row, slot):
    """Never transfer a reserved stack or count a projected receipt as inventory."""
    member = ((row.get("household") or {}).get("members") or {}).get(slot) or {}
    return _counts(member.get("available")) & _counts(_obs(row)["buddy"].get("inventory"))


def _fish_demand(rows):
    """A distant bag isn't dinner. Count only usable camp stock and confirmed returns."""
    from team_capabilities.camp.buddy_camp_pantry import _bag, _box, _food, _spare, CAMP_RADIUS
    guard = rows.get("buddy4")
    if not guard:
        bags = [_counts(_obs(r)["buddy"].get("inventory")) for r in rows.values()]
        return False, sum(bag[p] for bag in bags for p in RATIONS)<2
    if not ((guard.get("household") or {}).get("members") or {}).get("buddy4",{}).get("verified"):
        return False, False
    home = _home(guard)
    b = _obs(guard)["buddy"]
    world = (_obs(guard).get("world") or {}).get("world_id")
    supply = 0
    own = 0
    bank = None
    for s,r in rows.items():
        o = _obs(r)
        m = ((r.get("household") or {}).get("members") or {}).get(s) or {}
        if not m.get("verified") or r["household"].get("world_id") != world:
            continue
        if s == "buddy4":
            bag = _bag(r,s)
            own = sum(bag[p] for p in RATIONS)
            continue
        if (dist(_home(r),home)>2 or expedition_risk(o) or not o["buddy"].get("hunger_max")
                or not r.get("ready") or r.get("review_reason") in ("return_at_risk","return_deadline_missed")
                or (r.get("interaction") or {}).get("messages") or r["household"].get("transfers")):
            continue
        d = dist(o["buddy"]["position"],home)
        active = r.get("active_task_id")
        if d>CAMP_RADIUS:
            if not active or not any(t.get("id")==active and t.get("status")=="in_progress"
                    and (t.get("target") or {}).get("type")=="return_home"
                    and t["target"].get("home_id")==_home(r).get("id") for t in _tasks(r)):
                continue
        elif active or not _ready(s,r):
            continue
        # Conservative walk budget at the same pace used by the pantry.
        if max(d,dist(b["position"],home))/3 + 8 > b.get("hunger",0)/.20:
            continue
        spare = _spare(r,s)
        supply += sum(spare[p] for p in RATIONS)
    # Use only a live, authorized box seen by the guard, not a remembered chest.
    if "storage" in _obs(guard).get("capabilities",()):
        bank = _box(guard,"buddy4")
    if bank:
        food = _food(bank.get("items"))
        supply += sum(food[p] for p in RATIONS)
    # One confirmed meal satisfies a short guard; otherwise aim for two rations.
    return own == 0 and supply == 0, (own+supply < 2 if own else supply == 0)


def _rod_exists(rows):
    return any((_obs(r).get("fishing") or {}).get("rod")
               or (_obs(r)["buddy"].get("inventory") or {}).get("fishingrod")
               or any(t.get("status") not in FINAL and (t.get("target") or {}).get("recipe_id")=="fishingrod"
                      for t in _tasks(r))
               for r in rows.values())


def _sites(row):
    o = _obs(row)
    world = o.get("world") or {}
    pos = o["buddy"]["position"]
    for p in live_ponds(o):
        yield p, True
    for p in row.get("pond_sites") or ():
        if (p.get("prefab")=="pond" and p.get("fish_left") != 0 and not (p.get("unsafe") or p.get("frozen"))
                and p.get("world_id",world.get("world_id"))==world.get("world_id")
                and 2.5<=dist(p,p.get("approach"))<=6.5 and dist(pos,p)>7):
            yield p, False


def reserve_rod_silk(rows):
    """Do not commit the first pair of silk to another project until a rod exists."""
    if not team_world(_obs(r) for r in rows.values()):
        return False
    rows = {s:r for s,r in rows.items() if _enabled(r)}
    if "buddy4" not in rows or _rod_exists(rows) or not _fish_demand(rows)[0]:
        return False
    for s,r in rows.items():
        o = _obs(r)
        if (s=="buddy4" or o["world"].get("season")=="winter" or not o.get("fishing")
                or "pond_fish" not in o.get("capabilities",()) or expedition_risk(o)):
            continue
        if any(dist(p,_home(r))<=100 for p,_ in _sites(r)):
            return True
    return False


def _camp_stock(rows, home, world, busy=()):
    people = {}
    for s,r in rows.items():
        obs = _obs(r)
        b = obs["buddy"]
        hh = r.get("household") or {}
        if (s in busy or not _ready(s,r) or hh.get("transfers") or hh.get("world_id")!=world
                or not (hh.get("members") or {}).get(s,{}).get("verified")
                or (r.get("interaction") or {}).get("messages") or expedition_risk(obs)
                or b.get("freezing") or b.get("overheating") or not light(obs)
                or dist(_home(r),home)>2 or dist(b["position"],home)>8
                or any(not b.get(v+"_max") or b.get(v,0)<=.5*b[v+"_max"] for v in ("health","hunger","sanity"))
                or max(len(b.get("inventory") or {}),len(b.get("items") or ()))>=12):
            continue
        people[s] = _stock(r,s)
        if s=="buddy4":
            # Leave the guard's own spear and emergency lighting supplies untouched.
            people[s].pop("twigs",None)
    return people


def rod_reserve_by_slot(rows, restrictions=None):
    """Budget one rod for the entire camp, not one rod per survivor."""
    if not reserve_rod_silk(rows):
        return {}
    restrictions = restrictions or {}
    wendy = rows.get("buddy1")
    if not wendy or not _enabled(wendy) or "pond_fish" in restrictions.get("buddy1",()):
        return {}
    active = {k:r for k,r in rows.items() if _enabled(r)}
    people = _camp_stock(active,_home(wendy),_obs(wendy)["world"]["world_id"])
    eligible = [s for s in people if "give_buddy" in _obs(rows[s]).get("capabilities",())
                and "give_buddy" not in restrictions.get(s,())]
    result = {}
    for p in ("silk","twigs"):
        remaining = 2
        for s in sorted(eligible,key=lambda k:(-people[k][p],k)):
            amount = min(remaining, people[s][p])
            if amount:
                result.setdefault(s,{})[p] = amount
                remaining -= amount
    return result


@dataclass
class FishingTrip:
    slot: str
    guid: int
    site: dict
    deadline: float
    task: str = ""
    title: str = ""


class PondDispatch:
    """One fishing errand for the team. Irrigation and fishing share a pond lease."""
    def __init__(self, clock=time.monotonic):
        self.leases = AreaReservations(clock)
        self.water = WaterTrip()
        self.trip = None
        self.rest = {}
        self.water_identity = None

    def _release(self, now, delay=0):
        trip = self.trip
        if not trip:
            return
        self.leases.release(trip.slot, "pond")
        if delay:
            self.rest[self._key(trip.site)] = now + delay
        self.trip = None

    @staticmethod
    def _key(site):
        return round(site["x"], 1), round(site["z"], 1)

    def _open(self, slot, site):
        return point(site) and self.leases.available(slot, "pond", site["x"], site["z"])

    def _hold(self, slot, site):
        return self.leases.reserve(slot, "pond", site["x"], site["z"], ttl=12)

    def accepted(self, slot, task):
        if self.trip and slot == self.trip.slot and task["title"] in TITLES - {WATER}:
            self.trip.task, self.trip.title = task["id"], task["title"]

    def _water_order(self, rows, now, denied, busy):
        slot = "buddy2"
        row = rows.get(slot, {})
        identity = (_obs(row).get("buddy") or {}).get("guid")
        if identity != self.water_identity or not row or "farm_plot" in denied:
            self.water.reset()
            self.leases.release(slot, "pond")
            self.water_identity = identity
        if not row or "farm_plot" in denied:
            return
        if self.trip and self.trip.slot == slot:
            return
        occupied = slot in busy or not _ready(slot, row)
        if not self.water.active and occupied:
            return
        sites = [p for p in row.get("pond_sites") or () if self._open(slot, p)]
        # Observe danger/filled cans even while the actor is occupied, but never spend an attempt.
        snapshot = dict(row, active_task_id="occupied") if occupied else row
        target = self.water.target(slot, snapshot, now, sites)
        if self.water.pond:
            if not self._hold(slot, self.water.pond):
                self.water.reset()
                return
        else:
            self.leases.release(slot, "pond")
        if target and not occupied and _permitted(target, denied):
            return WATER, target

    def _rod_orders(self, rows, restrictions, busy, now, rods):
        """Pool only uncommitted camp stock, re-reading all bags after each native handoff."""
        wendy = rows.get("buddy1")
        if not wendy or "pond_fish" in restrictions.get("buddy1", ()):
            return {}
        o = _obs(wendy)
        w = o["world"]
        home = _home(wendy)
        if (o["buddy"].get("prefab")!="wendy" or not o.get("fishing") or not point(home)
                or "pond_fish" not in o.get("capabilities",()) or w.get("phase")!="day"
                or w.get("season")=="winter" or (w.get("seconds_until_next_phase") or 0)<60
                or (o.get("fishing") or {}).get("rod")
                or not any(self._open("buddy1",p) and self.rest.get(self._key(p),0)<=now
                           and dist(p,home)<=100 for p,_ in _sites(wendy))):
            return {}
        people = _camp_stock(rows, home, w["world_id"], busy)
        if "buddy1" not in people:
            return {}
        def can_give(s):
            return ("give_buddy" in _obs(rows[s]).get("capabilities",())
                    and "give_buddy" not in restrictions.get(s,()))
        def handoff(sender, receiver, product, count):
            src, dst = (_obs(rows[s])["buddy"]["position"] for s in (sender,receiver))
            if dist(src,dst)<=3:
                return {sender:(KIT,dict(type="give_buddy",target_buddy_id=receiver,prefab=product,count=count))}
            # Meet at a fixed camp anchor, never chase the other actor.
            return {s:(KIT,dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=1.4))
                    for s,pos in ((sender,src),(receiver,dst)) if dist(pos,home)>1.4
                    and "move" in _obs(rows[s]).get("capabilities",()) and "move_to" not in restrictions.get(s,())}
        if rods:
            for s,stock in people.items():
                if (s!="buddy1" and stock["fishingrod"] and can_give(s)
                        and (_obs(rows[s]).get("fishing") or {}).get("rod")):
                    return handoff(s,"buddy1","fishingrod",1)
            return {}
        choices=[]
        for s,stock in people.items():
            obs = _obs(rows[s])
            rec = (obs.get("recipes") or {}).get("fishingrod") or {}
            if (s=="buddy4" or "craft" not in obs.get("capabilities",())
                    or {"craft","inventory"}.intersection(restrictions.get(s,()))
                    or not rec.get("supported") or rec.get("product")!="fishingrod"
                    or s!="buddy1" and not can_give(s)):
                continue
            lab=None
            if not (rec.get("ready") or rec.get("can_prototype") or rec.get("known")
                    or rec.get("reason")=="ingredients_missing"):
                if ("visit_building" not in obs.get("capabilities",()) or
                        "visit_building" in restrictions.get(s,())):
                    continue
                lab=next((p for p in (obs.get("places") or {}).get("buildings") or ()
                          if p.get("id") and p.get("status")=="observed"
                          and p.get("prefab") in ("researchlab","researchlab2") and not p.get("arrived")
                          and dist(home,p)<=8),None)
                if not lab:
                    continue
            donors = [k for k in people if k!=s and can_give(k)]
            if any(stock[p]+sum(people[k][p] for k in donors)<2 for p in ("silk","twigs")):
                continue
            missing = sum(max(0,2-stock[p]) for p in ("silk","twigs"))
            if missing or rec.get("ready") or lab:
                choices.append((bool(lab),missing,s!="buddy1",s,donors,lab))
        if not choices:
            return {}
        _,_,_,maker,donors,lab=min(choices)
        for p in ("silk","twigs"):
            need=2-people[maker][p]
            if need>0:
                donor=max(donors,key=lambda k:people[k][p])
                return handoff(donor,maker,p,min(need,people[donor][p]))
        if lab:
            return {maker:(KIT,dict(type="visit_building",building_id=lab["id"]))}
        return {maker:(ROD,dict(type="inventory",prefab="fishingrod",recipe_id="fishingrod",count=1))}

    def _fishing_order(self, slot, row, now, denied, rod_exists, guard_short, trip):
        o = _obs(row)
        w, b = o["world"], o["buddy"]
        fish = o.get("fishing") or {}
        cap = set(o.get("capabilities") or ())
        hh = row.get("household") or {}
        own = (hh.get("members") or {}).get(slot) or {}
        bag = b.get("inventory") or {}
        pos = b["position"]
        home = (o.get("places") or {}).get("home") or {}
        remaining = w.get("seconds_until_next_phase") or 0
        # A newly revived Wendy may have a reduced health cap. Allow only a
        # short daytime cast, under confirmed sister cover, never a distant trip.
        covered=(slot=="buddy1" and b.get("prefab")=="wendy" and o.get("sister_ready")
                 and w.get("phase")=="day" and b.get("health",0)>=45
                 and not o.get("sister_target") and dist(pos,home)<=20 and fish.get("rod"))
        local_rod=(slot=="buddy4" and b.get("prefab")=="wathgrithr" and fish.get("rod")
                   and w.get("phase")=="day" and b.get("hunger",0)>10
                   and not any(bag.get(p) for p in ("meat","cookedmeat","froglegs","smallmeat")))
        if (not own.get("verified") or hh.get("transfers") or not _ready(slot, row)
                or expedition_risk(o) or b.get("freezing") or b.get("overheating")
                or not light(o) or w.get("phase") not in ("day", "dusk")
                or any(not b.get(v+"_max") or b.get(v,0) <= .5*b[v+"_max"] and not (v=="health" and covered or v=="hunger" and local_rod)
                       for v in ("hunger", "health", "sanity"))):
            return
        if not trip and dist(pos,home)>8 and any(bag.get(p) for p in (*FISH,"froglegs")):
            # After reconnect, yield to the existing hunt/food return instead of recasting.
            return
        strategy=row.get("_strategy") or {}
        keep_casting=(strategy.get("job")=="fish" and strategy.get("guard_days",0)>.4
                      and sum(bag.get(p,0) for p in FISH)<4 and remaining>80+dist(pos,home)/3
                      and w.get("phase")=="day" and fish.get("rod") and len(bag)<12
                      and not guard_short and now+20<trip.deadline) if trip else False
        if trip and not keep_casting and any(bag.get(p) for p in FISH):
            if ("home" in cap and home.get("id") and dist(pos, home)>8
                    and remaining > 12+dist(pos,home)/3 and "return_home" not in denied):
                return (0,), trip.site, BACK, dict(type="return_home", home_id=home["id"])
            return
        dusk = w.get("phase") == "dusk"
        if (w.get("season") == "winter" or (dusk and not fish.get("rod"))
                or "pond_fish" not in cap or "pond_fish" in denied or not fish
                or remaining < 60 or max(len(bag), len(b.get("items") or ())) >= 12
                or not point(home) or not hh.get("world_id") == w["world_id"]
                or (hh.get("camp_exchange") or {}).get(slot)
                or (hh.get("hunt_share") or {}).get(slot)):
            return
        # A riled-up Abigail can stay on guard even after the shore is clear.
        if (row.get("interaction") or {}).get("messages") or o.get("sister_target"):
            return
        if any(i.get("kind")=="pickup" and i.get("can_take") and i.get("product") in ("froglegs","silk")
               and i.get("distance",99)<=10 for i in o.get("nearby") or ()):
            return
        known = list(_sites(row))
        live = [p for p,current in known if current]
        sites = [trip.site] if trip else [p for p,_ in known]
        if trip and keep_casting and not any(dist(p,trip.site)<=1 for p,_ in known):
            if "home" in cap and home.get("id") and dist(pos,home)>8 and "return_home" not in denied:
                return (0,),trip.site,BACK,dict(type="return_home",home_id=home["id"])
            return
        for site in sorted(sites, key=lambda p: dist(pos, p)):
            if not self._open(slot, site) or self.rest.get(self._key(site), 0) > now:
                continue
            d = dist(pos, site)
            if d > 100 or remaining < 55 + (d + dist(home,site))/3:
                continue
            seen = next((p for p in live if dist(p,site) <= 1), None)
            # At dusk fish only a confirmed safe bank already in reach. Leave
            # the full native cast timeout and a walk home before darkness.
            if dusk and (not seen or remaining < 70+dist(site,home)/3):
                continue
            if b["health"]<=.5*b["health_max"] and not seen:continue
            if not seen and (d <= 7 or not point(site.get("approach")) or
                             "move" not in cap or "move_to" in denied or (d > 20 and "search" not in cap)):
                continue
            # Keep the guard at her post unless she already has a rod at this pond.
            if slot == "buddy4" and not (seen and fish.get("rod")):
                continue
            rank = (not fish.get("rod"), b.get("prefab")!="wendy", not seen, d, slot)
            if fish.get("rod"):
                if seen:
                    return rank, site, CAST, dict(type="pond_fish", pond_guid=seen["guid"])
                shore = site["approach"]
                if dist(pos,shore) <= 2:
                    continue
                return rank, site, WALK, dict(type="move_to", x=shore["x"], z=shore["z"], arrival_radius=2)
            recipe = (o.get("recipes") or {}).get("fishingrod") or {}
            free = own.get("available") or {}
            if (rod_exists or "inventory" in denied or "craft" in denied or "craft" not in cap
                    or not recipe.get("ready") or not recipe.get("supported")
                    or recipe.get("product") != "fishingrod" or dist(pos, home)>12
                    or min(free.get("twigs",0),bag.get("twigs",0)) < 2
                    or min(free.get("silk",0),bag.get("silk",0)) < (2 if guard_short else 8)):
                continue
            return rank, site, ROD, dict(type="inventory", prefab="fishingrod", recipe_id="fishingrod", count=1)

    def orders(self, rows, now, restrictions, busy=()):
        for row in rows.values():
            row.pop("_guard_needs_meat",None)
        world = team_world(_obs(r) for r in rows.values())
        if not world or world != self.leases.world_id:
            self.leases.reset(world)
            self.trip = None
            self.water.reset()
            self.rest.clear()
        if not world:
            return {}
        self.rest = {k:v for k,v in self.rest.items() if v>now}
        rows = {k:r for k,r in rows.items() if _enabled(r)}
        out = {}
        t = self.trip
        if t:
            r = rows.get(t.slot, {})
            b = _obs(r).get("buddy") or {}
            last = next((a for a in _tasks(r) if a.get("id")==t.task), {})
            empty = any(site.get("fish_left")==0 and dist(site,t.site)<=1 and site.get("world_id",world)==world
                        for site in r.get("pond_sites") or ())
            if (empty and not any((b.get("inventory") or {}).get(p) for p in FISH)
                    and not any(dist(p,t.site)<=1 for p in live_ponds(_obs(r)))):
                self._release(now)
            elif (not r or b.get("guid") != t.guid or now >= t.deadline
                    or last.get("status") in ("expired","failed","blocked","cancelled")
                    or last.get("status")=="done" and t.title==BACK or expedition_risk(_obs(r))):
                self._release(now, 30)
            elif t.title == BACK or any((b.get("inventory") or {}).get(p) for p in FISH):
                self.leases.release(t.slot,"pond")
            elif not self._hold(t.slot,t.site):
                self._release(now)
        water = self._water_order(rows,now,restrictions.get("buddy2",()),busy)
        if water:
            out["buddy2"] = water
        t = self.trip
        if t and (t.slot in busy or not _ready(t.slot, rows[t.slot])):
            return out
        guard_short, demand = _fish_demand(rows)
        planned_fishing=(rows.get("buddy1",{}).get("_strategy") or {}).get("job")=="fish"
        demand = demand or planned_fishing
        if guard_short and "buddy4" in rows and _obs(rows["buddy4"])["buddy"].get("prefab")=="wathgrithr":
            for slot in ("buddy1","buddy4"):
                if slot in rows and (slot == "buddy4" or not rows[slot].get("_independent_cook")):
                    rows[slot]["_guard_needs_meat"]=True
        if not t and not demand:
            return out
        rods = _rod_exists(rows)
        if not t and (guard_short or rods or planned_fishing):
            occupied = set(busy) | set(out)
            if self.water.active:
                occupied.add("buddy2")
            kit = self._rod_orders(rows,restrictions,occupied,now,rods)
            if kit:
                return {**out,**kit}
        options = []
        for slot, r in rows.items():
            if slot in busy or (t and t.slot!=slot) or slot=="buddy2" and self.water.active:
                continue
            result = self._fishing_order(slot,r,now,restrictions.get(slot,()),rods,guard_short,t)
            if result:
                rank, site, title, target = result
                options.append((rank,slot,site,title,target))
        if options:
            _,slot,site,title,target = min(options, key=lambda entry:entry[:2])
            if title == BACK or self._hold(slot, site):
                if not t:
                    self.trip = FishingTrip(slot,_obs(rows[slot])["buddy"]["guid"],site,now+110)
                out[slot] = title,target
        elif t:
            self._release(now, 30)
        return out
