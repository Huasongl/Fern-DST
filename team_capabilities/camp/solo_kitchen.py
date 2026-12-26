"""First kitchen and home storage for the opted-in Wendy host, using native jobs."""
from collections import Counter

from team_capabilities.camp.buddy_camp import materials
from team_capabilities.camp.buddy_camp_projects import LABS, _builder, _burnt_tree, _nearby, _projects, _site
from team_capabilities.camp.buddy_foundation import _distance, camp_anchor, site_threat
from team_capabilities.camp.buddy_stockpile import SOLO_STORES, NURSERY_STORES, solo_chests
from team_capabilities.camp.buddy_warehouse import BATCH
from team_capabilities.camp.buddy_production_shift import isolated_tree
from team_capabilities.expedition.buddy_gold19 import idle, science_safe
from team_capabilities.food.buddy_kitchen import idle_meal
from team_capabilities.perception.buddy_household import KEEP, _counts, _valid
from team_capabilities.perception.safety import by_fire, recovered_at_cap
from team_capabilities.runtime.buddy_config import is_wendy_host
from team_capabilities.survival.buddy_evening import light


SLOT = "buddy1"


def stage(row):
    """Only this world's camp counts. Absence from a scan is not evidence of loss."""
    o = row["observation"]
    h = row.get("household") or {}
    home = camp_anchor(o, h, row.get("camp_portal"))
    if (not home or not is_wendy_host(row,SLOT) or set(h.get("members") or {}) != {SLOT}
            or not h.get("world_id") or h["world_id"] != (o.get("world") or {}).get("world_id")):
        return
    sites = list(_site(o,home,h))
    existing = {site.get("prefab") for site in sites}
    if "cookpot" in existing:
        return "meals"
    if LABS & existing and any(name=="cookpot" for name,_ in _projects(o,existing,set())):
        return "build"
    field = o.get("farm") or {}
    if field.get("solo_storage") and (LABS & existing or field.get("has_supplies_bin")):
        return "storage"


def _tool(row, recipe_id, free, caps):
    o = row["observation"]
    recipes = o.get("recipes") or {}
    recipe = recipes.get(recipe_id) or {}
    bag = _counts(o["buddy"].get("inventory"))
    if (not {"inventory","craft"} <= caps or not recipe.get("supported") or recipe.get("placement")
            or recipe_id in (row.get("unsafe_products") or ())
            or recipe.get("product")!=recipe_id or not recipe.get("ingredients")):
        return
    gap = materials(recipe,recipes,free)
    if recipe.get("ready") and not gap:
        return dict(type="inventory",prefab=recipe_id,recipe_id=recipe_id,count=bag[recipe_id]+1)
    if recipe_id=="axe" and {"collect","search","move"} <= caps:
        for part in ("flint","twigs"):
            if gap[part] and part not in (row.get("unsafe_products") or ()):
                amount = max(bag[part],KEEP.get(part,0))+gap[part]
                return dict(type="inventory",prefab=part,count=amount,allow_search=True)


def _spear(row, lab, bag, free, caps, *, can_travel):
    """One personal spear after science. Keep torch supplies and honour reservations."""
    o = row["observation"]
    b = o["buddy"]
    recipes = o.get("recipes") or {}
    spear = recipes.get("spear") or {}
    blocked = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    if (not {"inventory","craft"} <= caps or not spear.get("supported") or not spear.get("ingredients")
            or spear.get("product")!="spear" or spear.get("placement") or "spear" in blocked
            or b.get("free_slots")==0 or len(bag)>=15 or bag["spear"]
            or any(t.get("prefab")=="spear" and t.get("usable") is not False
                   for t in o.get("equipment") or ())):
        return
    gap = materials(spear,recipes,free)
    if gap:
        if (not can_travel or not {"collect","search","move"} <= caps
                or b["hunger"] < .6*b["hunger_max"]):
            return
        for part in ("flint","twigs","cutgrass"):
            if gap[part] and part not in blocked:
                return dict(type="inventory",prefab=part,allow_search=True,
                            count=max(bag[part],KEEP.get(part,0))+gap[part])
        return
    need_rope = materials(spear,{},free)["rope"]
    part = "rope" if need_rope else "spear"
    if part in blocked:return
    job = _tool(row,part,free,caps)
    if job:return job
    if (lab and not lab.get("arrived") and "visit_building" in caps and "move" in caps
            and (recipes.get(part) or {}).get("reason")=="technology_or_unlock_required"):
        return dict(type="visit_building",building_id=lab["id"])


