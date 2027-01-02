"""One advisory step for camp construction or common supplies. No RPC or task submission."""
import math
from team_capabilities.perception.frog_risk import FROG_SWARM_THRESHOLD, frog_rain, nearby_frogs
from collections import Counter
import re

from team_capabilities.perception.buddy_household import _counts, _qty, _urgent, _valid, planning_sites


LABEL = {"cutgrass":"草","goldnugget": "金子", "rocks": "石头", "log": "木头",
         "flint": "燧石", "twigs": "树枝", "pickaxe": "鹤嘴锄", "axe": "斧头"}
MATERIALS = {"goldnugget", "rocks", "log", "flint", "twigs", "cutgrass"}
LOCAL_RANGE = 8
BATCH_LIMIT = 4
PACK_WARNING = 12  # Observed stacks, not the number of distinct prefabs.


# Day 1-4 routes are directions, never a shopping list. Amounts only prevent
# filling every slot with one abundant product.
LANES={"buddy1":("east",1,0,48),"buddy2":("north",0,1,26),
       "buddy3":("west",-1,0,48),"buddy4":("south",0,-1,22)}
BAG_LIMIT=dict(log=18,rocks=20,twigs=40,cutgrass=40,flint=8,goldnugget=8,
               silk=6,charcoal=6,berries=6,berries_juicy=4,carrot=5,honey=4,
               red_cap=4,green_cap=3,blue_cap=3,drumstick=4,monstermeat=4,
               meat=4,smallmeat=4,froglegs=4,froglegs_cooked=4,cookedmeat=4,cookedsmallmeat=4,meatballs=3)

PASSIVE_WILDLIFE = frozenset({"grassgekko", "rabbit", "butterfly", "perd", "gingerbreadpig",
                              "crow", "robin", "robin_winter"})
CARNIVORE_PLANTS = frozenset({
    "berries", "berries_cooked", "berries_juicy", "berries_juicy_cooked",
    "carrot", "carrot_cooked", "seeds", "seeds_cooked", "ratatouille",
    "trailmix", "dragonpie", "cactus_meat_cooked", "cookedgreen_cap",
    "red_cap", "green_cap", "blue_cap", "petals", "sweet_potato",
    "corn", "pumpkin", "eggplant", "pomegranate", "dragonfruit", "durian",
    "corn_cooked", "pumpkin_cooked", "potato_cooked", "tomato_cooked",
    "watermelon", "potato", "tomato", "asparagus", "garlic", "onion", "pepper",
})


def enemy_risk_level(e):
    """Tier nearby entities: critical (aggro) > hostile > cautious (passive frog) > benign."""
    if not isinstance(e, dict):
        return "hostile"
    if e.get("targeting_buddy") or e.get("targeting_owner"):
        return "critical"
    prefab = e.get("prefab")
    if e.get("hostile") is False:
        if prefab in PASSIVE_WILDLIFE:
            return "benign"
        if prefab == "frog":
            return "cautious"
    return "hostile"


def passive_frog_safe(enemies):
    return nearby_frogs({"enemies": enemies}) < FROG_SWARM_THRESHOLD


def expedition_risk(o, *, allow_passive_frog=True):
    if o.get("escape") or (o.get("perception") or {}).get("hazards"):
        return True
    return _enemy_risk(o, allow_passive_frog)


def camp_work_risk(row):
    """Only the observed, fueled campfire itself is safe for local work."""
    from team_capabilities.camp.buddy_camp_pantry import lit_camp_fire

    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    if o.get("escape") or b.get("overheating"):
        return True
    for h in (o.get("perception") or {}).get("hazards") or ():
        if (not isinstance(h, dict) or h.get("kind") != "fire" or h.get("prefab") != "campfire"
                or not h.get("guid") or not lit_camp_fire(row, campfire_guid=h["guid"])):
            return True
    return _enemy_risk(o, True)


def _enemy_risk(o, allow_passive_frog):
    # Passing ordinary frogs is different from starting work under attack.
    if frog_rain(o) or nearby_frogs(o) >= FROG_SWARM_THRESHOLD:
        return True
    for e in o.get("enemies") or ():
        level = enemy_risk_level(e)
        if level in ("critical", "hostile") or (level == "cautious" and not allow_passive_frog):
            return True
    return False


def carried_hunger_points(o, row=None):
    """Safe carried ration hunger points (strictly honors role diet via observation.foods)."""
    from team_capabilities.perception.buddy_household import _edible
    b = (o or {}).get("buddy") or {}
    inv = _counts(b.get("inventory"))
    if not inv:
        return 0.0
    foods = _edible(o, inv)
    if not foods:
        return 0.0
    reserved = Counter()
    if isinstance(row, dict):
        slot = row.get("_camp_slot") or (o or {}).get("buddy_id")
        member = ((row.get("household") or {}).get("members") or {}).get(slot) or {}
        reserved = _counts(member.get("reserved"))
    is_carnivore = b.get("prefab") == "wathgrithr"
    total = 0.0
    for prefab, value in foods.items():
        if is_carnivore and prefab in CARNIVORE_PLANTS:
            continue
        usable = max(0, inv[prefab] - reserved[prefab])
        if usable > 0:
            total += usable * float(value)
    return total


def effective_hunger_ratio(o, row=None):
    """Current hunger ratio plus carried safe edible rations, capped at 1.0."""
    b = (o or {}).get("buddy") or {}
    h, hmax = b.get("hunger"), b.get("hunger_max")
    if not (_valid(h) and _valid(hmax) and hmax > 0):
        return 0.0
    return min(1.0, (float(h) + carried_hunger_points(o, row)) / float(hmax))


def hunger_ready(o, min_effective, *, min_raw=0.35, row=None):
    """Allow departure when fed OR carrying enough safe rations above the raw floor."""
    b = (o or {}).get("buddy") or {}
    h, hmax = b.get("hunger"), b.get("hunger_max")
    if not (_valid(h) and _valid(hmax) and hmax > 0):
        return False
    raw = float(h) / float(hmax)
    if raw > min_effective:
        return True
    if raw < min_raw:
        return False
    carried = carried_hunger_points(o, row)
    return carried > 0 and min(1.0, (float(h) + carried) / float(hmax)) >= min_effective


