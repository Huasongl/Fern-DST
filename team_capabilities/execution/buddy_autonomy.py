"""Decide who may initiate work. Never manufacture an action or a game receipt."""
from team_capabilities.perception.safety import immediate_risk, _number


def owner(row, *, answer_ready=False):
    """Only protect executable work. A pending request never blocks idle local work."""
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


def needs_review(row, previous, now):
    """One planning turn at a blocked branch, never a wait for inference."""
    o = row.get("observation") or {}
    if previous and previous[0] == row.get("intent_version") and now < previous[1]:
        return False
    if (row.get("active_task_id") or (o.get("action") or {}).get("status") == "running"
            or row.get("review_reason") not in ("search_or_prerequisite_blocked", "autonomous_waiting")):
        return False
    board = row.get("current_task_board") or {}
    return not any(t.get("status") in ("ready","in_progress")
                   and (t.get("target") or {}).get("type") != "stay" for t in board.get("tasks") or ())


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
