"""A bounded, read-only view of observed ponds for the local planner."""
import math

from common.task_timing import number
from executor.world_graph import CELL, cell_at


def hunting_sites(graph, observed, limit=8):
    """Static landmarks from the current shared map. No live target IDs."""
    world = (observed.get("world") or {}).get("world_id")
    pos = (observed.get("buddy") or {}).get("position") or {}
    if not world or world != getattr(graph, "world_id", None) or not all(number(pos.get(k)) for k in ("x","z")):
        return []
    hints = [dict(kind=p["prefab"], x=p["x"], z=p["z"], world_id=world)
             for p in graph.pois.values() if p.get("prefab") in {"pond","tallbirdnest"}
             and number(p.get("x")) and number(p.get("z"))]
    return sorted(hints, key=lambda p: math.hypot(pos["x"]-p["x"], pos["z"]-p["z"]))[:limit]


def pond_sites(graph, observed, limit=8):
    """Only send shore hints. Neither GUIDs nor a remembered site authorize an action."""
    world = (observed.get("world") or {}).get("world_id")
    pos = (observed.get("buddy") or {}).get("position") or {}
    if not world or world != getattr(graph, "world_id", None) or not all(number(pos.get(k)) for k in ("x","z")):
        return []
    def distance(p):
        return math.hypot(pos["x"] - p["x"], pos["z"] - p["z"])
    ponds = (p for p in graph.pois.values() if p.get("prefab") == "pond"
             and number(p.get("x")) and number(p.get("z")) and distance(p) <= 140)
    hints = []
    for p in sorted(ponds, key=distance):
        gx, gz = cell_at(p["x"], p["z"])
        shore = []
        for x in range(gx-2, gx+3):
            for z in range(gz-2, gz+3):
                if not graph.cells.get((x, z), {}).get("land"):
                    continue
                if 3 <= math.hypot(x*CELL - p["x"], z*CELL - p["z"]) <= 6:
                    shore.append({"x": x*CELL, "z": z*CELL})
        if shore:
            hints.append(dict(prefab="pond", world_id=world, id=p["id"], x=p["x"], z=p["z"],
                              approach=min(shore, key=distance)))
            if len(hints) >= limit:
                break
    return hints
