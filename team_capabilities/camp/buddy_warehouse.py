"""Home stores. The builder event, not proximity to a chest, proves ownership."""
from collections import Counter

from team_capabilities.camp.buddy_camp import materials, ratios, LIMIT
from team_capabilities.camp.buddy_foundation import _distance, FINISHED, survival_goal
from team_capabilities.perception.buddy_household import KEEP, _counts, _qty, _valid, planning_sites
from team_capabilities.camp.buddy_stockpile import PER_BUDDY

# Leave a working stack on the builder. These are in addition to emergency reserves.
WORK = dict(log=4, rocks=4, twigs=4, cutgrass=4, flint=2, goldnugget=1)
# Retain the forager's working tool stock on ordinary bulk unloads.
# A specific construction request can still use non-emergency surplus.
CARRY = dict(WORK, flint=6)
BATCH = 10


def _safe(row,slot):
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    hh=row.get("household") or {}
    w=o.get("world") or {}
    left=w.get("seconds_until_next_phase")
    r=ratios(o)
    return bool(survival_goal(row) and row.get("ready") is not False and not row.get("paused")
        and o.get("bound") and not b.get("dead") and not o.get("is_self") and not row.get("is_self")
        and w.get("world_id") and w["world_id"]==hh.get("world_id")
        and hh.get("members",{}).get(slot,{}).get("verified") and not hh.get("transfers")
        and not hh.get("alerts",{}).get(slot) and not row.get("active_task_id")
        and (o.get("action") or {}).get("status")!="running"
        and not (o.get("escape") or o.get("enemies") or (o.get("perception") or {}).get("hazards"))
        and not b.get("freezing") and not b.get("overheating")
        and r.get("hunger",0)>=.6 and all(r.get(k,0)>v for k,v in LIMIT.items())
        and w.get("phase")=="day" and _valid(left) and left>=60
        and all(t.get("status") in FINISHED for t in (row.get("current_task_board") or {}).get("tasks") or []))


def _stock(chest):
    counts=Counter()
    for i in chest.get("items") or []:
        counts[i["prefab"]]+=i["count"]
    return counts


def _owned(o):
    from team_capabilities.camp.buddy_stockpile import supplies_chest
    return supplies_chest(o)