def camp_cooking_fire(row,slot,restricted):
    """Build at most one home cooking fire when actual meat needs roasting."""
    if slot!="buddy2" or {"structure","place"}.intersection(restricted) or not opening_safe(row,slot,until=5):return
    from team_capabilities.camp.buddy_foundation import _distance,_placement_target
    from team_capabilities.survival.buddy_fire import hot,ready_pit
    from team_capabilities.camp.buddy_camp import materials,PORTALS
    o=row["observation"];w=o["world"];b=o["buddy"];hh=row["household"]
    home=(o.get("places") or {}).get("home") or {}
    if (home.get("prefab") not in PORTALS or _distance(b.get("position"),home)>7
            or "place" not in o.get("capabilities",()) or w.get("phase") not in ("day","dusk")
            or (w.get("seconds_until_next_phase") or 0)<35 or hot(o)
            or any(v.get("prefab") in ("firepit","campfire")
                   and _distance(v,home)<=14 for v in planning_sites(o,hh))
            or any(v.get("prefab") in ("campfire","firepit") for v in (o.get("refueling") or {}).get("targets") or ())
            or any(j.get("kind") in ("structure","refuel") for m in hh["members"].values() for j in m.get("jobs",()))):return
    if not (row.get("_raw_meat_at_home") or any((b.get("inventory") or {}).get(p)
            for p in ("meat","smallmeat","froglegs","drumstick"))):return
    free=_counts(b.get("inventory"))-_counts(hh["members"][slot].get("reserved"))
    rec=(o.get("recipes") or {}).get("campfire") or {}
    if (not rec.get("ready") or not rec.get("supported") or not rec.get("placement") or rec.get("product")!="campfire"
            or not (rec.get("ingredients") or rec.get("buffered")) or ready_pit(o,free)
            or materials(rec,o["recipes"],free)):return
    return _placement_target("campfire",home,b["position"],(row.get("current_task_board") or {}).get("tasks") or [],o)


def needs_guard_pick(o):
    """Keep the last usable pick while the guard still has an actual kit recipe to fund."""
    b=o.get("buddy") or {}
    if b.get("prefab")!="wathgrithr":return False
    inv=_counts(b.get("inventory"))
    if inv["pickaxe"]>1 or any(g.get("usable") and g.get("prefab")=="goldenpickaxe"
                                for g in o.get("equipment") or ()):return False
    gear={g.get("prefab") for g in o.get("equipment") or () if g.get("usable")}
    return any(not inv[p] and p not in gear and ((o.get("recipes") or {}).get(p) or {}).get("supported")
               for p in ("spear_wathgrithr","wathgrithrhat"))


def miner_handoff(local,rows):
    """At camp the guard can free a spare pick or pool split flint for the miner."""
    from team_capabilities.camp.buddy_foundation import _distance
    if "buddy3" not in local:return
    o,b,bag=local["buddy3"]
    if (o["world"].get("phase") not in ("day","dusk") or b.get("prefab")!="winona" or
            b["hunger"]<.5*b["hunger_max"] or not needs_lab(o) or not {"work","equip"}<=set(o.get("capabilities",())) or
            max(len(bag),len(b.get("items") or []))>=PACK_WARNING or bag["pickaxe"] or bag["goldenpickaxe"] or
            any(t.get("usable") and "MINE" in (t.get("tools") or []) for t in o.get("equipment",()))):return
    hh=rows["buddy3"]["household"]
    stock=hh.get("stock") or {}
    if stock.get("goldnugget") or any(j.get("prefab")=="pickaxe" for m in hh["members"].values()
                                      for j in m.get("jobs",())):return
    for src in ("buddy4","buddy1","buddy2"):
        if src not in local:continue
        so,sb,inv=local[src]
        if ("give_buddy" not in so.get("capabilities",()) or so["world"]["world_id"]!=o["world"]["world_id"]
                or sb["hunger"]<.5*sb["hunger_max"] or _distance(sb["position"],b["position"])>5):continue
        avail=_counts(hh["members"][src].get("available"))
        if (src=="buddy4" and inv["pickaxe"] and avail["pickaxe"] and not needs_guard_pick(so)
                and any(i.get("prefab")=="pickaxe" and i.get("usable") and not i.get("equipped")
                        for i in so.get("equipment",()))):
            return {src:dict(type="give_buddy",target_buddy_id="buddy3",prefab="pickaxe",count=1)}
        if (not stock.get("pickaxe") and not stock.get("goldenpickaxe") and bag["flint"]==1 and bag["twigs"]>=2
                and "craft" in o.get("capabilities",()) and avail["flint"] and inv["flint"]
                and src!="buddy4" and (src!="buddy2" or inv["axe"] or inv["flint"]>1)):
            return {src:dict(type="give_buddy",target_buddy_id="buddy3",prefab="flint",count=1)}


def opening_safe(row,slot,*,until=4,confirmed_dead=(),solo_host=False):
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.camp.buddy_foundation import survival_goal
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    hh=row.get("household") or {}
    member=(hh.get("members") or {}).get(slot) or {}
    if solo_host:
        from team_capabilities.runtime.buddy_config import is_wendy_host
        if not is_wendy_host(row,slot):return False
    expected = {slot, "buddy2"} if solo_host and row.get("_duo_kitchen") else {slot} if solo_host else set(LANES)
    return (slot in LANES and set(hh.get("members") or {})==expected
            and (hh.get("complete") or (confirmed_dead and all(
                m.get("verified") or k in confirmed_dead for k,m in hh["members"].items())))
            and member.get("verified") and not member.get("jobs")
            and w.get("world_id") and w["world_id"]==hh.get("world_id")
            and w.get("season")=="autumn" and 1<=_qty(w.get("day"))<=until
            and _valid(b.get("hunger")) and _valid(b.get("hunger_max")) and b["hunger_max"]>0
            and o.get("bound") and not b.get("dead") and not b.get("freezing") and not b.get("overheating")
            and row.get("ready") and not row.get("paused") and not row.get("active_task_id")
            and not (row.get("interaction") or {}).get("instruction")
            and not (row.get("current_task_board") or {}).get("residence_constraint")
            and survival_goal(row) and spectator(row) and not hh.get("transfers")
            and not expedition_risk(o)
            and (o.get("action") or {}).get("status")!="running"
            and all(t.get("status") in {"done","failed","expired"} for t in
                    (row.get("current_task_board") or {}).get("tasks") or ()))

def field_night(row):
    """Permission to skip routine recall. Never overrides survival or an existing order."""
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.camp.buddy_foundation import survival_goal,site_threat
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    if (w.get("season")!="autumn" or _qty(w.get("day"))<1
            or w.get("phase") not in ("day","dusk","night") or w.get("israining") or w.get("issnowing")
            or not spectator(row) or not survival_goal(row) or not o.get("bound") or row.get("paused")
            or (row.get("interaction") or {}).get("instruction") or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or (row.get("current_task_board") or {}).get("residence_constraint")
            or b.get("dead") or b.get("freezing") or b.get("overheating") or site_threat(o)
            or expedition_risk(o)):return False
    for stat,limit in (("health",.45),("sanity",.35),("hunger",.4)):
        val,cap=b.get(stat),b.get(stat+"_max")
        if not _valid(val) or not _valid(cap) or cap<=0 or val<limit*cap:return False
    if w.get("phase")=="night":
        from common.gather_chain import autumn_night_mobile
        return autumn_night_mobile(o)
    torches=[e for e in o.get("equipment") or [] if e.get("usable") and e.get("prefab")=="torch"]
    stock=_counts(b.get("inventory"))
    from team_capabilities.survival.buddy_evening import torch_reserve
    return (torch_reserve(o)>=.85
            or bool(torches and stock["cutgrass"]>=2 and stock["twigs"]>=2 and
                    ((o.get("recipes") or {}).get("torch") or {}).get("ready") and "craft" in (o.get("capabilities") or [])))

