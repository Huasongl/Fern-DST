"""Current safety observations shared by planning and local control."""
import math
from math import isfinite


def _number(v):
    return type(v) in (int, float) and isfinite(v)


def _ratio(b, key):
    value, maximum = b.get(key), b.get(key + "_max")
    if _number(value) and _number(maximum) and maximum > 0:
        return value / maximum
    return 0


def immediate_risk(o):
    """An emergency may interrupt ordinary work, even between native actions."""
    b = o.get("buddy") or {}
    if b.get("dead") or o.get("escape") or b.get("freezing") or b.get("overheating"):
        return True
    if (o.get("world") or {}).get("phase") == "night" and not b.get("in_light"):
        return True
    if any(_ratio(b, key) <= .25 for key in ("hunger","health","sanity")):
        return True
    return any(e.get("targeting_buddy") or e.get("hostile") and
               (not _number(e.get("distance")) or e["distance"] < 10)
               for e in o.get("enemies") or ())


def danger(o):
    b = o["buddy"]
    return (
        o.get("escape")
        or b.get("freezing")
        or b.get("overheating")
        or any(
            e.get("targeting_buddy") or (e.get("hostile") and e.get("distance", 0) < 10)
            for e in o.get("enemies") or []
        )
    )


def safe_pick(o, item):
    # Check the path, not just the destination. The engine picks the nearest matching
    # product, so it is not safe to skip one risky berry bush and choose a farther one.
    p = o["buddy"].get("position") or {}
    if not all(_number(v.get(k)) for v in (p, item) for k in ("x", "z")):
        return False
    dx, dz = item["x"] - p["x"], item["z"] - p["z"]
    for h in (o.get("perception") or {}).get("hazards") or []:
        hx, hz = h["x"] - p["x"], h["z"] - p["z"]
        t = max(0, min(1, (hx * dx + hz * dz) / max(0.00001, dx * dx + dz * dz)))
        if math.hypot(hx - t * dx, hz - t * dz) < h.get("radius", 8) + 1:
            return False
    return True
