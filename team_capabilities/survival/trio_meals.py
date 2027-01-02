"""Short, evidence-based alternatives to sending hungry companions on blind searches."""
from team_capabilities.combat.buddy_hunts import COOKED, MEAT, RATIONS, dist, field_food, route
from team_capabilities.perception.buddy_household import _counts, _valid, inventory_room
from team_capabilities.planning.food_handoff import HANDOFF_DISTANCE, busy_for_sharing
from team_capabilities.survival.buddy_evening import light
from team_capabilities.survival.buddy_ration20 import _idle
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled

GARDEN = ("carrot", "carrot_cooked", "berries", "berries_cooked",
          "berries_juicy", "berries_juicy_cooked")


def limit_search(plan, row):
    """Only shorten unfocused food searches. Don't change quantities or dependencies."""
    control = row.get("interaction") or {}
    obs = row.get("observation") or {}
    b = obs.get("buddy") or {}
    if (control.get("mode") != "autonomous" or control.get("instruction") or control.get("messages")
            or row.get("paused") or b.get("dead") or not obs.get("bound")
            or not _valid(b.get("hunger")) or not _valid(b.get("hunger_max"))
            or not 0 <= b["hunger"] <= b["hunger_max"] or b["hunger_max"] <= 0):
        return
    hunter = b.get("prefab") == "wathgrithr"
    products = RATIONS + ("plantmeat", "monstermeat") if hunter else GARDEN
    bag = b.get("inventory")
    for task in plan.get("tasks") or ():
        t = task.get("target") or {}
        if (task.get("at") or t.get("pickup_guid") or t.get("source_prefabs")
                or t.get("recipe_id") or t.get("allow_search") is False):
            continue
        # A filler for a future meal isn't food for the hunter. Keep local
        # collection and dependencies, without roaming for it on an empty bag.
        if (hunter and t.get("type") == "inventory" and t.get("prefab") in GARDEN
                and isinstance(bag, dict) and not any(bag.get(p) for p in RATIONS)):
            t["allow_search"] = False
            continue
        if b["hunger"] > .45*b["hunger_max"]:
            continue
        # Flowers can be picked en route. Do not spend the last meal window
        # exploring for a bouquet; preserve explicit sources and scheduled trips.
        if (hunter and isinstance(bag, dict) and not any(bag.get(p) for p in RATIONS)
                and t.get("type") == "inventory" and t.get("prefab") == "petals"
                and not task.get("deadline") and not task.get("team_depends_on")
                and not task.get("depends_on_team")):
            t["allow_search"] = False
            continue
        if t.get("type") == "explore":
            stops = t.get("stop_on_products") or ()
            if not stops or t.get("stop_on_pois") or not set(stops).issubset(products):
                continue
            if t.get("cells"):
                t["cells"] = min(t["cells"], 4)
        elif t.get("type") != "inventory" or t.get("prefab") not in products:
            continue
        urgent = hunter and b["hunger"] <= .25*b["hunger_max"]
        # The executor requires at least four cells even in an emergency.
        # Tighten the time and distance budget instead of invalidating the order.
        for key, limit in (("search_budget_seconds", 10 if urgent else 18),
                           ("search_budget_distance", 24 if urgent else 48)):
            task[key] = min(task.get(key, limit), limit)


def _available(row, key, products):
    obs = row["observation"]
    stock = _counts(obs["buddy"].get("inventory"))
    account = row["household"]["members"][key]
    free = stock - _counts(account.get("reserved"))
    for p in products:
        if (free[p] and p not in (row.get("unsafe_products") or ())
                and not any(_is_food_stale_or_spoiled(f) for f in obs.get("foods") or ()
                            if f.get("prefab") == p)):
            return p


