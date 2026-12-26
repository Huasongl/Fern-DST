"""Short-lived production decisions for a four-buddy camp. No model or disk I/O."""
from collections import Counter
from math import isfinite

from team_capabilities.camp.buddy_foundation import _distance, camp_anchor, site_threat
from team_capabilities.perception.buddy_household import _counts, _valid, planning_sites


# Estimates size a trip only. Construction still requires the actor's own
# live, unlocked recipe and a new local check of ingredients and placement.
OPENING = {
    "researchlab": {"log":4,"rocks":4,"goldnugget":1},
    "firepit": {"log":2,"rocks":12},
    "treasurechest": {"boards":3},
    "cookpot": {"cutstone":3,"charcoal":6,"twigs":6},
    "researchlab2": {"boards":4,"cutstone":2,"transistor":2},
}
PARTS = {"boards":{"log":4}, "cutstone":{"rocks":3},
         "transistor":{"goldnugget":2,"cutstone":1}}
GUARD_KIT = {"spear_wathgrithr":{"goldnugget":2,"twigs":2,"flint":2},
             "wathgrithrhat":{"goldnugget":2,"rocks":2}}
POT_MEAT = ("froglegs","smallmeat","meat","fish","monstermeat")
POT_FRUIT = ("berries","berries_juicy")


def opening_bill(rows):
    """Recompute the whole build list against one settled set of supplies."""
    from team_capabilities.camp.buddy_camp import materials
    from team_capabilities.perception.buddy_household import team_world
    from team_capabilities.camp.buddy_stockpile import FIRST_TRIP, supplies_chest
    from team_capabilities.camp.buddy_warehouse import _stock
    lead=rows.get("buddy2") or {}
    hh=lead.get("household") or {}
    o=lead.get("observation") or {}
    w=o.get("world") or {}
    if (len(rows)!=4 or not hh.get("complete") or hh.get("transfers")
            or not w.get("world_id") or w["world_id"]!=hh.get("world_id")
            or w.get("world_id")!=team_world(r.get("observation") or {} for r in rows.values())
            or w.get("season")!="autumn" or not 1<=(w.get("day") or 0)<=5):
        return {}
    home=(o.get("places") or {}).get("home") or lead.get("camp_portal")
    if not home:
        return {}
    free=_counts(hh.get("available"))
    gross=_counts(hh.get("stock"))
    assigned={}
    seen=set()
    recipes={}
    moving=False
    for k in ("buddy2","buddy3","buddy1","buddy4"):
        r=rows.get(k) or {}
        state=r.get("household") or {}
        m=(hh.get("members") or {}).get(k) or {}
        obs=r.get("observation") or {}
        if (not m.get("verified") or state.get("checked_at")!=hh.get("checked_at")
                or state.get("world_id")!=w["world_id"] or (obs.get("buddy") or {}).get("dead")):
            return {}
        moving |= any(j.get("kind") in ("deposit","withdraw") for j in m.get("jobs") or ())
        gross -= _counts(m.get("reserved"))
        for job in m.get("jobs") or ():
            if job.get("kind")=="structure" and job.get("prefab") in OPENING:
                assigned.setdefault(job["prefab"],_counts(job.get("reserved")))
        for item in planning_sites(obs,state):
            if _distance(home,item)<=14:
                seen.add(item.get("prefab"))
        for name,rec in (obs.get("recipes") or {}).items():
            if (name in OPENING or name in PARTS) and rec.get("product")==name and rec.get("supported"):
                if rec.get("buffered") and name in OPENING:
                    seen.add(name)
                if rec.get("ingredients"):
                    recipes.setdefault(name,rec)
    if "researchlab2" in seen:
        seen.add("researchlab")
    if (o.get("farm") or {}).get("has_supplies_bin"):
        seen.add("treasurechest")
    chest=supplies_chest(o) if not moving else None
    if chest:
        free.update(_stock(chest))
        gross.update(_stock(chest))
    pending=[k for k in OPENING if k not in seen]
    for name,parts in {**OPENING,**PARTS}.items():
        recipes.setdefault(name,dict(supported=True,ingredients=[
            dict(prefab=p,count=n) for p,n in parts.items()]))
    combined=dict(ingredients=[i for name in pending for i in recipes[name]["ingredients"]])
    # Ingredients earmarked for these exact buildings are already paid
    # towards this forecast, but never release them for an actual transfer.
    for name in pending:
        free.update(assigned.get(name,{}))
        gross.update(assigned.get(name,{}))
    result={"待建":pending,"合计原料":dict(materials(combined,recipes,{})),
            "仍缺原料":dict(materials(combined,recipes,free))}
    if w["day"]<=3:
        first=dict(FIRST_TRIP)
        if "cookpot" not in pending:
            first.pop("charcoal")
        guard=rows["buddy4"]["observation"]
        if guard["buddy"].get("prefab")=="wathgrithr":
            gear=_counts(guard["buddy"].get("inventory"))
            equipped={i.get("prefab") for i in guard.get("equipment") or () if i.get("usable")}
            kit=Counter()
            for name,parts in GUARD_KIT.items():
                if gear[name] or name in equipped:
                    continue
                rec=(guard.get("recipes") or {}).get(name) or {}
                if rec.get("product")==name and rec.get("supported") and rec.get("ingredients"):
                    if not rec.get("buffered"):
                        kit.update(materials(rec,{},{}))
                else:
                    kit.update(parts)
            if kit:
                result["小妮战具用料"]=dict(kit)
                result["小妮随身仍缺"]=dict(kit-gear)
                for p,n in kit.items():
                    first[p]=max(first.get(p,0),result["合计原料"].get(p,0)+n)
        # Only estimate a first batch. The cooker still validates freshness,
        # exact ingredients, the resulting dish and the cook's own bag.
        if "cookpot" in pending and not gross["meatballs"]:
            result["首锅肉丸待补"]={"肉":max(0,1-sum(free[p] for p in POT_MEAT)),
                                  "浆果":max(0,3-sum(free[p] for p in POT_FRUIT))}
        result.update({"首趟目标":first,"首趟待补":dict(Counter(first)-gross)})
    return result


