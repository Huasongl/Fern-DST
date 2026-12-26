"""Solo camp production. Plan one observable step and let the native board own it."""
from collections import Counter

from executor.companion_tasks import FERTILIZER_ORDER
from team_capabilities.camp.buddy_foundation import _distance, _point
from team_capabilities.camp.buddy_stockpile import solo_chests
from team_capabilities.food.buddy_transplant_planner import DIG_PREFABS
from team_capabilities.perception.buddy_household import _counts, _valid
from team_capabilities.perception.safety import by_fire, safe_pick
from team_capabilities.survival.buddy_evening import light

ROOTS = {p:DIG_PREFABS[p] for p in ("dug_berrybush","dug_berrybush2","dug_berrybush_juicy",
                                     "dug_sapling","dug_grass")}
FERT = tuple(FERTILIZER_ORDER)


def _groups(items):
    totals=Counter()
    for p,k in ROOTS.items():
        totals[k]+=items[p]
    return totals


def _sufficient(o):
    b=o["buddy"]
    return (not o.get("escape") and not b.get("dead") and not b.get("freezing") and not b.get("overheating")
            and _valid(b.get("temperature")) and 10<b["temperature"]<60
            and all(_valid(b.get(k)) and _valid(b.get(k+"_max")) and b[k+"_max"]>0
                    and b[k]>=b[k+"_max"]*amount
                    for k,amount in (("hunger",.50),("health",.35),("sanity",.25))))


def _failed(row,job):
    return any(t.get("status") in ("expired","failed") and t.get("target")==job
               for t in (row.get("current_task_board") or {}).get("tasks") or ())


