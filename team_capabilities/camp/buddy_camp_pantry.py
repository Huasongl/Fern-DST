"""Camp provisioner. A remembered box can trigger a return, never a withdrawal."""
from collections import Counter

from team_capabilities.survival.buddy_evening import light
from team_capabilities.perception.buddy_household import _counts, _edible, _qty, _valid, inventory_room, team_world
from team_capabilities.food.buddy_kitchen import meal_plan
from team_capabilities.combat.buddy_hunts import COOKED, MEAT, RATIONS, dist, point
from team_capabilities.survival.buddy_ration20 import _idle, _roasting_step
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
from team_capabilities.camp.buddy_stockpile import supplies_chest

PLANTS = ("vegstinger", "salsa", "mashedpotatoes", "potatotornado", "dragonpie", "trailmix", "berries_juicy_cooked", "berries_juicy", "berries_cooked",
          "berries", "carrot_cooked", "carrot", "potato", "potato_cooked", "tomato", "tomato_cooked",
          "corn", "corn_cooked", "pumpkin", "pumpkin_cooked")
# Ingredients are storage-only. Never add monster meat to a ready-to-eat diet.
INGREDIENTS = ("tallbirdegg", "monstermeat", "bird_egg", "honey", "ice", "red_cap", "green_cap", "blue_cap")
PANTRY_FOODS = frozenset(RATIONS + PLANTS + INGREDIENTS)
CAMP_RADIUS = 7
CAMP_FIRE_HANDOFF_RADIUS = CAMP_RADIUS + 3
MEAL_STEP_LIMIT = CAMP_RADIUS + 1
GUARD = "buddy4"
KEEPER = "buddy2"


def _home(row):
    return (row["observation"].get("places") or {}).get("home") or row.get("camp_portal")


def lit_camp_fire(row, *, campfire_guid=None):
    """A short, currently lit approach to the fire, not permission to travel."""
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    # Older servers omit LightWatcher. The matched, nearby lit fire below is
    # sufficient evidence even at night, unless the watcher reports darkness.
    if (not row.get("_independent_cook") or b.get("in_light") is False or not point(home)
            or dist(b.get("position"),home)>CAMP_FIRE_HANDOFF_RADIUS):
        return
    for site in (o.get("places") or {}).get("buildings") or ():
        if campfire_guid is not None and (site.get("prefab") != "campfire"
                                          or site.get("id") != f"building:{campfire_guid}"):
            continue
        if (not site.get("id") or site.get("status")!="observed" or not point(site)
                or site.get("prefab") not in ("campfire","firepit") or dist(site,home)>CAMP_RADIUS):
            continue
        for f in (o.get("refueling") or {}).get("targets") or ():
            if (f.get("building_id")==site["id"] and f.get("lit") is True and f.get("prefab")==site["prefab"]
                    and _valid(f.get("distance")) and 0<=f["distance"]<=7
                    and abs(dist(site,b["position"])-f["distance"])<=1):
                return site


def _ok(row, slot, world):
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    return (o.get("buddy_id", slot) == slot and b.get("prefab")
            and ((slot == GUARD) == (b["prefab"] == "wathgrithr"))
            and _idle(row, slot, world,lit_camp=bool(lit_camp_fire(row)))
            and point(b.get("position")) and point(_home(row))
            and 0 <= b["hunger"] <= b["hunger_max"])


def _food(items):
    """Older storage observations have no freshness field. Reject known spoilage."""
    good = Counter()
    bad = set()
    for i in items or ():
        name = i.get("prefab")
        if name in PANTRY_FOODS:
            if _is_food_stale_or_spoiled(i):
                bad.add(name)
            else:
                good[name] += _qty(i.get("count", 1))
    for name in bad:
        del good[name]
    return good


def _bag(row, slot):
    o = row["observation"]
    member = row["household"]["members"][slot]
    bag = _counts(o["buddy"].get("inventory")) - _counts(member.get("reserved"))
    for f in o.get("foods") or ():
        if not f.get("container_guid") and _is_food_stale_or_spoiled(f):
            bag.pop(f.get("prefab"), None)
    return bag


