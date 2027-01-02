"""One personal lighting step. Camp fire, aid and search budgets belong to the caller."""
from team_capabilities.execution.buddy_craft_guard import _at_lit_pit
from team_capabilities.survival.buddy_evening import LIGHTS, spectator, torch_reserve
from team_capabilities.camp.buddy_foundation import _distance, survival_goal
from team_capabilities.perception.buddy_household import _counts, _valid
from team_capabilities.perception.safety import by_fire
from team_capabilities.survival.buddy_sanitation import should_craft_item
from team_capabilities.camp.buddy_supply import expedition_risk


def _nearest(obs, product):
    # Fern attempts the nearest product even when a recipe is specified.
    return min((i for i in obs.get("nearby") or () if i.get("product") == product),
               key=lambda i: i["distance"] if _valid(i.get("distance")) else -1, default=None)


def _within(item, pos, radius):
    return (item and item.get("guid") and item.get("can_take") is True
            and item.get("kind") in ("pickup", "pick") and _valid(item.get("distance"))
            and 0 <= item["distance"] <= radius and _distance(pos, item) <= radius + .1)


def stow_torch(o, caps, tasks, *, tending=False):
    """Save fuel while idle. A charcoal tender can swap hands even with a full bag."""
    w = o.get("world") or {}
    phase = w.get("phase")
    if w.get("is_cave") or w.get("cave") or not (phase == "day" or tending and phase == "dusk"):
        return
    gear = o.get("equipment") or ()
    torch = next((g for g in gear if g.get("prefab") == "torch" and g.get("equipped") is True), None)
    if not torch:
        return
    failed = [t.get("target") for t in tasks if t.get("status") in ("failed", "expired")]
    axe = dict(type="equip", prefab="axe")
    if (tending and "equip" in caps and axe not in failed
            and any(g.get("prefab") == "axe" and g.get("usable") and "CHOP" in (g.get("tools") or ())
                    for g in gear)):
        return axe
    slots = (o.get("buddy") or {}).get("free_slots")
    room = slots != 0 if tending else type(slots) is int and slots > 0
    target = dict(type="unequip", prefab="torch")
    if room and torch.get("can_unequip") is True and "unequip" in caps and target not in failed:
        return target


