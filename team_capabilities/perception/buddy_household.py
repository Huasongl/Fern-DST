"""In-memory household projection. No I/O, model calls, inventory mutation or task submission."""
from collections import Counter
import math
import re

from team_capabilities.food.buddy_fields import stock as seed_stock

ACTIVE = {"ready", "scheduled", "in_progress", "maintaining", "pending"}
CLOSED = {"done", "failed", "cancelled", "expired", "interrupted", "blocked"}
KEEP = {"cutgrass": 5, "twigs": 2, "log": 2}
SWITCH_SECONDS = 90
AREA = 32
WAIT_TRANSFER = 20
KEY = re.compile(r"[a-z0-9_]{1,64}")


def team_world(observations):
    """Lua omits world on a dead buddy. Never infer it for a live or missing actor."""
    world = None
    for o in observations:
        seen = (o.get("world") or {}).get("world_id")
        if not seen and (o.get("buddy") or {}).get("dead") is True:
            continue
        if not seen or (world and seen != world):
            return None
        world = seen
    return world


def _valid(n):
    return type(n) in (float, int) and math.isfinite(n)


def _site_key(site):
    """Use the native building GUID; positions cover older observations."""
    if not isinstance(site,dict) or not isinstance(site.get("prefab"),str):
        return
    kind = site["prefab"]
    uid = site.get("guid") or site.get("id")
    if isinstance(uid,(int,str)) and uid:
        return kind, str(uid).removeprefix("building:")
    if _valid(site.get("x")) and _valid(site.get("z")):
        return kind, (round(site["x"],2),round(site["z"],2))


def _reports(o):
    for item in (o.get("places") or {}).get("buildings") or ():
        if isinstance(item,dict):
            yield item if "status" in item else dict(item,status="unconfirmed")
    for raw in o.get("structures") or ():
        if isinstance(raw,dict):
            yield dict(raw,status=raw.get("status","observed"))


def planning_sites(o, household=None):
    """Planning only. Never infer arrival, access, contents or an available action."""
    hh = household or {}
    world = (o.get("world") or {}).get("world_id")
    sites = {}
    unlocated = []
    invalid = set()
    if world and world == hh.get("world_id"):
        for item in hh.get("mapped_buildings") or ():
            key = _site_key(item)
            if item["status"] in ("missing","unavailable"):
                invalid.add(key)
            else:
                sites[key] = item
    # Keep native observed entries (including their own action IDs) intact.
    for item in _reports(o):
        key = _site_key(item)
        if not key:
            if item.get("prefab") and item.get("status") in ("observed","unconfirmed"):
                unlocated.append(item)
            continue
        status = item.get("status")
        if status in ("missing","unavailable"):
            invalid.add(key)
            sites.pop(key,None)
        elif status == "observed":
            if sites.get(key,{}).get("status") != "observed":
                sites[key] = item
        elif status == "unconfirmed" and key not in invalid:
            sites.setdefault(key,item)
    return [*sites.values(),*unlocated]


def lost_site(row, prefab, home, radius=14):
    """An explicit loss supersedes old construction receipts, never simple absence."""
    o = row.get("observation") or {}
    hh = row.get("household") or {}
    if not home or not all(_valid(home.get(p)) for p in ("x","z")):
        return False
    prior = hh.get("mapped_buildings") if hh.get("world_id") == (o.get("world") or {}).get("world_id") else ()
    return any(p.get("prefab")==prefab and p.get("status") in ("missing","unavailable")
               and _valid(p.get("x")) and _valid(p.get("z"))
               and math.hypot(p["x"]-home["x"],p["z"]-home["z"])<=radius
               for p in [*(prior or ()),*_reports(o)])


def _refresh_sites(memory, observations):
    """An invalidated GUID cannot be revived by a teammate's stale copy."""
    reports = {}
    ranks = {"observed":3,"missing":2,"unavailable":2,"unconfirmed":1}
    for o in observations:
        for item in _reports(o):
            key = _site_key(item)
            status = item.get("status") if key else None
            if status not in ranks or key[0] in ("campfire","coldfire"):
                continue
            if not _valid(item.get("x")) or not _valid(item.get("z")):
                if key not in memory or status not in ("missing","unavailable"):
                    continue
                item = dict(memory[key],status=status)
            if key not in reports or ranks[status] > ranks[reports[key]["status"]]:
                reports[key] = item
    for key,item in reports.items():
        if item["status"] == "unconfirmed" and key in memory:
            continue
        site = {k:item[k] for k in ("id","guid","prefab","x","z") if k in item}
        site["status"] = "unconfirmed" if item["status"]=="observed" else item["status"]
        memory.pop(key,None)
        memory[key] = site
    while len(memory)>512:
        memory.pop(next(iter(memory)))
    return [dict(v) for v in memory.values()]