def _construction(o,home,free,existing,household=None):
    field=o["farm"]
    recipe=(o.get("recipes") or {}).get("treasurechest") or {}
    if (type(field.get("has_seed_bin")) is not bool or type(field.get("has_supplies_bin")) is not bool
            or not {"place","storage"}.issubset(o.get("capabilities") or [])
            or not recipe.get("supported") or not recipe.get("placement") or recipe.get("product")!="treasurechest"
            or not (recipe.get("ingredients") or recipe.get("buffered"))
            or "structures" not in o or not {"researchlab","researchlab2"}.intersection(existing)):
        return {}
    # A previously assigned but distant chest is not a reason to build another.
    shared=field.get("team_storage") is True
    supplies=field["has_supplies_bin"]
    if supplies and (not shared or not field.get("supplies_bin") or field["has_seed_bin"]):
        return {"状态":"先靠近物资箱复核，未确认前不存取"}
    seed=field["has_seed_bin"]
    if seed and not field.get("seed_bin"):
        return {"状态":"先确认原种子箱位置"}
    purpose="物资箱" if seed or shared and not supplies else "种子箱"
    existing_bin=field.get("seed_bin") if seed else field.get("supplies_bin")
    boxes=[p for p in planning_sites(o,household) if p.get("prefab")=="treasurechest"
           and p.get("status") in ("observed","unconfirmed") and _distance(home,p)<=14]
    owned={existing_bin}
    if field.get("solo_storage") and supplies:
        from team_capabilities.camp.buddy_stockpile import solo_chests
        owned={c["guid"] for c in solo_chests(o)}
        if not owned or len(owned)!=field.get("solo_bin_count"):
            return {}
        purpose="物资箱"
    if any(p.get("status")=="unconfirmed" for p in boxes) or len(boxes)>(len(owned) if seed or supplies else 0):
        return {"状态":"附近有归属未核实的木箱，暂缓自动建箱"}
    raw=o.get("structures")
    if not isinstance(raw,list) and raw!={}:
        return {}
    positions=[v for v in list(raw or [])+list(o.get("containers") or [])
               if v.get("prefab")=="treasurechest" and _distance(v,home)<=14]
    if (seed or supplies) and not any(v.get("guid")==existing_bin for v in positions+boxes):
        return {"状态":"核实原箱位置，避免选址重叠"}
    if any(v.get("guid") not in owned for v in positions if v.get("guid")):
        return {"状态":"未知木箱不认领，先复核选址"}
    missing=materials(recipe,o["recipes"],free)
    if missing:
        return {"状态":"先保留照明和口粮，分批为"+purpose+"备料","建箱缺料":dict(missing)}
    if not recipe.get("ready"):
        boards=o["recipes"].get("boards") or {}
        if (recipe.get("reason")!="ingredients_missing" or not boards.get("ready") or
                not any(i.get("prefab")=="boards" and _qty(i.get("missing")) for i in recipe.get("ingredients",())) or
                "craft" not in o["capabilities"]):
            return {"状态":"确认木板配方及附近科技站后再建"+purpose}
    # Executor considers an existing chest inside the target radius a completed job.
    # Separate the two placement disks. Native collision checks decide actual placement.
    # Start on known passable ground. Keep the second disk near the builder
    # and the science station instead of sending her to a far shore.
    sites=[dict(x=home["x"]+dx,z=home["z"]+dz)
           for dx,dz in ((3,0),(0,0),(0,3),(0,-3),(-3,0))]
    if seed or supplies:
        sites=sites[1:]+sites[:1]
    if field.get("solo_storage") and supplies:
        sites.extend(dict(x=home["x"]+dx,z=home["z"]+dz) for dx in (-4,4) for dz in (-4,4))
    old=positions+boxes
    for site in sites:
        gap=min((_distance(site,p) for p in old),default=6)
        if gap>=3 and _distance(site,o["buddy"].get("position"))<=10:
            return {"状态":"建"+purpose+"，再核对建造者标记",
                    "候选动作":dict(type="structure",recipe_id="treasurechest",prefab="treasurechest",
                                     **site,radius=min(4,gap-.5))}
    return {"状态":"没有不重叠的建箱位置"}


def warehouse_hint(row,slot="buddy2"):
    if slot!="buddy2" or not _safe(row,slot):
        return {}
    o=row["observation"]
    b=o["buddy"]
    home=(o.get("places") or {}).get("home") or {}
    field=o.get("farm") or {}
    hh=row["household"]
    if (not field.get("near_home") or b.get("prefab") not in ("wickerbottom","wilson") or
            "storage" not in (o.get("capabilities") or []) or _distance(b.get("position"),home)>8
            or any(j.get("kind") in ("structure","deposit","withdraw","give_buddy")
                   for m in hh["members"].values() for j in m.get("jobs",()))):
        return {}
    me=hh["members"][slot]
    free=_counts(me.get("available"))
    bag=_counts(b.get("inventory"))
    buildings=[v for v in (o["places"].get("buildings") or [])
               if v.get("status")=="observed" and _distance(home,v)<=14]
    existing={v.get("prefab") for v in buildings}
    chest=_owned(o)
    if not chest:
        return _construction(o,home,free,existing,hh)
    bank=_stock(chest)
    base={"箱内":dict(bank)}
    def movement(kind,name,n,why):
        return {**base,"状态":why,"候选动作":dict(type=kind,prefab=name,count=min(n,BATCH),
                                               container_guid=chest["guid"])}
    for name in ("log","cutgrass","twigs"):
        lack=KEEP[name]-bag[name]
        if lack>0 and bank[name]:
            return movement("withdraw",name,min(bank[name],lack),"补回小克随身应急份额")
    # Only unbank for an actual next project. Never empty the chest for a speculative recipe.
    protect=Counter(WORK)
    recipes=o.get("recipes") or {}
    mapped={v["prefab"] for v in planning_sites(o,hh) if _distance(home,v)<=14}
    for kind in ("firepit","researchlab","cookpot"):
        if kind in mapped or (kind=="researchlab" and "researchlab2" in mapped):
            continue
        if kind=="firepit" and o["world"].get("season")=="summer":
            continue
        recipe=recipes.get(kind) or {}
        if not (recipe.get("supported") and recipe.get("placement") and recipe.get("product")==kind
                and recipe.get("ingredients") and not recipe.get("buffered")):
            continue
        protect |= materials(recipe,recipes,{})
        missing=materials(recipe,recipes,free)
        if missing and not (missing-bank) and recipe.get("reason")!="technology_or_unlock_required":
            p=next(iter(missing))
            return movement("withdraw",p,missing[p],"先从物资箱取料，入包后复核再建"+kind)
    if _qty(chest.get("free_slots")):
        surplus=free-protect
        for name,n in surplus.most_common():
            if name in PER_BUDDY and n>=3:
                return movement("deposit",name,n,"随身应急和施工份额留足，剩余分批入库")
    if (field.get("team_storage") and not field.get("has_seed_bin") and
            any(n and (p=="seeds" or p.endswith("_seeds")) for p,n in bag.items())):
        return _construction(o,home,free,existing,hh)
    return {**base,"状态":"不需存取，继续生产"}


