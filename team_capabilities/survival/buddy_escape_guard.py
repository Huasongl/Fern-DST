"""Read-only pickup checks against the active cells supplied by buddy_threat."""
import math

from team_capabilities.perception.buddy_threat import AREA, area_center, position_to_area


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _crosses(start, end, center):
    """Clip the segment to the tracker's half-open square, not a circle."""
    lo, hi = 0., 1.
    for a, b, c in zip(start, end, center):
        left, right = c - AREA/2, c + AREA/2
        if a == b:
            if not left <= a < right:
                return False
            continue
        t1, t2 = (left-a)/(b-a), (right-a)/(b-a)
        lo, hi = max(lo, min(t1, t2)), min(hi, max(t1, t2))
        if lo >= hi:
            return False
    return True


_POND_FOOD = {"berrybush": "berries", "berrybush2": "berries",
              "berrybush_juicy": "berries_juicy", "carrot_planted": "carrot"}
_NEUTRAL = ("crow", "robin", "robin_winter", "butterfly", "pigman", "rabbit")


def _quiet_view(obs, *, pond=False, herd=False):
    enemies = obs.get("enemies")
    if not isinstance(enemies, list) or obs.get("escape") or obs.get("guarding"):
        return False
    return all(isinstance(e, dict) and e.get("hostile") is False
               and e.get("targeting_buddy") is False and e.get("targeting_owner") is False
               and (e.get("prefab") in _NEUTRAL or (pond and e.get("prefab") == "catcoon")
                    or (herd and e.get("prefab") == "beefalo" and e.get("calm_herd") is True))
               for e in enemies)


def _free_source(obs, item):
    return (item.get("can_take") is True
            and item.get("guid") not in (obs.get("_team_claimed_guids") or ())
            and not any(item.get(k) for k in ("owner", "owner_guid", "container_guid", "private", "reserved")))


def _cleared_pond(obs, item, zone, distance):
    if (zone.get("source") != "live_threat" or zone.get("persistent") is not False
            or zone.get("enemy_prefabs") != ["frog"] or distance > 8
            or not _quiet_view(obs, pond=True) or not _free_source(obs, item)):
        return False
    if item.get("kind") == "pickup":
        return True
    return (item.get("kind") == "pick" and type(item.get("guid")) is int and item["guid"] > 0
            and bool(item.get("product")) and _POND_FOOD.get(item.get("prefab")) == item["product"])


def _cleared_drop(obs, item, zone, distance):
    """Allow only a directly observed, unclaimed drop within a short step."""
    threats = zone.get("enemy_prefabs")
    return (zone.get("source") == "live_threat" and isinstance(threats, list) and bool(threats)
            and all(p in ("hound", "spider", "spiderden") for p in threats)
            and distance <= 3 and item.get("kind") == "pickup"
            and type(item.get("guid")) is int and item["guid"] > 0
            and bool(item.get("product")) and item.get("prefab") == item["product"]
            and _free_source(obs, item) and _quiet_view(obs))


def _cleared_herd_drop(obs, item, zone, distance):
    """A recent contact is not evidence of a live pursuit. No distant fetches."""
    hit = obs.get("recent_hit") or {}
    if hit and (not _number(hit.get("age")) or hit["age"] < 4):
        return False
    return (zone.get("source") == "live_threat" and zone.get("persistent") is False
            and zone.get("enemy_prefabs") == ["beefalo"] and distance <= 3
            and item.get("kind") == "pickup" and type(item.get("guid")) is int and item["guid"] > 0
            and item.get("product") in ("meat", "horn", "beefalowool")
            and item.get("prefab") == item["product"] and _free_source(obs, item)
            and _quiet_view(obs, herd=True))


def _cleared_hound_food(obs, item, zone, distance):
    """One visible food pickup in a cleared hound cell, never a route through it."""
    hunger = (obs.get("buddy") or {}).get("hunger")
    return (zone.get("source") == "live_threat" and zone.get("persistent") is False
            and zone.get("enemy_prefabs") == ["hound"] and distance <= 10
            and _number(hunger) and hunger <= 12 and item.get("kind") == "pickup"
            and type(item.get("guid")) is int and item["guid"] > 0
            and item.get("product") in ("meat", "smallmeat", "monstermeat", "froglegs", "seeds")
            and item.get("prefab") == item["product"] and _free_source(obs, item)
            and _quiet_view(obs, herd=True))


def unsafe_pick(obs, item, zones) -> bool:
    """Veto a crossing, but never forbid a step directly away from danger."""
    if not zones or not isinstance(item, dict):
        return False
    pos = (obs.get("buddy") or {}).get("position")
    origin, target = position_to_area(pos), position_to_area(item)
    if origin is None or target is None:
        return False
    a = (pos["x"], pos["z"]) if isinstance(pos, dict) else pos
    b = item["x"], item["z"]
    for zone in zones:
        if not isinstance(zone, dict):
            continue
        area, ttl = zone.get("area"), zone.get("expires_in_s")
        if not (_number(ttl) and ttl > 0 and isinstance(area, list)
                and len(area) == 2 and all(type(i) is int for i in area)):
            continue
        # Recheck only close, visible sources in this same cell after combat.
        # Cooldowns still apply on approach, or for any overlapping dangerous zone.
        distance = math.dist(a, b)
        if target == tuple(area) and _cleared_hound_food(obs, item, zone, distance):
            # A step across the cell boundary is still inside the live scan.
            continue
        if origin == tuple(area) == target:
            if (_cleared_pond(obs, item, zone, distance) or _cleared_drop(obs, item, zone, distance)
                    or _cleared_herd_drop(obs, item, zone, distance)):
                continue
        cell = tuple(area)
        center = area_center(cell)
        if origin == cell:
            # Nonnegative radial derivative means the entire segment moves
            # away. A farther endpoint reached through the center is unsafe.
            if tuple(a) == b or sum((x-c)*(y-x) for x, y, c in zip(a, b, center)) < 0:
                return True
        elif target == cell or _crosses(a, b, center):
            return True
    return False


def blocked_products(obs, zones) -> set[str]:
    """Native inventory goals collect a matching nearby product before work."""
    if not zones:
        return set()
    pos = (obs.get("buddy") or {}).get("position")
    if position_to_area(pos) is None:
        return set()
    start = (pos["x"], pos["z"]) if isinstance(pos, dict) else pos
    nearest = {}
    for priority, field in enumerate(("nearby", "work_targets")):
        for item in obs.get(field) or ():
            if not isinstance(item, dict):
                continue
            distance = item.get("distance")
            if not _number(distance) or distance < 0:
                if position_to_area(item) is None:
                    continue
                distance = math.dist(start, (item["x"], item["z"]))
            rank = (priority, distance)
            products = item.get("products") if priority else [item.get("product")]
            if not isinstance(products, (list, tuple)):
                continue
            for name in products:
                if isinstance(name, str) and name and (name not in nearest or rank < nearest[name][0]):
                    nearest[name] = (rank, item)
    return {name for name, (_, item) in nearest.items() if unsafe_pick(obs, item, zones)}