# Tools, food, weapons and character items never enter the deposit allowlist.
PACK = Counter(log=4, cutgrass=8, twigs=8, flint=3, rocks=3, goldnugget=1)

# Priority keep-set for home ground stashing: decide what is needed RIGHT NOW,
# and allow ANY other item (vanilla or modded, gear, extra lights, surplus food) to be placed on camp ground.
_SOUL_ITEMS = frozenset({"abigail_flower", "lucy", "bernie_inactive", "bernie_active", "willow_lighter"})
_LIGHT_PREFABS = frozenset({"torch", "lantern", "minerhat", "lighter", "molehat"})
_GEAR_PREFABS = frozenset({
    "shovel", "hammer", "pitchfork", "razor", "bugnet", "fishingrod", "trap",
    "armorgrass", "armorwood", "footballhat", "spear", "hambat", "spear_wathgrithr",
    "wathgrithrhat", "axe", "pickaxe", "goldenaxe", "goldenpickaxe",
}) | _LIGHT_PREFABS
_CORE_BASICS = frozenset({"log", "cutgrass", "twigs", "flint", "rocks", "boards", "cutstone", "charcoal", "rope"})


def _stash_at_home(row, home, bag, free, caps, denied, needed=None):
    """At home with a full pack, keep only high-priority active items and drop any other unneeded stack."""
    o = row["observation"]
    b = o["buddy"]
    if not home or _distance(b.get("position"), home) > 8:
        return None
    can_drop = "drop_item" in caps and "drop_item" not in denied
    can_stack = "drop_item_stack" in caps and "drop_item_stack" not in denied
    if not (can_drop or can_stack):
        return None
    slots = b.get("free_slots")
    if slots is None:
        slots = max(0, 15 - max(len(bag), len(b.get("items") or ())))
    if slots > 1:
        return None
    me = (row.get("household") or {}).get("members", {}).get(SLOT) or {}
    reserved = _counts(me.get("reserved"))
    need = Counter(needed or {})
    blocked = set(row.get("unsafe_products") or ()) | _SOUL_ITEMS
    use_stack = not can_drop and can_stack

    equipped_prefabs = {e.get("prefab") for e in (o.get("equipment") or ()) if e.get("equipped")}
    lights = [e for e in (o.get("equipment") or ()) if e.get("usable") and e.get("prefab") in _LIGHT_PREFABS]
    total_lights = max(len(lights), sum(bag[p] for p in _LIGHT_PREFABS))
    food_prefabs = {f.get("prefab") for f in (o.get("foods") or ()) if f.get("prefab") and not f.get("container_guid")}
    # Keep at most 1 best safe food stack only if currently hungry (<70%).
    keep_food = None
    if b.get("hunger_max", 0) > 0 and b.get("hunger", 0) < 0.70 * b["hunger_max"]:
        edible = [f for f in (o.get("foods") or ()) if f.get("prefab") and bag[f["prefab"]] > 0
                  and not f.get("container_guid") and (f.get("hunger_delta") or 0) > 0
                  and (f.get("health_delta") or 0) >= 0 and (f.get("sanity_delta") or 0) >= 0]
        if edible:
            keep_food = max(edible, key=lambda f: f.get("hunger_delta", 0))["prefab"]

    # Determine which primary work tools are actively needed right now.
    active_tools = set()
    if need["rocks"] or need["goldnugget"] or need["flint"]:
        active_tools.update(("pickaxe", "goldenpickaxe"))
    if need["log"] or need["charcoal"]:
        active_tools.update(("axe", "goldenaxe"))

    candidates = []  # (priority_rank, prefab, whole_stack) — lower rank dropped first
    for p, qty in bag.items():
        if qty <= 0 or p in blocked or reserved[p] or need[p]:
            continue
        if p in _CORE_BASICS:
            continue
        if p in ("petals", "spoiled_food", "rottenegg", "ash", "stinger"):
            candidates.append((-1, p, True))
            continue
        if p in _LIGHT_PREFABS:
            # Keep 1 active light source; any spare/extra light can be placed at camp.
            if total_lights >= 2 and p not in equipped_prefabs:
                candidates.append((1, p, False))
            continue
        if p in _GEAR_PREFABS:
            if p in active_tools and qty <= 1:
                continue
            if p in equipped_prefabs and qty <= 1:
                continue
            # Drop 1 if duplicate active/equipped gear, or drop unused gear on camp ground.
            candidates.append((1, p, False))
            continue
        if p in food_prefabs or "seeds" in p or p in ("berries", "berries_juicy", "carrot", "froglegs", "meat", "smallmeat", "monstermeat"):
            if p == keep_food:
                continue
            if not site_threat(o):
                candidates.append((2, p, True))
            continue
        # Anything else (materials, gems, trinkets, boss loot, mod items, etc.) -> lowest priority to carry!
        candidates.append((0, p, True))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, prefab, whole = candidates[0]
    if use_stack:
        return dict(type="drop_item_stack", prefab=prefab, whole_stack=True) if whole else dict(type="drop_item_stack", prefab=prefab, count=1)
    return dict(type="drop_item", prefab=prefab, count=int(bag[prefab]) if whole else 1)


