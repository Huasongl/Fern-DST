"""First kitchen and home storage for the opted-in Wendy host, using native jobs."""
from collections import Counter

from common.gather_chain import PACKS, ground_pack
from team_capabilities.camp.buddy_camp import materials
from team_capabilities.camp.buddy_camp_projects import LABS, _builder, _burnt_tree, _nearby, _projects, _site
from team_capabilities.camp.buddy_foundation import _distance, camp_anchor, site_threat
from team_capabilities.camp.buddy_stockpile import SOLO_STORES, NURSERY_STORES, solo_chests
from team_capabilities.camp.buddy_warehouse import BATCH, _stock
from team_capabilities.camp.buddy_production_shift import CHARCOAL_ARRIVAL, OPENING, isolated_tree
from team_capabilities.expedition.buddy_gold19 import idle, science_safe
from team_capabilities.food.buddy_kitchen import idle_meal
from team_capabilities.perception.buddy_household import KEEP, _counts, _valid
from team_capabilities.perception.safety import by_fire, recovered_at_cap
from team_capabilities.runtime.buddy_config import is_wendy_host
from team_capabilities.survival.buddy_evening import light


SLOT = "buddy1"


def _host_roster(row, h):
    expected = {SLOT, "buddy2"} if row.get("_duo_kitchen") else {SLOT}
    return is_wendy_host(row, SLOT) and set(h.get("members") or {}) == expected


def stage(row):
    """Only this world's camp counts. Absence from a scan is not evidence of loss."""
    o = row["observation"]
    h = row.get("household") or {}
    home = camp_anchor(o, h, row.get("camp_portal"))
    if (not home or not _host_roster(row, h)
            or not h.get("world_id") or h["world_id"] != (o.get("world") or {}).get("world_id")):
        return
    sites = list(_site(o,home,h))
    existing = {site.get("prefab") for site in sites}
    if "cookpot" in existing:
        return "meals"
    if LABS & existing:
        # An absent recipe (e.g. between scans) doesn't finish the project.
        # Only _projects and _builder can approve an actual placement.
        return "build"
    field = o.get("farm") or {}
    if field.get("solo_storage") and (LABS & existing or field.get("has_supplies_bin")):
        return "storage"


def pot_reminder(row):
    """Same-world, carried materials only. The local board rechecks camp storage."""
    o = row["observation"]
    b = o["buddy"]
    world = o.get("world") or {}
    if (world.get("phase") != "day" or b.get("dead") or not b.get("hunger_max")
            or (b.get("hunger") or 0) <= .5 * b["hunger_max"] or stage(row) != "build"):
        return
    recipes = o.get("recipes") or {}
    pot = next((r for name,r in _projects(o,set(),set()) if name=="cookpot"), None)
    if not pot:
        return {"建议": "首锅尚未确认，回营复查一本和锅配方，按实物续工。"}
    free = _counts(row["household"]["members"][SLOT].get("available")) & _counts(b.get("inventory"))
    gap = materials(pot, recipes, free)
    return {"扣除随身预留后缺": dict(gap), "建议": "首锅落地前持续备料。先查箱子，砍焦树后重扫捡炭，按入包量补缺。自救后续工，齐料回营造锅，暂缓非紧急狩猎。"}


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


def _travel_gear(row, bag, free, caps):
    """Use spare materials and live recipes. Keep the body slot for a pack."""
    o=row["observation"]
    b=o["buddy"]
    if (o["world"].get("phase")=="night" or o.get("escape") or o.get("enemies")
            or (o.get("perception") or {}).get("hazards") or b.get("freezing") or b.get("overheating")
            or not b.get("hunger_max") or b.get("hunger",0)<.45*b["hunger_max"]):
        return
    gear=o.get("equipment") or ()
    worn={e.get("slot"):e for e in gear if e.get("equipped")}
    body=worn.get("body") or {}
    pack=next((e for e in gear if e.get("prefab") in PACKS and e.get("usable") is not False),None)
    loose = pickup = make = None
    if not pack and not any(bag[p] for p in PACKS):
        loose = ground_pack(o)
        if loose:
            if (not {"collect","inventory","equip"} <= caps or "backpack" in (row.get("unsafe_products") or ())
                    or "backpack" in (o.get("_team_claimed_products") or ())):
                return
            if loose.get("can_take") is True:
                pickup = dict(type="inventory",prefab="backpack",count=1,allow_search=False,pickup_guid=loose["guid"])
            elif not body:
                return
        else:
            make=_tool(row,"backpack",free,caps)
    if loose or make or (pack and not pack.get("equipped") and "equip" in caps):
        if not body:
            return pickup or make or dict(type="equip",prefab=pack["prefab"])
        if (body.get("prefab") in ("armorwood","armorgrass") and body.get("can_unequip") is True
                and "unequip" in caps and b.get("free_slots")!=0):
            return dict(type="unequip",prefab=body["prefab"])
    if "head" in worn:return
    helmet=next((e for e in gear if e.get("prefab") in ("footballhat","wathgrithrhat")
                 and e.get("usable") is not False),None)
    if helmet and "equip" in caps and not helmet.get("equipped"):
        return dict(type="equip",prefab=helmet["prefab"])
    if helmet or bag["footballhat"] or bag["wathgrithrhat"] or not free["pigskin"]:
        return
    hat=(o.get("recipes") or {}).get("footballhat") or {}
    if hat.get("ready") and free["rope"]:
        return _tool(row,"footballhat",free,caps)
    if (hat.get("supported") and (hat.get("known") or hat.get("can_prototype")) and not bag["rope"] and free["cutgrass"]>=3):
        return _tool(row,"rope",free,caps)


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
_CORE_BASICS = frozenset(PACK) | PACKS | {"boards", "cutstone", "charcoal", "rope"}