def needs_lab(o, household=None):
    return not any(v.get("prefab") in ("researchlab","researchlab2")
                   for v in planning_sites(o,household))

def save_first_gold(o,members):
    w=o.get("world") or {}
    manager=members.get("buddy2") or {}
    return (w.get("season")=="autumn" and 1<=_qty(w.get("day"))<=5 and needs_lab(o)
            and ((o.get("places") or {}).get("home") or {}).get("prefab") in ("multiplayer_portal","multiplayer_portal_moonrock")
            and manager.get("verified") and not (manager.get("stock") or {}).get("goldnugget"))

def dusk_window(row):
    """Return budget includes a detour, a short pickup and time to light camp."""
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.survival.buddy_evening import torch_reserve
    o=row.get("observation") or {}
    w=o.get("world") or {}
    b=o.get("buddy") or {}
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    d=_distance(b.get("position"),home)
    left=w.get("seconds_until_next_phase")
    if (w.get("phase")!="dusk" or w.get("season")!="autumn" or not _valid(left)
            or not math.isfinite(d) or w.get("israining") or w.get("issnowing")
            or torch_reserve(o)<.35 or _urgent(o,b) or expedition_risk(o)):return False
    return left>=35+d/2.5


def trail_stop(row,slot,restricted):
    """Use a visible ration or vein before walking to the next frontier."""
    from team_capabilities.survival.buddy_evening import torch_reserve
    from team_capabilities.execution.buddy_forage import choose, safe_pick
    if not opening_safe(row,slot,until=5) or "inventory" in restricted:return
    o=row["observation"];w=o["world"];b=o["buddy"];hh=row["household"]
    ratio=b["hunger"]/b["hunger_max"]
    caps=set(o.get("capabilities") or ())
    if (w.get("phase") not in {"day","dusk"} or (w.get("seconds_until_next_phase") or 0)<45
            or w.get("israining") or w.get("issnowing") or "collect" not in caps
            or ratio<.40 or torch_reserve(o)<.85):return
    inv=_counts(b.get("inventory"))
    if max(len(inv),len(b.get("items") or []))>=PACK_WARNING:return
    skip=set(row.get("unsafe_products",()))
    skip.update(j.get("prefab") for k,m in hh["members"].items() if k!=slot for j in m.get("jobs",()))
    skip.update((t.get("target") or {}).get("prefab") for t in (row.get("current_task_board") or {}).get("tasks") or []
                if t.get("status") in ("failed","expired"))
    guard=b.get("prefab")=="wathgrithr"
    plants={"berries","berries_juicy","carrot"}
    meats={"meat","smallmeat","drumstick","drumstick_cooked","cookedsmallmeat","cookedmeat","froglegs","froglegs_cooked","meatballs"}
    menu=meats if guard else plants
    ready=choose(o,[],False,allow_forage=False)
    if ratio<=.5 and ready:return
    nearby=sorted((i for i in o.get("nearby") or [] if i.get("guid") and i.get("product") not in skip
                   and _valid(i.get("distance")) and 0<=i["distance"]<=10 and i.get("kind") in ("pick","pickup")
                   and safe_pick(o,i)),key=lambda i:i["distance"])
    # Keep two portable rations. Raw meat is for cooking, never an instruction to eat.
    if sum(inv[p] for p in menu)<2:
        for i in nearby:
            p=i.get("product")
            if p in menu and (not guard or i["kind"]=="pickup"):
                return dict(type="inventory",prefab=p,count=inv[p]+1,allow_search=False)
    if (guard or "goldnugget" in skip or inv["goldnugget"] or (hh.get("stock") or {}).get("goldnugget")
            or not needs_lab(o) or (w.get("seconds_until_next_phase") or 0)<65):return
    if any(i.get("product")=="goldnugget" and i["kind"]=="pickup" for i in nearby):
        return dict(type="inventory",prefab="goldnugget",count=1,allow_search=False)
    # After a reliable light and nearby food, use the first available pair of flints.
    stock=hh.get("stock") or {}
    guard_stock=hh["members"].get("buddy4",{}).get("stock") or {}
    guard_only=(slot=="buddy3" and stock.get("pickaxe")==1 and guard_stock.get("pickaxe")==1)
    if (slot in ("buddy3","buddy2","buddy1") and ratio>.50 and (not stock.get("pickaxe") or guard_only)
            and not stock.get("goldenpickaxe") and not inv["pickaxe"]
            and not any(j.get("prefab")=="pickaxe" for m in hh["members"].values() for j in m.get("jobs",()))
            and not any("MINE" in (g.get("tools") or []) and g.get("usable") for g in o.get("equipment") or [])
            and {"craft","work","equip"}<=caps and not {"craft","work","equip"}.intersection(restricted)
            and "pickaxe" not in skip):
        reserved=hh["members"][slot].get("reserved") or {}
        missing=[p for p in ("flint","twigs") if inv[p]-reserved.get(p,0)<2]
        recipe=(o.get("recipes") or {}).get("pickaxe") or {}
        if not missing and recipe.get("ready") and recipe.get("supported"):
            return dict(type="inventory",prefab="pickaxe",recipe_id="pickaxe",count=1)
        if slot in ("buddy3","buddy2"):
            for item in nearby:
                p=item.get("product")
                if p in missing and p not in skip:
                    return dict(type="inventory",prefab=p,count=inv[p]+1,allow_search=False)
    if ({"work","equip"}<=caps and not {"work","equip"}.intersection(restricted)
            and not hh["members"][slot].get("reserved",{}).get("pickaxe")
            and any(t.get("guid") and t.get("usable") and "MINE" in (t.get("tools") or []) for t in o.get("equipment") or [])
            and any(x.get("prefab")=="rock2" and x.get("work")=="MINE" and x.get("guid")
                    and _valid(x.get("distance")) and 0<=x["distance"]<=12
                    and "goldnugget" in (x.get("products") or []) for x in o.get("work_targets") or [])):
        return dict(type="inventory",prefab="goldnugget",count=1,allow_search=False,source_prefabs=["rock2"])