class Nursery:
    def __init__(self):
        self.offer=None
        self.key=None
        self.bank=Counter()
        self.places={}
        self.visited=set()

    def observe(self,o):
        w=o.get("world") or {}
        home=(o.get("places") or {}).get("home") or {}
        day=w.get("day") or 0
        key=(w.get("world_id"),home.get("x"),home.get("z"))
        if key!=self.key or day<getattr(self,"day",0):
            self.key=key
            self.bank.clear()
            self.places.clear()
            self.visited.clear()
        if day!=getattr(self,"day",0):
            self.visited.clear()
        self.day=day
        field=o.get("farm") or {}
        if not key[0] or not field.get("solo_storage") or not _point(home):
            return
        boxes=solo_chests(o)
        if len(boxes)==field.get("solo_bin_count"):
            self.bank=Counter()
            for c in boxes:
                for item in c.get("items") or ():
                    self.bank[item["prefab"]]+=item["count"]
        # Use the approach position actually walked by the host, never the
        # centre of a herd, an offshore waypoint or a previous world's marker.
        pos=o["buddy"].get("position")
        if not _point(pos) or o.get("escape"):
            return
        seen=set()
        terrain=o.get("perception") or {}
        savanna=(terrain.get("tile_ids") or {}).get("SAVANNA")
        if savanna is not None and any(t.get("land") and t.get("tile")==savanna
                                        for t in terrain.get("cells") or ()):
            seen.add("savanna")
        for t in terrain.get("pois") or ():
            if t.get("prefab")=="beefalo" and 7<=_distance(pos,t)<=14:
                seen.add("fertilizer")
        for t in o.get("nearby") or ():
            if t.get("product")=="poop" and _distance(pos,t)<=12:
                seen.add("fertilizer")
        for t in o.get("work_targets") or ():
            if t.get("wild_ready") and _distance(t,home)>12 and _distance(t,pos)<=10:
                seen.add(ROOTS.get("dug_"+t["prefab"]))
        for group in seen-{None}:
            key=(group,round(pos["x"]/20),round(pos["z"]/20))
            self.places[key]=(day,dict(x=pos["x"],z=pos["z"]))
        while len(self.places)>64:
            del self.places[min(self.places,key=lambda k:self.places[k][0])]

    def accepted(self,target):
        if target["type"]=="explore":
            self.visited.add("manure_scout" if target.get("stop_on_pois") else "plant_scout")
        if target["type"]=="move_to":
            self.visited.update(k for k,(_,p) in self.places.items() if _distance(p,target)<1)

    def job(self,row,home,bag,free,caps,denied,existing):
        o=row["observation"]
        field=o.get("farm") or {}
        data=field.get("nursery") or {}
        w,b=o["world"],o["buddy"]
        pos=b.get("position")
        if (not field.get("solo_storage") or not data or not _point(home) or not _point(pos)
                or not _sufficient(o) or row.get("interaction",{}).get("messages")
                or (row.get("current_task_board") or {}).get("residence_constraint")
                or (row["household"].get("alerts") or {}).get("buddy1")
                or not {"researchlab","researchlab2"} & existing
                or (w.get("seconds_until_next_phase") or 0)<12):
            return
        blocked=set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
        stock=_counts(data.get("plants"))
        barren=_counts(data.get("barren"))
        live=stock-barren
        goals=Counter(berrybush=5 if live["berrybush"]<5 else 10 if live["berrybush"]<10 else 20,
                      grass=10,sapling=10)
        held=_groups(bag)
        missing=goals-stock-held-_groups(self.bank)
        slots=b.get("free_slots")
        if not isinstance(slots,int):slots=max(0,15-len(bag))
        night=w.get("phase")=="night"
        lit=(by_fire(o) and any(t.get("lit") and (t.get("fuel_percent") or 0)>=.25
                and t.get("prefab") in ("campfire","firepit") and t.get("distance",99)<=3
                for t in (o.get("refueling") or {}).get("targets") or ()))
        if night and not lit:return
        if w.get("phase")=="dusk" and not (lit or light(o)):return
        season=w.get("season")
        grow=(season in ("autumn","spring") and (w.get("remaining_days_in_season") is None
              or w["remaining_days_in_season"]>2))
        at_home=data.get("full") and field.get("near_home") and _distance(pos,home)<=8
        ready_fert=next((p for p in FERT if bag[p]),None)
        needs=sum(barren.values())+held["berrybush"]+held["grass"]
        boxes=solo_chests(o) if at_home else []
        if night:
            boxes=[c for c in boxes if c["guid"] in (data.get("lit_bins") or ())]
        if at_home:
            plant=data.get("target") or {}
            if (grow and ready_fert and free[ready_fert] and ready_fert not in blocked and "fertilize" in caps
                    and plant.get("guid") and _distance(home,plant)<=12 and safe_pick(o,plant)):
                job=dict(type="fertilize",count=1,plant_guid=plant["guid"])
                if not _failed(row,job):return job
            site=data.get("site") or {}
            p=site.get("prefab")
            if (grow and p in ROOTS and free[p] and p not in blocked and "deploy" in caps
                    and stock[ROOTS[p]]<goals[ROOTS[p]] and 6<=_distance(home,site)<=12 and safe_pick(o,site)):
                job=dict(type="deploy",prefab=p,count=1,x=site["x"],z=site["z"],radius=2,nursery=True)
                if not _failed(row,job):return job
            if "storage" in caps:
                from team_capabilities.camp.solo_kitchen import _deposit,_withdraw
                if grow and not night and "withdraw" not in denied:
                    want=Counter()
                    if not ready_fert and needs:
                        for p in FERT:
                            if self.bank[p]:
                                want[p]=needs
                                break
                    if not sum(held.values()):
                        for p,k in ROOTS.items():
                            if self.bank[p] and stock[k]<goals[k]:
                                want[p]=min(10,goals[k]-stock[k])
                                break
                    job=_withdraw(boxes,want,blocked,bag,slots)
                    if job and not _failed(row,job):return job
                if "deposit" not in denied:
                    spare={p:free[p] for p,k in ROOTS.items() if free[p] and p not in blocked
                           and (night or not grow or stock[k]>=goals[k])}
                    if (not needs or not grow):
                        spare.update({p:free[p] for p in FERT if free[p] and p not in blocked})
                    job=_deposit(boxes,spare)
                    if job and not _failed(row,job):return job
        if not grow or night or not light(o):return
        # _sufficient guards half hunger. Below the expedition threshold
        # allow nearby stops and a return with seedlings, never a new trip.
        short=b["hunger"]<.60*b["hunger_max"]
        radius=6 if short else 12
        def back():
            if _distance(pos,home)>5 and {"move","move_to"}<=caps:
                return dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=3)
        if w.get("phase")=="dusk" or slots<=1 or w.get("seconds_until_next_phase",0)<45:
            return back() if sum(held.values()) or ready_fert and needs else None
        if w.get("phase")!="day":return
        if not data.get("full") and data.get("plants") is None:
            return back() if sum(held.values()) else None
        if "collect" not in caps or "inventory" in denied:return
        near=o.get("nearby") or ()
        gap=needs-sum(free[p]+self.bank[p] for p in FERT)
        if gap>0:
            for p in FERT:
                if p in blocked:continue
                for t in near:
                    if p=="poop" and season=="spring" and any(
                            herd.get("prefab")=="beefalo" and _distance(herd,t)<7
                            for herd in (o.get("perception") or {}).get("pois") or ()):
                        continue
                    if (t.get("product")==p and t.get("kind")=="pickup" and t.get("can_take") is True
                            and t.get("guid") and _distance(pos,t)<=radius and safe_pick(o,t)):
                        job=dict(type="inventory",prefab=p,pickup_guid=t["guid"],count=bag[p]+1,allow_search=False)
                        if not _failed(row,job):return job
        if not at_home and (ready_fert and needs or sum(held.values())>=10 or any(
                held[k] and not missing[k] for k in held)):
            return back()
        shovel=any(t.get("usable") and "DIG" in (t.get("tools") or ()) for t in o.get("equipment") or ())
        if shovel and {"work","equip"}<=caps and slots>=3:
            plants=[t for t in o.get("work_targets") or () if t.get("work")=="DIG" and t.get("wild_ready")
                    and _distance(home,t)>12 and _distance(pos,t)<=radius and safe_pick(o,t)]
            for p,k in ROOTS.items():
                if not missing[k] or p in blocked:continue
                patch=[t for t in plants if p in t.get("products",()) and t.get("prefab")==p[4:]]
                if len(patch)<2:continue
                for t in sorted(patch,key=lambda t:_distance(pos,t)):
                    job=dict(type="inventory",prefab=p,count=bag[p]+1,dig_guid=t["guid"],
                             source_prefabs=[t["prefab"]],allow_search=False)
                    if not _failed(row,job):return job
        if sum(held.values()):return None if at_home else back()
        # Only invest in dedicated trips after the first kitchen is running.
        if short or "cookpot" not in existing or w.get("seconds_until_next_phase",0)<100:return
        if at_home and not shovel and missing and not bag["shovel"] and slots>=2 and "work" in caps:
            from team_capabilities.camp.solo_kitchen import _tool
            job=_tool(row,"shovel",free,caps)
            if job and "shovel" not in blocked and not _failed(row,job):return job
        groups=(["fertilizer","savanna"] if gap>0 else [])+([k for k in ("berrybush","sapling","grass") if missing[k]] if shovel else [])
        for k in groups:
            choices=[p for key,(day,p) in self.places.items() if key[0]==k and key not in self.visited
                     and self.day-day<=3 and 12<_distance(pos,p)<=160 and safe_pick(o,p)]
            if choices and {"move","move_to","search"}<=caps:
                p=min(choices,key=lambda item:_distance(pos,item))
                job=dict(type="move_to",arrival_radius=3,**p)
                if not _failed(row,job):return job
        if ({"move","search"}<=caps and "explore" not in denied and (o.get("perception") or {}).get("points")):
            if gap>0 and "manure_scout" not in self.visited:
                return dict(type="explore",cells=5,stop_on_products=["poop"],stop_on_pois=["beefalo"])
            if shovel and missing and "plant_scout" not in self.visited and at_home:
                products=[p for p,k in (("berries","berrybush"),("berries_juicy","berrybush"),
                          ("twigs","sapling"),("cutgrass","grass")) if missing[k]]
                return dict(type="explore",cells=6,stop_on_products=products)
