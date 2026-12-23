"""One personal lighting step. Camp fire, aid and search budgets belong to the caller."""
from team_capabilities.execution.buddy_craft_guard import _at_lit_pit
from team_capabilities.survival.buddy_evening import LIGHTS, spectator, torch_reserve
from team_capabilities.camp.buddy_foundation import _distance, survival_goal
from team_capabilities.perception.buddy_household import _counts, _valid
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


def light_step(row, slot, restricted):
    """Return a total-stock or equip target, never interrupt another task."""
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
                   for e in o.get("enemies") or ()) or _at_lit_pit(o)):
        return
    caps = set(o.get("capabilities") or ()) - set(restricted or ())
    inv = _counts(b.get("inventory"))
    gear = [g for g in o.get("equipment") or () if g.get("usable") and g.get("prefab") in LIGHTS
            and (not _valid(g.get("fuel_percent")) or g["fuel_percent"] > 0)]
    other = next((g for g in gear if g["prefab"] != "torch"), None)
    worn = any(g.get("equipped") for g in gear)
    if phase == "night" and not worn and gear and "equip" in caps:
        return dict(type="equip", prefab=(other or gear[0])["prefab"])
    if other or "inventory" in (restricted or ()):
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
    if ("craft" not in caps or not recipe.get("supported") or recipe.get("product") != "torch"
            or recipe.get("placement")):
        return
    cost = {"cutgrass": 2, "twigs": 2}
    for item in recipe.get("ingredients") or ():
        if item.get("prefab") not in cost or type(item.get("count")) is not int or item["count"] <= 0:
            return
        cost[item["prefab"]] = item["count"]
    missing = {} if recipe.get("buffered") else {p: n-inv[p] for p, n in cost.items() if inv[p] < n}
    if not missing:
        if (not stocked and not ground and recipe.get("ready") and should_craft_item(o, "torch")["allow"]
                and inv["torch"] < 2):
            return dict(type="inventory", prefab="torch", count=inv["torch"]+1, recipe_id="torch")
        return
    if not safe or "collect" not in caps or dark or (hungry and phase == "night"):
        return
    if phase == "night" and (reserve < .15 or left < 10):
        return
    if phase == "dusk" and left < 6:
        return
    failed = {(t.get("target") or {}).get("prefab") for t in tasks
              if t.get("status") in ("failed", "expired")}
    # Twigs were the limiting resource after portal revives. Resolve each
    # pickup against the current snapshot instead of reserving a whole patch.
    for product in ("twigs", "cutgrass"):
        if product not in missing or product in unsafe:
            continue
        item = _nearest(o, product)
        if (_within(item, b.get("position"), radius) and item["guid"] not in claimed
                and not (hungry and phase == "day" and item["distance"] > 5)):
            return dict(type="inventory", prefab=product, count=inv[product]+1, allow_search=False)
    # The caller caps this at one short search. Never leave for a spare kit.
    if (not stocked and phase in ("day", "dusk") and left >= 42 and "search" in caps
            and not hungry and (len(missing) == 1 or opening and phase == "day" and left >= 80)):
        for product in ("twigs", "cutgrass"):
            if (product in missing and product not in unsafe and product not in failed
                    and not _nearest(o, product)):
                return dict(type="inventory", prefab=product, count=cost[product], allow_search=True)