def survey_radius(row,slot,restricted,extent):
    """Safe radius for the next short leg. Distance actually reached unlocks the next band."""
    if slot!="buddy3" or not opening_safe(row,slot,until=5):return 0
    from team_capabilities.survival.buddy_evening import torch_reserve
    from team_capabilities.execution.buddy_forage import CARRIED_SAFE_FOODS
    from team_capabilities.survival.buddy_triage import unsafe_carried
    from team_capabilities.camp.buddy_foundation import _distance
    o=row["observation"];w=o["world"];b=o["buddy"];hh=row["household"]
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    d=_distance(b.get("position"),home)
    left=w.get("seconds_until_next_phase")
    if (b.get("prefab")!="winona" or w.get("phase")!="day" or w.get("israining") or w.get("issnowing")
            or not math.isfinite(d) or not _valid(left) or left<max(95,55+d/2.5)
            or not needs_lab(o) or (hh.get("stock") or {}).get("goldnugget")
            or "inventory" in restricted or "explore" in restricted or "search" not in o.get("capabilities",())
            or not (o.get("perception") or {}).get("points") or torch_reserve(o)<.85
            or row.get("review_reason") in ("return_at_risk","return_deadline_missed")):return 0
    for stat,minimum in (("health",.6),("sanity",.45),("hunger",.70)):
        val,cap=b.get(stat),b.get(stat+"_max")
        if not _valid(val) or not _valid(cap) or cap<=0 or val<minimum*cap:return 0
    # A full scout can carry a ration even when eat-now would reject it.
    inv=_counts(b.get("inventory"))
    reserved=hh["members"][slot].get("reserved") or {}
    skip=unsafe_carried(o)|{"seeds","seeds_cooked"}|set(row.get("unsafe_products",()))
    if inv["goldnugget"] or "eat" not in o.get("capabilities",()) or "eat" in restricted:return 0
    if not any(f.get("prefab") in CARRIED_SAFE_FOODS and f["prefab"] not in skip
               and inv[f["prefab"]]>reserved.get(f["prefab"],0) and f.get("count",1)>0
               and f.get("hunger_delta",0)>0 and f.get("health_delta",-1)>=0 and f.get("sanity_delta",-1)>=0
               for f in o.get("foods") or ()):return 0
    # Keep a productive day-one branch moving while food and daylight last.
    # The extra distance is optional; near the end of the day use the base band.
    packed=(left>=150 and b["hunger"]>=.8*b["hunger_max"]
            and sum(max(0,inv[p]-reserved.get(p,0)) for p in ("carrot","berries","berries_juicy")
                    if p not in skip)>=2)
    if (w["day"]>=3 or packed and w["day"]>=2) and extent>=140:return 220
    return 160 if (w["day"]>=2 or packed) and extent>=80 else 100


def opening_trip(row,slot,restricted,scouts,*,survey=0):
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.perception.safety import safe_pick
    if not opening_safe(row,slot,until=5 if survey else 4):return
    o=row["observation"];w=o["world"];b=o["buddy"];hh=row["household"]
    caps=set(o.get("capabilities") or ())
    home=(o.get("places") or {}).get("home") or {}
    center=home or row.get("camp_portal")
    pos=b.get("position")
    distance=_distance(pos,center)
    phase=w.get("phase")
    left=w.get("seconds_until_next_phase")
    if not math.isfinite(distance) or not _valid(left) or phase not in ("day","dusk"):return
    direction,dx,dz,reach=LANES[slot]
    inv=_counts(b.get("inventory"))
    full=max(len(inv),len(b.get("items") or ()))>=PACK_WARNING
    from team_capabilities.camp.buddy_camp import PORTALS
    installed={v.get("prefab") for v in planning_sites(o,hh)
               if v.get("status") in ("observed","unconfirmed") and _distance(center,v)<=14}
    if "researchlab2" in installed:installed.add("researchlab")
    building_ready=(slot=="buddy2" and (not home or home.get("prefab") in PORTALS)
                    and any(p not in installed and (o.get("recipes") or {}).get(p,{}).get("ready")
                            for p in ("firepit","researchlab")))
    camping=field_night(row)
    first=needs_lab(o) and not (hh.get("members",{}).get("buddy2",{}).get("stock") or {}).get("goldnugget")
    deliver=slot!="buddy2" and first and inv["goldnugget"]>0
    strategy = row.get("_strategy") or {}
    if (slot == "buddy4" and strategy.get("guard_gold", 0) >= inv["goldnugget"]
            and phase == "day" and left > 70 + distance / 3 and light(o)):
        deliver = False
    # Gold scouting follows a usable tool, including the manager when she
    # has nothing ready to build. Preserve the guard's patrol and all recalls.
    dusk_mining=phase=="dusk" and camping and left>=65
    equipped_miner=(slot in ("buddy1","buddy2","buddy3") and (phase=="day" or dusk_mining) and first
                    and not hh.get("stock",{}).get("goldnugget") and not inv["goldnugget"]
                    and "work" in caps and "work" not in restricted and "equip" not in restricted
                    and any(t.get("usable") and t.get("guid") and "MINE" in (t.get("tools") or [])
                            for t in o.get("equipment") or []))
    if camping and (slot in ("buddy1","buddy3") or equipped_miner):reach=100
    if slot=="buddy4" and phase=="day" and left>=90 and light(o) and hh.get("hunt_marks") is not None:
        reach=100
    if survey:reach=survey
    overtime=dusk_window(row)
    if (building_ready or full or deliver or (not camping and not overtime and (distance>=reach or phase=="dusk" or left<=35+distance/3))):

        if distance<=7 or phase=="dusk" and (not light(o) or left<8+distance/3):return
        if home.get("id") and "home" in caps and "return_home" not in restricted:
            return dict(type="return_home",home_id=home["id"])
        if "move" in caps and "move_to" not in restricted and (distance<=18 or "search" in caps):
            return dict(type="move_to",x=center["x"],z=center["z"])
        return
    if phase=="dusk" and not overtime and not equipped_miner and (not camping or distance<=10):return
    if distance>=reach+(20 if survey else 0):return
    if (not light(o) or (not overtime and left<55) or _urgent(o,b) or "inventory" in restricted
            or "collect" not in caps or (b.get("hunger") or 0)<.55*(b.get("hunger_max") or 150)):return
    if slot=="buddy2" and home and w["day"]>=2 and not equipped_miner:return
    avoid=set(row.get("unsafe_products",()))|set(hh.get("blocked",{}).get(slot,()))
    avoid.update((t.get("target") or {}).get("prefab") for t in (row.get("current_task_board") or {}).get("tasks") or ()
                 if t.get("status") in {"failed","expired"})
    avoid.update(j.get("prefab") for key,m in hh["members"].items() if key!=slot for j in m.get("jobs",()))
    if ((phase=="day" or equipped_miner) and first and not hh.get("stock",{}).get("goldnugget")
            and (slot in ("buddy1","buddy3") or equipped_miner) and "goldnugget" not in avoid
            and any(v.get("prefab")=="rock2" and "goldnugget" in (v.get("products") or [])
                    and _valid(v.get("distance")) and 0<=v["distance"]<=15 for v in o.get("work_targets") or [])):
        step=supply_hint(row,{"goldnugget":1},slot=slot).get("候选动作")
        if step and step.get("type")=="inventory":return step
    miner=(equipped_miner and "goldnugget" not in avoid and scouts<(1 if dusk_mining else 2) and left>=(65 if dusk_mining else 95) and distance<reach-10
           and "search" in caps and "explore" not in restricted
           and (o.get("perception") or {}).get("points"))
    surveying=survey and scouts<12 and "goldnugget" not in avoid
    nearest={}
    for item in o.get("nearby") or ():
        p=item.get("product")
        if p not in BAG_LIMIT or not _valid(item.get("distance")):continue
        if b.get("prefab")=="wathgrithr" and p in CARNIVORE_PLANTS:continue
        if p not in nearest or item["distance"]<nearest[p]["distance"]:nearest[p]=item
    options=[]
    for p,item in nearest.items():
        if (p in avoid or inv[p]>=BAG_LIMIT[p] or not item.get("guid") or item.get("kind") not in ("pickup","pick")
                or not 0<=item["distance"]<=13 or not safe_pick(o,item) or _distance(center,item)>reach+3):continue
        along=(item["x"]-center["x"])*dx+(item["z"]-center["z"])*dz
        across=abs((item["x"]-center["x"])*dz-(item["z"]-center["z"])*dx)
        gold=first and p=="goldnugget"
        if not gold and item["distance"]>3 and along<across-2:continue
        if phase=="dusk" and item["distance"]>6:continue
        if surveying and not gold and (p not in ("flint","twigs") or inv[p]>=2):continue
        if miner and not gold and item["distance"]>4:continue
        # A slight preference for rare finds, never a distant single-item hunt.
        score=item["distance"]+inv[p]*.22-(2 if p in {"goldnugget","silk","flint"} else 0)
        options.append((score-20 if gold else score,p))
    if options:
        p=min(options)[1]
        return dict(type="inventory",prefab=p,count=inv[p]+1,allow_search=False)
    if surveying and "goldnugget" not in nearest and not any(
            "goldnugget" in (t.get("products") or []) for t in o.get("work_targets") or []):
        products=["goldnugget"]
        if not equipped_miner and inv["flint"]<2 and "flint" not in avoid and "flint" not in nearest:
            products.append("flint")
        return dict(type="explore",cells=6,stop_on_products=products)
    if survey:return
    if miner and "goldnugget" not in nearest and not any(
            "goldnugget" in (t.get("products") or []) for t in o.get("work_targets") or []):
        return dict(type="explore",cells=4 if dusk_mining else 6,stop_on_products=["goldnugget"])
    if (phase=="day" and scouts<2 and "explore" not in restricted and "search" in caps and left>=95
            and distance<reach-10 and (o.get("perception") or {}).get("points")):
        seen=set(nearest)|{p for t in o.get("work_targets") or () for p in t.get("products",())}
        products=[p for p in ("flint","goldnugget","berries_juicy","berries","carrot","rocks","cutgrass","twigs","log","silk")
                  if p not in seen|avoid and inv[p]<BAG_LIMIT[p]]
        if products:return dict(type="explore",direction=direction,cells=4,stop_on_products=products[:6])

