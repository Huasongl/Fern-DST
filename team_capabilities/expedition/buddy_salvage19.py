"""Recover observed losses via ordinary navigation and GUID-checked pickups."""
import re
from hashlib import sha256
from math import isfinite
from time import monotonic, time

from team_capabilities.camp.buddy_camp import ratios
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.camp.buddy_foundation import _distance, _point, survival_goal
from team_capabilities.expedition.buddy_gather import safe_work_health
from team_capabilities.camp.buddy_supply import expedition_risk, hunger_ready

FLOWER = "abigail_flower"
DURABLE = (FLOWER, "spear_wathgrithr", "spear", "wathgrithrhat", "armorwood", "footballhat",
           "winterhat", "beefalohat", "earmuffshat", "heatrock", "pickaxe", "goldenpickaxe", "axe")
PRIORITY = DURABLE + ("goldnugget", "rocks", "log", "meatballs", "froglegs", "smallmeat",
                      "meat", "torch", "flint", "silk", "cutgrass", "twigs")
TTL = 960
# After a distant portal revival, food, light and escape may take several days.
# Extend only personally witnessed durable gear, never an inferred drop.
GEAR_TTL = 2400
FINISHED = {"done","expired","failed","cancelled"}

def _num(v):
    return type(v) in (int,float) and isfinite(v)

def _prefab(p):
    return isinstance(p,str) and re.fullmatch(r"[a-z0-9_]{1,60}",p)

def _retain_sites(sites):
    """Keep the latest outstanding flower per owner even under repeated deaths."""
    pinned={site["owner"]:i for i,site in enumerate(sites) if FLOWER in site["items"]}
    keep=set(pinned.values())
    for i in reversed(range(len(sites))):
        if len(keep)>=16:break
        keep.add(i)
    return [sites[i] for i in sorted(keep)]

def _eligible(row, distance, owner):
    o=row["observation"]
    b,w=o["buddy"],o.get("world") or {}
    stats=ratios(o)
    nearby=distance<=10
    hp,cap,base=b.get("health"),b.get("health_cap"),b.get("health_max")
    capped=all(_num(v) for v in (hp,cap,base)) and 30<=cap<base and hp>=cap
    # A portal penalty can put even full health below the usual departure
    # threshold. Keep the absolute floor and recheck food on every leg.
    hunger=stats.get("hunger",0)
    provisioned=(owner and light(o) and _num(cap) and _num(base) and 0<cap<base
                 and hunger>=.40 and b["hunger"]>=35+distance/16)
    return (row.get("ready") and o.get("bound") and not row.get("paused")
            and not b.get("dead") and not b.get("freezing") and not b.get("overheating")
            and survival_goal(row) and spectator(row) and not (row.get("interaction") or {}).get("instruction")
            and not row.get("active_task_id") and (o.get("action") or {}).get("status")!="running"
            and all(t.get("status") in FINISHED
                    for t in (row.get("current_task_board") or {}).get("tasks") or ())
            and not expedition_risk(o) and "collect" in (o.get("capabilities") or ())
            and w.get("phase") in ("day","dusk") and _num(w.get("seconds_until_next_phase"))
            and w["seconds_until_next_phase"] >= (12 if nearby else 35)
            and (hunger > (.25 if nearby else .50) or provisioned
                 or hunger_ready(o, 0.50, min_raw=0.35, row=row))
            and stats.get("sanity",0) > .20
            and (capped or safe_work_health(b) or (stats.get("health",0)>=.25 and hp>=40)))

def _kit(b,o):
    # GUIDs distinguish spare tools and multiple ground stacks of the same type.
    items={}
    for i in (*(b.get("items") or ()), *(o.get("equipment") or ())):
        p,g=i.get("prefab"),i.get("guid")
        if _prefab(p) and type(g) is int and g>0 and g not in items.setdefault(p,[]):
            items[p].append(g)
    for p,n in (b.get("inventory") or {}).items():
        if _prefab(p) and n:items.setdefault(p,[None])
    return items

