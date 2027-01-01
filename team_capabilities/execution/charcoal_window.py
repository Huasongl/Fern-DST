"""One optional planning turn during a burn. Never grant ignition permission."""
from team_capabilities.combat.buddy_hunts import dist, point
from team_capabilities.execution.buddy_action_validator import ignition_options
from team_capabilities.perception.safety import immediate_risk


def clear_route(start, end, fires):
    if not point(start) or not point(end) or not all(map(point, fires)):
        return False
    dx, dz = end["x"] - start["x"], end["z"] - start["z"]
    for fire in fires:
        dot = (fire["x"] - start["x"]) * dx + (fire["z"] - start["z"]) * dz
        t = max(0, min(1, dot / (dx*dx + dz*dz or 1)))
        if dist(fire, {"x": start["x"] + t*dx, "z": start["z"] + t*dz}) < 6:
            return False
    return True


def opportunity(row, restricted):
    obs = row.get("observation") or {}
    board = row.get("current_task_board") or {}
    control = row.get("interaction") or {}
    if (not row.get("ready") or row.get("paused") or row.get("active_task_id")
            or not control.get("enabled") or control.get("mode") != "autonomous"
            or control.get("instruction") or control.get("messages") or board.get("residence_constraint")
            or row.get("review_reason") not in (None, "", "autonomous_waiting")
            or (obs.get("action") or {}).get("status") == "running"):
        return
    live = [t["target"] for t in board.get("tasks") or () if t.get("status") in ("ready","in_progress")]
    if not live or any(t.get("type") != "inventory" or t.get("prefab") != "charcoal" for t in live):
        return
    world = obs.get("world") or {}
    if (world.get("phase") != "day" or world.get("israining") or world.get("raining")
            or immediate_risk(obs) or any(e.get("hostile") for e in obs.get("enemies") or ())):
        return
    trees = (obs.get("camp_work") or {}).get("trees") or ()
    fires = [r for r in trees if r.get("status") == "burning"]
    if (not fires or not all(r.get("guid") for r in fires)
            or any(t.get("status") in ("burnt", "burned") for t in trees)
            or any("charcoal" in (w.get("products") or ()) for w in obs.get("work_targets") or ())
            or any(r.get("product") == "charcoal" for r in obs.get("nearby") or ())):
        return
    pos = (obs.get("buddy") or {}).get("position")
    def reachable(r):
        return dist(pos, r) <= 14 and clear_route(pos, r, fires)
    ids, torch = ignition_options(obs)
    next_trees = [r["guid"] for r in trees if torch and "ignite_tree" not in restricted
                  and r.get("guid") in ids and reachable(r) and all(dist(r, f) >= 10 for f in fires)]
    nearby = [r for r in obs.get("nearby") or () if r.get("kind") in ("pickup","pick")
              and r.get("can_take") is not False and not r.get("unsafe_reason")
              and r.get("product") in ("cutgrass","twigs","seeds","flint","log","berries","berries_juicy")
              and r.get("guid") and reachable(r)]
    errands = [(r["product"],r["guid"]) for r in sorted(nearby,key=lambda x: dist(pos,x))[:3]]
    if next_trees or errands:
        return tuple(sorted(f["guid"] for f in fires)), {"远离火点的树":next_trees, "顺路可复查":errands}