def _storage_budget(o,existing,bag,free,blocked):
    recipes=o.get("recipes") or {}
    bill=[item for name,r in _projects(o,existing,set()) if name in ("cookpot","firepit")
          and not r.get("buffered") for item in r.get("ingredients",())]
    need=materials({"ingredients":bill},recipes,Counter(cutstone=free["cutstone"]))
    kit=Counter(KEEP)
    missing=(kit-bag) | (need-free)
    # Leave committed items untouched even when the bag holds several stacks.
    spare=(free-need) & (bag-(PACK | kit))
    legacy="solo_bin_count" not in o["farm"]
    surplus={p:spare[p] for p in SOLO_STORES if spare[p] and p not in blocked
             and not (legacy and (p in PACK or p in need))}
    return missing,surplus


def _withdraw(boxes,missing,blocked,bag,slots):
    for p,n in missing.items():
        if p in blocked or not (bag[p] or slots):
            continue
        for chest in boxes:
            amount=sum(i["count"] for i in chest.get("items") or () if i["prefab"]==p)
            if amount:
                return dict(type="withdraw",container_guid=chest["guid"],prefab=p,count=min(amount,n,BATCH))


def _deposit(boxes,surplus):
    for p,n in surplus.items():
        amount=min(BATCH,n)
        # A box with zero vacant slots may still accept a partial stack.
        for chest in boxes:
            room=sum(i["room"] for i in chest.get("items") or () if i["prefab"]==p
                     and type(i.get("room")) is int and i["room"]>0)
            if room:
                return dict(type="deposit",container_guid=chest["guid"],prefab=p,count=min(room,amount))
        for chest in boxes:
            if chest.get("free_slots",0)>0:
                return dict(type="deposit",container_guid=chest["guid"],prefab=p,count=amount)