def _diet(row):
    b = row["observation"]["buddy"]
    if b["prefab"] == "wathgrithr":
        return COOKED + MEAT
    if _ratio(row) <= .20:
        return PLANTS + COOKED + MEAT
    guard = (((row.get("household") or {}).get("members") or {}).get(GUARD) or {})
    if (guard.get("verified") and any(_counts(guard.get("stock"))[p] for p in COOKED)
            and _fraction(b,"hunger") < .85 and min(_fraction(b,"health"),_fraction(b,"sanity")) < .7):
        return ("perogies","honeyham","honeynuggets","talleggs","frogglebunwich") + PLANTS
    return PLANTS


def _ratio(row):
    b = row["observation"]["buddy"]
    return b["hunger"] / b["hunger_max"]


def _rescue_portion(row, slot, bag):
    """Release one uncommitted ration. Do not strand a hungry donor without a meal."""
    b = row["observation"]["buddy"]
    if _ratio(row) <= .35 or _fraction(b,"health") <= .45 or _fraction(b,"sanity") <= .35:
        return Counter()
    free = bag & _counts(row["household"]["members"][slot].get("available"))
    if _ratio(row) <= .50:
        if slot == GUARD or sum(bag[p] for p in RATIONS + PLANTS) < 2:
            return Counter()
        # A scout carrying a guard's meat may be reserving both pieces for travel.
        free = Counter({p:bag[p] for p in RATIONS + PLANTS if bag[p]})
    return free


def _lit_meal_step(receiver, donor, distance):
    """Keep both ends of a dusk or night handoff inside the lit camp."""
    from team_capabilities.execution.buddy_forage import lit_here
    if distance>MEAL_STEP_LIMIT or _ratio(receiver)>.20:
        return False
    for row in (receiver,donor):
        o=row["observation"]
        phase=o["world"].get("phase")
        if (phase not in ("dusk","night") or dist(o["buddy"].get("position"),_home(receiver))>CAMP_FIRE_HANDOFF_RADIUS
                or not (phase=="dusk" and light(o) or lit_here(o) or lit_camp_fire(row))):
            return False
    return True


def _guard_portion(row, slot, bag):
    """One early portion for the carnivore, using real uncommitted food only."""
    if _ratio(row) <= .50:
        return Counter()
    member = row["household"]["members"][slot]
    free = bag & _counts(member.get("available"))
    # A well-fed donor in camp, or one with a verified plant alternative,
    # can release travel food. _bag has already excluded committed items.
    if _ratio(row) >= .75 or any(p in PLANTS for p in _edible(row["observation"], bag)):
        free |= bag & _counts(member.get("keep"))
    return Counter({p:free[p] for p in RATIONS if free[p]})


def _spare(row, slot):
    """Preserve up to two individual travel rations, reservations and seed stock."""
    if _ratio(row) <= .5:
        return Counter()
    m = row["household"]["members"][slot]
    bag = _bag(row, slot)
    free = bag & _counts(m.get("available"))
    keep = _counts(m.get("keep"))
    diet = _diet(row)
    # The household reserves the highest-yield meal. A healthy cook with a
    # verified alternative can share that meal while retaining travel food.
    if slot == KEEPER and any(keep[p] for p in COOKED):
        edible = _edible(row["observation"], free)
        if any(p in edible for p in PLANTS):
            free.update({p:keep[p] for p in COOKED if keep[p] and bag[p]})
    left = max(0, 2 - sum(keep[p] for p in diet))
    for p in reversed(diet):
        n = min(left, free[p])
        free[p] -= n
        left -= n
    return Counter({p: free[p] for p in PANTRY_FOODS if free[p] > 0})


def _box(row, slot):
    o = row["observation"]
    farm = o.get("farm") or {}
    # A pre-upgrade supplies bin only accepts construction materials.
    if farm.get("team_storage") is not True or farm.get("has_supplies_bin") is not True:
        return None
    if slot != KEEPER and farm.get("shared_supplies") is not True:
        return None
    if dist(o["buddy"]["position"], _home(row)) > CAMP_RADIUS:
        return None
    return supplies_chest(o)


def _room(row, p):
    return inventory_room(row["observation"]["buddy"],p)


