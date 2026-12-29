"""Per-tick household reserve advice. No storage actions, I/O or cross-world cache."""
from collections import Counter

from team_capabilities.perception.buddy_household import ACTIVE, _as_map, _counts, _valid

# Mirror buddy_winter's thresholds without importing the camp/executor chain.
PRE_WINTER_DAY_THRESHOLD = 15
PRE_WINTER_REMAINING_DAYS = 6
PER_BUDDY = {"log": 20, "rocks": 20, "cutgrass": 40, "twigs": 40, "flint": 6, "goldnugget": 4}
# Keep active kitchen, lighting, tool and food supplies in the solo host's pack.
SOLO_STORES = ("nitre", "houndstooth", "marble", "pigskin", "beefalowool", "gears", "silk", "spidergland",
               "goldnugget", "log", "cutgrass", "twigs", "rocks", "flint", "charcoal", "pinecone", "acorn", "cutreeds")
NURSERY_STORES = frozenset(("dug_berrybush", "dug_berrybush2", "dug_berrybush_juicy", "dug_sapling",
                            "dug_grass", "spoiled_food", "poop", "guano", "compost", "glommerfuel"))
# Gross team targets for the first expedition, not a per-player quota.
FIRST_TRIP = {"log":40, "rocks":40, "goldnugget":20, "charcoal":6, "twigs":16, "flint":8}
LABEL = {"log": "木头", "rocks": "石头", "cutgrass": "草", "twigs": "树枝", "flint": "燧石", "goldnugget": "金子"}


def _guid(value):
    return type(value) is int and 0 < value < 2**53


def supplies_chest(o, *, duo=False):
    """Return the original current, usable supplies bin or None. Never infer ownership."""
    obs = _as_map(o)
    farm = _as_map(obs.get("farm"))
    buddy = _as_map(obs.get("buddy"))
    uid = farm.get("supplies_bin")
    shared = (farm.get("team_storage") is True and farm.get("shared_supplies") is True
              and farm.get("has_supplies_bin") is True and obs.get("buddy_id") in ("buddy1","buddy3","buddy4"))
    # jev_home_farm.mark_bin only recognises this actor's buildstructure event.
    # has_supplies_bin can remain true while the chest itself is out of view.
    if (obs.get("bound") is not True or obs.get("is_self") or not buddy or buddy.get("dead")
            or not shared and (obs.get("buddy_id", "buddy2") != "buddy2" or buddy.get("prefab", "wilson") not in ("wickerbottom","wilson"))
            or farm.get("near_home") is not True or farm.get("has_supplies_bin", True) is not True
            or not _guid(uid) or uid == farm.get("seed_bin")
            or _as_map(obs.get("action")).get("op") in ("deposit", "withdraw")):
        return None
    containers = obs.get("containers")
    if not isinstance(containers, list):
        return None
    matches = [c for c in containers if _as_map(c).get("guid") == uid]
    if len(matches) != 1:
        return None
    chest = matches[0]
    if (not _guid(chest["guid"]) or chest.get("prefab") != "treasurechest"
            or chest.get("contents_known") is not True or chest.get("items_complete") is not True
            or chest.get("reason") or chest.get("busy_openers") or chest.get("opener_count")
            or chest.get("busy")):
        return None
    if "distance" in chest and (not _valid(chest["distance"]) or not 0 <= chest["distance"] <= 8):
        return None
    items = chest.get("items")
    capacity, free = chest.get("slot_count"), chest.get("free_slots")
    if items == {}:  # Lua serialises an empty table either way.
        if type(capacity) is not int or capacity != free:
            return None
        items = []
    if not isinstance(items, list) or len(items) > 40:
        return None
    if capacity is not None and (type(capacity) is not int or not 0 < capacity <= 40
                                 or type(free) is not int or not 0 <= free == capacity - len(items)):
        return None
    if free is not None and (type(free) is not int or not 0 <= free <= 40 - len(items)):
        return None
    slots, stacks = set(), set()
    allowed = set(PER_BUDDY)
    if farm.get("team_storage") is True:
        from team_capabilities.camp.buddy_camp_pantry import PANTRY_FOODS
        allowed.update(PANTRY_FOODS)
        allowed.add("spoiled_food")
        if duo or (shared and farm.get("solo_storage") is True and obs.get("host_manager") is True and buddy.get("prefab")=="wendy"):
            allowed.update(SOLO_STORES)
            allowed.update(NURSERY_STORES)
    for item in items:
        p = _as_map(item).get("prefab")
        if not isinstance(p, str) or p not in allowed or type(item.get("count")) is not int or item["count"] <= 0:
            return None
        for key, seen in (("slot", slots), ("guid", stacks)):
            if key in item:
                value = item[key]
                if not _guid(value) or value in seen or (key == "slot" and value > (capacity or 40)):
                    return None
                seen.add(value)
    return chest