SENDER_SLOTS = ("buddy1", "buddy3", "buddy4")


def _handoff_from(rows, slot, extra_promised=None, teeth_promised=0):
    """One short, safe delivery from `slot` to `buddy2`."""
    if slot not in SENDER_SLOTS:
        return {}
    src, dst = rows.get(slot), rows.get("buddy2")
    if not src or not dst or not _safe(src, slot) or not _safe(dst, "buddy2"):
        return {}
    hh = src["household"]
    a, b = src["observation"], dst["observation"]
    if (hh.get("world_id") != dst["household"].get("world_id") or not hh.get("complete")
            or slot not in hh.get("members", {}) or "buddy2" not in hh.get("members", {})
            or "give_buddy" not in (a.get("capabilities") or []) or b["buddy"].get("prefab") not in ("wickerbottom","wilson")
            or _distance(a["buddy"].get("position"), b["buddy"].get("position")) > 6
            or max(len(b["buddy"].get("inventory") or {}), len(b["buddy"].get("items") or [])) >= 12):
        return {}
    home = (b.get("places") or {}).get("home") or dst.get("camp_portal")
    if _distance(b["buddy"].get("position"), home) > 8:
        return {}
    promised = Counter(extra_promised or {})
    spare = _counts(hh["members"][slot].get("available"))
    if a["buddy"].get("prefab")=="wathgrithr":
        equipped={g.get("prefab") for g in a.get("equipment") or () if g.get("usable")}
        owned=set(a["buddy"].get("inventory") or ())|equipped
        if "spear_wathgrithr" not in owned:spare.subtract({"goldnugget":2,"flint":2,"twigs":2})
        if "wathgrithrhat" not in owned:spare.subtract({"goldnugget":2,"rocks":2})
        if not any(t.get("prefab")=="tent" and _distance(t,home)<=16 for t in planning_sites(a,hh)):
            spare.subtract({"silk":6,"rope":3,"twigs":4})
        spare=+spare
    free = _counts(hh["members"]["buddy2"].get("available"))
    bank = _owned(b)
    stored = _stock(bank) if bank else Counter()
    existing = {v.get("prefab") for v in planning_sites(b,hh)
                if v.get("status") in ("observed", "unconfirmed") and _distance(v, home) <= 14}
    recipes = b.get("recipes") or {}
    for kind in ("firepit", "researchlab", "cookpot", "treasurechest"):
        if kind == "treasurechest":
            # An observed seed box satisfies the generic structure recipe but
            # cannot hold materials. Use the missing second box's bill instead.
            raw_want = warehouse_hint(dst).get("建箱缺料", {})
            want = {p: n - promised[p] for p, n in raw_want.items() if n > promised[p]}
        else:
            if kind in existing or (kind == "researchlab" and "researchlab2" in existing):
                continue
            if kind == "firepit" and b["world"].get("season") == "summer":
                continue
            r = recipes.get(kind) or {}
            if not (r.get("supported") and r.get("product") == kind and r.get("placement") and r.get("ingredients")):
                continue
            want = materials(r, recipes, free + stored + promised)
        for p, n in want.items():
            if p in PER_BUDDY and spare[p]:
                return dict(type="give_buddy", target_buddy_id="buddy2", prefab=p, count=min(n, spare[p], BATCH))
    if hh.get("hound_field"):
        from team_capabilities.combat.buddy_tooth_delivery import _room, delivery
        tooth = delivery(rows, slot=slot)
        if tooth:
            cap = min(tooth["count"], max(0, _room(src) - teeth_promised))
            if cap > 0:
                return dict(tooth, count=cap)
    if bank and _qty(bank.get("free_slots")):
        for name, n in (spare - Counter(CARRY)).most_common():
            if name in PER_BUDDY and n >= 4 and (free[name] + promised[name]) <= WORK[name]:
                return dict(type="give_buddy", target_buddy_id="buddy2", prefab=name, count=min(n, BATCH))
    return {}


