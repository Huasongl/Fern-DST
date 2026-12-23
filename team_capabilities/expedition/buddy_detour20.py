"""Short material stops for idle autumn scouts, using the current team's map."""
from team_capabilities.survival.buddy_evening import LIGHTS, torch_reserve
from team_capabilities.camp.buddy_foundation import _distance
from team_capabilities.perception.buddy_household import _counts, _urgent, _valid
from team_capabilities.camp.buddy_supply import PACK_WARNING, needs_lab, opening_safe


# Personal cap, team cap, maximum pickup distance. Counts include reserves.
LIMITS = {
    "goldnugget": (1, 2, 15), "rocks": (6, 18, 15), "flint": (4, 10, 15),
    "log": (6, 16, 9), "twigs": (6, 24, 8), "cutgrass": (8, 28, 8),
}
MINERALS = {"goldnugget", "rocks", "flint"}


def loose_material(row, slot, bag, stock):
    """One confirmed loose stack for an idle, safe scout. No work or search."""
    o, hh = row["observation"], row["household"]
    avoid = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    avoid.update((hh.get("blocked") or {}).get(slot) or ())
    avoid.update(j.get("prefab") for m in hh["members"].values() for j in m.get("jobs") or ())
    nearest = {}
    for item in o.get("nearby") or ():
        p = item.get("product")
        if p not in MINERALS | {"log"} or p in avoid:
            continue
        d = item.get("distance")
        if not _valid(d):
            avoid.add(p)
        elif p not in nearest or d < nearest[p]["distance"]:
            nearest[p] = item
    for p in ("goldnugget", "rocks", "flint", "log"):
        item = nearest.get(p)
        personal, team, radius = LIMITS[p]
        if not item or p in avoid or bag[p] >= personal or stock.get(p, 0) >= team:
            continue
        guid = item.get("guid")
        if (type(guid) is not int or guid <= 0 or guid in (o.get("_team_claimed_guids") or ())
                or item.get("kind") != "pickup" or item.get("can_take") is False
                or not 0 <= item["distance"] <= radius):
            continue
        yield item["distance"], dict(type="inventory", prefab=p, count=bag[p]+1,
                                     source_prefabs=[p], allow_search=False)


def detour(row, slot, restricted):
    """Return one local pickup or a single offered step to recheck a loose mineral."""
    if ({"inventory", "collect"}.intersection(restricted)
            or row.get("review_reason") in ("return_at_risk", "return_deadline_missed")
            or not opening_safe(row, slot, until=5)):
        return
    from team_capabilities.execution.buddy_forage import need_light_supplies, safe_pick

    o, hh = row["observation"], row["household"]
    b, w = o["buddy"], o["world"]
    left = w.get("seconds_until_next_phase")
    caps = set(o.get("capabilities") or ())
    pos = b.get("position")
    home = (o.get("places") or {}).get("home") or row.get("camp_portal")
    bag, stock = _counts(b.get("inventory")), _counts(hh.get("stock"))
    # Only allow short, visible mineral stops on partial fuel with a backup kit.
    fuel=torch_reserve(o)
    spare=(fuel>=.40 and bag['cutgrass']>=2 and bag['twigs']>=2)
    close_only=(spare and fuel<.85)
    if (w.get("phase") != "day" or w.get("israining") or w.get("issnowing")
            or not _valid(left) or left < 40 + _distance(pos, home)/3
            or "collect" not in caps or _urgent(o, b) or slot in (hh.get("alerts") or {})
            or b["hunger"] < .55*b["hunger_max"] or (need_light_supplies(o) and not spare)
            or (fuel < .85 and not spare and not any(i.get("usable") and i.get("prefab") in LIGHTS - {"torch"}
                                                   for i in o.get("equipment") or ()))
            or max(len(bag), len(b.get("items") or ())) >= PACK_WARNING
            or (bag["goldnugget"] and needs_lab(o))
            or (slot == "buddy2" and any(((o.get("recipes") or {}).get(p) or {}).get("ready")
                                         for p in ("researchlab", "firepit")))):
        return
    board = row.get("current_task_board") or {}
    failed = [t.get("target") or {} for t in board.get("tasks") or ()
              if t.get("status") in {"failed", "expired"}]
    avoid = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    avoid.update((hh.get("blocked") or {}).get(slot) or ())
    avoid.update(t.get("prefab") for t in failed)
    avoid.update(j.get("prefab") for m in hh["members"].values() for j in m.get("jobs") or ())
    wanted = {p for p,(personal,team,_) in LIMITS.items()
              if p not in avoid and bag[p] < personal and stock[p] < team}
    if not wanted:
        return

    # Resolve the same nearest item the inventory executor will take.
    nearest = {}
    for item in o.get("nearby") or ():
        p = item.get("product")
        if p not in wanted:
            continue
        if not _valid(item.get("distance")):
            wanted.discard(p)
        elif p not in nearest or item["distance"] < nearest[p]["distance"]:
            nearest[p] = item

    def rank(p):
        if p == "goldnugget":
            return 0
        if p == "flint" and stock[p] < 2 and not (stock["pickaxe"] or stock["goldenpickaxe"]):
            return 1
        if p in MINERALS:
            return 2 if stock[p] < (12 if p == "rocks" else 4) else 3
        return 4

    choices = []
    for p, item in nearest.items():
        guid = item.get("guid")
        if close_only and p not in MINERALS:continue
        radius = min(6,LIMITS[p][2]) if close_only else LIMITS[p][2]
        if (p not in wanted or type(guid) is not int or guid <= 0 or guid in (o.get("_team_claimed_guids") or ())
                or item.get("can_take") is False or not 0 <= item["distance"] <= radius
                or _distance(pos, item) > radius + .1 or left < 35 + (_distance(home, item)+item["distance"])/3
                or not safe_pick(o, item) or not (item.get("kind") == "pickup"
                    or (item.get("kind") == "pick" and p in {"cutgrass", "twigs"}))):
            continue
        # A vanished drop must not trigger mining or chopping at a different source.
        target = dict(type="inventory", prefab=p, count=bag[p]+1, allow_search=False)
        if item["kind"] == "pickup":
            target["source_prefabs"] = [p]
        choices.append(((rank(p), item["distance"], p), target))
    if choices and min(key for key,_ in choices)[0] < 4:
        return min(choices, key=lambda c:c[0])[1]

    # Re-enter the resource scan radius in one server-offered leg. A mark
    # never authorizes gathering before a fresh observation confirms the item.
    if ("move" in caps and not {"move_to", "move", "search"}.intersection(restricted)
            and left >= 75 + _distance(pos, home)/3 and torch_reserve(o) >= .85
            and b["hunger"] >= .65*b["hunger_max"]):
        for mark in (board.get("search_memory") or {}).get("sources") or ():
            p = mark.get("product")
            age = mark.get("age_seconds")
            if (p not in MINERALS or p not in wanted or p in nearest or mark.get("work")
                    or mark.get("prefab") != p or mark.get("available_when_seen") is not True
                    or not _valid(age) or not 0 <= age <= 120 or not 15 < _distance(pos, mark) <= 28):
                continue
            for point in (o.get("perception") or {}).get("points") or ():
                d = _distance(pos, point)
                if (not point.get("id") or not 3 <= d <= 20 or _distance(point, mark) > 11
                        or not safe_pick(o, point) or any(t.get("type") == "move_to" and _distance(t, point) <= 4
                                                       for t in failed)):
                    continue
                target = dict(type="move_to", x=point["x"], z=point["z"], arrival_radius=2)
                choices.append(((rank(p), d, p), target))
    if choices:
        return min(choices, key=lambda c:c[0])[1]