class Salvage:
    def __init__(self, folder=None, *, defer_commit=False):
        self.defer_commit=defer_commit
        self.folder=folder
        self.path=None
        self.world=None
        self.alive={}
        self.drops=[]
        self.offset=0
        self.pending={}
        self.dirty=False
        self.save_after=0

    def _load(self, world, now):
        self.world=world
        self.path=None
        self.drops.clear()
        self.alive.clear()
        self.pending.clear()
        self.dirty=False
        self.save_after=0
        if not self.folder or not world:return
        from team_capabilities.runtime.buddy_roles import read
        self.path=self.folder/sha256(str(world).encode()).hexdigest()[:16]/"recovery.json"
        sites=read(self.path).get("sites")
        if not isinstance(sites,list):return
        for d in sites[-16:]:
            if (not isinstance(d,dict) or not _point(d.get("pos")) or not _num(d.get("saved"))
                    or d["saved"]>time() or d.get("owner") not in ("buddy1","buddy2","buddy3","buddy4")
                    or not isinstance(d.get("items"),dict)):continue
            items={p:gs for p,gs in d["items"].items() if _prefab(p) and isinstance(gs,list) and gs
                   and all(g is None or type(g) is int and g>0 for g in gs)}
            # Real time can advance for hours while the world is paused.
            # Keep the owner's quest site, not stale supplies from the same bag.
            if time()-d["saved"]>=3600:
                items={FLOWER:items[FLOWER]} if FLOWER in items else {}
            if items:
                self.drops.append(dict(owner=d["owner"],pos=d["pos"],saved=d["saved"],items=items,
                      at=now,restored=True,rebind=d.get("rebind") is True,guid=d.get("guid"),
                      danger=bool(d.get("danger")),inspect=d.get("inspect",True),tries={}))

    def _save(self):
        if not self.path or not self.dirty or monotonic()<self.save_after:return
        from team_capabilities.runtime.buddy_roles import put
        self.save_after=monotonic()+2
        try:
            put(self.path,{"sites":[{k:d[k] for k in ("owner","pos","saved","items","guid","danger","inspect","rebind")}
                                    for d in self.drops]})
            self.dirty=False
        except OSError:pass

    def accepted(self,slot,target):
        # Offers are not receipts. Do not spend retries on a busy planner.
        record=self.pending.get(slot)
        if record and record[0]==target:
            del self.pending[slot]
            _,drop,key,count,now,distance=record
            drop["tries"][key]=(count+1,now)
            if key=="move":
                drop["best"]=min(distance,drop.get("best",distance))
                drop["legs"]=drop.get("legs",0)+1
            else:
                drop["picking_until"]=now+2
            drop["assigned"]=slot

    def update(self, rows, external=()):
        obs={k:r["observation"] for k,r in rows.items() if (r.get("observation") or {}).get("buddy")
             and k in ("buddy1","buddy2","buddy3","buddy4")
             and not r.get("is_self") and not r["observation"].get("is_self")}
        self.pending.clear()
        worlds={(o.get("world") or {}).get("world_id") for o in obs.values()}-{None,""}
        if len(worlds)>1:
            # Freeze during a split. A transient reconnect must not reload
            # every site and spend the same retries again.
            self.alive.clear()
            return {}
        tick=monotonic()
        now=max((o["sampled_at"] for o in obs.values() if _num(o.get("sampled_at"))),default=tick+self.offset)
        self.offset=now-tick
        if worlds and self.world not in worlds:self._load(next(iter(worlds)),now)
        held=set()
        for slot,o in obs.items():
            b=o["buddy"]
            guid,pos=b.get("guid"),b.get("position")
            if not guid or not self.world or not o.get("bound"):
                self.alive.pop(slot,None)
                continue
            sampled=o["sampled_at"] if _num(o.get("sampled_at")) else now
            if b.get("dead"):
                # Lua returns before world, nearby and food telemetry for
                # ghosts. Consume the last live kit once, even if all died.
                prev=self.alive.pop(slot,None)
                if (prev and prev["items"] and prev["guid"]==guid and 0<=sampled-prev["at"]<=15
                        and _point(prev["pos"])):
                    # Never trail the ghost back to the portal.
                    site=pos if _distance(pos,prev["pos"])<=7 else prev["pos"]
                    self.drops.append(dict(prev,owner=slot,pos=dict(site),at=now,saved=time(),tries={},inspect=True,rebind=False))
                    self.drops=_retain_sites(self.drops)
                    self.dirty=True
                    self.save_after=0
                continue
            if (o.get("world") or {}).get("world_id")!=self.world:
                self.alive.pop(slot,None)
                continue
            kit=_kit(b,o)
            held.update(g for gs in kit.values() for g in gs if g)
            self.alive[slot]=dict(guid=guid,pos=dict(pos or {}),at=sampled,items=kit,danger=bool(expedition_risk(o)))
        claimed={(t.get("target") or {}).get("pickup_guid") for row in rows.values()
                 for t in (row.get("current_task_board") or {}).get("tasks") or ()
                 if t.get("status") not in FINISHED}
        for o in obs.values():
            claimed.update(o.get("_team_claimed_guids") or ())
        choices=[]
        for index,drop in enumerate(self.drops):
            owner,site,items=drop["owner"],drop["pos"],drop["items"]
            actor=self.alive.get(owner,{})
            if owner in rows and owner not in obs:continue
            if drop.get("restored") and not actor:continue
            if actor and actor["guid"]!=drop.get("guid"):
                # Entity IDs are local to one load. Reconfirm on the ground.
                if not drop.get("restored") and FLOWER not in items:
                    items.clear()
                else:
                    if not drop.get("restored"):
                        items={FLOWER:items[FLOWER]}
                        drop["items"]=items
                    items.update({p:[None] for p in items})
                    drop["rebind"]=True
                    drop["guid"]=actor["guid"]
                    self.dirty=True
            if actor:drop["restored"]=False
            age = now - drop["at"]
            for p,ids in list(items.items()):
                remaining=ids if p==FLOWER else [i for i in ids if not i or i not in held]
                # A lingering ghost is not a receipt for the dropped flower.
                if p==FLOWER and p in actor.get("items",{}):
                    remaining=[]
                lifetime=GEAR_TTL if p in DURABLE and None not in ids and not drop.get("rebind") else TTL
                if p!=FLOWER and not 0<=age<lifetime:
                    remaining=[]
                if not remaining:
                    del items[p]
                    if p==FLOWER:self.save_after=0
                else:items[p]=remaining
                if remaining!=ids:self.dirty=True
            if not items:continue
            if not worlds:continue
            if any(_distance(e,site)<=14 for o in obs.values() for e in o.get("enemies") or ()
                   if e.get("hostile") or e.get("targeting_buddy") or e.get("targeting_owner")):continue
            if any(_distance(h,site)<=max(10,h.get("radius") or 0)+2 for o in obs.values()
                   for h in (o.get("perception") or {}).get("hazards") or ()):continue
            # A full bag leaves an inspection request for a teammate.
            own=obs.get(owner,{}).get("buddy") or {}
            full=len(own.get("items") or ())>=15 or drop.get("full",False)
            assigned=drop.get("assigned")
            if assigned and any(
                    t.get("title")=="回收遗物" and t.get("status") not in FINISHED
                    for t in (rows.get(assigned,{}).get("current_task_board") or {}).get("tasks") or ()):
                continue
            for slot,o in obs.items():
                b,w,caps=o["buddy"],o.get("world") or {},o.get("capabilities") or ()
                d=_distance(b.get("position"),site)
                if (slot in external or w.get("world_id")!=self.world or d>800
                        or not _eligible(rows[slot],d,slot==owner)):continue
                eligible={p:gs for p,gs in items.items() if (None not in gs or slot==owner)
                          and (p!=FLOWER or (slot==owner and b.get("prefab")=="wendy"
                                             and not (o.get("sister_summoned") and d>12)))}
                if not eligible:continue
                rank=min((PRIORITY.index(p) if p in PRIORITY else len(PRIORITY)) for p in eligible)
                seen=can_take=approach=False
                for i in o.get("nearby") or ():
                    p,g=i.get("product"),i.get("guid")
                    if (p not in eligible or i.get("kind")!="pickup" or i.get("prefab")!=p
                            or type(g) is not int or g<=0 or g in held or _distance(i,site)>7
                            or any(i.get(k) for k in ("private","owner","owner_guid","reserved","container_guid"))):continue
                    if g not in eligible[p]:
                        # Rebound IDs after a save/load: only the owner can
                        # confirm a single unambiguous stack at the death spot.
                        if ((not drop.get("rebind") and p!=FLOWER) or None not in eligible[p] or d>3 or _distance(i,site)>3
                                or o.get("resources_complete") is False
                                or any(other is not drop and p in other["items"]
                                       and _distance(other["pos"],i)<=7 for other in self.drops)
                                or sum(j.get("product")==p and j.get("kind")=="pickup"
                                       and _distance(j,site)<=7 for j in o.get("nearby") or ())!=1):continue
                        eligible[p][:]=[g]
                        self.dirty=True
                    seen=True
                    n=(b.get("inventory") or {}).get(p,0)
                    if (i.get("can_take") is not True or not _num(i.get("distance")) or not 0<=i["distance"]<=15
                            or type(n) is not int or not 0<=n<100 or g in claimed
                            or p in (rows[slot].get("unsafe_products") or ())):continue
                    if max(i["distance"],_distance(i,b.get("position")))>12:
                        approach=True
                        continue
                    can_take=True
                    # One stack, then refresh both capacity and the actual ground.
                    target=dict(type="inventory",prefab=p,count=n+1,allow_search=False,pickup_guid=g)
                    priority=PRIORITY.index(p) if p in PRIORITY else len(PRIORITY)
                    choices.append(((0,slot!=owner,priority,i["distance"]),slot,index,g,target))
                if d<=10 and seen and slot==owner:
                    drop["full"]=not (can_take or approach)
                if (d<=3 and not seen and drop["inspect"] and slot==owner
                        and o.get("resources_complete") is not False):
                    drop["inspect"]=False
                    self.dirty=True
                if ((seen and not approach) or now<drop.get("picking_until",0) or not drop["inspect"] or d<=3 or "move" not in caps or w["phase"]!="day"
                        or d>18 and "search" not in caps or slot!=owner and not full and d>32
                        or d>32 and (not light(o) or len(b.get("items") or ())>=15)
                        or w["seconds_until_next_phase"]<max(60,25+min(d,75)/2)
                        or drop["danger"] and now-drop["at"]<45):continue
                # The observed site is on land. An interpolated point en route
                # may be at sea. Let the executor choose connected waypoints.
                move=dict(type="move_to",x=site["x"],z=site["z"],arrival_radius=2.5)
                choices.append(((1,slot!=owner and d>12,rank,d),slot,index,"move",move))
        offers={}
        for _,slot,index,key,target in sorted(choices,key=lambda c:c[0]):
            if slot in offers:continue
            drop=self.drops[index]
            count,last=drop["tries"].get(key,(0,-1e10))
            if key=="move":
                distance=_distance(obs[slot]["buddy"]["position"],drop["pos"])
                if distance<=drop.get("best",distance)-5:count=0
                if drop.get("legs",0)>=16:continue
            if count>=2 or now-last<(6 if key=="move" else 3):continue
            if any(t.get("target")==target and t.get("status") not in FINISHED
                   for row in rows.values() for t in (row.get("current_task_board") or {}).get("tasks") or ()):continue
            if any(c[1] is drop or (key!="move" and c[2]==key) for c in self.pending.values()):continue
            offers[slot]=target
            self.pending[slot]=(target,drop,key,count,now,distance if key=="move" else None)
        if not self.defer_commit:
            for slot,target in offers.items():
                self.accepted(slot,target)
        self.drops=[d for d in self.drops if d["items"]]
        self._save()
        return offers

    def has_recoverable(self, slot, prefabs=("pickaxe", "goldenpickaxe")):
        """Return True if a live, non-exhausted drop still holds any requested tool for slot."""
        wanted = set(prefabs)
        for drop in self.drops:
            items = drop.get("items") or {}
            if not wanted.intersection(items):
                continue
            if drop.get("owner") != slot and all(None in items[p] for p in wanted.intersection(items)):
                continue
            if not drop.get("inspect", True):
                continue
            if drop.get("legs", 0) >= 16:
                continue
            move_tries = (drop.get("tries") or {}).get("move", (0, 0))[0]
            if move_tries >= 2:
                continue
            return True
        return False
