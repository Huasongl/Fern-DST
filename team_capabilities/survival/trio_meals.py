"""Short, evidence-based alternatives to sending hungry companions on blind searches."""
from team_capabilities.combat.buddy_hunts import RATIONS, dist, field_food, route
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
            or not 0 <= b["hunger"] <= .45*b["hunger_max"] or b["hunger_max"] <= 0):
        return
    products = RATIONS if b.get("prefab") == "wathgrithr" else GARDEN
    for task in plan.get("tasks") or ():
        t = task.get("target") or {}
        if (task.get("at") or t.get("pickup_guid") or t.get("source_prefabs")
                or t.get("recipe_id") or t.get("allow_search") is False):
            continue
        if t.get("type") == "explore":
            stops = t.get("stop_on_products") or ()
            if not stops or t.get("stop_on_pois") or not set(stops).issubset(products):
                continue
            if t.get("cells"):
                t["cells"] = min(t["cells"], 4)
        elif t.get("type") != "inventory" or t.get("prefab") not in products:
            continue
        for key, limit in (("search_budget_seconds", 18), ("search_budget_distance", 48)):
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
        meat = _available(donor,"buddy1",RATIONS)
        if (meat and b.get("prefab") == "wendy" and b["hunger"] > .50*b["hunger_max"]
                and b.get("health",0) > .45*(b.get("health_max") or 150)
                and "give_buddy" in caps and "give_buddy" not in restricted["buddy1"]
                and inventory_room(g,meat)):
            if "buddy4" in ready and dist(b.get("position"),g.get("position")) <= HANDOFF_DISTANCE:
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
    if need and (obs.get("world") or {}).get("phase") == "day":
        # Use the same equipment, prey, distance and retreat checks as the solo hunter.
        step = route(dict(hunter,_independent_cook=True,_trio_hunter=True),"buddy4",restricted["buddy4"])
        if step and step["type"] == "attack":
            prey = [e for e in obs.get("enemies") or () if e.get("prefab") == "frog"]
            if len(prey) == 1 and prey[0].get("guid") == step.get("target_guid"):
                return offer("buddy4",step)
        if step and step["type"] == "move_to" and dist(g.get("position"),step) <= 36:
            marks = (hunter.get("household") or {}).get("hunt_marks") or ()
            if any(m.get("kind") == "frog" and m.get("age",99)<8 and not m.get("remembered")
                   and dist(step,m)<=14 for m in marks):
                return offer("buddy4",step)
    # A vegetable in the meat-only hunter's bag can help an adjacent hungry gardener.
    if ("buddy2" in ready and g["hunger"] > .1*g["hunger_max"]
            and "give_buddy" in (obs.get("capabilities") or ()) and not any(g["inventory"].get(p) for p in RATIONS)):
        dest = ready["buddy2"]["observation"]["buddy"]
        veg = _available(hunter,"buddy4",GARDEN)
        if (veg and dest.get("prefab") == "wickerbottom" and dest["hunger"] <= .20*dest["hunger_max"]
                and dist(g.get("position"),dest.get("position")) <= HANDOFF_DISTANCE
                and inventory_room(dest,veg) and not any((dest.get("inventory") or {}).get(p) for p in GARDEN)):
            return offer("buddy4",dict(type="give_buddy",target_buddy_id="buddy2",prefab=veg,count=1))