def batch_window(row,back):
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.camp.buddy_supply import PACK_WARNING, expedition_risk
    o=row["observation"]
    b,w=o["buddy"],o["world"]
    return (w.get("season")=="autumn" and 1<=(w.get("day") or 0)<=3
            and w.get("phase")=="day" and back>8 and (w.get("seconds_until_next_phase") or 0)>=85+back/3
            and not w.get("israining") and not w.get("issnowing") and light(o)
            and b.get("hunger_max") and b.get("hunger",0)>=.6*b["hunger_max"]
            and not expedition_risk(o) and not (row.get("interaction") or {}).get("messages")
            and not (row.get("interaction") or {}).get("instruction")
            and row.get("review_reason") not in ("return_at_risk","return_deadline_missed")
            and max(len(b.get("inventory") or {}),len(b.get("items") or ()))<PACK_WARNING)


def opening_logs(row,slot,back,caps,missing):
    """Keep one equipped logger in a safe stand, without requesting a search."""
    from team_capabilities.perception.safety import safe_pick
    o=row["observation"]
    if (slot=="buddy4" or missing<=0 or not {"work","equip","inventory","collect"}<=caps
            or not batch_window(row,back) or "log" in (row.get("unsafe_products") or ())
            or "log" in (o.get("_team_claimed_products") or ())):
        return
    reserved=row["household"]["members"][slot].get("reserved") or {}
    if not any(i.get("usable") and i.get("guid") and "CHOP" in (i.get("tools") or ())
               and not reserved.get(i.get("prefab")) for i in o.get("equipment") or ()):
        return
    trees=[t for t in o.get("work_targets") or () if t.get("work")=="CHOP"
           and "log" in (t.get("products") or ()) and t.get("remaining",1)>0
           and t.get("guid") and 0<=t.get("distance",99)<=15]
    if (len({t["guid"] for t in trees})<2 or any(not safe_pick(o,t)
            or t["guid"] in (o.get("_team_claimed_guids") or ()) for t in trees)):
        return
    have=_counts(o["buddy"].get("inventory"))["log"]
    if have<20:
        return dict(type="inventory",prefab="log",count=20 if row.get("_strategy") else min(20,have+missing),allow_search=False)