def nursery_trip(row,slot,restricted,returned,scouts):
    """After a supply trip, gather a small first batch. No manure prerequisite."""
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.survival.buddy_evening import light
    from team_capabilities.perception.safety import safe_pick
    if slot not in ("buddy1","buddy3") or not opening_safe(row,slot,until=10):return
    o=row["observation"];b=o["buddy"];w=o["world"];hh=row["household"]
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    d=_distance(b.get("position"),home)
    caps=set(o.get("capabilities") or ())
    bag=_counts(b.get("inventory"));stock=_counts(hh.get("stock"))
    if (not home or d>68 or not light(o) or _urgent(o,b) or bag["goldnugget"] and needs_lab(o)
            or not (returned or w["day"]>=2 and not needs_lab(o))
            or w["phase"]!="day" and not dusk_window(row)
            or (w.get("seconds_until_next_phase") or 0)<25
            or b["hunger"]<.6*b["hunger_max"] or len(bag)>=12 or "inventory" in restricted
            or "collect" not in caps):return
    blocked=set(row.get("unsafe_products",()))|set(hh.get("blocked",{}).get(slot,()))
    blocked.update((t.get("target") or {}).get("prefab") for t in (row.get("current_task_board") or {}).get("tasks") or ()
                   if t.get("status") in ("failed","expired"))
    near=o.get("nearby") or []
    if slot=="buddy1":
        if stock["poop"]+stock["spoiled_food"]>=4 or "poop" in blocked:return
        for t in near:
            if (t.get("product")=="poop" and t.get("kind")=="pickup" and t.get("guid")
                    and _valid(t.get("distance")) and t["distance"]<=10 and safe_pick(o,t)):
                return dict(type="inventory",prefab="poop",count=bag["poop"]+1,allow_search=False)
        if (w["phase"]=="day" and scouts<1 and not needs_lab(o) and "search" in caps and "explore" not in restricted
                and (w.get("seconds_until_next_phase") or 0)>100 and (o.get("perception") or {}).get("points")
                and not any(p.get("prefab")=="beefalo" for p in o["perception"].get("pois") or [])):
            return dict(type="explore",cells=5,stop_on_products=["poop"],stop_on_pois=["beefalo"])
        return
    if not any(e.get("usable") and "DIG" in (e.get("tools") or []) for e in o.get("equipment") or []):
        if (d<=10 and not bag["shovel"] and "shovel" not in blocked and "craft" in caps and bag["twigs"]>=4
                and (o.get("recipes") or {}).get("shovel",{}).get("ready")):
            return dict(type="inventory",prefab="shovel",count=1,recipe_id="shovel")
        return
    roots=("dug_grass","dug_sapling")
    if sum(bag[p] for p in roots)>=4 and d>10 and "home" in caps and home.get("id") and "return_home" not in restricted:
        return dict(type="return_home",home_id=home["id"])
    if d<=12 or not {"work","equip"}<=caps or "work" in restricted:return
    # The inventory executor chooses the nearest matching node. Never permit
    # a nearer camp plant to satisfy the same action, or clear a lone plant.
    for product in sorted(roots,key=lambda p:stock[p]):
        if product in blocked or max(stock[product],bag[product])>=2:continue
        plant=product[4:]
        nodes=[t for t in o.get("work_targets") or [] if t.get("prefab")==plant and t.get("work")=="DIG"
               and product in (t.get("products") or []) and _valid(t.get("distance")) and t["distance"]<=15]
        if len(nodes)<2 or any(not 12<_distance(home,t)<90 for t in nodes):continue
        node=min(nodes,key=lambda t:t["distance"])
        if node["distance"]>9 or not safe_pick(o,node):continue
        pick=next((t for t in near if t.get("guid")==node.get("guid") and t.get("kind")=="pick"),None)
        if node.get("wild_ready") and not set(("work","equip","collect")).intersection(restricted):
            return dict(type="inventory",prefab=product,count=bag[product]+1,dig_guid=node["guid"],
                        source_prefabs=[plant],allow_search=False)
        if pick:
            p=pick.get("product")
            if p in ("cutgrass","twigs") and p not in blocked:
                return dict(type="inventory",prefab=p,count=bag[p]+1,allow_search=False)
            continue
        return dict(type="inventory",prefab=product,count=bag[product]+1,source_prefabs=[plant],allow_search=False)