def _stash_at_home(row, home, bag, free, caps, denied, needed=None):
    """At home with a full pack, keep only high-priority active items and drop any other unneeded stack."""
    o = row["observation"]
    b = o["buddy"]
    from team_capabilities.food.buddy_fields import near_farm
    if near_farm(o) or row.get("_near_team_farm") or (b.get("pack_free_slots") or 0) > 1:
        return None
    if not home or _distance(b.get("position"), home) > 8:
        return None
    can_drop = "drop_item" in caps and "drop_item" not in denied
    can_stack = "drop_item_stack" in caps and "drop_item_stack" not in denied
    if not (can_drop or can_stack):
        return None
    slots = b.get("free_slots")
    if slots is None:
        slots = max(0, 15 - max(len(bag), len(b.get("items") or ())))
    if slots > 1 or (slots == 1 and (needed or {}).get("charcoal") and not bag["charcoal"]):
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


def night_tree(row, shift, *, slot=SLOT, team_stock=None):
    """Only this proposal can walk away from a previous fire. Keep all other hazards."""
    from team_capabilities.survival.buddy_ration20 import _idle
    o = row["observation"]
    w = o["world"]
    bag = _counts(o["buddy"].get("inventory"))
    daylight = team_stock is not None and row.get("_pot_errand") and w.get("phase") in ("day", "dusk")
    if ((w.get("phase") != "night" and not daylight) or shift.world != w.get("world_id") or stage(row) == "meals"
            or ((o.get("recipes") or {}).get("cookpot") or {}).get("buffered")
            or (not bag["charcoal"] and (o["buddy"].get("free_slots") == 0 or len(bag) >= 15))):
        return
    # Only confirmed targets of our own actions count toward tonight's batch.
    # Wildfire spread is extra harvest, never a reason to stop early.
    marks = {g:m for g,m in shift.overnight.items() if m["day"] == w.get("day") and m.get("slot",SLOT) == slot}
    if any(not m["confirmed"] for m in marks.values()):
        return
    stock = (bag["charcoal"] + sum(_stock(c)["charcoal"] for c in solo_chests(o))
             if team_stock is None else max(bag["charcoal"], team_stock))
    # Same-snapshot orders and pending receipts reserve trees, not inventory.
    reserved = set(marks)
    if team_stock is not None:
        reserved.update(g for g, m in shift.overnight.items() if m["day"] == w.get("day"))
        reserved.update(row.get("_reserved_fires", ()))
    if stock + len(reserved) >= OPENING["cookpot"]["charcoal"]:
        return
    trees = (o.get("camp_work") or {}).get("trees") or ()
    perception = o.get("perception") or {}
    hazards = perception.get("hazards") or ()
    fires = [h for h in hazards if h.get("kind") == "fire"]
    fires.extend(t for t in trees if t.get("status") == "burning")
    burnt = {t.get("guid") for t in trees if t.get("status") == "burnt"}
    # A receipt can precede the next fire scan. Don't turn back through that tree.
    fires.extend(m for g,m in marks.items() if g not in burnt)
    other = [h for h in hazards if h.get("kind") != "fire"]
    view = dict(o, perception=dict(perception, hazards=other))
    local = dict(row, observation=view)
    if not _idle(local, slot, w.get("world_id")):
        return
    failed = {t["target"].get("tree_guid") for t in (row.get("current_task_board") or {}).get("tasks") or ()
              if t.get("status") in ("expired","failed") and (t.get("target") or {}).get("type") == "ignite_tree"}
    if team_stock is not None:
        failed.update(shift.rejected_trees)
    return isolated_tree(local, solo=team_stock is None, exclude=reserved | failed, fires=fires)


