"""Last daylight at a known camp. Never equate a landmark with a lit fire."""
from uuid import uuid4

from team_capabilities.combat.buddy_hunts import dist, RATIONS
from team_capabilities.perception.buddy_household import _valid, inventory_room, transfer_busy
from team_capabilities.survival.buddy_evening import LIGHTS, torch_reserve, spare_torch
from team_capabilities.planning.food_handoff import HANDOFF_DISTANCE


def hearth(o):
    places = o.get("places") or {}
    home = places.get("home") or {}
    pos = (o.get("buddy") or {}).get("position")
    return min((p for p in places.get("buildings") or ()
                if p.get("prefab") == "firepit" and p.get("id")
                and p.get("status") in ("observed", "unconfirmed", "known")
                and dist(p, home) <= 14 and dist(p, pos) < float("inf")),
               key=lambda p: dist(p, pos), default=None)


def dusk_margin(o):
    """Reserve a walk back plus time for detours and refuelling."""
    w = o.get("world") or {}
    left = w.get("seconds_until_next_phase")
    if w.get("phase") != "dusk" or not _valid(left) or left < 0:
        return
    pit = hearth(o)
    if not pit:
        return
    distance = dist((o.get("buddy") or {}).get("position"), pit)
    portable = torch_reserve(o) * 75
    if any(g.get("prefab") in LIGHTS - {"torch"} and g.get("usable")
           and g.get("fuel_percent") != 0 for g in o.get("equipment") or ()):
        return
    reserve = distance / 3 + 20
    if portable >= reserve:
        return
    return pit, distance, left - reserve


def avoid_light_search(o):
    # A blind search may spend the full budget in the wrong direction.
    # Continue to permit local, visible ingredients and crafting.
    margin = dusk_margin(o)
    return bool(margin and (margin[1] <= 14 or margin[2] <= 60))


def dusk_hint(row):
    o = row.get("observation") or {}
    margin = dusk_margin(o)
    if margin:
        pit, distance, spare = margin
        return {"营地火坑": pit["id"], "距离": round(distance, 1), "扣返程添柴后余秒": round(spare),
                "建议": "随身灯火余量不足。能做火把先做，近处能捡才补材料。带着晚餐食材先返营，"
                        "到火坑核实火势，必要时添柴。近身交接后核对入包，别为缺草离开火边。"}


def _handoff(rows, slot, restricted):
    """Finish one verified recipe, one nearby delivery at a time."""
    from team_capabilities.food.buddy_kitchen import _free, meal_plan
    from team_capabilities.survival.buddy_ration20 import _idle
    from team_capabilities.perception.buddy_household import _counts

    row = rows[slot]
    o = row["observation"]
    b = o["buddy"]
    w = o["world"]["world_id"]
    hh = row["household"]
    own = hh["members"][slot]
    if ("give_buddy" in restricted or "give_buddy" not in o.get("capabilities", ())
            or not _valid(b.get("health")) or not _valid(b.get("health_max"))
            or b["health"] <= .45*b["health_max"] or b["hunger"] <= .45*b["hunger_max"]):
        return
    free = _free(o, own, personal=True) - _counts(own.get("keep"))
    for dest, peer in rows.items():
        obs = peer.get("observation") or {}
        actor = obs.get("buddy") or {}
        if (dest == slot or actor.get("prefab") != "wathgrithr" or not actor.get("in_light")
                or dist(actor.get("position"), b.get("position")) > HANDOFF_DISTANCE
                or not _idle(peer, dest, w, alongside_refuel=True)
                or actor["hunger"] > .20*actor["hunger_max"]
                or any((actor.get("inventory") or {}).get(p) for p in RATIONS)):
            continue
        if ("eat" not in (obs.get("capabilities") or ())
                or (peer.get("interaction") or {}).get("messages")
                or not any(f.get("lit") and not f.get("is_cold")
                           and f.get("prefab") in ("campfire", "firepit")
                           and _valid(f.get("distance")) and 0 <= f["distance"] <= 3
                           for f in (obs.get("refueling") or {}).get("targets") or ())):
            continue
        plan = meal_plan(peer, (), supply=free, supper=True)
        if not plan or plan[0]["product"] != "meatballs" or len(plan[1]) != 1:
            continue
        product, count = next(iter(plan[1].items()))
        if (product in {"monstermeat", "berries", "berries_juicy", "ice", "carrot"}
                and inventory_room(actor, product)):
            return dict(type="give_buddy", target_buddy_id=dest, prefab=product, count=count)