def allowed_transfer(target, row, slot=None):
    """Validate again at the board boundary, against this actor's own live view."""
    o = row.get("observation") or {}
    slot = slot or o.get("buddy_id")
    if (slot not in ("buddy1", KEEPER, "buddy3", GUARD)
            or not isinstance(target, dict) or set(target) != {"type","prefab","count","container_guid"}
            or "storage" not in (o.get("capabilities") or ())
            or not _ok(row, slot, (o.get("world") or {}).get("world_id"))):
        return False
    chest = _box(row, slot)
    name = target["prefab"]
    n = _qty(target["count"])
    if (not chest or type(target["container_guid"]) is not int or target["container_guid"] != chest["guid"]
            or not isinstance(name, str) or name not in PANTRY_FOODS or not n):
        return False
    if target["type"] == "deposit":
        return bool(_qty(chest.get("free_slots")) and n <= min(5, _spare(row,slot)[name]))
    if target["type"] != "withdraw" or n != 1:
        return False
    bank = _food(chest.get("items"))
    if not bank[name] or not _room(row,name):
        return False
    if slot == KEEPER:
        plan = meal_plan(row, (), bank)
        if plan and plan[1][name]:
            return True
    if name not in _diet(row):
        return False
    # One unit at a time. Stop once the traveller has two, or needs to cook.
    bag = _bag(row,slot)
    if sum(bag[p] for p in _diet(row)) >= 2:
        return False
    if name in MEAT and (any(bank[p] for p in COOKED) or any(bag[p] for p in MEAT)):
        return False
    return True


def _camp_flame(peers, home):
    """Check current observations, not a remembered pit or a teammate's plan."""
    for row in peers.values():
        o = row["observation"]
        lit = {f["building_id"] for f in (o.get("refueling") or {}).get("targets") or ()
               if f.get("building_id") and f.get("lit") and f.get("prefab") in ("campfire","firepit")}
        if any(site.get("id") in lit and site.get("status") == "observed"
               and site.get("prefab") in ("campfire","firepit") and dist(site,home) <= CAMP_RADIUS
               for site in (o.get("places") or {}).get("buildings") or ()):
            return True
    return False


def _return(row):
    o = row["observation"]
    home = _home(row)
    d = dist(o["buddy"]["position"], home)
    w = o["world"]
    if d <= CAMP_RADIUS or (not light(o) and
            (w["phase"] != "day" or (w.get("seconds_until_next_phase") or 0) < 15 + d / 3)):
        return
    if (o.get("places") or {}).get("home") and home.get("id") and "home" in o.get("capabilities", ()):
        return dict(type="return_home", home_id=home["id"])
    if d <= 18 or "search" in o.get("capabilities", ()):
        return dict(type="move_to", x=home["x"], z=home["z"], arrival_radius=3)


def _meal(row, slot):
    from team_capabilities.execution.buddy_forage import choose
    o = row["observation"]
    bag = _bag(row, slot)
    allowed = _diet(row)
    carried = [f for f in o.get("foods") or () if f.get("prefab") in allowed
               and bag[f["prefab"]] and not f.get("container_guid")]
    snap = dict(o, foods=carried)
    b = o["buddy"]
    if _ratio(row) > .5:
        # In emergencies use the ordinary hunger-first selector. Otherwise
        # prefer observed restorative food if it also fits the hunger deficit.
        for stat in ("health", "sanity"):
            limit = _fraction(b, stat)
            if limit >= .7:
                continue
            for f in sorted(carried, key=lambda i:i.get(stat+"_delta") or 0, reverse=True):
                if (f.get(stat+"_delta") or 0) > 0:
                    hit = choose(dict(o,foods=[f]), [], False, allow_forage=False)
                    if hit:
                        return hit
    selected=choose(snap, [], False, allow_forage=False) or _roasting_step(
        snap, bag, camp_fire=lit_camp_fire(row) if slot==GUARD and _ratio(row)<=.2 else None)
    if not selected and row.get("_independent_cook") and _ratio(row)<=.5:
        from team_capabilities.survival.buddy_ration20 import cooking_step
        return cooking_step(dict(row, observation=snap, _no_field_fire=True),slot,())
    return selected


def _fraction(b, stat):
    now, cap = b.get(stat), b.get(stat+"_max")
    if stat == "health" and _valid(b.get("health_cap")) and b["health_cap"] > 0:
        cap = b["health_cap"]
    return now/cap if _valid(now) and _valid(cap) and cap > 0 else 1


def _meal_need(peers, at):
    local = {s:peers[s]["observation"]["buddy"] for s in at}
    if GUARD in local and not any(_bag(peers[GUARD],GUARD)[p] for p in RATIONS):
        if _ratio(peers[GUARD]) <= .50:
            return "urgent_guard"
        return "guard_health" if _fraction(local[GUARD],"health") < .7 else "guard"
    for stat in ("health","sanity"):
        if any(_fraction(b, stat) < .7 for b in local.values()):
            return stat