def observe_charcoal(row, shift):
    """Remember one walked approach across meals, even when another job owns the board."""
    o = row["observation"]
    b, w = o["buddy"], o["world"]
    day, pos = w.get("day"), b.get("position") or {}
    stock = _counts(b.get("inventory"))["charcoal"]
    if (not _valid(day) or not all(_valid(pos.get(k)) for k in ("x","z"))
            or b.get("dead") or not is_wendy_host(row,SLOT)
            or w.get("world_id") != shift.world or stage(row) == "meals"
            or ((o.get("recipes") or {}).get("cookpot") or {}).get("buffered")
            or stock >= OPENING["cookpot"]["charcoal"]):
        shift.charcoal_site = None
        return
    site = shift.charcoal_site
    if site:
        route = shift.return_to_tree(site)
        finished = any(t.get("target") == route and t.get("status") in
                       ("done","failed","blocked","expired","cancelled","interrupted")
                       for t in (row.get("current_task_board") or {}).get("tasks") or ())
        if _distance(pos, site["approach"]) > CHARCOAL_ARRIVAL:
            site["away"] = True
        elif site.get("away"):
            finished = True
        if (not site["day"] <= day <= site["day"] + 1 or finished
                or site["actor"] != b.get("guid")
                or stock > site["stock"]):
            shift.charcoal_site = None
    if (w.get("phase") == "day" and not o.get("escape") and not site_threat(o)
            and _nearby(row, "charcoal")):
        # Never replay an old pickup GUID. On arrival check the ground again.
        shift.charcoal_site = dict(approach=dict(pos), day=day, actor=b.get("guid"), stock=stock)


def _early_charcoal(row, shift, now, allow_fire, denied, can_travel, bag, free, caps):
    """Prepare the first pot during an existing torch trip, even before science."""
    o = row["observation"]
    b, w = o["buddy"], o["world"]
    if (w.get("season") != "autumn" or not _valid(w.get("day"))
            or not {"work", "equip", "collect", "inventory"} <= caps
            or "charcoal" in (row.get("unsafe_products") or ())
            or "charcoal" in (o.get("_team_claimed_products") or ())
            or ((o.get("recipes") or {}).get("cookpot") or {}).get("buffered")
            or (not bag["charcoal"] and (b.get("free_slots") == 0
                or b.get("free_slots") is None and len(bag) >= 15))):
        return
    if w.get("phase") == "night":
        if (SLOT, "charcoal") in shift.avoid:
            return
        if allow_fire and "ignite_tree" in caps and now is not None:
            return night_tree(row, shift)
        return
    marks = shift.overnight if shift.world == w.get("world_id") else {}
    stock = bag["charcoal"] + sum(_stock(c)["charcoal"] for c in solo_chests(o))
    if stock >= OPENING["cookpot"]["charcoal"]:
        return
    # A short pickup after a meal doesn't require the full expedition window.
    pickup = _nearby(row, "charcoal")
    if (pickup and w.get("phase") == "day" and not o.get("escape")
            and (w.get("seconds_until_next_phase") or 0) >= 15 and not site_threat(o)
            and b["hunger"] > .5*b["hunger_max"] and (b.get("health") or 0) >= 25
            and idle(row,SLOT,solo_host=True)):
        return pickup
    if not can_travel or (SLOT, "charcoal") in shift.avoid or site_threat(o):
        return
    local = _burnt_tree(row, denied)
    if local:
        return local
    site = shift.charcoal_site
    if (site and shift.world == w.get("world_id") and {"move", "move_to"} <= caps
            and CHARCOAL_ARRIVAL < _distance(b.get("position"), site["approach"])
            < min(700, 3 * (w["seconds_until_next_phase"] - 30))):
        return shift.return_to_tree(site)
    ready = [m for guid, m in marks.items() if m["confirmed"] and w["day"] == m["day"] + 1
             and guid not in (o.get("_team_claimed_guids") or ())]
    if not ready:
        return
    if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
        return _tool(row, "axe", free, caps)
    if {"move", "move_to"} <= caps:
        pos = b.get("position")
        limit = min(700, 3 * (w["seconds_until_next_phase"] - 30))
        reachable = [m for m in ready if not m.get("arrived")
                     and CHARCOAL_ARRIVAL < _distance(pos, m["approach"]) < limit]
        if reachable:
            return shift.return_to_tree(min(reachable, key=lambda m: _distance(pos, m["approach"])))