def solo_chests(o):
    """Only the host's build-event certified bins in this snapshot."""
    field = o.get("farm") or {}
    if not (field.get("solo_storage") is True and o.get("host_manager") is True
            and o.get("buddy_id")=="buddy1" and o["buddy"].get("prefab")=="wendy"):
        return []
    ids = field.get("supplies_bins", [field.get("supplies_bin")])
    if not isinstance(ids,list) or not all(map(_guid,ids)) or len(set(ids))!=len(ids):
        return []
    if field.get("supplies_bin") not in ids:
        return []
    return [c for uid in ids
            if (c:=supplies_chest(dict(o,farm=dict(field,supplies_bin=uid)))) is not None]


def _winter(world):
    season = world.get("season")
    if season != "autumn":
        return season == "winter"
    left = world.get("remaining_days_in_season")
    # A custom autumn can be longer than 20 days. Prefer the live countdown.
    if _valid(left) and left >= 0:
        return left <= PRE_WINTER_REMAINING_DAYS
    day = world.get("day")
    return _valid(day) and day >= PRE_WINTER_DAY_THRESHOLD


def stockpile(rows):
    """Count each live verified member once, including their emergency kit.

    Household.stock is already adjusted for asynchronous handoffs. Its
    available field excludes personal safety reserves, so use each member's
    stock minus commitments instead. Only the builder's own live supplies-bin
    observation can add material counts. A peer's sighting is not extra stock.
    """
    current = None
    people = 0
    cold = False
    stock = Counter()
    bins = {}
    moving = set()
    for slot, raw in _as_map(rows).items():
        if slot not in ("buddy1", "buddy2", "buddy3", "buddy4"):
            continue
        row = _as_map(raw)
        obs = _as_map(row.get("observation"))
        buddy = _as_map(obs.get("buddy"))
        if row.get("is_self") or obs.get("is_self") or obs.get("bound") is False or buddy.get("dead"):
            continue
        world = _as_map(obs.get("world"))
        hh = _as_map(row.get("household"))
        member = _as_map(_as_map(hh.get("members")).get(slot))
        if not world.get("world_id") or world["world_id"] != hh.get("world_id"):
            return {}
        snapshot = (world["world_id"], hh.get("checked_at"))
        if current is not None and current != snapshot:
            return {}
        current = snapshot
        if member.get("verified") is not True or not isinstance(member.get("stock"), dict):
            return {}  # An unknown live bag is not an empty bag.
        people += 1
        cold |= _winter(world)
        stock.update(_counts(member["stock"]) - _counts(member.get("reserved")))
        if slot=="buddy1" and set(hh.get("members") or {})=={"buddy1"}:
            for chest in solo_chests(obs):
                bins[chest["guid"]] = chest
        if slot == "buddy2":
            chest = supplies_chest(obs)
            if chest is not None:
                bins[chest["guid"]] = chest
        # During a transfer either side may already reflect the new quantity.
        # Do not promise the bin's affected stacks until a settled observation.
        for job in member.get("jobs") or ():
            if job.get("kind") in ("deposit", "withdraw"):
                moving.add(job.get("prefab"))
        for task in _as_map(row.get("current_task_board")).get("tasks") or ():
            target = _as_map(task.get("target"))
            if task.get("status") in ACTIVE and target.get("type") in ("deposit", "withdraw"):
                moving.add(target.get("prefab"))
    if not people:
        return {}

    storage = Counter()
    for chest in bins.values():
        for item in chest["items"]:
            if None not in moving and item["prefab"] not in moving:
                if item["prefab"] in PER_BUDDY:
                    storage[item["prefab"]] += item["count"]
    stock.update(storage)
    each = dict(PER_BUDDY)
    if cold:
        each.update(log=30)
    target = {p: people * n for p, n in each.items()}
    if people == 4 and all((r["observation"].get("world") or {}).get("season")=="autumn"
            and 1 <= (r["observation"]["world"].get("day") or 0) <= 3
            for k,r in rows.items() if k in ("buddy1","buddy2","buddy3","buddy4")):
        target["goldnugget"] = FIRST_TRIP["goldnugget"]
    available = {p: stock[p] for p in target}
    need = {p: n - available[p] for p, n in target.items() if available[p] < n}
    if need:
        items = "、".join(f"{LABEL[p]}×{n}" for p, n in need.items())
        hint = f"安全且空闲时顺路补{items}。不打断自救、返家和在办任务，入包后复核。"
    else:
        hint = "基础物资已达标，停止为囤货采集。"
    return {"目标": target, "可用库存": available, "待补": need, "建议": hint,
            "人数": people, "冬季储备": cold, "物资箱": dict(storage)}