def tent_builder(rows):
    """Prefer the resident builder. Keep one destination for loose silk."""
    obs={k:r.get("observation") or {} for k,r in rows.items()}
    from team_capabilities.camp.buddy_foundation import _distance
    center=((obs.get("buddy2") or {}).get("places") or {}).get("home") or (rows.get("buddy2") or {}).get("camp_portal")
    if any(s.get("prefab")=="tent" and (not center or not _valid(s.get("x"))
           or not _valid(s.get("z")) or _distance(s,center)<=16)
           for k,o in obs.items() for s in planning_sites(o,rows[k].get("household"))):
        return None
    manager=(obs.get("buddy2") or {}).get("buddy") or {}
    if manager.get("prefab")=="wilson" and not manager.get("dead"):
        guard=(obs.get("buddy4") or {}).get("buddy") or {}
        if not guard.get("dead") and (guard.get("inventory") or {}).get("silk",0)>=6:
            gear=set(guard.get("inventory") or {})|{g.get("prefab") for g in obs["buddy4"].get("equipment") or () if g.get("usable")}
            if {"spear_wathgrithr","wathgrithrhat"}<=gear:return "buddy4"
        return "buddy2"
    return "buddy4"


def opening_exchange(rows):
    """One nearby, observed transfer per snapshot, no trade chains or ground piles."""
    from common.game_rules import ROAST_ONLY_MEATS
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.execution.buddy_forage import lit_here
    local={}
    for slot,row in sorted(rows.items()):
        if not opening_safe(row,slot,until=5):continue
        o=row["observation"];w=o["world"];b=o["buddy"]
        center=(o.get("places") or {}).get("home") or row.get("camp_portal")
        if (w.get("phase") not in ("day","dusk","night") or (w.get("phase")=="night" and not lit_here(o))
                or (w.get("seconds_until_next_phase") or 0)<12 or _distance(center,b.get("position"))>8
                or row["household"].get("tent_assignments",{}).get(slot)):continue
        local[slot]=(o,b,_counts(b.get("inventory")))
    requests=[]
    manager=local.get("buddy2")
    first=bool(manager and not manager[2]["goldnugget"] and needs_lab(manager[0]) and manager[0]["world"]["day"]<=5)
    if first:requests.append(("buddy2","goldnugget",1))
    if not any(b["hunger"]<=.50*b["hunger_max"] for _,b,_ in local.values()):
        handoff=miner_handoff(local,rows)
        if handoff:return handoff
    for dst,(o,b,bag) in local.items():
        if (b.get("hunger") or 0)<.75*(b.get("hunger_max") or 150):
            menu=("meatballs","cookedmeat","cookedsmallmeat","froglegs_cooked")
            if (b.get("prefab")=="wathgrithr" and any(t.get("prefab") in ("firepit","campfire")
                    and t.get("lit") and t.get("distance",99)<=3 for t in (o.get("refueling") or {}).get("targets") or ())):
                menu+=ROAST_ONLY_MEATS
            if b.get("prefab")!="wathgrithr":
                menu=("carrot_cooked","berries_juicy_cooked","berries_cooked","carrot","berries_juicy","berries")+menu
            for p in (() if any(bag[p] for p in menu) else menu):
                if not bag[p]:requests.append((dst,p,1))
        for p,n in (("cutgrass",5),("twigs",2),("log",2)):
            if bag[p]<n:requests.append((dst,p,n-bag[p]))
    for dst,(o,b,bag) in local.items():
        equipment=set(bag)|{t.get("prefab") for t in o.get("equipment") or () if t.get("usable")}
        if b.get("prefab")=="wathgrithr":
            goals=Counter()
            if "spear_wathgrithr" not in equipment:goals.update(goldnugget=2,flint=2,twigs=2)
            if "wathgrithrhat" not in equipment and (not goals or rows[dst].get("_strategy")):
                goals.update(goldnugget=2,rocks=2)
        elif dst=="buddy2":goals=dict(rocks=12,log=6,goldnugget=1,cutgrass=9,twigs=6,flint=3)
        else:continue
        if dst==tent_builder(rows):goals["silk"]=6
        for p,n in goals.items():
            if bag[p]<n:requests.append((dst,p,n-bag[p]))
    for dst,p,short in requests:
        d,db,di=local[dst]
        first_handoff=first and dst=="buddy2" and p=="goldnugget"
        # At camp, daybreak is a good time to pass a hungry partner a spare meal.
        # Donor's safe ration, tool reserves and existing orders remain protected.
        daytime_meal=(p in {"meatballs","cookedmeat","cookedsmallmeat","froglegs_cooked",
                            "carrot_cooked","berries_juicy_cooked","berries_cooked","carrot","berries","berries_juicy"}
                      and db["hunger"]<=.50*db["hunger_max"])
        # A daytime return should be sufficient to equip the guard. Give
        # only verified surplus from a nearby partner, one observed step at a time.
        gear_request = (dst=="buddy4" and db.get("prefab")=="wathgrithr"
                        and p in {"twigs","flint","goldnugget","rocks"}
                        and (rows[dst]["household"].get("opening_bill") or {}).get("小妮随身仍缺",{}).get(p)
                        and not rows[dst]["household"].get("transfers"))
        if d["world"].get("phase")=="day" and not (first_handoff or daytime_meal or gear_request or p in ROAST_ONLY_MEATS or p=="silk"):continue
        if p not in di and max(len(di),len(db.get("items") or []))>=12:continue
        for src,(o,b,inv) in local.items():
            if (src=="buddy4" and rows[src].get("_strategy") and p=="goldnugget" and
                    inv[p]<=rows[src]["_strategy"].get("guard_gold",0)):continue
            if gear_request and _distance(b["position"],db["position"])>3:continue
            if (src==dst or "give_buddy" not in (o.get("capabilities") or [])
                    or o["world"]["world_id"]!=d["world"]["world_id"]
                    or _distance(b["position"],db["position"])>5
                    or (b.get("hunger") or 0)<.6*(b.get("hunger_max") or 150)):continue
            floor={"cutgrass":5,"twigs":2,"log":2,"flint":2,"rocks":2,"goldnugget":1}.get(p,1)
            if src=="buddy2":floor=max(floor,dict(rocks=12,log=6,goldnugget=1,cutgrass=9,twigs=6,flint=3).get(p,0))
            if first_handoff:floor=0
            if p in ROAST_ONLY_MEATS:
                stacks=[f for f in o.get("foods") or () if f.get("prefab")==p and not f.get("container_guid")]
                if (b.get("prefab")=="wathgrithr" or not stacks or _distance(b["position"],db["position"])>3
                        or any(_is_food_stale_or_spoiled(f) or f.get("count",1)<=0 for f in stacks)):continue
                floor=0
            if p in ("meatballs","cookedmeat","cookedsmallmeat","froglegs_cooked","carrot_cooked","berries_cooked",
                     "berries_juicy_cooked","carrot","berries","berries_juicy"):
                # Household already protected the donor's own best ration.
                if not any(v.get("prefab")==p and v.get("health_delta",-1)>=0 and v.get("sanity_delta",-1)>=0
                           and v.get("hunger_delta",0)>0 for v in o.get("foods",())):continue
                floor=0
            if not first_handoff and b.get("prefab")=="wathgrithr" and p in {"rocks","twigs","flint","goldnugget"}:continue
            if p=="silk" and dst==tent_builder(rows):floor=0
            avail=_counts(rows[src]["household"]["members"][src].get("available"))
            n=min(short,6,avail[p],inv[p]-floor)
            if n>0:return {src:dict(type="give_buddy",target_buddy_id=dst,prefab=p,count=n)}
    return {}