def surplus(row, product):
    """Deprioritize common supplies only after science, never the last torch kit."""
    hh = row.get("household") or {}
    o = row.get("observation") or {}
    if (product not in ("cutgrass","twigs") or not hh.get("complete")
            or not hh.get("world_id") or hh["world_id"] != (o.get("world") or {}).get("world_id")
            or (row.get("_mapped_lab") != hh["world_id"]
                and not {"researchlab","researchlab2"}.intersection(hh.get("buildings") or ()))
            or len(hh.get("members") or {}) != 4):
        return False
    bag = _counts(o["buddy"].get("inventory"))
    available = _counts(hh.get("available"))
    if row.get("_strategy"):
        # One shared stack is only ten per person. Keep filling personal
        # stacks until the four-person reserve is met.
        return available[product]>=160 and bag[product]>=6 and not _counts(hh.get("shortages"))[product]
    return (bag[product] >= 6 and available[product] >= 40
            and not _counts(hh.get("shortages"))[product])


def timber(row, remaining):
    """Batch a real stand of trees without turning this into a blind search."""
    from team_capabilities.expedition.buddy_gather import available
    o = row["observation"]
    start = _counts(o["buddy"].get("inventory"))["log"]
    if remaining <= 0 or start >= 20 or "log" not in available(row,()):
        return
    if not any(i.get("work")=="CHOP" and "log" in (i.get("products") or ())
               and i.get("remaining",1)>0 and 0 <= i.get("distance",99) <= 15
               and i.get("guid") and i["guid"] not in (o.get("_team_claimed_guids") or ())
               for i in o.get("work_targets") or ()):
        return
    return dict(type="inventory",prefab="log",count=20 if row.get("_strategy") else min(20,start+min(remaining,10)),allow_search=False)


# Native movement reports arrival within 2.5 units. Leave rounding room.
CHARCOAL_ARRIVAL = 3


def _clear_approach(pos, target, fires):
    """Check the whole walk, including the point where the last retreat ended."""
    dx, dz = target["x"] - pos["x"], target["z"] - pos["z"]
    for fire in fires:
        radius = fire.get("radius", 4)
        if not _valid(radius) or radius < 0 or not isfinite(_distance(target, fire)):
            return False
        along = ((fire["x"] - pos["x"]) * dx + (fire["z"] - pos["z"]) * dz) / (dx*dx + dz*dz)
        along = min(1, max(0, along))
        nearest = dict(x=pos["x"] + dx * along, z=pos["z"] + dz * along)
        if _distance(nearest, fire) < max(5.5, radius + 1.5) or _distance(target, fire) <= 8:
            return False
    return True