def _ready(row, key, world):
    c = row.get("interaction") or {}
    o = row.get("observation") or {}
    return (c.get("enabled") and not c.get("messages") and not busy_for_sharing(row)
            and ((o.get("world") or {}).get("phase") != "night" or (o.get("buddy") or {}).get("in_light"))
            and not (row.get("current_task_board") or {}).get("residence_constraint")
            and _idle(row, key, world))


def provision_return(row):
    """Bring ingredients back while there is still time to cook, not at zero hunger."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    w = o.get("world") or {}
    home = (o.get("places") or {}).get("home") or {}
    left = w.get("seconds_until_next_phase")
    distance = dist(b.get("position"), home)
    if (b.get("prefab") != "wathgrithr" or not home.get("id") or "home" not in (o.get("capabilities") or ())
            or not 10 < distance <= 180 or not _valid(left) or w.get("phase") not in ("day", "dusk")
            or not light(o) or o.get("escape") or o.get("guarding") or b.get("freezing")
            or any(e.get("targeting_buddy") or e.get("hostile") for e in o.get("enemies") or ())
            or (o.get("perception") or {}).get("hazards")
            or any(f.get("lit") and _valid(f.get("distance")) and f["distance"] <= 5
                   for f in (o.get("refueling") or {}).get("targets") or ())):
        return
    stock = b.get("inventory") or {}
    travel = distance/3 + 25  # conservative seconds for the trip, detours and cooking
    if (not _valid(b.get("hunger")) or not _valid(b.get("hunger_max")) or b["hunger_max"] <= 0
            or b["hunger"] < travel * 75/480 + 5 or left < travel
            or any(stock.get(p) for p in COOKED)):
        return
    cargo = ("meat", "tallbirdegg", "plantmeat", "monstermeat")
    if not any(stock.get(p) for p in cargo):
        return
    if (stock.get("meat") or stock.get("tallbirdegg") or stock.get("plantmeat", 0) >= 2
            or b["hunger"] <= .45*b["hunger_max"] or left < travel + 60
            or (_valid(b.get("sanity")) and _valid(b.get("sanity_max"))
                and b["sanity"] <= .45*b["sanity_max"])):
        return dict(type="return_home", home_id=home["id"])


def _rabbit_step(ready, restricted, hunter):
    """Each transfer or preparation requires a fresh observation on the next turn."""
    wendy = ready.get("buddy1") or {}
    peer = wendy.get("observation") or {}
    w = peer.get("buddy") or {}
    g = hunter["observation"]["buddy"]
    near = (w.get("prefab") == "wendy" and not peer.get("is_self")
            and not wendy.get("is_self") and w.get("health", 0) > .45*(w.get("health_max") or 150)
            and w["hunger"] > .50*w["hunger_max"]
            and dist(g.get("position"), w.get("position")) <= HANDOFF_DISTANCE)
    for slot in ("buddy4", "buddy1"):
        row = ready.get(slot)
        if not row or (slot == "buddy1" and not near):
            continue
        obs = row["observation"]
        caps = obs.get("capabilities") or ()
        held = (obs.get("camp_work") or {}).get("rabbit_meal") or {}
        guid = held.get("guid")
        if ("prepare_rabbit" not in caps or type(guid) is not int or guid <= 0
                or not _available(row, slot, ("rabbit",))):
            continue
        if held.get("ready") is True and "prepare_rabbit" not in restricted[slot]:
            return slot, dict(type="prepare_rabbit", target_guid=guid)
        # A transfer selects by prefab. Never guess which rabbit if several are carried.
        if (slot == "buddy4" and near and held.get("ready") is False
                and g["inventory"].get("rabbit") == 1 and inventory_room(w, "rabbit")
                and "give_buddy" in caps and "give_buddy" not in restricted[slot]
                and {"prepare_rabbit", "give_buddy"}.issubset(peer.get("capabilities") or ())
                and not {"prepare_rabbit", "give_buddy"}.intersection(restricted["buddy1"])
                and not w["inventory"].get("rabbit") and _valid(w.get("sanity"))
                and _valid(w.get("sanity_max")) and w["sanity_max"] > 0
                and w["sanity"] > .45*w["sanity_max"]):
            return slot, dict(type="give_buddy", target_buddy_id="buddy1", prefab="rabbit", count=1)


def first_meal(rows, restricted, busy):
    """Choose at most one local action. No waiting, remote gifts or claims of success."""
    hunter = rows.get("buddy4") or {}
    obs = hunter.get("observation") or {}
    world = (obs.get("world") or {}).get("world_id")
    g = obs.get("buddy") or {}
    control = hunter.get("interaction") or {}
    if (not world or not obs.get("bound") or obs.get("is_self") or hunter.get("is_self")
            or not control.get("enabled") or control.get("mode") != "autonomous"
            or control.get("instruction") or control.get("messages")
            or g.get("prefab") != "wathgrithr" or g.get("dead") or hunter.get("paused")
            or not isinstance(g.get("inventory"), dict) or not _valid(g.get("hunger"))
            or not _valid(g.get("hunger_max")) or g["hunger_max"] <= 0):
        return
    ready = {k:r for k,r in rows.items() if k not in busy and _ready(r,k,world)}
    if not ready:
        return
    need = (g["hunger"] <= .35*g["hunger_max"] and not any(g["inventory"].get(p) for p in RATIONS))
    def offer(actor, target):
        board = rows[actor].get("current_task_board") or {}
        if (target["type"] not in restricted[actor] and
                not any(t.get("target") == target for t in board.get("tasks") or ())):
            return actor, target

    if need and "buddy4" in ready:
        item = field_food(hunter, "buddy4", restricted["buddy4"])
        if (item and item["type"] == "inventory" and item.get("pickup_guid")
                and item["prefab"] in RATIONS and inventory_room(g,item["prefab"])):
            return offer("buddy4", item)
        if item and item["type"] == "move_to" and inventory_room(g):
            # field_food admits only a nearby, recent drop or a short retreat
            # for an injured actor. Recheck on arrival rather than claiming a meal.
            return offer("buddy4", item)
    # A real meal within reach beats a new fight when already critical.
    nearby_meal = need and g["hunger"] <= .20*g["hunger_max"] and any(
        slot in ready and dist(g.get("position"), ready[slot]["observation"]["buddy"].get("position")) <= HANDOFF_DISTANCE
        and _available(ready[slot], slot, COOKED + MEAT) for slot in ("buddy1", "buddy2"))
    if (need and "buddy4" in ready and (obs.get("world") or {}).get("phase") == "day"
            and not nearby_meal and not (g["inventory"].get("plantmeat") or g["inventory"].get("plantmeat_cooked"))):
        # Use the same equipment, prey, distance and retreat checks as the solo hunter.
        step = route(dict(hunter,_independent_cook=True,_trio_hunter=True),"buddy4",restricted["buddy4"])
        if step and step["type"] == "attack":
            # The solo hunter already checks equipment, health and distance.
            # Don't discard a verified close turkey or rabbit just because
            # the emergency path originally only recognized frogs.
            enemies = obs.get("enemies") or ()
            prey = next((e for e in enemies if e.get("guid") == step.get("target_guid")), {})
            kind = prey.get("prefab")
            if kind == "frog" and sum(e.get("prefab") == "frog" for e in enemies) == 1:
                return offer("buddy4", step)
            if (kind in ("rabbit", "perd") and not (obs.get("perception") or {}).get("hazards")
                    and not any(e.get("hostile") for e in enemies)
                    and dist(prey, g.get("position")) <= (2 if kind == "rabbit" else 8)):
                return offer("buddy4", step)
        if step and step["type"] == "move_to" and dist(g.get("position"),step) <= 36:
            marks = (hunter.get("household") or {}).get("hunt_marks") or ()
            if any(m.get("kind") == "frog" and m.get("age",99)<8 and not m.get("remembered")
                   and dist(step,m)<=14 for m in marks):
                return offer("buddy4",step)
    # In the offline trio the gardener is also managed, not a human owner.
    # Only release a verified spare at arm's length; never divert a farmer
    # across the map or count unharvested food as the donor's reserve.
    if need and "buddy4" in ready and "buddy2" in ready and ready["buddy2"].get("_lab_short_food"):
        donor = ready["buddy2"]
        o = donor["observation"]
        b = o["buddy"]
        account = donor["household"]["members"]["buddy2"]
        surplus = _counts(account.get("available"))
        meat = _available(donor, "buddy2", [p for p in RATIONS if surplus[p]])
        if (meat and b.get("prefab") == "wickerbottom"
                and b["hunger"] > .50*b["hunger_max"]
                and b.get("health",0) > .45*(b.get("health_max") or 150)
                and "give_buddy" in (o.get("capabilities") or ())
                and "give_buddy" not in restricted["buddy2"]
                and inventory_room(g,meat) and dist(b.get("position"),g.get("position")) <= HANDOFF_DISTANCE):
            return offer("buddy2",dict(type="give_buddy",target_buddy_id="buddy4",prefab=meat,count=1))
    if need and "buddy1" in ready:
        donor = ready["buddy1"]
        o = donor["observation"]
        b,w = o["buddy"],o["world"]
        caps = o.get("capabilities") or ()
        meat = _available(donor,"buddy1",COOKED + MEAT)
        close = "buddy4" in ready and dist(b.get("position"),g.get("position")) <= HANDOFF_DISTANCE
        threshold = .30 if close and meat in COOKED and g["hunger"] <= .20*g["hunger_max"] else .50
        if (meat and b.get("prefab") == "wendy" and b["hunger"] > threshold*b["hunger_max"]
                and b.get("health",0) > .45*(b.get("health_max") or 150)
                and "give_buddy" in caps and "give_buddy" not in restricted["buddy1"]
                and inventory_room(g,meat)):
            if close:
                return offer("buddy1", dict(type="give_buddy",target_buddy_id="buddy4",prefab=meat,count=1))
            # Return to a known home only, never chase coordinates of a moving teammate.
            home = (o.get("places") or {}).get("home") or {}
            d = dist(b.get("position"),home)
            if (home.get("id") and "home" in caps and 8 < d <= 60 and dist(g.get("position"),home) <= 8
                    and w.get("phase") in ("day","dusk") and light(o)
                    and (w.get("seconds_until_next_phase") or 0) > 30+d/3):
                return offer("buddy1", dict(type="return_home",home_id=home["id"]))
    if "buddy4" not in ready:
        return
    if need:
        rabbit = _rabbit_step(ready, restricted, hunter)
        if rabbit:
            return offer(*rabbit)
    bring_back = provision_return(hunter)
    if bring_back and _available(hunter, "buddy4", ("meat", "tallbirdegg", "plantmeat", "monstermeat")):
        return offer("buddy4", bring_back)
    # A vegetable in the meat-only hunter's bag can help an adjacent hungry gardener.
    if ("buddy2" in ready and g["hunger"] > .1*g["hunger_max"]
            and "give_buddy" in (obs.get("capabilities") or ()) and not any(g["inventory"].get(p) for p in RATIONS)):
        dest = ready["buddy2"]["observation"]["buddy"]
        veg = _available(hunter,"buddy4",GARDEN)
        if (veg and dest.get("prefab") == "wickerbottom" and dest["hunger"] <= .20*dest["hunger_max"]
                and dist(g.get("position"),dest.get("position")) <= HANDOFF_DISTANCE
                and inventory_room(dest,veg) and not any((dest.get("inventory") or {}).get(p) for p in GARDEN)):
            return offer("buddy4",dict(type="give_buddy",target_buddy_id="buddy2",prefab=veg,count=1))