def _qty(n):
    return n if type(n) is int and n > 0 else 0


def inventory_room(buddy, prefab=None):
    """Trust observed pack capacity. Older snapshots only report inventory and items."""
    bag = buddy.get("inventory") or {}
    if prefab and bag.get(prefab):
        return True
    slots = buddy.get("free_slots")
    if type(slots) is int and slots >= 0:
        return slots > 0
    return max(len(bag), len(buddy.get("items") or ())) < 12


def _counts(values):
    if not isinstance(values, dict):
        return Counter()
    return Counter({k: n for k, n in values.items()
                    if isinstance(k, str) and KEY.fullmatch(k) and _qty(n)})


def _as_map(value):
    return value if isinstance(value, dict) else {}


def _target(task):
    return _as_map(task.get("target"))


def _products(target):
    if target.get("type") == "explore":
        raw = target.get("stop_on_products") or []
    elif target.get("type") == "inventory" and target.get("allow_search", True):
        raw = [target.get("prefab")]
    else:
        return ()
    return tuple(sorted({v for v in raw if isinstance(v, str) and KEY.fullmatch(v)}))


def _area(b):
    pos = _as_map(b.get("position"))
    if not all(_valid(pos.get(k)) for k in ("x", "z")):
        return None
    return tuple(math.floor(pos[k] / AREA + .5) for k in ("x", "z"))


def _threat(o):
    return bool(o.get("escape") or any(
        e.get("targeting_buddy") or (e.get("hostile") and e.get("distance", 0) < 10)
        for e in o.get("enemies") or []))


def _urgent(o, b):
    if b.get("dead"):
        return "等待伙伴按世界规则复活"
    if _threat(o):
        return "先脱险，脱险后复查三值"
    if b.get("freezing") or b.get("overheating"):
        return "先恢复安全体温"
    if (o.get("world") or {}).get("phase") == "night" and b.get("in_light") is False:
        return "先恢复照明"
    for name, threshold, reason in (("health", .45, "先保命回血"), ("hunger", .5, "先解决口粮"),
                                    ("sanity", .35, "避开影怪，优先恢复理智")):
        n, m = b.get(name), b.get(name + "_max")
        if _valid(n) and _valid(m) and m > 0 and n <= threshold * m:
            return reason
    return None


def safe_ration(f):
    """A carried bite with observed non-negative effects, excluding planting stock."""
    name = f.get("prefab")
    return (isinstance(name, str) and bool(name) and name != "acorn" and "seeds" not in name
            and not f.get("container_guid") and not f.get("stale") and not f.get("spoiled")
            and f.get("freshness") not in ("stale", "spoiled")
            and _qty(f.get("count", 1)) > 0
            and _valid(f.get("hunger_delta")) and f["hunger_delta"] > 0
            and all(_valid(f.get(k)) and f[k] >= 0 for k in ("health_delta", "sanity_delta")))


def _edible(o, inventory):
    # Only observed safe carried food. A planted seed, an unharvested pot and
    # a remembered chest cannot contribute to available hunger points.
    foods = Counter()
    for f in o.get("foods") or []:
        name = f.get("prefab")
        if safe_ration(f) and inventory[name]:
            foods[name] = f["hunger_delta"]
    return foods


