"""Local frog density. Never add up frogs from different players' ponds."""
import math

FROG_SWARM_THRESHOLD = 10
FROG_RANGE = 12


def nearby_frogs(obs):
    perception = obs.get("perception") or {}
    count = perception.get("nearby_frogs")
    if type(count) is int and count >= 0:
        return count  # Native count precedes the capped enemy list.
    seen = set()
    # Use the larger anonymous count; a hazard can describe the same enemy.
    anonymous = 0
    for rows in (obs.get("enemies"), perception.get("hazards")):
        unknown = 0
        for item in rows or ():
            if isinstance(item, str):
                unknown += int(item == "frog")
                continue
            if not isinstance(item, dict) or (item.get("prefab") or item.get("kind")) != "frog":
                continue
            d = item.get("distance")
            if isinstance(d, (int, float)) and (not math.isfinite(d) or d > FROG_RANGE):
                continue
            guid = item.get("guid")
            if isinstance(guid, (int, str)):
                seen.add(guid)
            else:
                unknown += 1
        anonymous = max(anonymous, unknown)
    return len(seen) + anonymous


def frog_rain(obs):
    return (obs.get("world") or {}).get("frog_rain") is True