def _due(row):
    """Return at half hunger, plus enough time to walk back with a safety margin."""
    b = row["observation"]["buddy"]
    d = dist(b["position"], _home(row))
    return b["hunger"] <= min(.78 * b["hunger_max"], .50 * b["hunger_max"] + (d / 3 + 8) * .20)


class CampPantry:
    def __init__(self):
        self._last = None
        self._camp_load = {}
        self._meal_step = None

    def orders(self, rows, now, restrictions, busy=(), *, deferred_gifts=None, handoff_only=()):
        world = team_world(r.get("observation") or {} for r in rows.values())
        if not world:
            self._last = None
            self._camp_load.clear()
            return {}
        eligible = {s:r for s,r in rows.items() if _ok(r,s,world)}
        anchor = eligible.get(KEEPER) or eligible.get(GUARD) or next(iter(eligible.values()), None)
        if not anchor:
            return {}
        home = _home(anchor)
        peers = {s:r for s,r in eligible.items() if dist(_home(r),home) <= 2}
        ready = {s:r for s,r in peers.items() if s not in busy}
        at = {s for s,r in peers.items() if dist(r["observation"]["buddy"]["position"],home) <= CAMP_RADIUS}
        offers = {}

        def issue(s, t, *, approach=False, ingredient=False):
            if s not in ready or s in offers or not t:
                return False
            k = t["type"]
            if s in handoff_only and not (approach or k=="give_buddy" and t["target_buddy_id"]==GUARD):
                return False
            cap = {"move_to":"move", "return_home":"home", "deposit":"storage", "withdraw":"storage", "inventory":"collect"}.get(k,k)
            blocked = restrictions.get(s, ())
            if cap not in ready[s]["observation"].get("capabilities", ()) or k in blocked or cap in blocked:
                return False
            if any(j.get("target")==t and j.get("status") in ("failed","expired")
                   for j in (ready[s].get("current_task_board") or {}).get("tasks") or ()):
                return False
            if k == "give_buddy" and deferred_gifts is not None and not ingredient:
                # A suggestion, not an assignment. Continue looking for food
                # on the ground, kitchen work and storage for both actors.
                deferred_gifts.setdefault(s, t)
                return False
            offers[s] = t
            return True

        # The memory is only a short-lived route hint. Drops, withdrawals and arrivals
        # never create stock. Only simultaneous, consistent box observations count.
        boxes = {}
        for s, r in rows.items():
            # A keeper cooking dinner can report the bin without taking a new job.
            o = r.get("observation") or {}
            member = ((r.get("household") or {}).get("members") or {}).get(s) or {}
            if (r.get("is_self") or o.get("buddy_id") != s or not member.get("verified")
                    or not o.get("buddy") or dist(_home(r), home) > 2):
                continue
            box = _box(r,s)
            if box:
                boxes[s] = box
        stock = Counter()
        if boxes:
            first = next(iter(boxes.values()))
            stock = _food(first.get("items"))
            if any(b["guid"] != first["guid"] or _food(b.get("items")) != stock for b in boxes.values()):
                stock.clear()
                boxes.clear()
            self._last = world, now, dict(home), stock
        elif self._last:
            w, t, last_home, bank = self._last
            if world == w and 0 <= now-t < 40 and dist(home,last_home)<=2 and not at:
                stock = bank
            else:
                self._last = None

        # This is a preview row. Never carry yesterday's needs to a new tick.
        if KEEPER in ready:
            need = _meal_need(peers, at)
            if KEEPER in boxes and sum(stock[p] for p in COOKED) >= 2:
                need = "stocked"
            ready[KEEPER]["_kitchen_need"] = need
            # Score for the actual diner in camp, never pool deficits across people.
            if at:
                stat = need if need in ("health", "sanity") else "hunger"
                diner = GUARD if need in ("guard","urgent_guard","guard_health") else min(
                    at, key=lambda s: (_fraction(peers[s]["observation"]["buddy"], stat), s))
                ready[KEEPER]["_kitchen_diner"] = peers[diner]["observation"]["buddy"]
            else:
                ready[KEEPER].pop("_kitchen_diner", None)
        urgency = sorted(ready, key=lambda s: (_ratio(ready[s]), s))
        bags = {s:_bag(r,s) for s,r in ready.items()}
        for s in urgency:
            r = ready[s]
            if _ratio(r) < .85 and (s in at or _due(r) or s == GUARD):
                issue(s, _meal(r,s))

        # A marked bin may be full, busy or hold only materials. Never wait on it
        # if a verified camp mate can make a native handoff right here.
        step_donor = None
        meal_donor = None
        for dst in urgency:
            local_guard = dst == GUARD and ready[dst].get("_independent_cook")
            if (dst not in at and not local_guard) or dst in offers or _ratio(ready[dst]) > (.50 if dst == GUARD else .20):
                continue
            receiver = ready[dst]
            early = dst == GUARD and _ratio(receiver) > .20
            if early and dst in boxes and any(stock[p] for p in RATIONS):
                continue
            if ("eat" not in receiver["observation"].get("capabilities",())
                    or "eat" in restrictions.get(dst,()) or any(bags[dst][p] for p in _diet(receiver))):
                continue
            pos = receiver["observation"]["buddy"]["position"]
            day = receiver["observation"]["world"].get("phase") == "day"
            candidates = []
            sources = ready.keys() if local_guard else at & ready.keys()
            for src in sorted(sources - offers.keys() - {dst}):
                donor = ready[src]
                if early and src in boxes and dst in boxes and boxes[src]["guid"]==boxes[dst]["guid"]:
                    continue  # Preserve normal shared-bin deposits before emergency levels.
                donor_pos = donor["observation"]["buddy"]["position"]
                d = dist(pos,donor_pos)
                if ("give_buddy" not in donor["observation"].get("capabilities",())
                        or "give_buddy" in restrictions.get(src,())):
                    continue
                in_camp = local_guard and dst in at and src in at
                early_step = early and in_camp and d <= CAMP_RADIUS and day
                close = in_camp and not early and (d <= CAMP_RADIUS or _lit_meal_step(receiver,donor,d))
                # A fire near the portal boundary can light a donor just outside camp.
                if local_guard and not early and dst in at and src not in at:
                    close = (dist(donor_pos,home) <= CAMP_FIRE_HANDOFF_RADIUS and d <= MEAL_STEP_LIMIT
                             and (day or _lit_meal_step(receiver,donor,d)))
                if local_guard and d > 3 and not (close or early_step):
                    continue
                free = (_guard_portion if early or local_guard else _rescue_portion)(donor,src,bags[src])
                if close and not free and _ratio(donor)>.50:
                    buddy = donor["observation"]["buddy"]
                    # Only a donor who can eat plants may give up the last travel ration.
                    minimum = 2 if buddy.get("prefab") == "wathgrithr" else 1
                    if _fraction(buddy,"health")>.45 and sum(bags[src][p] for p in RATIONS)>=minimum:
                        free = Counter({p:bags[src][p] for p in RATIONS if bags[src][p]})
                if close and .35 < _ratio(donor) <= .50:
                    free = _rescue_portion(donor,src,bags[src])
                for rank,p in enumerate(_diet(receiver)):
                    if free[p] and _room(receiver,p):
                        candidates.append((d>3,rank,d,src,p,close))
            for meet,_,d,src,p,close in sorted(candidates):
                if meet:
                    if receiver.get("_independent_cook"):
                        from team_capabilities.planning.food_handoff import busy_for_sharing
                        lit_step = _lit_meal_step(receiver,ready[src],d)
                        if (local_guard and not step_donor and not busy_for_sharing(receiver)
                                and not busy_for_sharing(ready[src])
                                and all(not r.get("_meal_ids") or (not early and (d<=5 or lit_step) and r.get("_blocked_meal_step"))
                                        for r in (receiver,ready[src]))
                                and (day or lit_step)):
                            step_donor = src
                        continue
                    if dst in boxes and any(stock[item] for item in _diet(receiver)):
                        break
                    # One fixed point inside camp. Recheck both inventories and
                    # actual distance before proposing GIVE on a later tick.
                    approach=[s for s in (src,dst)
                              if dist(ready[s]["observation"]["buddy"]["position"],home)>1.4]
                    target=dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=1.4)
                    if approach and all(issue(s,target.copy()) for s in approach):
                        return offers
                    for s in approach:
                        offers.pop(s,None)
                    continue
                if issue(src,dict(type="give_buddy",target_buddy_id=dst,prefab=p,count=1)):
                    # Don't double-book either participant for cooking or storage.
                    return offers
                if (close and src not in at and not meal_donor and deferred_gifts
                        and deferred_gifts.get(src,{}).get("target_buddy_id") == GUARD):
                    meal_donor = src

        # A safe meat drop in reach takes precedence over walking back hungry.
        if GUARD in ready and GUARD not in offers and _due(ready[GUARD]):
            from team_capabilities.expedition.loose_items import loose_supply
            r = ready[GUARD]
            o = r["observation"]
            if not any(bags[GUARD][p] for p in RATIONS):
                take = loose_supply(r,dict.fromkeys(_diet(r),1), radius=12)
                if take:
                    item = min((i for i in o["nearby"] if i.get("product")==take["prefab"]),
                               key=lambda i:i["distance"])
                    if (item.get("can_take") is not False and item["guid"] not in (o.get("_team_claimed_guids") or ())
                            and _room(r,take["prefab"]) and not _is_food_stale_or_spoiled(item)):
                        issue(GUARD,dict(take,pickup_guid=item["guid"]))

        # Aim at the donor and stop within GIVE range. Recheck both actors next scan.
        if (step_donor and not deferred_gifts and GUARD not in offers
                and not (self._meal_step and self._meal_step[0]==world and 0<=now-self._meal_step[1]<30)):
            dest = ready[step_donor]["observation"]["buddy"]["position"]
            step = dict(type="move_to", x=dest["x"], z=dest["z"], arrival_radius=2.5)
            if issue(GUARD,step,approach=True):
                meal_donor = step_donor
                self._meal_step = world,now

        # Serialize all chest moves. A material transfer must also be allowed to settle.
        moving = any((r.get("observation",{}).get("action") or {}).get("op") in ("deposit","withdraw")
                     or any((j.get("target") or {}).get("type") in ("deposit","withdraw")
                            and j.get("status") in ("pending","scheduled","ready","in_progress","maintaining")
                            for j in (r.get("current_task_board") or {}).get("tasks") or ())
                     for r in rows.values())
        spare = {s:_spare(r,s) for s,r in ready.items()}
        # A carried dinner bypasses the bin when the guard is already here.
        # Reserve both participants so no more work can be sent to the eater.
        if (GUARD in at and GUARD in ready and GUARD not in offers and _ratio(ready[GUARD]) < .85
                and not any(bags[GUARD][p] for p in COOKED)):
            for s in sorted(at & ready.keys()):
                if s == GUARD or s in offers:
                    continue
                if dist(ready[s]["observation"]["buddy"]["position"],
                        ready[GUARD]["observation"]["buddy"]["position"]) > 3:
                    continue
                item = next((p for p in COOKED if spare[s][p] and _room(ready[GUARD],p)),None)
                if item and issue(s,dict(type="give_buddy",target_buddy_id=GUARD,prefab=item,count=1)):
                    break

        receiving = {t["target_buddy_id"] for t in offers.values() if t["type"] == "give_buddy"}
        # A real fire lets the guard use the native roast-then-eat path.
        # Prefer a ready dinner (including one in the bin) over raw meat.
        if (GUARD in at and GUARD in ready and GUARD not in offers and GUARD not in receiving
                and _due(ready[GUARD]) and not any(bags[GUARD][p] for p in RATIONS)
                and not (GUARD in boxes and any(stock[p] for p in COOKED))
                and any(f.get("lit") and f.get("prefab") in ("firepit","campfire")
                        and _valid(f.get("distance")) and 0 <= f["distance"] <= 3
                        for f in (ready[GUARD]["observation"].get("refueling") or {}).get("targets") or ())):
            pos = ready[GUARD]["observation"]["buddy"]["position"]
            for s in sorted((at & ready.keys()) - offers.keys() - {GUARD},
                            key=lambda k:(dist(ready[k]["observation"]["buddy"]["position"],pos),k)):
                item = next((p for p in MEAT if spare[s][p] and _room(ready[GUARD],p)),None)
                if not item:
                    continue
                if dist(ready[s]["observation"]["buddy"]["position"],pos) > 3:
                    continue
                if issue(s,dict(type="give_buddy",target_buddy_id=GUARD,prefab=item,count=1)):
                    receiving.add(GUARD)
                    break
        # Relight one reached pit for a hungry guard with actual ingredients.
        # No heat is assumed until a new observation confirms the flame.
        if (GUARD in at and GUARD in ready and GUARD not in offers and GUARD not in receiving
                and _due(ready[GUARD]) and any(bags[GUARD][p] for p in MEAT)
                and not any(bags[GUARD][p] or stock[p] for p in COOKED)
                and not any(f.get("lit") and f.get("prefab") in ("campfire","firepit")
                            for f in (ready[GUARD]["observation"].get("refueling") or {}).get("targets") or ())):
            from team_capabilities.survival.buddy_fire import tend_unlit_home
            for s in (KEEPER,GUARD,"buddy1","buddy3"):
                if s in ready and s in at and s not in offers and s not in receiving:
                    if issue(s,tend_unlit_home(ready[s],s,roasting=True)):
                        break

        # Do not send the ingredients of the next verified meal back into the
        # box. Withdraw one observed shortage at a time and re-evaluate on receipt.
        plan = None
        for dst in (KEEPER, "buddy1", "buddy3"):
            if dst not in at or dst not in ready or dst in receiving or dst in handoff_only:
                continue
            cook = ready[dst]
            independent = cook.get("_independent_cook")
            if dst != KEEPER and (boxes or not independent):
                continue
            if dst in offers and not (independent and not boxes and offers[dst]["type"] == "eat"):
                continue
            denied = restrictions.get(dst, ())
            bank = stock if dst in boxes and not {"storage","withdraw"}.intersection(denied) else None
            if meal := meal_plan(cook,denied,bank):
                if dst == KEEPER:
                    plan = meal
                break
            if boxes or cook.get("_meal_ids") or cook.get("_pantry_rest") or dst in (deferred_gifts or {}):
                continue
            # A single confirmed handoff can replace a snack. Never assume the
            # transfer succeeded: cooking requires the next inventory snapshot.
            for s in sorted((at & ready.keys()) - {dst, GUARD}):
                if (s in offers or s in receiving or not spare[s] or s in (deferred_gifts or {})
                        or ready[s].get("_meal_ids") or ready[s].get("_pantry_rest")
                        or dist(ready[s]["observation"]["buddy"]["position"],
                                cook["observation"]["buddy"]["position"]) > 3):
                    continue
                candidate = meal_plan(cook,denied,spare[s])
                if not candidate or sum(candidate[1].values()) != 1:
                    continue
                item = next(iter(candidate[1]))
                if _room(cook,item) and issue(s,dict(type="give_buddy",target_buddy_id=dst,
                                                   prefab=item,count=1),ingredient=True):
                    offers.pop(dst,None)
                    receiving.add(dst)
                    break
            if dst in receiving:
                break

        for op in ("withdraw","deposit"):
            for s in urgency:
                if moving or s not in boxes or s in offers or s in receiving:
                    continue
                r = ready[s]
                if s == KEEPER and plan:
                    items = plan[1] if op == "withdraw" else ()
                else:
                    items = _diet(r) if op == "withdraw" else COOKED + MEAT + PLANTS + INGREDIENTS
                for p in items:
                    n = 1 if op == "withdraw" else min(5,spare[s][p])
                    if not n or op == "withdraw" and not stock[p]:
                        continue
                    target = dict(type=op, container_guid=boxes[s]["guid"], prefab=p, count=n)
                    if allowed_transfer(target,r,s) and issue(s,target):
                        moving = True
                        break

        # No accessible bin: co-located actors can use native GIVE. Never navigate to
        # an actor, promise a distant handoff, or leave food in an unmarked pile.
        if not moving and (not boxes or not stock and all(not b.get("free_slots") for b in boxes.values())):
            participants = set(receiving)
            for receiver in urgency:
                if receiver not in at or receiver in offers or receiver in participants:
                    continue
                r = ready[receiver]
                own = bags[receiver]
                need = _diet(r) if _ratio(r)<.85 and not any(own[p] for p in _diet(r)) else ()
                # Temporary storage before a box exists. The keeper never pursues
                # another carrier. Leave direct handoff to a hungry guard first.
                if receiver == KEEPER and not plan and GUARD not in at and not any(own[p] for p in RATIONS):
                    need += COOKED + MEAT
                if not need:
                    continue
                for sender in sorted(at & ready.keys()):
                    if sender == receiver or sender in offers or sender in participants:
                        continue
                    source = ready[sender]["observation"]["buddy"]
                    food = next((p for p in need if spare[sender][p] and _room(r,p)), None)
                    if not food:
                        continue
                    if dist(source["position"], r["observation"]["buddy"]["position"]) > 3:
                        if r.get("_independent_cook"):
                            continue
                        # Approach a fixed meeting point, not a moving actor.
                        for slot in (sender,receiver):
                            if dist(ready[slot]["observation"]["buddy"]["position"],home)>1.4:
                                issue(slot,dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=1.4))
                        participants.update((sender,receiver))
                        break
                    if issue(sender, dict(type="give_buddy",target_buddy_id=receiver,prefab=food,count=1)):
                        participants.update((sender,receiver))
                        break

        # Return to a fixed camp only. A simultaneous recall, a visible
        # keeper's surplus or current chest contents can justify a return trip.
        # A long hunt requires a head start. Ask one verified carrier and
        # the guard to meet at camp; never send the guard after a moving buddy.
        if (GUARD in ready and not ready[GUARD].get("_independent_cook")
                and GUARD not in offers and GUARD not in receiving
                and not _due(ready[GUARD]) and not any(bags[GUARD][p] for p in RATIONS)):
            guard = ready[GUARD]
            back = dist(guard["observation"]["buddy"]["position"],home)
            donors = sorted((dist(ready[s]["observation"]["buddy"]["position"],home),s)
                            for s in ready if s!=GUARD and s not in offers and s not in receiving
                            and any(spare[s][p] for p in RATIONS))
            for trip,s in donors:
                if _ratio(guard)>min(.72,.55+max(back,trip)/900):
                    continue
                if s in at or issue(s,_return(ready[s])):
                    if GUARD not in at:
                        issue(GUARD,_return(guard))
                    break
        demand = {p for s,r in ready.items() if _due(r) and not r.get("_independent_cook")
                  and not any(bags[s][p] for p in _diet(r))
                  for p in _diet(r)}
        incoming = Counter(stock)
        # A busy teammate counts only when already on a confirmed home leg.
        for s,r in rows.items():
            o = r.get("observation") or {}
            b = o.get("buddy") or {}
            tasks = (r.get("current_task_board") or {}).get("tasks") or ()
            if (s in peers or not o.get("bound") or not (r.get("household") or {}).get("members",{}).get(s,{}).get("verified")
                    or not _valid(b.get("hunger_max")) or b["hunger_max"] <= 0 or not _valid(b.get("hunger"))
                    or b.get("dead") or o.get("is_self") or r.get("is_self")
                    or not r.get("active_task_id") or dist(_home(r),home)>2):
                continue
            if any(t.get("id")==r["active_task_id"] and (t.get("target") or {}).get("type")=="return_home"
                   and t["target"].get("home_id")==_home(r).get("id") for t in tasks):
                incoming.update(_spare(r,s))
        for s,r in ready.items():
            o = r["observation"]
            identity = world, o["buddy"].get("guid"), home["x"], home["z"]
            load = sum(bags[s][p] for p in PANTRY_FOODS)
            if s in at:
                self._camp_load[s] = identity,load
                if s not in offers:
                    incoming.update(spare[s])
                continue
            # A routine recall would move the donor away or preempt the deferred gift.
            if s in offers or s == meal_donor:
                continue
            w = o["world"]
            # No room in a box or no box yet: do not recall a carrier again
            # the instant she crosses the camp boundary with the same cargo.
            last_id, last_load = self._camp_load.get(s, (None,0))
            routine = ((w.get("day", 0)>3 or w.get("day")==3 and w.get("phase")!="day")
                       and (last_id != identity or load > last_load))
            if any(spare[s][p] for p in demand) or routine and sum(spare[s].values()) >= 3:
                if issue(s,_return(r)):
                    incoming.update(spare[s])
        for s,r in ready.items():
            if s in at or s in offers or not _due(r):
                continue
            bag = bags[s]
            supply = stock if r.get("_independent_cook") else incoming
            # Recalling an independent hunter to an empty portal on every
            # excursion breaks the short trips needed to gather fuel.
            if (s == GUARD and r.get("_independent_cook") and any(bag[p] for p in MEAT)
                    and not any(supply[p] for p in COOKED) and not _camp_flame(peers,home)):
                continue
            if (any(supply[p] for p in _diet(r)) or
                    s == GUARD and any(bag[p] for p in MEAT)):
                issue(s,_return(r))
        return offers