def _store(row,home,lab,existing,bag,free,caps,shift,denied,*,can_travel):
    o = row["observation"]
    b, field = o["buddy"], o.get("farm") or {}
    me = row["household"]["members"][SLOT]
    if (field.get("solo_storage") is not True or field.get("team_storage") is not True
            or "storage" not in caps or not me.get("verified") or row["household"].get("transfers")):
        return
    near = field.get("near_home") and _distance(b["position"],home)<=8
    slots = b.get("free_slots")
    if slots is None:
        slots = max(0,15-max(len(bag),len(b.get("items") or ())))
    blocked = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())

    def back():
        if can_travel and {"move","move_to"} <= caps and _distance(b["position"],home)>4:
            return dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=3)

    expand = False
    if field.get("has_supplies_bin"):
        if "deposit" in denied:
            return
        missing,surplus=_storage_budget(o,existing,bag,free,blocked)
        if not near:
            return back() if slots<=3 and surplus else None
        boxes=[c for c in solo_chests(o) if _distance(c,home)<=10]
        if not field.get("supplies_bin") and surplus:
            return back()
        if "withdraw" not in denied:
            job=_withdraw(boxes,missing,blocked,bag,slots)
            if job:return job
        job=_deposit(boxes,surplus)
        if job:
            return job
        expand=((surplus or any(free[p] and p not in blocked for p in NURSERY_STORES))
                and 0<len(boxes)==field.get("solo_bin_count")
                and all(c.get("free_slots")==0 for c in boxes))
        if not expand:
            return

    if (not expand and (field.get("has_supplies_bin") is not False or "treasurechest" in existing) or not LABS & existing
            or not {"place","craft","inventory"} <= caps or "structure" in denied
            or blocked.intersection(("boards","treasurechest"))):
        return
    if not expand and any(c.get("prefab")=="treasurechest" and _distance(c,home)<=14
           for c in list(o.get("containers") or ())+list(o.get("structures") or ())):
        return
    recipes = o.get("recipes") or {}
    chest = dict(_projects(o,existing,set(),expand_storage=expand)).get("treasurechest")
    if not chest:
        return
    gap = materials(chest,recipes,free)
    if gap:
        if expand and "withdraw" not in denied:
            job=_withdraw(boxes,gap,blocked,bag,slots)
            if job:return job
        if (not can_travel or not gap["log"] or "log" in blocked or shift.skip(SLOT,row,"log")
                or "collect" not in caps or b["hunger"]<.6*b["hunger_max"]
                or (not bag["log"] and slots==0)):
            return
        take = _nearby(row,"log")
        if take:return take
        if not {"work","equip","move","search"} <= caps:return
        if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
            return _tool(row,"axe",free,caps) if slots else None
        amount = bag["log"]+min(6,gap["log"]+max(0,KEEP["log"]-bag["log"]))
        return dict(type="inventory",prefab="log",count=amount,allow_search=True)

    if _distance(b["position"],home)>7:
        return back()
    if not lab:
        return
    job = _builder(row,home,lab,[("treasurechest",chest)],free,existing)
    if job and job["type"]!="structure":
        return job
    if not near:
        return
    if not chest.get("buffered") and materials(chest,{},free)["boards"]:
        if not bag["boards"] and slots==0:
            return
        return _tool(row,"boards",free,caps)
    return job


def _camp_window(o,home):
    """Short chores inside the camp only. Never authorize a trip by this check."""
    b,w = o["buddy"],o["world"]
    if not home or _distance(b.get("position"),home)>8:
        return False
    temp = b.get("temperature",30)
    if (w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<20
            or w.get("phase")=="dusk" and not (light(o) or by_fire(o))
            or not _valid(temp) or not 10<temp<60):
        return False
    if not all(_valid(b.get(k)) and b[k]>0 for k in ("health","health_max","sanity","sanity_max")):
        return False
    return ((recovered_at_cap(b) or b["health"]>.35*b["health_max"])
            and b["sanity"]>.20*b["sanity_max"] and b["hunger"]>.30*b["hunger_max"])


def _snack(row,denied,home):
    """One verified serving. The next snapshot decides whether to keep eating."""
    from team_capabilities.execution.buddy_forage import choose, EAT_STOP, START
    from team_capabilities.survival.buddy_ration20 import cooking_step
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    o = row["observation"]
    b = o["buddy"]
    ratio = b["hunger"]/b["hunger_max"]
    at_home = home and _distance(b.get("position"),home)<=8
    if ("eat" in denied or "eat" not in o.get("capabilities",()) or ratio>=EAT_STOP
            or ratio>START and not (at_home or by_fire(o))):
        return
    me = row["household"]["members"][SLOT]
    held = set(_counts(me.get("reserved"))) | set(row.get("unsafe_products") or ())
    bag = _counts(b.get("inventory"))
    foods = o.get("foods") or ()
    held.update(f.get("prefab") for f in foods if not f.get("container_guid") and _is_food_stale_or_spoiled(f))
    view = dict(o,foods=[f for f in foods if not f.get("container_guid") and bag[f.get("prefab")]
                         and f.get("prefab") not in held])
    food = choose(view,[],False,allow_forage=False)
    if food:
        return food
    # Leave building a fresh campfire to the existing timed survival routine.
    if ratio<=START or at_home:
        step = cooking_step(dict(row,observation=view,_no_field_fire=True),SLOT,denied)
        if step and step["type"] not in denied and not (step["type"]=="move_to" and "move" in denied):
            if step["type"]=="refuel" and ratio>START:
                return
            return step


def reserves_turn(row, denied, shift, nursery=None):
    """Avoid sending a loaded host mining when a meal or storage job is ready."""
    phase = stage(row)
    if phase=="build":
        return True
    return bool(propose(row,denied,None,shift,None,False,nursery))


