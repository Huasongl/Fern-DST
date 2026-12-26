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
                result["米妮战具用料"]=dict(kit)
                result["米妮随身仍缺"]=dict(kit-gear)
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


def isolated_tree(row, *, solo=False):
    """Only an engine-approved solitary tree away from camp, with a usable exit kit."""
    o = row["observation"]
    b,w = o["buddy"],o["world"]
    home = camp_anchor(o, row.get("household"), row.get("camp_portal"))
    pos = b.get("position")
    back = _distance(pos,home)
    camp = o.get("camp_work") or {}
    equipment = [i for i in o.get("equipment") or () if i.get("usable")]
    if solo:
        from team_capabilities.runtime.buddy_config import is_wendy_host
        if not is_wendy_host(row,"buddy1") or set((row.get("household") or {}).get("members") or {})!={"buddy1"}:
            return
    if (not isfinite(back) or back < 30 or (not solo and b.get("prefab") != "winona")
            or w.get("phase")!="day" or w.get("season")!="autumn"
            or (w.get("seconds_until_next_phase") or 0)<90+back/3
            or w.get("israining") or w.get("issnowing") or o.get("escape")
            or (o.get("perception") or {}).get("hazards") or site_threat(o)
            or not camp.get("available") or camp.get("charcoal_scan_radius")!=8
            or not {"ignite_tree","work","equip","collect"} <= set(o.get("capabilities") or ())
            or not any(i.get("prefab")=="torch" and _valid(i.get("fuel_percent"))
                       and .35 <= i["fuel_percent"] <= 1 for i in equipment)
            or not any("CHOP" in (i.get("tools") or ()) for i in equipment)
            or "charcoal" in (row.get("unsafe_products") or ())
            or "charcoal" in (o.get("_team_claimed_products") or ())):
        return
    trees = camp.get("trees") or ()
    if any(t.get("status") in ("burning","burnt") for t in trees):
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
        if any(other is not t and _distance(other,t)<8 for other in trees):
            continue
        if any(_distance(p,t)<12 for p in (o.get("places") or {}).get("buildings") or ()):
            continue
        return dict(type="ignite_tree",tree_guid=t["guid"])


class Shift:
    """Rotate a failed material assignment without cancelling native work."""
    def __init__(self):
        self.world = None
        self.pending = {}
        self.avoid = {}
        self.fire_until = 0
        self.tree = None
        self.silk_turn = 0
        self.silk_pause = 0
        self.failures = Counter()

    def accepted(self,slot,row,task,now):
        target = task["target"]
        if target["type"]=="ignite_tree":
            self.fire_until = now+40
            self.tree = (row["observation"]["buddy"].get("guid"),target["tree_guid"])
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