def _charcoal_trip(row, home, bag, free, caps, shift, now, allow_fire, gap):
    """A dedicated trip for the first pot, after food, loose drops and camp supplies."""
    o = row["observation"]
    b,w = o["buddy"],o["world"]
    camp = o.get("camp_work") or {}
    slots = b.get("free_slots")
    if slots is None:
        slots = max(0,15-max(len(bag),len(b.get("items") or ())))
    if (not allow_fire or now is None or now < shift.fire_until
            or not {"work","equip","collect","inventory","ignite_tree"} <= caps
            or "charcoal" in (row.get("unsafe_products") or ())
            or "charcoal" in (o.get("_team_claimed_products") or ())
            or shift.skip(SLOT,row,"charcoal") or site_threat(o) or o.get("escape")
            or w.get("israining") or w.get("issnowing")
            or not camp.get("available") or camp.get("charcoal_scan_radius") != 8
            or not bag["charcoal"] and slots < 1
            or any(_stock(box)["charcoal"] for box in solo_chests(o))):
        return
    if not any(e.get("usable") and "CHOP" in (e.get("tools") or ()) for e in o.get("equipment") or ()):
        return _tool(row,"axe",free,caps)
    tree = isolated_tree(row,solo=True)
    if tree:
        return tree
    if (not {"search","move"} <= caps or b["hunger"] < .6*b["hunger_max"]
            or w["seconds_until_next_phase"] < 90 + _distance(b["position"],home)/3
            or not any(e.get("usable") and e.get("prefab")=="torch" and (e.get("fuel_percent") or 0)>=.35
                       for e in o.get("equipment") or ())):
        return
    if any(t.get("status")=="ignitable" for t in camp.get("trees") or ()):
        # An unburnable tree near camp also satisfies the native charcoal search.
        # Walk a short exploration leg without that stop condition and rescan.
        return dict(type="explore",cells=4)
    return dict(type="inventory",prefab="charcoal",count=bag["charcoal"]+min(3,gap),allow_search=True)


def _expansion_site(row, home, existing, job):
    # A structure goal is immediately satisfied if its circle contains an old pot.
    # Offer an adjacent, non-overlapping circle and let native placement check land.
    old=[p for p in existing if p.get("prefab")=="cookpot" and _distance(p,home)<=14]
    if not old:return
    o=row["observation"]
    prior=[t.get("target") or {} for t in (row.get("current_task_board") or {}).get("tasks",())
           if t.get("status") in ("failed","expired")]
    choices=[]
    for dx in (-6,-3,0,3,6):
        for dz in (-6,-3,0,3,6):
            candidate=dict(job,x=home["x"]+dx,z=home["z"]+dz,radius=3.25)
            if _distance(candidate,home)>7 or _distance(candidate,o["buddy"]["position"])>12:
                continue
            nearest=min(_distance(p,candidate) for p in old)
            if nearest>3.5 and candidate not in prior:
                choices.append((nearest,candidate))
    return min(choices,key=lambda item:item[0])[1] if choices else None


def reserves_turn(row, denied, shift, nursery=None):
    """Avoid sending a loaded host mining when a meal or storage job is ready."""
    # This preview runs before mining, which otherwise takes the first dawn turn.
    shift.observe_overnight(row)
    phase = stage(row)
    if phase=="build":
        return True
    return bool(propose(row,denied,None,shift,None,False,nursery))