def handoff(rows):
    """One short, safe delivery. A live external lease still owns its actions."""
    return _handoff_from(rows, "buddy1")


def guard_silk(rows):
    """Pass free silk to the nearby first-tent builder."""
    from team_capabilities.camp.buddy_supply import tent_builder
    slot=tent_builder(rows)
    src=rows.get("buddy1")
    dst=rows.get(slot)
    if not src or not dst or not _safe(src,"buddy1") or not _safe(dst,slot):return
    a,b=src["observation"],dst["observation"]
    hh=src["household"]
    if (a["buddy"].get("prefab")!="wendy" or b["buddy"].get("prefab")!=("wilson" if slot=="buddy2" else "wathgrithr")
            or not hh.get("complete") or hh["world_id"]!=dst["household"].get("world_id")
            or "give_buddy" not in (a.get("capabilities") or ())
            or _distance(a["buddy"].get("position"),b["buddy"].get("position"))>6):
        return
    inv=b["buddy"].get("inventory") or {}
    if not inv.get("silk") and max(len(inv),len(b["buddy"].get("items") or []))>=12:return
    count=min(_counts(hh["members"]["buddy1"].get("available"))["silk"],6-_qty(inv.get("silk")),
              _qty((a["buddy"].get("inventory") or {}).get("silk")))
    if count>0:return dict(type="give_buddy",target_buddy_id=slot,prefab="silk",count=count)


def handoffs_by_slot(rows):
    deliveries=_camp_deliveries(rows)
    cargo=guard_silk(rows)
    if cargo:deliveries["buddy1"]=cargo
    return deliveries


def _camp_deliveries(rows):
    """Per-sender safe near-camp handoffs to buddy2, deduplicated in deterministic slot order."""
    dst = rows.get("buddy2")
    if not dst or not _safe(dst, "buddy2"):
        return {}
    b = dst["observation"]
    if b["buddy"].get("prefab") not in ("wickerbottom","wilson"):
        return {}
    home = (b.get("places") or {}).get("home") or dst.get("camp_portal")
    if _distance(b["buddy"].get("position"), home) > 8:
        return {}
    dst_inv = b["buddy"].get("inventory") or {}
    dst_slots_used = max(len(dst_inv), len(b["buddy"].get("items") or []))
    slots_left = max(0, 12 - dst_slots_used)
    if slots_left <= 0:
        return {}
    dst_prefabs = {k for k, v in _counts(dst_inv).items() if v > 0}
    promised = Counter()
    teeth_promised = 0
    result = {}
    for slot in SENDER_SLOTS:
        if slots_left <= 0:
            break
        action = _handoff_from(rows, slot, extra_promised=promised, teeth_promised=teeth_promised)
        if not action:
            continue
        result[slot] = action
        prefab = action.get("prefab")
        count = _qty(action.get("count"))
        if prefab:
            if prefab == "houndstooth":
                teeth_promised += count
            else:
                promised[prefab] += count
            if prefab not in dst_prefabs:
                dst_prefabs.add(prefab)
                slots_left -= 1
    return result


def storage_view(members, slot, cfg):
    """Resolve teammate registration from the current roster, never from a plan."""
    row = members[slot]
    if not cfg.get("duo_wendy") or set(members) != {"buddy1", "buddy2"}:
        return row
    other = members["buddy2" if slot == "buddy1" else "buddy1"]
    peer = other.get("observation") or {}
    obs = row.get("observation") or {}
    world = (obs.get("world") or {}).get("world_id")
    owner = (obs.get("owner") or {}).get("guid")
    if (not world or (peer.get("world") or {}).get("world_id") != world
            or not owner or (peer.get("owner") or {}).get("guid") != owner):
        return row
    return dict(row, _duo_storage_peer=peer)


