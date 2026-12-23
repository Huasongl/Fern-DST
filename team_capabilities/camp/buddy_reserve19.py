"""Pick one extra visible ration on a safe autumn trip. No search or inventory mutation."""
from team_capabilities.survival.buddy_evening import light
from team_capabilities.camp.buddy_foundation import _distance
from team_capabilities.perception.buddy_household import _counts, _urgent, _valid
from team_capabilities.combat.buddy_hunts import RATIONS
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
from team_capabilities.camp.buddy_supply import PACK_WARNING, dusk_window, needs_lab, opening_safe


PLANTS = {"berries", "berries_juicy", "carrot", "berries_cooked", "berries_juicy_cooked", "carrot_cooked"}
MEATS = set(RATIONS) | {"meat_dried", "smallmeat_dried"}
PORTIONS = 4  # Two to carry and two to share. Raw meat still requires cooking.


def reserve_trip(row, slot, restricted):
    """Return an absolute inventory target, then reassess after the next pickup."""
    if ("inventory" in restricted or "collect" in restricted
            or row.get("review_reason") in ("return_at_risk", "return_deadline_missed")
            or not opening_safe(row, slot, until=10)):
        return
    o, hh = row["observation"], row["household"]
    b, w = o["buddy"], o["world"]
    left = w.get("seconds_until_next_phase")
    if (w["day"] < 2 or not light(o) or "collect" not in (o.get("capabilities") or ())
            or w.get("israining") or w.get("issnowing") or not _valid(left) or left < 40
            or (w.get("phase") != "day" and not dusk_window(row))
            or _urgent(o, b) or slot in (hh.get("alerts") or {})
            or any(not _valid(b.get(key)) or b[key] <= 0
                   for key in ("health", "health_max", "sanity", "sanity_max"))):
        return
    home = (o.get("places") or {}).get("home") or row.get("camp_portal")
    bag = _counts(b.get("inventory"))
    if (not home or max(len(bag), len(b.get("items") or ())) >= PACK_WARNING
            or (bag["goldnugget"] and needs_lab(o))
            or (slot == "buddy2" and any((o.get("recipes") or {}).get(p, {}).get("ready")
                                        for p in ("researchlab", "firepit")))):
        return

    members = hh["members"]
    stock = _counts(hh.get("stock"))
    avoid = set(row.get("unsafe_products") or ())
    avoid.update(o.get("_team_claimed_products") or ())
    avoid.update((t.get("target") or {}).get("prefab")
                 for t in (row.get("current_task_board") or {}).get("tasks") or ()
                 if t.get("status") in ("failed", "expired"))
    for member in members.values():
        stock -= _counts(member.get("reserved"))
        avoid.update(j.get("prefab") for j in member.get("jobs") or () if j.get("kind") == "inventory")

    guard = b.get("prefab") == "wathgrithr"
    guard_bag = _counts(members["buddy4"].get("stock"))
    guard_short = sum(guard_bag[p] for p in MEATS) < 2
    menu = set()
    if (not guard and sum(stock[p] for p in PLANTS) < (len(members)-1)*PORTIONS
            and sum(bag[p] for p in PLANTS) < PORTIONS):
        menu.update(PLANTS)
    if (sum(stock[p] for p in MEATS) < PORTIONS
            and sum(bag[p] for p in MEATS) < (PORTIONS if guard else 2)):
        menu.update(MEATS)
    if not menu:
        return

    # The executor resolves inventory targets to the nearest matching GUID.
    # Filter after selecting that row, never silently target a farther duplicate.
    from team_capabilities.perception.safety import safe_pick
    nearest = {}
    for item in o.get("nearby") or ():
        p = item.get("product")
        if p not in menu or p in avoid:
            continue
        if not _valid(item.get("distance")):
            avoid.add(p)
        elif p not in nearest or item["distance"] < nearest[p]["distance"]:
            nearest[p] = item
    choices = []
    radius = 15 if w["phase"] == "day" else 7
    for p, item in nearest.items():
        guid = item.get("guid")
        if (p in avoid or type(guid) is not int or guid <= 0 or guid in (o.get("_team_claimed_guids") or ())
                or item.get("kind") not in ("pick", "pickup") or item.get("can_take") is False
                or (item["kind"] == "pick" and p not in {"berries", "berries_juicy", "carrot"})
                or not 0 <= item["distance"] <= radius or not safe_pick(o, item)
                or _is_food_stale_or_spoiled(item)
                or left < 25 + (item["distance"] + _distance(home, item))/3):
            continue
        choices.append((guard_short and p not in MEATS, item["distance"], p))
    if choices:
        p = min(choices)[2]
        return dict(type="inventory", prefab=p, count=bag[p]+1, allow_search=False)