def isolated_tree(row, *, solo=False, exclude=(), fires=()):
    """Engine-approved tree. Allow managed autumn trips for Wendy and squad Winona."""
    o = row["observation"]
    b,w = o["buddy"],o["world"]
    home = camp_anchor(o, row.get("household"), row.get("camp_portal"))
    pos = b.get("position")
    back = _distance(pos,home)
    camp = o.get("camp_work") or {}
    equipment = [i for i in o.get("equipment") or () if i.get("usable")]
    if solo:
        from team_capabilities.runtime.buddy_config import is_wendy_host
        expected = {"buddy1","buddy2"} if row.get("_duo_kitchen") else {"buddy1"}
        if not is_wendy_host(row,"buddy1") or set((row.get("household") or {}).get("members") or {})!=expected:
            return
    squad_burner = (row.get("_independent_cook") and row.get("_local_charcoal")
                    and o.get("buddy_id") == "buddy3" and b.get("prefab") == "winona")
    night = w.get("phase") == "night"
    if night:
        from common.gather_chain import autumn_night_mobile
        if (not (solo or squad_burner) or not _valid(w.get("day")) or not autumn_night_mobile(o)
                or w["seconds_until_next_phase"] < 15 or b["hunger"] < .55 * b["hunger_max"]
                or not any(i.get("prefab") == "torch" and i.get("equipped")
                           and _valid(i.get("fuel_percent")) and .35 <= i["fuel_percent"] <= 1
                           and 75 * i["fuel_percent"] >= w["seconds_until_next_phase"] + 5
                           for i in equipment)):
            return
    elif squad_burner and w.get("phase")=="dusk":
        if (w.get("seconds_until_next_phase") or 0)<35 or b["hunger"]<.6*b["hunger_max"]:
            return
    elif w.get("phase") != "day" or (w.get("seconds_until_next_phase") or 0) < 90 + back/3:
        return
    if (not isfinite(back) or back < 30 or (not solo and b.get("prefab") != "winona")
            or w.get("season")!="autumn"
            or w.get("israining") or w.get("issnowing") or o.get("escape")
            or any(h.get("prefab") != "abigail" or not night
                   for h in (o.get("perception") or {}).get("hazards") or ()) or site_threat(o)
            or not camp.get("available") or camp.get("charcoal_scan_radius")!=8
            or not {"ignite_tree","work","equip","collect"} <= set(o.get("capabilities") or ())
            or not any(i.get("prefab")=="torch" and _valid(i.get("fuel_percent"))
                       and .35 <= i["fuel_percent"] <= 1 for i in equipment)
            or (not night and not any("CHOP" in (i.get("tools") or ()) for i in equipment))
            or "charcoal" in (row.get("unsafe_products") or ())
            or "charcoal" in (o.get("_team_claimed_products") or ())):
        return
    trees = camp.get("trees") or ()
    if not night and any(t.get("status") in ("burning","burnt") for t in trees):
        return
    for t in trees:
        d = _distance(pos,t)
        if (t.get("status")!="ignitable" or t.get("unsafe_reason")
                or t.get("prefab") not in ("evergreen", "evergreen_sparse", "deciduoustree")
                or type(t.get("guid")) is not int or t["guid"]<=0
                or t["guid"] in (o.get("_team_claimed_guids") or ())
                or not 4 <= d <= 12 or not _valid(t.get("distance")) or abs(d-t["distance"])>1
                or not 32 <= _distance(t,home) < float("inf")):
            continue
        if t["guid"] in exclude or (night and not _clear_approach(pos, t, fires)):
            continue
        if not (solo or squad_burner) and any(other is not t and _distance(other,t)<8 for other in trees):
            continue
        if any(_distance(p,t)<12 for p in (o.get("places") or {}).get("buildings") or ()):
            continue
        return dict(type="ignite_tree",tree_guid=t["guid"])


def _squad_stock(row):
    from team_capabilities.camp.buddy_stockpile import supplies_chest
    from team_capabilities.camp.buddy_warehouse import _stock
    o = row["observation"]
    hh = row["household"]
    chest = supplies_chest(o)
    return _counts(hh.get("stock"))["charcoal"] + (_stock(chest)["charcoal"] if chest else 0)


def squad_night_tree(row, shift):
    from team_capabilities.camp.solo_kitchen import night_tree
    return night_tree(row, shift, slot="buddy3", team_stock=_squad_stock(row))