def reserve_hint(row, slot):
    """One short, observable batch. The shared reserve already includes both bags."""
    hh = row.get("household") or {}
    stock = hh.get("stockpile") or {}
    o = row.get("observation") or {}
    control = row.get("interaction") or {}
    if (not isinstance(stock.get("待补"), dict) or hh.get("alerts") or not hh.get("complete")
            or control.get("messages") or row.get("active_task_id")
            or (o.get("action") or {}).get("status") == "running"
            or row.get("review_reason") in {"return_at_risk", "return_deadline_missed"}):
        return {}
    targets = _counts(stock.get("目标"))
    inventory = _counts(stock.get("可用库存"))
    own = hh.get("members", {}).get(slot, {})
    inventory |= _counts(own.get("stock")) - _counts(own.get("reserved"))
    need = _counts(stock.get("待补"))
    if targets:
        need &= targets - inventory
    busy = {j.get("prefab") for m in hh.get("members", {}).values() for j in m.get("jobs", [])}
    urgent = hh.get("shortages", {})
    keys = sorted(need, key=lambda k: (not urgent.get(k), -need[k]/max(1, targets[k])))
    todo = {k: need[k] for k in keys if k not in busy and k in MATERIALS}
    return _plan(row, todo, slot, reserve=True, complete=bool(targets) and not need)


def _unload(o, full):
    home = (o.get("places") or {}).get("home") or {}
    reason = "背包已装了不少东西" if full else "家庭储备已达标"
    advice = {"提示": reason + "，停止备货，先返家核对可交接物资，留足自用口粮和照明"}
    if home.get("arrived"):
        advice["提示"] = reason + "，已到家，核对可交接余量与收纳空间"
    elif ("home" in (o.get("capabilities") or []) and isinstance(home.get("id"), str)
          and re.fullmatch(r"[A-Za-z0-9_:.-]{1,100}", home["id"])
          and all(_valid(home.get(k)) for k in ("x", "z"))):
        advice["候选动作"] = dict(type="return_home", home_id=home["id"])
    elif not home.get("id"):
        advice["提示"] = reason + "，停止备货，先确认营地与交接位置"
    return advice


def spare_pickup(row,slot):
    """While idle take one nearby item. Leave tool use, routes and handoffs to the planner."""
    from team_capabilities.camp.buddy_foundation import survival_goal, FINISHED
    from team_capabilities.camp.buddy_camp import ratios
    o=row.get("observation") or {}
    inv=(o.get("buddy") or {}).get("inventory") or {}
    hh=row.get("household") or {}
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    left=(o.get("world") or {}).get("seconds_until_next_phase")
    if (not survival_goal(row) or hh.get("shortages") or any(t.get("status") not in FINISHED for t in tasks)
            or ratios(o).get("hunger",0)<.75 or o.get("escape")
            or not _valid(left) or left<90):
        return
    if hh.get('hound_field'):
        from team_capabilities.combat.buddy_tooth_delivery import pickup
        tooth=pickup(row,slot)
        if tooth:return tooth
    candidate=reserve_hint(row,slot).get("候选动作") or {}
    p=candidate.get("prefab")
    if (candidate.get("type")!="inventory" or candidate.get("allow_search") is not False
            or candidate.get("source_prefabs") or p not in hh["stockpile"]["待补"]
            or any(j.get("prefab")==p for v in hh["members"].values() for j in v.get("jobs",[]))):
        return
    if any(t.get("status") in ("failed","expired") and (t.get("target") or {}).get("prefab")==p for t in tasks):
        return
    if any(i.get("product")==p and i.get("kind") in ("pickup","pick") and i.get("guid")
           and _valid(i.get("distance")) and 0<=i["distance"]<=LOCAL_RANGE for i in o.get("nearby") or []):
        return dict(candidate, count=_counts(inv)[p]+1)


def supply_hint(row, need, *, slot="buddy1"):
    """need is the net gather deficit. Inventory targets use physical totals."""
    return _plan(row, need, slot)