def light_step(row, slot, restricted, *, min_search_hunger=None):
    """Return one lighting target, never interrupt another task."""
    o = row.get("observation") or {}
    b, w = o.get("buddy") or {}, o.get("world") or {}
    phase, left = w.get("phase"), w.get("seconds_until_next_phase")
    tasks = (row.get("current_task_board") or {}).get("tasks") or ()
    if (not slot or o.get("buddy_id", slot) != slot or not row.get("ready") or row.get("paused")
            or not o.get("bound") or b.get("dead") or o.get("escape") or row.get("active_task_id")
            or phase not in ("day", "dusk", "night") or not _valid(left) or left < 0
            or not survival_goal(row) or not spectator(row) or (row.get("interaction") or {}).get("instruction")
            or (o.get("action") or {}).get("status") == "running"
            or any(t.get("status") not in ("done", "expired", "failed", "cancelled") for t in tasks)
            or any(e.get("targeting_buddy") or (e.get("hostile") and (e.get("distance") or 0) <= 12)
                   for e in o.get("enemies") or ())):
        return
    restricted = set(restricted or ())
    caps = set(o.get("capabilities") or ()) - restricted
    stow = stow_torch(o, caps, tasks)
    if stow or _at_lit_pit(o):
        return stow
    inv = _counts(b.get("inventory"))
    gear = [g for g in o.get("equipment") or () if g.get("usable") and g.get("prefab") in LIGHTS
            and (not _valid(g.get("fuel_percent")) or g["fuel_percent"] > 0)]
    other = next((g for g in gear if g["prefab"] != "torch"), None)
    worn = any(g.get("equipped") for g in gear)
    if phase == "night" and not worn and gear and "equip" in caps:
        equip = dict(type="equip", prefab=(other or gear[0])["prefab"])
        if not any(t.get("target") == equip and t.get("status") in ("failed", "expired") for t in tasks):
            return equip
    if other or "inventory" in restricted:
        return
    # A full torch lasted about 75 s in the opening runs. Leave a margin
    # against rain and scheduling delays. Count fuel once per item GUID.
    night = (w.get("phase_duration_seconds") or {}).get("night")
    seconds = left if phase == "night" else night if _valid(night) and night > 0 else 60
    reserve = torch_reserve(o)
    stocked = reserve >= (seconds + 5) / 75
    if not _valid(b.get("hunger")) or not _valid(b.get("hunger_max")) or b["hunger_max"] <= 0:
        return
    hungry = b["hunger"] <= .25 * b["hunger_max"]
    opening = w.get("season") == "autumn" and _valid(w.get("day")) and 1 <= w["day"] <= 10
    # One full torch covers tonight but typically leaves just 19% tomorrow.
    # Collect a second kit only as a daylight detour past visible resources.
    if stocked and not (opening and phase == "day" and left >= 60 and reserve < 1.5
                        and b["hunger"] > .5 * b["hunger_max"]):
        return
    # A portal revive often has low health and no kit. Do not require the
    # usual expedition health threshold for local pickup or crafting in place.
    dark = phase == "night" and not worn
    radius = 2 if dark else 6 if phase == "night" or (phase == "dusk" and left < 15) else 15
    if stocked:
        radius = 10
    safe = not (expedition_risk(o) or b.get("freezing") or b.get("overheating"))
    unsafe = row.get("unsafe_products") or ()
    ground = _nearest(o, "torch")
    claimed = o.get("_team_claimed_guids") or ()
    if (not stocked and ground and ground.get("guid") not in claimed
            and safe and "collect" in caps and "torch" not in unsafe and inv["torch"] < 2
            and ground.get("kind") == "pickup" and ground.get("prefab") == "torch"
            and _within(ground, b.get("position"), radius)):
        return dict(type="inventory", prefab="torch", count=inv["torch"]+1, allow_search=False)

    recipe = (o.get("recipes") or {}).get("torch") or {}
    can_craft = ("craft" in caps and recipe.get("supported") and recipe.get("product") == "torch"
                 and not recipe.get("placement"))
    cost = {"cutgrass": 2, "twigs": 2}
    for item in recipe.get("ingredients") or ():
        if item.get("prefab") not in cost or type(item.get("count")) is not int or item["count"] <= 0:
            return
        cost[item["prefab"]] = item["count"]
    missing = {} if recipe.get("buffered") else {p: n-inv[p] for p, n in cost.items() if inv[p] < n}
    if not missing:
        if (can_craft and not stocked and not ground and recipe.get("ready")
                and should_craft_item(o, "torch")["allow"] and inv["torch"] < 2):
            return dict(type="inventory", prefab="torch", count=inv["torch"]+1, recipe_id="torch")
        return
    if not safe:
        return
    can_collect = (can_craft and "collect" in caps and not dark
                   and not (phase == "night" and (hungry or reserve < .15 or left < 10))
                   and not (phase == "dusk" and left < 6))
    # Twigs were the limiting resource after portal revives. Resolve each
    # pickup against the current snapshot instead of reserving a whole patch.
    for product in ("twigs", "cutgrass"):
        if not can_collect or product not in missing or product in unsafe:
            continue
        item = _nearest(o, product)
        if (_within(item, b.get("position"), radius) and item["guid"] not in claimed
                and not (hungry and phase == "day" and item["distance"] > 5)):
            return dict(type="inventory", prefab=product, count=inv[product]+1, allow_search=False)
    # A portal or science machine cannot light a stranded player.
    unlit = not gear and not inv["torch"]
    short_search = False
    if not stocked and reserve < .25 and (phase == "night" or phase == "dusk" and left < 45):
        if by_fire(o):
            return
        if unlit:
            sites = {s.get("id"): s for s in (o.get("places") or {}).get("buildings") or ()
                     if s.get("status") == "observed" and s.get("prefab") in ("campfire", "firepit")}
            for f in sorted((o.get("refueling") or {}).get("targets") or (), key=lambda t: t.get("distance") or 999):
                site = sites.get(f.get("building_id"))
                if (site and f.get("lit") and _distance(site,b.get("position")) <= 18
                        and "move" in caps and "move_to" not in restricted):
                    return dict(type="move_to", x=site["x"], z=site["z"], arrival_radius=2)
            short_search = phase == "dusk" and left >= 18 and len(missing) == 1
            if not short_search:
                return
        home = (o.get("places") or {}).get("home")
        if not unlit and 8 < _distance(b.get("position"), home) <= 60 and not home.get("arrived"):
            if "home" in caps and "return_home" not in restricted and home.get("id"):
                return dict(type="return_home", home_id=home["id"])
            if "move" in caps and "move_to" not in restricted:
                return dict(type="move_to", x=home["x"], z=home["z"], arrival_radius=3)
    # The caller caps this at one short search. Never leave for a spare kit.
    from team_capabilities.survival.dusk_camp import avoid_light_search
    if avoid_light_search(o):
        return
    if not can_collect or stocked or phase not in ("day", "dusk") or (left < 42 and not short_search) or "search" not in caps:
        return
    if min_search_hunger is None and len(missing) == 1:
        min_search_hunger = .08
    can_search = not hungry if min_search_hunger is None else b["hunger"] >= min_search_hunger * b["hunger_max"]
    if can_search and (len(missing) == 1 or opening and phase == "day" and left >= 80):
        failed = {(t.get("target") or {}).get("prefab") for t in tasks
                  if t.get("status") in ("failed", "expired")}
        for product in ("twigs", "cutgrass"):
            if (product in missing and product not in unsafe and product not in failed
                    and not _nearest(o, product)):
                return dict(type="inventory", prefab=product, count=cost[product], allow_search=True)