def _duo_chest(row):
    """Only the acting player's live, usable chest can authorize an operation."""
    from team_capabilities.camp.buddy_stockpile import supplies_chest
    o = row["observation"]
    peer = row.get("_duo_storage_peer")
    owner = (o.get("owner") or {}).get("guid")
    if (not peer or not owner or (peer.get("owner") or {}).get("guid") != owner
            or "storage" not in (o.get("capabilities") or ())):
        return None
    field, other = o.get("farm") or {}, peer.get("farm") or {}
    if field.get("near_home") is not True or field.get("team_storage") is not True:
        return None
    # Older saves may register the materials chest with the builder alone.
    uid = next((f.get("supplies_bin") for f in (field, other)
                if f.get("has_supplies_bin") is True and type(f.get("supplies_bin")) is int), None)
    if uid is None or uid in (field.get("seed_bin"), other.get("seed_bin")):
        return None
    home = (o.get("places") or {}).get("home")
    local = dict(field, shared_supplies=True, has_supplies_bin=True, supplies_bin=uid)
    chest = supplies_chest(dict(o, farm=local), duo=True)
    if (chest and _distance(home, chest) <= 10
            and _distance(home, o["buddy"].get("position")) <= 8):
        return chest
    return None


def _duo_transfer(g, row):
    from team_capabilities.camp.buddy_stockpile import SOLO_STORES
    kind, name = g.get("type"), g.get("prefab")
    uid, n = g.get("container_guid"), g.get("count", 1)
    if (name not in SOLO_STORES or kind not in ("deposit", "withdraw")
            or type(n) is not int or n <= 0 or type(uid) is not int):
        return False
    chest = _duo_chest(row)
    if not chest or chest["guid"] != uid:
        return False
    if kind == "deposit":
        bag = _counts(row["observation"]["buddy"].get("inventory"))
        return bool(_qty(chest.get("free_slots")) and bag[name] >= n)
    return _stock(chest)[name] >= n


def home_storage(row, slot, denied=()):
    """Offer independent store/retrieve options; no assignments or peer travel."""
    from team_capabilities.camp.buddy_stockpile import SOLO_STORES
    from team_capabilities.camp.buddy_camp_pantry import PANTRY_FOODS, allowed_transfer
    from team_capabilities.perception.buddy_household import inventory_room
    o = row["observation"]
    farm = o.get("farm") or {}
    actor = o.get("buddy") or {}
    if (not row.get("_duo_storage_peer") or not farm.get("near_home")
            or "storage" not in (o.get("capabilities") or ())
            or not o.get("bound") or actor.get("dead") or o.get("escape") or o.get("enemies")
            or ((o.get("world") or {}).get("phase") == "night" and actor.get("in_light") is not True)
            or farm.get("solo_keeper") or {"deposit", "withdraw"} <= set(denied)):
        return {}
    chest = _duo_chest(row)
    if not chest:
        if (farm.get("team_storage") and farm.get("has_supplies_bin") is False
                and (row["_duo_storage_peer"].get("farm") or {}).get("has_supplies_bin") is False):
            return {"状态": "双方未登记物资箱，按需建首箱，未建好前随身保管，不等人"}
        return {}
    bag, bank = _counts(actor.get("inventory")), _stock(chest)
    household = row.get("household") or {}
    account = (household.get("members") or {}).get(slot) or {}
    available = Counter()
    if (account.get("verified") and household.get("world_id")
            and household["world_id"] == (o.get("world") or {}).get("world_id")):
        available = _counts(account.get("available")) & bag
    # available already excludes emergency light, food and pending commitments.
    surplus = available - Counter(WORK)
    uid = chest["guid"]
    result = {"container_guid": uid, "箱内实见": dict(bank), "空格": chest.get("free_slots")}
    for kind, stock in (("deposit", surplus), ("withdraw", bank)):
        if kind in denied or (kind == "deposit" and not _qty(chest.get("free_slots"))):
            continue
        options = {}
        for name, count in stock.items():
            if kind == "withdraw" and not inventory_room(actor, name):
                continue
            if name in PANTRY_FOODS:
                # Reuse the normal per-person diet, freshness and reserve checks.
                for n in range(min(count, 5 if kind == "deposit" else 1), 0, -1):
                    target = dict(type=kind, prefab=name, count=n, container_guid=uid)
                    if allowed_transfer(target, row, slot):
                        options[name] = n
                        break
            elif name in SOLO_STORES and not (kind == "deposit" and name == "acorn"):
                options[name] = min(count, BATCH)
        if options:
            result[kind] = options
    return result