def early_squad_charcoal(row, shift, denied, now):
    """Winona can start on the first pot without waiting for science or gold."""
    from team_capabilities.camp.buddy_camp_projects import _burnt_tree, _nearby
    from team_capabilities.camp.solo_kitchen import _tool
    from team_capabilities.survival.buddy_ration20 import _idle
    from team_capabilities.survival.buddy_evening import light
    o, hh = row["observation"], row["household"]
    w,b = o["world"], o["buddy"]
    caps = (set(o.get("capabilities") or ()) | {"inventory","move_to"}) - set(denied)
    if (not row.get("_local_charcoal") or not row.get("_independent_cook") or b.get("prefab")!="winona"
            or w.get("season")!="autumn" or not hh.get("complete")
            or (hh.get("alerts") or {}).get("buddy3") or not {"work","collect","equip","inventory"} <= caps
            or shift.skip("buddy3",row,"charcoal") or "charcoal" in (row.get("unsafe_products") or ())
            or "charcoal" in (o.get("_team_claimed_products") or ())
            or "cookpot" in (hh.get("buildings") or ()) or _squad_stock(row)>=OPENING["cookpot"]["charcoal"]
            or any(s.get("prefab")=="cookpot" for s in planning_sites(o,hh))
            or any(j.get("prefab") in ("cookpot","charcoal") or j.get("kind")=="ignite_tree"
                   for m in hh["members"].values() for j in m.get("jobs") or ())
            or ((o.get("recipes") or {}).get("cookpot") or {}).get("buffered")):
        return
    if w.get("phase")=="night":
        return squad_night_tree(row,shift)
    if (w.get("phase") not in ("day","dusk") or not _idle(row,"buddy3",w.get("world_id")) or site_threat(o)
            or (w.get("seconds_until_next_phase") or 0)<30):
        return
    target = _nearby(row,"charcoal") or _burnt_tree(row,denied)
    if target:
        return target
    if not light(o) or b["hunger"] < .60*b["hunger_max"]:
        return
    marks = [m for m in shift.overnight.values() if m.get("slot")=="buddy3"
             and m["confirmed"] and m["day"]+1==w.get("day")]
    if not marks:
        camp = o.get("camp_work") or {}
        if (now < shift.fire_until or w.get("israining") or w.get("issnowing")
                or "ignite_tree" not in (o.get("capabilities") or ()) or not camp.get("available")
                or any(t.get("status") in ("burnt","burning") for t in camp.get("trees") or ())
                or any(m.get("slot")=="buddy3" and m["day"]==w["day"] for m in shift.overnight.values())):
            return
        ready = isolated_tree(row)
        if ready:
            return ready
        # One short survey per phase. Stop for observed trees outside the
        # firebreak, never spend an unlit night on a speculative search.
        phase = (w["day"],w["phase"])
        if (phase in shift.surveys or w["seconds_until_next_phase"]<50
                or w["phase"]=="day" and w["seconds_until_next_phase"]>155
                or not {"search","move"}<=caps or "explore" in denied
                or not (o.get("perception") or {}).get("points") or b.get("free_slots")==0
                or not any(i.get("prefab")=="torch" and i.get("usable")
                           and (i.get("fuel_percent") or 0)>=.8 for i in o.get("equipment") or ())):
            return
        if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
            tool = _tool(row,"axe",_counts(hh["members"]["buddy3"].get("available")),caps)
            if tool and tool.get("recipe_id")=="axe":
                return tool
        home=camp_anchor(o,hh,row.get("camp_portal"))
        back=_distance(b.get("position"),home)
        if not isfinite(back) or back>90:
            return
        # A short four-cell probe starting at home often ends inside the
        # firebreak. Bias the outward leg toward surveyed forest, but leave
        # the actual walk to the normal land-connected frontier search.
        if back<30:
            import math
            probe=dict(type="explore",cells=10)
            perception=o["perception"]
            forest=(perception.get("tile_ids") or {}).get("FOREST")
            size=perception.get("cell_size")
            if forest is not None and _valid(size) and size>0:
                trees=[dict(x=c["gx"]*size,z=c["gz"]*size) for c in perception.get("cells") or ()
                       if c.get("land") and c.get("tile")==forest and _valid(c.get("gx")) and _valid(c.get("gz"))]
                patch=min((p for p in trees if _distance(p,home)>=32),
                          key=lambda p:_distance(p,b["position"]),default=None)
                if patch:
                    angle=math.atan2(patch["z"]-b["position"]["z"],patch["x"]-b["position"]["x"])
                    probe["direction"]=("east","ne","north","nw","west","sw","south","se")[round(angle*4/math.pi)%8]
            return probe
        return dict(type="explore",cells=4,stop_on_products=["log"])
    if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
        return _tool(row,"axe",_counts(hh["members"]["buddy3"].get("available")),caps)
    pos = b.get("position")
    limit = min(700,3*(w["seconds_until_next_phase"]-30))
    choices = [m for m in marks if not m.get("arrived")
               and CHARCOAL_ARRIVAL < _distance(pos,m["approach"]) < limit]
    if choices and {"move","move_to"} <= caps:
        return shift.return_to_tree(min(choices,key=lambda m:_distance(pos,m["approach"])))