def _return_instead(row, tasks, caps):
    """Replace only a lone, already deferred excursion with a confirmed camp option."""
    active = [t for t in tasks if t.get("status") not in ("done","expired","failed","cancelled","canceled")]
    if len(active) != 1 or "visit_building" not in caps:
        return
    job = active[0]
    goal = job.get("target") or {}
    reason = job.get("blocked_reason")
    if (job.get("status") != "blocked" or not job.get("id") or goal.get("type")!="move_to"
            or reason not in ("outbound_route_review","repeated_enemy_targeting")
            or any(job.get(k) for k in ("at","start_at","deadline","depends_on","team_depends_on","depends_on_team"))
            or (row.get("current_task_board") or {}).get("residence_constraint")):
        return
    o = row["observation"]
    b = o.get("buddy") or {}
    pit = hearth(o)
    pos = b.get("position")
    if not pit or pit.get("arrived") or not all(_valid(goal.get(k)) for k in ("x","z")):
        return
    distance = dist(pos,pit)
    if distance <= 4 or dist(goal,pit) <= max(20,distance+2):
        return
    # A torch buys light, not food. Recheck available food on this frame,
    # rather than cancelling a newly provisioned trip based on an old report.
    from team_capabilities.perception.buddy_household import personal_food
    food = personal_food(o)
    if not _valid(food.get("total")) or food.get("ready",0)>0:
        return
    from common.task_timing import trip_budget
    budget = trip_budget(dist(pos,goal), dist(goal,pit), distance, food["hunger"], food["ready"],
                         o["world"].get("seconds_until_next_phase"), dusk=True)
    if not (reason=="repeated_enemy_targeting" or budget["tight"] or budget["late"]):
        return
    return dict(goal=row["interaction"].get("goal") or "自主生存", cancel_task_ids=[job["id"]],
                tasks=[dict(id="evening_"+uuid4().hex[:12], title="放弃受阻远行，回营复查火坑和晚餐",
                            priority=1, focus=True, target=dict(type="visit_building",building_id=pit["id"]))])


def evening_step(rows, slot, restricted):
    """One bounded autonomous safety step. Do not cancel player or productive jobs."""
    from team_capabilities.survival.buddy_ration20 import _idle
    from team_capabilities.camp.buddy_foundation import survival_goal
    from team_capabilities.survival.buddy_evening import spectator
    from team_capabilities.perception.safety import danger
    from team_capabilities.camp.buddy_supply import camp_work_risk

    row = rows[slot]
    o = row.get("observation") or {}
    w, b = o.get("world") or {}, o.get("buddy") or {}
    board = row.get("current_task_board") or {}
    tasks = board.get("tasks") or ()
    if (w.get("phase") != "dusk" or not o.get("bound") or not row.get("ready")
            or row.get("paused") or row.get("active_task_id") or b.get("dead")
            or (o.get("action") or {}).get("status") == "running" or not survival_goal(row)
            or not spectator(row) or (row.get("interaction") or {}).get("instruction")
            or danger(o) or camp_work_risk(row) or not w.get("world_id")
            or (row.get("household") or {}).get("world_id") != w["world_id"]
            or transfer_busy(row["household"], slot)):
        return
    caps = set(o.get("capabilities") or ()) - set(restricted)
    alternative = _return_instead(row,tasks,caps)
    if alternative:
        return alternative
    cancel = []
    for task in tasks:
        if task.get("status") in ("done", "expired", "failed", "cancelled"):
            continue
        t = task.get("target") or {}
        if (task.get("id", "").startswith("0_snack_") and task.get("status") == "blocked"
                and t.get("type") == "inventory" and t.get("prefab") in ("cutgrass","twigs")
                and t.get("allow_search") is True):
            cancel.append(task["id"])
        elif not (task.get("status") == "scheduled" and t.get("type") == "refuel"):
            return
    target = None
    margin = dusk_margin(o)
    if margin:
        pit, distance, spare = margin
        if "inventory" not in restricted and "craft" in caps:
            target = spare_torch(row, daytime=True)
        if (not target and not pit.get("arrived") and distance > 4 and "visit_building" in caps
                and (spare <= 60 or (b.get("inventory") or {}).get("monstermeat"))
                and (b.get("inventory", {}).get("log") or any(
                    f.get("lit") and f.get("building_id") == pit["id"]
                    for peer in rows.values() if ((peer.get("observation") or {}).get("world") or {}).get("world_id")==w["world_id"]
                    for f in ((peer["observation"].get("refueling") or {}).get("targets") or ())))):
            target = dict(type="visit_building", building_id=pit["id"])
    if not target and _idle(row,slot,w["world_id"],alongside_refuel=True):
        target = _handoff(rows,slot,restricted)
    if not target or any(t.get("target") == target and t.get("status") != "done" for t in tasks):
        return
    return dict(goal=row["interaction"].get("goal") or "自主生存", cancel_task_ids=cancel,
                tasks=[dict(id="evening_"+uuid4().hex[:12], title="黄昏备餐与照明",
                            priority=1, focus=True, target=target)])