class BinRefusal(ValueError):
    """Public, stable reasons only. Never serialize arbitrary validation errors."""


def keeper_moves(o):
    """Snapshot limits for the solo librarian's own tagged materials bin."""
    from team_capabilities.camp.buddy_stockpile import SOLO_STORES, NURSERY_STORES, supplies_chest
    farm, actor = o.get("farm") or {}, o.get("buddy") or {}
    if (not farm.get("solo_keeper") or o.get("host_manager") is not True
            or o.get("buddy_id") != "buddy2" or actor.get("prefab") != "wickerbottom"
            or not actor.get("guid") or actor["guid"] != (o.get("owner") or {}).get("guid")
            or "storage" not in (o.get("capabilities") or ()) or not farm.get("team_storage")
            or farm.get("has_supplies_bin") is not True):
        return {}
    box = supplies_chest(o, duo=True)
    if not box or not _valid(box.get("distance")) or box["distance"] > 8:
        return {}
    bag, bank = _counts(actor.get("inventory")), Counter()
    for item in box["items"] or ():
        bank[item["prefab"]] += item["count"]
    allowed = set(SOLO_STORES) | NURSERY_STORES
    room = _qty(actor.get("free_slots")) + _qty(actor.get("pack_free_slots"))
    return {"container_guid": box["guid"], "building_id": "building:" + str(box["guid"]),
            "deposit": {k:n for k,n in bag.items() if k in allowed and _qty(box.get("free_slots"))},
            "withdraw": {k:n for k,n in bank.items() if k in allowed and (room or bag[k])}}


def check_storage(plan,row):
    """Model-produced storage actions must target the same verified bin as local actions."""
    if (row.get("interaction") or {}).get("mode")!="autonomous":
        return
    o=row.get("observation") or {}
    moves=[(t.get("target") or t) for t in plan.get("tasks") or []
           if (t.get("target") or t).get("type") in ("inspect_storage","deposit","withdraw")]
    if not moves:
        return
    from common.companion_transfer import container_guid_for
    from team_capabilities.food.buddy_fields import field_plan
    if len(moves) > 1:
        raise BinRefusal("one_transfer_per_observation")
    g=moves[0]
    if (o.get("farm") or {}).get("solo_keeper") and g.get("type") in ("deposit", "withdraw"):
        options = keeper_moves(o)
        if not options or container_guid_for(g, o.get("places")) != options["container_guid"]:
            raise BinRefusal("recheck_owned_bin_range_or_contents")
        amount = g.get("count", 1)
        if type(amount) is not int or not 0 < amount <= options[g["type"]].get(g.get("prefab"), 0):
            raise BinRefusal("check_material_quantity_or_free_slots")
        return
    if len(moves)==1 and _duo_transfer(g, row):
        return
    if len(moves)==1 and (o.get("farm") or {}).get("team_storage"):
        from team_capabilities.camp.buddy_camp_pantry import allowed_transfer
        if allowed_transfer(g,row,o.get("buddy_id")):
            return
    if (o.get("farm") or {}).get("shared_supplies"):
        raise ValueError("Leave shared material deposits to the local camp dispatcher.")
    allowed=[v for v in (warehouse_hint(row).get("候选动作"),field_plan(o,{}).get("种子交接"))
             if v and v.get("type") in ("deposit","withdraw")]
    if len(moves)==1 and any(container_guid_for(g,o.get("places"))==v.get("container_guid")
            and g["type"]==v["type"] and g.get("prefab")==v.get("prefab")
            and 0<_qty(g.get("count",1))<=v["count"] for v in allowed):
        return
    raise ValueError("Use one currently suggested seed or supply transfer only. Skip all other storage work.")