def _plan(row, need, slot, *, reserve=False, complete=False):
    want = [p for p,n in (need or {}).items() if p in MATERIALS and _qty(n)]
    if not want and not reserve:
        return {}
    o, hh = row.get("observation") or {}, row.get("household") or {}
    world, b = o.get("world") or {}, o.get("buddy") or {}
    own = hh.get("members", {}).get(slot, {})
    board = row.get("current_task_board") or {}
    ctrl = row.get("interaction") or {}
    if (not world.get("world_id") or world["world_id"] != hh.get("world_id")
            or not own.get("verified") or not o.get("bound") or o.get("is_self")
            or row.get("is_self") or row.get("paused") or row.get("ready") is False
            or ctrl.get("enabled") is False or ctrl.get("mode", "autonomous") != "autonomous"
            or board.get("residence_constraint") or hh.get("transfers")
            or any(j["kind"] != "follow" for j in own.get("jobs", []))):
        return {}
    alert = _urgent(o, b) or hh.get("alerts", {}).get(slot)
    if alert:
        from team_capabilities.camp.buddy_foundation import can_work_at_cap
        if reserve or alert!="先保命回血" or not can_work_at_cap(row,slot):
            return {"提示": alert}
    left = world.get("seconds_until_next_phase")
    if world.get("phase") != "day" or not _valid(left) or left < 45:
        if field_night(row):
            return {"提示":"秋季照明足够时沿已知安全路线续程，就近徒手采草、树枝或拾取掉落，不因天黑折返"}
        return {"提示": "先返家备光，白天再采料"}
    perception = o.get("perception") or {}
    from team_capabilities.camp.buddy_foundation import site_threat
    if site_threat(o) or perception.get("hazards"):
        return {"提示": "避开危险，安全后重新观察矿石和散料"}

    caps = set(o.get("capabilities") or ())
    inv, free = _counts(b.get("inventory")), _counts(own.get("available"))
    if alert and not free and "keep" in own and "reserved" in own:
        free=(inv & _counts(own.get("stock")))-_counts(own["keep"])-_counts(own["reserved"])
    if reserve:
        full = max(len(inv), len(b.get("items") or [])) >= PACK_WARNING
        if full or (complete and MATERIALS.intersection(free)):
            return _unload(o, full)
        if not want:
            return {}
        if left < 90:
            if field_night(row):
                return {"提示":"天色渐晚，核对火把与口粮，可就近露宿，秋夜安全有光时续程并就近徒手采料"}
            return {"提示": "白天余量不多，先返家备光"}
        hunger, maximum = b.get("hunger"), b.get("hunger_max")
        if not (_valid(hunger) and _valid(maximum) and maximum > 0 and hunger >= .6 * maximum):
            return {"提示": "先确认口粮和饥饿状态，再外出备货"}
    if "collect" not in caps:
        return {}
    nearby, works = o.get("nearby") or [], o.get("work_targets") or []
    blocked = set(hh.get("blocked", {}).get(slot, ()))

    def local(item):
        d = item.get("distance")
        return _qty(item.get("guid")) and _valid(d) and 0 <= d <= (LOCAL_RANGE if reserve else 15)

    def gather(p, source=None, available=1, limit=1):
        amount = min(BATCH_LIMIT, available, limit, 100-inv[p]) if reserve else 1
        target = dict(type="inventory", prefab=p, count=inv[p]+amount, allow_search=False)
        if source:
            target["source_prefabs"] = [source]
        action = "就近收集" if not source else ("就近砍树取" if p == "log" else "就近采矿取")
        return {"提示": f"{action}{LABEL[p]}，本批再取{amount}份，入包后复核", "候选动作": target}

    def loose(products, limits):
        for p in products:
            sources = {x["guid"] for x in nearby if x.get("product") == p and local(x)
                       and (not reserve or x.get("kind") in {"pick", "pickup"})}
            if inv[p] < 100 and sources:
                return gather(p, available=len(sources), limit=limits[p])

    def scout(products):
        # Explore stops even on tool-only sources. Do not send a tool-less
        # companion into a loop "finding" flint on the very same boulder.
        seen = {x.get("product") for x in nearby}
        seen.update(p for x in works for p in x.get("products") or [])
        find = [p for p in products if p not in blocked and p not in seen]
        if find and "search" in caps and perception.get("points") and left >= 90:
            return {"提示": "短探一轮找" + "、".join(LABEL[p] for p in find) + "，空搜后换区",
                    "候选动作": dict(type="explore", cells=4, stop_on_products=find)}
        return {"提示": "暂缓远搜，换来源或向小克核实余料"}

    def tool_gap(hint):
        # Avoid waiting for an unavailable tool while hand supplies are low.
        if reserve and "候选动作" not in hint:
            alternative = scout([p for p in want if p in ("twigs", "cutgrass")])
            if "候选动作" in alternative:
                return alternative
        return hint

    result = loose(want, need)
    if result:
        return result
    if not any(p in ("rocks","flint","log","goldnugget") for p in want):
        return scout(want)
    if not {"work", "equip"} <= caps:
        return tool_gap({"提示": "暂不能用工具，留意地面散料"})
    missing, prepare = [], []
    for p in want:
        if p in ("twigs","cutgrass") or (reserve and any(r.get("product") == p for r in nearby)):
            continue
        action, tool = ("CHOP", "axe") if p == "log" else ("MINE", "pickaxe")
        usable = any(e.get("usable") and e.get("guid") and action in (e.get("tools") or [])
                     and not own.get("reserved", {}).get(e.get("prefab")) for e in o.get("equipment") or [])
        if not usable and not inv[tool]:
            prepare.append(tool)
        choices = [x for x in works if local(x) and x.get("work") == action
                   and x.get("prefab") and p in (x.get("products") or [])
                   and (p != "goldnugget" or x["prefab"] == "rock2")]
        if not choices or inv[p] >= 100:
            continue
        if usable:
            source = min(choices, key=lambda x: (x["prefab"] != "rock2", x["distance"]))
            # The native work target reports hits left, not guaranteed drops.
            # Count each distinct offered source once, never each axe swing.
            distinct = {x["guid"] for x in choices if x["prefab"] == source["prefab"]}
            return gather(p, source["prefab"], len(distinct), need[p])
        missing.append(tool)
    if not missing and (reserve or not prepare):
        # Routine reserve gathering must not exceed the flint/twig target
        # for a hypothetical tool before a tree or rock is even in sight.
        return scout(want)

    # While scouting, take visible tool ingredients before walking past them.
    # Only spend them when an actual tree or boulder is in sight.
    tool = (missing or prepare)[0]
    recipe = (o.get("recipes") or {}).get(tool) or {}
    if (inv[tool] or "craft" not in caps or not recipe.get("supported")
            or recipe.get("product") != tool or recipe.get("placement") or not recipe.get("ingredients")):
        return tool_gap({"提示": "先核实" + LABEL[tool] + "的可用状态和实时配方"}) if missing else scout(want)
    cost = Counter()
    for ing in recipe["ingredients"]:
        if ing.get("prefab") not in {"flint", "twigs"} or not _qty(ing.get("count")):
            return tool_gap({"提示": "工具配方有变化，先核实材料"})
        cost[ing["prefab"]] += ing["count"]
    deficit = cost - free
    items = sorted(deficit)
    hint = loose(items, deficit)
    if not missing and not hint:
        return scout(want)
    if deficit:
        hint = hint or scout(items)
        hint["提示"] = "为" + LABEL[tool] + "备料，" + hint["提示"]
        hint["工具缺料"] = dict(deficit)
        return tool_gap(hint)
    if recipe.get("ready"):
        return {"提示": "先制作" + LABEL[tool] + "，再核对可用工具",
                "候选动作": dict(type="inventory", prefab=tool, recipe_id=tool, count=1)}
    return tool_gap({"提示": "工具配方尚未就绪，核实科技和材料"})
