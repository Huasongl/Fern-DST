"""A bounded, read-only view of observed ponds for the local planner."""
import math

from common.task_timing import number
from executor.world_graph import CELL, cell_at


def gold_regions(graph, observed, limit=4):
    """Previously observed gold regions. No GUID or claim that ore remains."""
    world = (observed.get("world") or {}).get("world_id")
    pos = (observed.get("buddy") or {}).get("position") or {}
    if not world or world != getattr(graph, "world_id", None) or not all(number(pos.get(k)) for k in ("x","z")):
        return []
    hints = []
    for name, node in getattr(graph, "nodes", {}).items():
        if "goldnugget" not in node["products"] or not node["cells"]:
            continue
        cx, cz = (node[k] / len(node["cells"]) for k in ("sum_x","sum_z"))
        # Stable target on surveyed land, not a constantly moving nearest edge.
        candidates = (p for p in node["cells"] if graph.cells.get(p, {}).get("land")
                      and graph.cells[p].get("node_id") == name)
        cell = min(candidates, key=lambda p: ((p[0]*CELL-cx)**2+(p[1]*CELL-cz)**2,p), default=None)
        if cell:
            hints.append(dict(world_id=world, x=cell[0]*CELL, z=cell[1]*CELL))
    return sorted(hints, key=lambda p: math.hypot(pos["x"]-p["x"],pos["z"]-p["z"]))[:limit]


def hunting_regions(graph, observed, limit=8):
    """A few distinct scouting points on surveyed land. No presumed nest or enemy."""
    world = (observed.get("world") or {}).get("world_id")
    pos = (observed.get("buddy") or {}).get("position") or {}
    if not world or world != getattr(graph, "world_id", None) or not all(number(pos.get(k)) for k in ("x","z")):
        return []
    hints = []
    for name, node in getattr(graph, "nodes", {}).items():
        room = node.get("room_type")
        if room not in ("Rocky", "BGRocky"):
            continue
        cells = [p for p in node["cells"] if graph.cells.get(p, {}).get("land")
                 and graph.cells[p].get("node_id") == name]
        # Keep an anchor and sample the perimeter, even if gold is already mined.
        chosen = []
        for x,z in sorted(cells):
            if any(math.hypot(x*CELL-p["x"], z*CELL-p["z"]) < 24 for p in chosen):
                continue
            chosen.append(dict(world_id=world, x=x*CELL, z=z*CELL, kind=room))
            if len(chosen) == 3:
                break
        hints.extend(chosen)
    return sorted(hints, key=lambda p: (p["kind"]!="Rocky", math.hypot(pos["x"]-p["x"],pos["z"]-p["z"])))[:limit]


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
    world_state = observed.get("world") or {}
    day, fraction = world_state.get("day"), world_state.get("time")
    now = day + fraction if number(day) and number(fraction) and 0 <= fraction <= 1 else None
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
            hint = dict(prefab="pond", world_id=world, id=p["id"], x=p["x"], z=p["z"],
                        approach=min(shore, key=distance))
            if now is not None and p.get("fish_seen", math.inf) <= now + .001 and now < p.get("fish_due", 0):
                hint.update(fish_left=p["fish_left"], fish_recheck_days=round(p["fish_due"]-now, 6))
            hints.append(hint)
    # Keep nearby empty ponds usable for water and include alternative fishing sites.
    near = hints[:limit]
    return near + [p for p in hints[limit:] if p.get("fish_left") != 0][:sum(p.get("fish_left")==0 for p in near)]