class Shift:
    """Rotate a failed material assignment without cancelling native work."""
    def __init__(self):
        self.world = None
        self.pending = {}
        self.avoid = {}
        self.fire_until = 0
        self.tree = None
        self.overnight = {}
        self.charcoal_site = None
        self.surveys = set()
        self.silk_turn = 0
        self.silk_pause = 0
        self.failures = Counter()

    def accepted(self,slot,row,task,now):
        target = task["target"]
        if slot=="buddy3" and target["type"]=="explore" and target.get("cells") in (4,10) and target.get("stop_on_products") in (None,["log"]):
            w=row["observation"]["world"]
            self.surveys.add((w.get("day"),w.get("phase")))
        if target["type"]=="ignite_tree":
            o = row["observation"]
            if o["world"].get("phase") != "night":
                self.fire_until = now+40
            self.tree = (o["buddy"].get("guid"),target["tree_guid"])
            if slot in ("buddy1","buddy3") and o["world"].get("phase") in ("night","dusk"):
                tree = next((t for t in o["camp_work"]["trees"] if t.get("guid") == target["tree_guid"]), None)
                if tree:
                    # Save a walked approach, never path directly onto a tree.
                    self.overnight[tree["guid"]] = dict(day=o["world"]["day"], task=task["id"], issued=now, slot=slot,
                        approach=dict(o["buddy"]["position"]), x=tree["x"], z=tree["z"], confirmed=False)
        if (slot=="buddy1" and target["type"]=="explore"
                and target.get("stop_on_products")==["silk"]):
            self.silk_turn = (self.silk_turn+1)%3
            self.silk_pause = now + (60 if self.silk_turn==0 else 10)
        if target["type"]!="inventory":
            return
        o = row["observation"]
        p = target["prefab"]
        self.pending[slot] = (task["id"],o["buddy"].get("guid"),p,
                              _counts(o["buddy"].get("inventory"))[p],now)

    def observe(self,world,rows,now):
        if world != self.world:
            self.__init__()
            self.world = world
        for slot in {m.get("slot","buddy1") for m in self.overnight.values()}:
            if slot in rows:
                self.observe_overnight(rows[slot], now)
        self.avoid = {k:v for k,v in self.avoid.items() if v>now}
        for slot,(identity,guid,p,start,since) in list(self.pending.items()):
            row = rows.get(slot) or {}
            b = (row.get("observation") or {}).get("buddy") or {}
            tasks = (row.get("current_task_board") or {}).get("tasks") or ()
            job = next((t for t in tasks if t.get("id")==identity),None)
            key = (slot,p)
            if b.get("guid")!=guid or b.get("dead") or now<since:
                self.failures.pop(key,None)
            elif _counts(b.get("inventory"))[p] > start:
                self.failures.pop(key,None)
                self.avoid.pop(key,None)
                if job and job.get("status") not in ("done","cancelled","failed","expired","blocked"):
                    self.pending[slot]=(identity,guid,p,_counts(b.get("inventory"))[p],now)
                    continue
            elif (job and p=="charcoal" and job.get("status")=="blocked"
                    and job.get("blocked_reason")=="ignitable_tree_found"):
                # The search handed off to the fire safety check. No charcoal earned yet.
                self.failures.pop(key,None)
            elif job and job.get("status") in ("blocked","expired","failed"):
                self.failures[key]+=1
                if self.failures[key]>=2 or now-since>=30:
                    self.avoid[key]=now+45
                    self.failures.pop(key,None)
            elif job and job.get("status") not in ("done","cancelled") and now-since>=45:
                self.avoid[key]=now+45
            elif ((job and job.get("status") not in ("done","cancelled"))
                  or (not job and now-since<5)):
                continue
            del self.pending[slot]

    def observe_overnight(self, row, now=None):
        """Keep receipts through dawn, including while a native action owns the board."""
        o = row["observation"]
        world = o.get("world") or {}
        day = world.get("day")
        if not self.overnight or self.world != world.get("world_id") or not _valid(day):
            return
        camp = o.get("camp_work") or {}
        trees = {t.get("guid"): t.get("status") for t in camp.get("trees") or ()}
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        for guid, mark in list(self.overnight.items()):
            if mark.get("slot","buddy1") != o.get("buddy_id","buddy1"):
                continue
            job = next((t for t in tasks if t.get("id") == mark["task"]), {})
            status = job.get("status")
            if not mark["day"] <= day <= mark["day"] + 1:
                del self.overnight[guid]
                continue
            if day == mark["day"] and world.get("phase") == "day":
                del self.overnight[guid]  # rolled back to before ignition
                continue
            if trees.get(guid) in ("burning", "burnt") or status == "done" or any(
                    t.get("guid") == guid and "charcoal" in (t.get("products") or ())
                    for t in o.get("work_targets") or ()):
                mark["confirmed"] = True
            if not mark["confirmed"]:
                lost = not job and now is not None and now - mark["issued"] >= 10
                if lost or status in ("failed", "expired", "cancelled", "blocked", "interrupted") or day > mark["day"]:
                    del self.overnight[guid]
                continue
            if day == mark["day"]:
                continue
            # Never loop on an unreachable approach or a harvested stump.
            route = self.return_to_tree(mark)
            results = {t.get("status") for t in tasks if t.get("target") == route}
            failed = results.intersection(("failed", "expired", "blocked", "cancelled", "interrupted"))
            reached = "done" in results or _distance(o["buddy"].get("position"), mark["approach"]) <= CHARCOAL_ARRIVAL
            if reached:
                mark["arrived"] = True  # Still allow an axe job while standing at the site.
            if failed or (camp.get("available") and guid not in trees
                          and _distance(o["buddy"].get("position"), mark) <= 13
                          and not any(t.get("guid") == guid for t in o.get("work_targets") or ())
                          and not any(t.get("product") == "charcoal" for t in o.get("nearby") or ())):
                del self.overnight[guid]

    @staticmethod
    def return_to_tree(mark):
        p = mark["approach"]
        return dict(type="move_to", x=p["x"], z=p["z"], arrival_radius=CHARCOAL_ARRIVAL)

    def charcoal_stage(self,row,now):
        o = row.get("observation") or {}
        b = o.get("buddy") or {}
        if (not self.tree or now>=self.fire_until or self.world!=(o.get("world") or {}).get("world_id")
                or b.get("dead") or b.get("guid")!=self.tree[0]):
            return
        return next((t.get("status") for t in (o.get("camp_work") or {}).get("trees") or ()
                     if t.get("guid")==self.tree[1] and t.get("status") in ("burning","burnt")),None)

    def skip(self,slot,row,product):
        if (slot,product) in self.avoid:
            return True
        hh = row.get("household") or {}
        if product not in (hh.get("blocked") or {}).get(slot,()):
            return False
        # New physical evidence supersedes an exhausted-area report.
        o = row["observation"]
        return not (any(v.get("product")==product and v.get("can_take") is not False
                        for v in o.get("nearby") or ())
                    or any(product in (v.get("products") or ()) and v.get("remaining",1)>0
                           for v in o.get("work_targets") or ()))