def _claim(t, o):
    g = _target(t)
    kind = g.get("type")
    need = Counter()
    progress = _as_map(t.get("progress"))
    remaining = max(0, _qty(g.get("count", 1)) - _qty(progress.get("current")))
    if kind in {"give_buddy", "give_owner", "deposit", "drop_item", "eat", "heal", "deploy", "dry_meat"}:
        need[g.get("prefab")] = remaining
        if (kind == "eat" and g.get("prefab") in ("tomato_cooked", "potato_cooked")
                and o.get("can_roast_produce") is True and not o.get("is_self")):
            cooked = g["prefab"]
            bag = _counts((o.get("buddy") or {}).get("inventory"))
            if remaining > bag[cooked]:
                need[cooked] = bag[cooked]
                need[cooked.removesuffix("_cooked")] = remaining - bag[cooked]
    elif kind == "cook_meal" and not t.get("meal_started"):
        need.update(g.get("ingredients") or [])
        for fixture in (o.get("camp_work") or {}).get("fixtures") or []:
            if fixture.get("building_id") == g.get("building_id") and fixture.get("contents_known"):
                for item in fixture.get("items") or []:
                    need[item.get("prefab")] -= _qty(item.get("count"))
                break
    elif kind == "refuel":
        need[g.get("fuel_prefab")] = remaining
    elif kind in {"structure", "inventory"} and g.get("recipe_id"):
        recipe = (o.get("recipes") or {}).get(g["recipe_id"]) or {}
        if not recipe.get("buffered"):
            for item in recipe.get("ingredients") or []:
                need[item.get("prefab")] += _qty(item.get("count"))
    return _counts(need)


def personal_food(obs):
    """Observed safe food only. No credit for plans, ingredients or teammates."""
    b = obs.get("buddy") or {}
    if not (_valid(b.get("hunger")) and b["hunger"] >= 0 and isinstance(b.get("inventory"), dict)):
        return {}
    out = {"hunger": round(b["hunger"], 2)}
    if not isinstance(obs.get("foods"), list):
        return out
    remaining = _counts(b["inventory"])
    calories = 0
    seen = set()
    for f in obs["foods"]:
        if not isinstance(f, dict) or not safe_ration(f):
            continue
        if type(f.get("guid")) is int:
            if f["guid"] in seen:
                continue
            seen.add(f["guid"])
        p = f["prefab"]
        n = min(remaining[p], _qty(f.get("count", 1)))
        calories += f["hunger_delta"] * n
        remaining[p] -= n
    out.update(ready=round(calories, 2), total=round(b["hunger"] + calories, 2))
    return out


def transfer_busy(household, slot):
    """Unknown endpoints stay conservative. Only a proven third party is free."""
    members = household.get("members") or {}
    for tx in household.get("transfers") or ():
        if not isinstance(tx, dict):
            return True
        src, dst = tx.get("sender"), tx.get("recipient")
        if (not isinstance(src, str) or not isinstance(dst, str) or src == dst
                or src not in members or dst not in members or slot not in members
                or slot in (src, dst)):
            return True
    return False


