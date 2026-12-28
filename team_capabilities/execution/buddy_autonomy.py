"""Decide who may initiate work. Never manufacture an action or a game receipt."""
from team_capabilities.perception.safety import immediate_risk, _number


def owner(row, *, answer_ready=False):
    """Classify current work before the dispatcher reserves an AI decision."""
    c = row.get("interaction") or {}
    o = row.get("observation") or {}
    if c.get("instruction") or c.get("messages"):
        return "player"
    if not c.get("enabled") or c.get("mode") != "autonomous" or not row.get("ready"):
        return "local"
    if immediate_risk(o) or row.get("review_reason") in ("return_at_risk", "return_deadline_missed"):
        return "survival"
    if answer_ready:
        return "model"
    board = row.get("current_task_board") or {}
    if (row.get("review_reason") or board.get("residence_constraint")
            or any(t.get("status")=="blocked" for t in board.get("tasks") or ())):
        return "local"
    for task in board.get("tasks") or ():
        if task.get("status") not in ("ready", "in_progress"):
            continue
        if task.get("id","").startswith(("0_snack_", "bulk_", "0_camp_")):
            continue
        if (task.get("target") or {}).get("type") not in (None, "stay", "stay_home", "follow"):
            return "executor"
    return "local"


def needs_review(row, previous, now, *, queued=False):
    """One planning turn at a blocked branch, never a wait for inference."""
    o = row.get("observation") or {}
    if previous and previous[0] == row.get("intent_version") and now < previous[1]:
        return False
    if (row.get("active_task_id") or (o.get("action") or {}).get("status") == "running"
            or not queued and row.get("review_reason") not in ("search_or_prerequisite_blocked", "autonomous_waiting")):
        return False
    board = row.get("current_task_board") or {}
    return not any(t.get("status") in ("ready","in_progress")
                   and (t.get("target") or {}).get("type") != "stay" for t in board.get("tasks") or ())


def decision_point(row):
    """A new plan belongs to the actor. Never replan in the middle of a step."""
    o = row.get("observation") or {}
    board = row.get("current_task_board") or {}
    return (not row.get("paused") and not row.get("active_task_id") and not board.get("residence_constraint")
            and not (o.get("buddy") or {}).get("dead") and (o.get("action") or {}).get("status")!="running"
            and not any(t.get("status") in {"ready","in_progress","scheduled","blocked"}
                        for t in board.get("tasks") or ()))


def urgent_window(row):
    """Allow safety checks without advancing ordinary local search counters."""
    o = row.get("observation") or {}
    b, w = o.get("buddy") or {}, o.get("world") or {}
    return bool(immediate_risk(o) or w.get("phase")=="night"
                or w.get("phase")=="dusk" and (w.get("seconds_until_next_phase") or 0)<=50
                or _number(b.get("temperature")) and b["temperature"]<=10)


def urgent_intervention(row, title, target, members=None):
    """Distinguish immediate relief from a new expedition triggered by a low stat."""
    o = row.get("observation") or {}
    b, w = o.get("buddy") or {}, o.get("world") or {}
    kind = target.get("type")
    if title=="营地补给" and kind=="give_buddy":
        from team_capabilities.combat.buddy_hunts import dist, RATIONS
        recipient = (members or {}).get(target.get("target_buddy_id")) or {}
        peer = (recipient.get("observation") or {}).get("buddy") or {}
        return bool(target.get("prefab") in RATIONS and peer.get("hunger_max")
                    and _number(peer.get("hunger")) and peer["hunger"]<=.2*peer["hunger_max"]
                    and dist(b.get("position"),peer.get("position"))<=3)
    night = w.get("phase")=="night" or (w.get("phase")=="dusk" and (w.get("seconds_until_next_phase") or 0)<=50)
    if night and (title in {"个人照明","营地照明","备好火把","备火把材料"}
                  or kind=="refuel" or target.get("prefab") in {"torch","campfire","firepit"}):
        return True
    if kind=="thermal_comfort" or title=="就近取暖":
        return bool(b.get("freezing") or b.get("overheating")
                    or _number(b.get("temperature")) and b["temperature"]<=10)
    if not immediate_risk(o):
        return False
    if kind in {"eat","cook_meal","heal","use_healing_item"}:
        return True
    if kind=="inventory" and target.get("pickup_guid"):
        from team_capabilities.combat.buddy_hunts import RATIONS
        return target.get("prefab") in (*RATIONS,"berries","berries_juicy","carrot")
    return False


def site_safe(o):
    """Short work on site. Never apply this test to travel, combat or remote builds."""
    if immediate_risk(o) or (o.get("perception") or {}).get("hazards"):
        return False
    for e in o.get("enemies") or ():
        if e.get("targeting_owner") or e.get("hostile") is not False:
            return False
    return True


def camp_window(row, center):
    """A short, stationary job can use a wider window than a new expedition."""
    from team_capabilities.camp.buddy_foundation import _distance
    o = row.get("observation") or {}
    b, w = o.get("buddy") or {}, o.get("world") or {}
    left = w.get("seconds_until_next_phase")
    return bool(w.get("phase") in ("day", "dusk") and _number(left) and left >= 12
                and _distance(b.get("position"), center) <= 8 and site_safe(o)
                and _number(b.get("health")) and b["health"] >= 30)


def team_facts(rows):
    """Compact physical facts for the planner, independent of advisory role rankings."""
    from team_capabilities.perception.buddy_household import _counts
    from team_capabilities.camp.buddy_foundation import _distance
    from team_capabilities.combat.buddy_hunts import RATIONS
    result = {}
    for slot, row in rows.items():
        o = row.get("observation") or {}
        b = o.get("buddy") or {}
        if not o.get("bound") or not b or b.get("dead") or o.get("is_self") or row.get("is_self"):
            continue
        bag = _counts(b.get("inventory"))
        center = (o.get("places") or {}).get("home") or row.get("camp_portal")
        result[slot] = dict(近营=_distance(b.get("position"), center) <= 8,
                            持有金木石=[bag[p] for p in ("goldnugget","log","rocks")],
                            肉食库存=sum(bag[p] for p in RATIONS),
                            紧急=immediate_risk(o))
    return result