def propose(row, denied, quarry, shift, now, allow_fire, nursery=None):
    """One observed step. Safety, player input and an active board always win."""
    from team_capabilities.survival.buddy_ration20 import _idle
    o = row["observation"]
    h = row.get("household") or {}
    if (not is_wendy_host(row,SLOT) or set(h.get("members") or {})!={SLOT}
            or not h.get("complete") or row.get("_urgent_offers")
            or not _idle(row,SLOT,(o.get("world") or {}).get("world_id"))):
        return
    phase = stage(row)
    home = camp_anchor(o, h, row.get("camp_portal"))
    if phase=="meals":
        meal = idle_meal(row,SLOT,denied)
        if meal:return meal
    snack = _snack(row,denied,home)
    if snack:return snack
    if not home:return
    # Only short, local jobs may use the year-round camp window.
    can_travel = (idle(row,SLOT,solo_host=True) and science_safe(row,stack_limit=float("inf"))
                  and light(o) and o["world"].get("phase")=="day"
                  and o["world"]["seconds_until_next_phase"]>=60)
    local_work = _camp_window(o,home)
    night_work=(nursery is not None and o["world"].get("phase")=="night" and by_fire(o))
    if not can_travel and not local_work and not night_work and not (nursery and light(o)):
        return
    b = o["buddy"]
    bag = _counts(b.get("inventory"))
    me = h["members"][SLOT]
    free = _counts(me.get("available")) & bag
    if local_work and (h.get("alerts") or {}).get(SLOT):
        # Alerts freeze exports. Only the solo host may use uncommitted
        # stock for safe home chores. Never modify the shared ledger.
        keep = _counts(me.get("keep")) | Counter(KEEP)
        free = (bag & _counts(me.get("stock"))) - _counts(me.get("reserved")) - keep
    caps = (set(o.get("capabilities") or ()) | {"inventory","move_to","return_home"}) - set(denied)
    sites = list(_site(o,home,h))
    existing = {s.get("prefab") for s in sites}
    projects = [(name,r) for name,r in _projects(o,existing,set()) if name in ("firepit","cookpot")]
    lab = next((s for s in sites if s.get("prefab") in LABS and s.get("status")=="observed" and s.get("id")),None)
    any_lab = lab or next((s for s in sites if s.get("prefab") in LABS and s.get("status")=="unconfirmed" and s.get("id")),None)
    recipes = o.get("recipes") or {}
    if not (o.get("places") or {}).get("home") and any_lab and "home" in caps:
        if lab and _distance(b.get("position"), lab) <= 8:
            if lab.get("arrived") and _distance(b.get("position"), lab) <= 3:
                return dict(type="set_home", anchor_id=lab["id"])
            if "visit_building" in caps and "move" in caps and light(o) and b["hunger"] > .5 * b["hunger_max"]:
                return dict(type="visit_building", building_id=lab["id"])
        elif can_travel and _distance(b.get("position"), any_lab) > 8:
            if "visit_building" in caps and "move" in caps:
                return dict(type="visit_building", building_id=any_lab["id"])
            if "move_to" in caps and "move" in caps:
                return dict(type="move_to", x=any_lab["x"], z=any_lab["z"], arrival_radius=4)
    if nursery:
        nursery.offer=None
        if not can_travel and not local_work:
            nursery.offer=nursery.job(row,home,bag,free,caps,denied,existing)
            return nursery.offer
    if LABS & existing or (recipes.get("spear") or {}).get("known"):
        defense = _spear(row,lab,bag,free,caps,can_travel=can_travel)
        if defense:return defense
    if not phase:return
    if nursery:
        nursery.offer=nursery.job(row,home,bag,free,caps,denied,existing)
        if nursery.offer and phase!="build":return nursery.offer
    storage = _store(row,home,lab,existing,bag,free,caps,shift,denied,can_travel=can_travel)
    if phase!="build" or quarry is None:
        return storage
    # Pay for the pit and pot together. Existing cut stone reduces the raw stone goal.
    bill = [i for _,r in projects if not r.get("buffered") for i in r.get("ingredients",())]
    missing = materials({"ingredients":bill},recipes,free)
    if lab:
        build = _builder(row,home,lab,projects,free,existing)
        if build and (build["type"]!="structure" or {"craft","place"} <= caps):
            return build
    # A short stop for wild plants may fill an otherwise idle leg. Never
    # detour for it at the expense of a known source of missing stone.
    dig = nursery.offer if nursery and nursery.offer and nursery.offer.get("dig_guid") else None
    if nursery and nursery.offer and not dig:return nursery.offer
    if storage:
        return storage
    if not missing or any(not materials(r,recipes,free) for _,r in projects):
        if can_travel and _distance(b.get("position"),home)>7 and "move_to" in caps and "move" in caps:
            return dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=4)
        if free["rocks"]>=3 and any(i["prefab"]=="cutstone" and free["cutstone"]<i["count"] for i in bill):
            part = _tool(row,"cutstone",free,caps)
            if part:return part
    # At home near science, pre-cut stone for the first cookpot when pack is tight (<=2 free slots)
    # or when charcoal isn't actively being burned right now.
    slots_now = b.get("free_slots")
    if slots_now is None:
        slots_now = max(0, 15 - max(len(bag), len(b.get("items") or ())))
    if (can_travel and lab and _distance(b.get("position"), home) <= 8
            and any(name == "cookpot" for name, _ in projects)
            and free["rocks"] >= 9 and free["cutstone"] < 3
            and (slots_now <= 2 or not missing["charcoal"] or not allow_fire)
            and (bag["cutstone"] > 0 or slots_now > 0)):
        part = _tool(row, "cutstone", free, caps)
        if part:
            return part
    # Unblock full-pack deadlock at home (no chest yet or all chests full) by stashing excess stacks on camp ground.
    stash_need = Counter(missing)
    for item in bill:
        stash_need[item["prefab"]] += item.get("count", 0)
    stash = _stash_at_home(row, home, bag, free, caps, denied, needed=stash_need)
    if stash:
        return stash
    if not can_travel:
        return dig
    if (not {"collect","inventory"} <= caps or b.get("free_slots")==0
            or max(len(bag),len(b.get("items") or ()))>=15):
        return
    blocked = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    fire = (allow_fire and {"work","equip","ignite_tree"} <= caps and now>=shift.fire_until
            and not o["world"].get("israining") and not o["world"].get("issnowing"))
    if missing["charcoal"] and "charcoal" not in blocked:
        target = _nearby(row,"charcoal") or _burnt_tree(row,denied)
        if target:return target
        if shift.charcoal_stage(row,now)=="burning" and {"work","equip"} <= caps:
            # Native charcoal jobs retreat from fire and wait for the burnt tree.
            return dict(type="inventory",prefab="charcoal",count=bag["charcoal"]+1,allow_search=False)
        if fire and not shift.skip(SLOT,row,"charcoal"):
            has_axe = any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ())
            if not has_axe and (not missing["rocks"] or any(t.get("status") == "ignitable" for t in (o.get("camp_work") or {}).get("trees") or ())):
                axe_job = _tool(row, "axe", free, caps)
                if axe_job:
                    return axe_job
            tree = isolated_tree(row,solo=True)
            if tree:return tree
    if missing["rocks"] and not shift.skip(SLOT,row,"rocks"):
        mine = quarry.offer({SLOT:row},set(),{SLOT:denied},SLOT,stone_gap=missing["rocks"])
        if mine and not (dig and mine.get("allow_search")):return mine
    if dig:return dig
    for product in ("twigs","log","charcoal"):
        if not missing[product] or product in blocked or shift.skip(SLOT,row,product):
            continue
        take = _nearby(row,product)
        if take:return take
        if product=="charcoal" and not fire:
            return
        if product in ("log","charcoal"):
            if not {"work","equip"} <= caps:return
            if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
                return _tool(row,"axe",free,caps)
        if "search" in caps and "move" in caps and b["hunger"]>=.6*b["hunger_max"]:
            if product=="charcoal":
                # A charcoal search ends immediately on *any* ignitable tree.
                # Move a few cells first when a tree fails the safety checks.
                camp = o.get("camp_work") or {}
                if (not camp.get("available") or camp.get("charcoal_scan_radius")!=8
                        or o["world"]["seconds_until_next_phase"]<90+_distance(b["position"],home)/3
                        or not any(i.get("usable") and i.get("prefab")=="torch"
                                   and (i.get("fuel_percent") or 0)>=.35 for i in o.get("equipment") or ())):
                    return
                if any(t.get("status")=="ignitable" for t in camp.get("trees") or ()):
                    return dict(type="explore",cells=4,stop_on_products=["charcoal"])
            return dict(type="inventory",prefab=product,count=bag[product]+min(3,missing[product]),allow_search=True)