def propose(row, denied, quarry, shift, now, allow_fire, nursery=None):
    """One observed step. Safety, player input and an active board always win."""
    from team_capabilities.survival.buddy_ration20 import _idle
    o = row["observation"]
    h = row.get("household") or {}
    if (not _host_roster(row, h)
            or not h.get("complete") or row.get("_urgent_offers")):
        return
    if not _idle(row,SLOT,(o.get("world") or {}).get("world_id")):
        if (allow_fire and (o.get("world") or {}).get("phase") == "night"
                and any(hz.get("kind") == "fire" for hz in (o.get("perception") or {}).get("hazards") or ())
                and camp_anchor(o,h,row.get("camp_portal"))):
            caps = (set(o.get("capabilities") or ()) | {"inventory"}) - set(denied)
            return _early_charcoal(row, shift, now, allow_fire, denied, False,
                                   _counts(o["buddy"].get("inventory")), None, caps)
        return
    phase = stage(row)
    if phase=="build" and row.get("_peer_building_pot"):
        # The peer owns this blueprint. Keep eating, equipping and using storage.
        phase = "support"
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
    b = o["buddy"]
    bag = _counts(b.get("inventory"))
    me = h["members"][SLOT]
    free = _counts(me.get("available")) & bag
    if local_work and not row.get("_duo_kitchen") and (h.get("alerts") or {}).get(SLOT):
        # Alerts freeze exports. Only the solo host may use uncommitted
        # stock for safe home chores. Never modify the shared ledger.
        keep = _counts(me.get("keep")) | Counter(KEEP)
        free = (bag & _counts(me.get("stock"))) - _counts(me.get("reserved")) - keep
    caps = (set(o.get("capabilities") or ()) | {"inventory","move_to","return_home"}) - set(denied)
    gear = _travel_gear(row,bag,free,caps) if can_travel or local_work else None
    if gear and (gear.get("pickup_guid") or gear["type"]=="unequip"
                 or gear["type"]=="equip" and gear.get("prefab") in PACKS):
        return gear
    if phase not in ("meals","support") and o["world"].get("phase") in ("day", "night"):
        charcoal = _early_charcoal(row, shift, now, allow_fire, denied, can_travel, bag, free, caps)
        if charcoal:
            return charcoal
    sites = list(_site(o,home,h))
    existing = {s.get("prefab") for s in sites}
    projects = [(name,r) for name,r in _projects(o,existing,set()) if name in ("firepit","cookpot")]
    lab = next((s for s in sites if s.get("prefab") in LABS and s.get("status")=="observed" and s.get("id")),None)
    if phase=="meals" and row.get("_duo_kitchen") and local_work and not row.get("_peer_building_pot"):
        from team_capabilities.food.buddy_kitchen import needs_extra_pot
        recipe=(o.get("recipes") or {}).get("cookpot") or {}
        if ({"craft","place"} <= caps and recipe.get("placement") and recipe.get("ready")
                and lab and needs_extra_pot(row, free)):
            job=_builder(row,home,lab,[("cookpot",recipe)],free,existing)
            if job and job.get("type")=="structure":
                expansion=_expansion_site(row,home,sites,job)
                if expansion:return expansion
    # Once the first pot is funded, don't spend the last sticks on optional gear.
    pot = [(name,r) for name,r in projects if name=="cookpot"]
    pot_gap = materials(pot[0][1],o.get("recipes") or {},free) if pot else None
    if (phase == "build" and pot and (can_travel or local_work)
            and not pot_gap
            and {"craft","place"} <= caps):
        if can_travel and _distance(b["position"],home)>7 and {"move","move_to"} <= caps:
            return dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=4)
        if lab:
            ready = _builder(row,home,lab,pot,free,existing)
            if ready:return ready
    charcoal_only = phase == "build" and pot_gap is not None and set(pot_gap)=={"charcoal"}
    fuel_trip = charcoal_only or (row.get("_duo_kitchen") and phase == "build"
                                   and pot_gap and "charcoal" in pot_gap and set(pot_gap) <= {"charcoal", "twigs"})
    if (fuel_trip and can_travel
            and (o.get("places") or {}).get("home") and "firepit" in existing):
        trip = _charcoal_trip(row,home,bag,free,caps,shift,now,allow_fire,pot_gap["charcoal"])
        if trip:return trip
    # A few steps to a visible hole do not require a daytime expedition.
    from team_capabilities.planning.buddy_routine import rabbit_trap
    trap = rabbit_trap(row,caps)
    if trap:return trap
    if can_travel or local_work:
        if gear and not (charcoal_only and gear.get("recipe_id")=="backpack"
                         and free["twigs"] <= OPENING["cookpot"]["twigs"]):
            return gear
    if not can_travel and not local_work and not night_work and not (nursery and light(o)):
        return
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
            or b.get("free_slots") is None and max(len(bag),len(b.get("items") or ()))>=15):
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
    for product in ("twigs","log"):
        if not missing[product] or product in blocked or shift.skip(SLOT,row,product):
            continue
        take = _nearby(row,product)
        if take:return take
        if product=="log":
            if not {"work","equip"} <= caps:return
            if not any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ()):
                return _tool(row,"axe",free,caps)
        if "search" in caps and "move" in caps and b["hunger"]>=.6*b["hunger_max"]:
            return dict(type="inventory",prefab=product,count=bag[product]+min(3,missing[product]),allow_search=True)
    if missing["charcoal"]:
        return _charcoal_trip(row,home,bag,free,caps,shift,now,allow_fire,missing["charcoal"])