class Household:
    """One instance per controller. All counters are projections of live boards."""
    def __init__(self):
        self.world_id = None
        self.sites = {}
        self.site_day = 0
        self.searches = {}
        self.misses = {}
        self.previous_bags = {}
        self.transfers = {}
        self.seen = {}
        self.actors = {}

    def _search(self, slot, task, bag, zone, now, danger, observation, discovered):
        g = _target(task)
        products = _products(g)
        if not products or not task.get("id") or g.get("recipe_id"):
            return
        key = (slot, task["id"], products)
        status = task.get("status")
        if status in ACTIVE:
            self.seen.pop(key, None)
            before, unsafe, _ = self.searches.get(key, ({p: bag[p] for p in products}, False, now))
            self.searches[key] = (before, unsafe or danger, now)
            return
        if key in self.seen:
            self.seen[key] = now
            return
        if status not in CLOSED:
            return
        self.seen[key] = now
        # A completed scan belongs to the observed arrival area. The start
        # point can be an entirely different biome, even a home camp.
        before, unsafe, _ = self.searches.pop(key, ({}, False, now))
        if zone is None:
            return
        found = task.get("found_product")
        if found in products:
            discovered.add((zone, found))
        if found or task.get("found_poi"):
            return
        reason = str(task.get("blocked_reason", "")).lower()
        if danger or unsafe or status in {"cancelled", "interrupted"} or any(
                word in reason for word in ("enemy", "escape", "interrupt", "paused", "game_resumed")):
            return
        if status == "done" and g["type"] == "inventory":
            return
        if status != "done" and not any(x in reason for x in ("search_budget_exhausted", "frontier", "not_found")):
            return
        if observation.get("resources_complete") is not True or observation.get("nearby") is None:
            return
        spent = _as_map(task.get("search_spent"))
        if "search_spent" in task or status != "done":
            # A stalled search, or an explorer advanced only by its peer's
            # shared cell count, is not evidence that this actor searched.
            if not _valid(spent.get("distance")) or spent["distance"] <= 0:
                return
        if any(bag[p] > before.get(p, bag[p]) for p in products):
            return
        for p in products:
            if (p in {"log", "rocks", "goldnugget", "flint", "twigs", "charcoal", "ice", "nitre",
                      "pinecone", "acorn", "twiggy_nut"} or p.startswith("dug_")) and (
                    observation.get("work_targets_complete") is not True or observation.get("work_targets") is None):
                continue
            item = (zone, p)
            count, _ = self.misses.get(item, (0, now))
            self.misses[item] = (count + 1, now)

    def _reconcile(self, states, bags, now):
        # Allocate each observed inventory change once. Match the lagging end
        # first, then tasks with receipts, then use first-seen order.
        # The two ends can arrive in different ticks, even for identical jobs.
        pending, hidden = [], {s: Counter() for s in bags}
        current, finished, reported = {}, set(), Counter()
        for slot, (o, b, tasks) in states.items():
            if slot not in bags:
                continue
            # Only the local projection sees adjusted reservations.
            tasks = list(tasks)
            states[slot] = (o, b, tasks)
            for index, task in enumerate(tasks):
                g = _target(task)
                dst, name = g.get("target_buddy_id"), g.get("prefab")
                if g.get("type") != "give_buddy" or dst not in bags or slot == dst or not name:
                    continue
                uid = (slot, task.get("id"), dst, name)
                status = task.get("status")
                if status in {"cancelled", "failed", "expired", "interrupted"}:
                    self.transfers.pop(uid, None)
                    continue
                if status in ACTIVE:
                    self.transfers.setdefault(uid, (bags[slot][name], bags[dst][name], now,
                                                    _qty(g.get("count", 1)), 0, 0))
                if uid in self.transfers:
                    current.setdefault(uid, index)
                    reported[uid] = max(reported[uid], _qty(_as_map(task.get("progress")).get("current")))
                    if status not in ACTIVE:
                        finished.add(uid)

        def priority(uid):
            sent, received = self.transfers[uid][-2:]
            return (sent == received, uid not in finished and reported[uid] <= sent)

        outgoing, incoming = {}, {}
        for uid in sorted(self.transfers, key=priority):
            src0, dst0, start, size, sent, received = self.transfers[uid]
            src, _, dst, name = uid
            if src not in bags or dst not in bags:
                del self.transfers[uid]
                continue
            src1, dst1 = bags[src][name], bags[dst][name]
            loss, gain = max(0, src0 - src1), max(0, dst1 - dst0)
            debit = min(size - sent, outgoing.setdefault((src, name), loss)) if loss else 0
            credit = min(size - received, incoming.setdefault((dst, name), gain)) if gain else 0
            if debit:
                outgoing[src, name] -= debit
            if credit:
                incoming[dst, name] -= credit
            sent += debit
            received += credit
            self.transfers[uid] = (src1, dst1, start, size, sent, received)
            if uid in current and uid not in finished:
                tasks = states[src][2]
                i = current[uid]
                progress = _as_map(tasks[i].get("progress"))
                # A receipt ahead of the sender snapshot must not make the
                # same stack available to another task.
                tasks[i] = dict(tasks[i], progress=dict(progress, current=sent))
            if uid not in current and (sent == received or now-start >= SWITCH_SECONDS):
                del self.transfers[uid]
                continue
            # A blocked handoff can remain on the board indefinitely. Drop its
            # claim only on a stable, balanced snapshot with no unseen receipt.
            if (uid in finished and states[src][2][current[uid]].get("status") == "blocked"
                    and sent == received and reported[uid] <= sent
                    and src0 == src1 and dst0 == dst1):
                del self.transfers[uid]
                continue
            if sent == received == size:
                # Keep a fully settled active ID until it leaves the board.
                if uid in finished:
                    del self.transfers[uid]
                continue
            hidden[dst][name] += max(0, min(received, size) - sent)
            pending.append(dict(sender=src, recipient=dst, prefab=name, count=size,
                                confirmed=min(sent, received, size),
                                recheck=uid in finished or uid not in current or now-start >= WAIT_TRANSFER))
        for slot in bags:
            bags[slot] -= hidden[slot]
        return pending

    def update(self, rows, now):
        members = {}
        for slot, row in rows.items():
            o = row.get("observation") or {}
            if row.get("is_self") or o.get("is_self") or not re.fullmatch(r"buddy[1-4]", slot):
                continue
            b = o.get("buddy") or {}
            tasks = (row.get("current_task_board") or {}).get("tasks") or []
            members[slot] = (o, b, tasks)
        world = team_world(o for o, _, _ in members.values())
        if not world:
            self.__init__()
            return {}
        identities = {s: b.get("guid") for s, (_, b, _) in members.items()}
        reset = world != self.world_id or any(self.actors.get(s) not in (None, guid)
                                              for s, guid in identities.items())
        changed = reset and self.world_id is not None
        day = max((_qty((o.get("world") or {}).get("day")) for o,_,_ in members.values()),default=0)
        rewind = bool(day and day < self.site_day)
        if reset or rewind:
            previous_sites = self.sites if world == self.world_id and not rewind else {}
            self.__init__()
            self.sites = previous_sites
        if day:
            self.site_day = day
        self.world_id, self.actors = world, identities
        self.seen = {k: t for k, t in self.seen.items() if now-t < 900}
        self.searches = {k: v for k, v in self.searches.items() if now-v[2] < 300}
        self.misses = {k: v for k, v in self.misses.items() if now-v[1] < SWITCH_SECONDS}
        bags = {s: _counts(b.get("inventory")) for s, (o, b, _) in members.items()
                if not b.get("dead") and o.get("bound", True) and (isinstance(b.get("inventory"), dict) or b.get("inventory") == [])}
        # Compare physical counts, not the projection after hiding transfers.
        discovered = set()
        for slot, bag in bags.items():
            o, b, _ = members[slot]
            zone = _area(b)
            if zone is None:
                continue
            if slot in self.previous_bags:
                discovered.update((zone, p) for p in bag - self.previous_bags[slot])
            for item in o.get("nearby") or []:
                if item.get("product"):
                    discovered.add((zone, item["product"]))
            for source in o.get("work_targets") or []:
                discovered.update((zone, p) for p in source.get("products") or [])
        self.previous_bags = {slot: bag.copy() for slot, bag in bags.items()}
        pending = self._reconcile(members, bags, now)
        team, next_steps, alerts, blocked = {}, {}, {}, {}
        stock, available, shortage = Counter(), Counter(), Counter()
        structures = set()
        mapped = _refresh_sites(self.sites,(members[k][0] for k in bags))
        keeper = (rows.get("buddy2") or {})
        home = ((keeper.get("observation") or {}).get("places") or {}).get("home") or keeper.get("camp_portal") or {}
        camp_counts = Counter()
        if _valid(home.get("x")) and _valid(home.get("z")):
            camp_counts.update(v["prefab"] for v in mapped if v["status"]=="unconfirmed"
                               and math.hypot(v["x"]-home["x"],v["z"]-home["z"])<=14)
        pit_sites = {(v["x"],v["z"]) for v in mapped
                     if v["prefab"]=="firepit" and v["status"]=="unconfirmed"}
        seed_bins = {}
        has_home = productive = False
        for slot, (o, b, tasks) in members.items():
            urgent = _urgent(o, b)
            if urgent:
                alerts[slot] = urgent
            if slot not in bags:
                team[slot] = dict(stock=None, available={}, verified=False)
                continue
            places = o.get("places") or {}
            structures.update(v.get("prefab") for v in places.get("buildings") or []
                              if v.get("status") == "observed" and v.get("prefab"))
            has_home |= bool(places.get("home"))
            productive |= (o.get("farm") or {}).get("plants", 0) > 0
            field = o.get("farm") or {}
            if field.get("seed_bin"):
                _, seeds, chest = seed_stock(o, field)
                if chest:
                    uid = chest["guid"]
                    # Two observations of one chest are not two chests.
                    seed_bins[uid] = seeds if uid not in seed_bins else seed_bins[uid] & seeds
            zone = _area(b)
            bag = bags[slot]
            stock.update(bag)
            foods = _edible(o, bag)
            free = bag.copy()
            claimed = Counter()
            seen_tasks = set()
            jobs = []
            unsafe = (_threat(o) or b.get("freezing") or b.get("overheating")
                      or ((o.get("world") or {}).get("phase") == "night" and b.get("in_light") is False))
            for t in tasks:
                if t.get("id") and t["id"] in seen_tasks:
                    continue
                seen_tasks.add(t.get("id"))
                # A terminal task may still be on the old board on first
                # observation after a world change. Consume it only once.
                stale = changed and t.get("status") in CLOSED
                self._search(slot, t, self.previous_bags[slot], None if stale else zone,
                             now, unsafe, o, discovered)
                if t.get("status") not in ACTIVE:
                    continue
                g = _target(t)
                need = _claim(t, o)
                accepted = free & need
                shortage.update(need - accepted)
                claimed.update(accepted)
                free -= accepted
                jobs.append(dict(id=t.get("id"), kind=g.get("type"), prefab=g.get("prefab"),
                                 reserved=dict(accepted), status=t["status"]))
                if g.get("type") in {"cook_meal", "harvest_meal"} and g.get("building_id"):
                    jobs[-1]["building_id"]=g["building_id"]
            keep = free & Counter(KEEP)
            keep.update({k: v for k, v in free.items() if k == "seeds" or k.endswith("_seeds")})
            if not b.get("dead"):
                snack = max((p for p in foods if free[p]),key=foods.get, default=None)
                if snack:
                    keep[snack] += 1
            free -= keep
            if urgent or any(x["recheck"] and slot in (x["sender"], x["recipient"]) for x in pending):
                free.clear()
            available.update(free)
            team[slot] = dict(stock=dict(bag), available=dict(free), reserved=dict(claimed),
                              keep=dict(keep), jobs=jobs, verified=True,
                              hunger_points=sum((bag[p]-claimed[p])*v for p,v in foods.items()))
        # Resolve all receipts first so a fresh sighting wins regardless of
        # the order of the members in the snapshot.
        for item in discovered:
            self.misses.pop(item, None)
        for slot in bags:
            zone = _area(members[slot][1])
            avoid = sorted(p for (area, p), (count, _) in self.misses.items()
                           if area == zone and count >= 2)
            if avoid:
                blocked[slot] = avoid
        if not has_home:
            goal = "沿途探图、备光备粮，核实营址与资源后再设家"
        elif not productive:
            goal = "能带着口粮和装备独立往返后，按地利选择狩猎、移栽或开田，已有作物及时照料"
        elif not camp_counts["cookpot"] and "cookpot" not in structures:
            goal = "核对口粮、炭和锅料，照料已有作物，按现场决定制炭、做饭或补给"
        else:
            goal = "备餐、留种和复种，补充过冬储备"
        for slot, row in team.items():
            if slot in alerts:
                next_steps[slot] = alerts[slot]
            elif not row["verified"]:
                next_steps[slot] = "等待新观测，不能按旧库存承诺物资"
            elif any(t["recheck"] and slot in (t["sender"], t["recipient"]) for t in pending):
                next_steps[slot] = "交接待核实，复查双方背包，暂勿重发"
            elif row["jobs"]:
                next_steps[slot] = "继续已领取任务，检查实际回执"
            elif slot in blocked:
                next_steps[slot] = "本区空搜两次，换来源或区域，眼前资源仍可采"
            else:
                next_steps[slot] = "按当前分工推进家庭目标"
        return dict(world_id=world, checked_at=now, goal=goal, next=next_steps, blocked=blocked,
                    stock=dict(stock), available=dict(available), shortages=dict(shortage),
                    members=team, transfers=pending, buildings=sorted(structures), mapped_buildings=mapped,
                    camp_counts=dict(camp_counts),
                    firepits=[dict(x=x,z=z) for x,z in sorted(pit_sites)], alerts=alerts,
                    seed_bank=dict(sum(seed_bins.values(), Counter())) if seed_bins else None,
                    complete=len(bags)==len(members))


def advice(state, slot):
    """Small presentation for a planner. World IDs and task IDs stay local."""
    own = state["members"][slot]
    return {**({"前五天工程估算":state["opening_bill"]} if state.get("opening_bill") else {}),
            **({"营地已知设施数量（使用前复核）":state["camp_counts"]} if state.get("camp_counts") else {}),
            "猎场与险情":state.get("hunt_marks",[])[:6],"生产目标":state["goal"], "本轮":state["next"][slot],
            "在办分工":{k:[(job["kind"],job["prefab"]) for job in v.get("jobs",())][:4]
                        for k,v in state["members"].items()},
            "队伍需自救":state["alerts"], "本区换来源":state["blocked"].get(slot, []),
            "库存齐全":state["complete"], "背包合计":state["stock"],
            "已核实种子箱":state["seed_bank"], "可调配":state["available"], "在办缺口":state["shortages"],
            "我的可调配":own["available"], "我的安全饱食收益":own.get("hunger_points"),
            "我的预留":own.get("reserved", {}), "我的自留":own.get("keep", {}),
            "交接核实":state["transfers"]}
