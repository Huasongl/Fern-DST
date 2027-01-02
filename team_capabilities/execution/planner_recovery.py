"""One survival action from a fresh observation after consecutive planning failures."""
from queue import Empty, SimpleQueue
from uuid import uuid4

from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.combat.buddy_hunts import dist
from team_capabilities.execution.independent_turns import generation
from team_capabilities.perception.buddy_household import transfer_busy
from team_capabilities.perception.safety import danger, by_fire
from team_capabilities.survival.dusk_camp import hearth


class PlanningRecovery:
    def __init__(self):
        self.results = SimpleQueue()
        self.failures = {}
        self.scouted = {}

    def accepted(self, slot, row, board):
        self.failures.pop(slot, None)
        # A replaced board changes version but doesn't end a model outage.
        if board["tasks"][0]["target"]["type"] == "explore":
            self.scouted[slot] = generation(row)[:-1]

    def board_for(self, slot, row, restricted):
        if slot in self.scouted:
            restricted = set(restricted) | {"explore"}
        return survival_board(row, slot, restricted)

    def record(self, snapshot, requested, cancel, failed):
        # Called on planner threads. Don't retain prompts or whole game snapshots.
        for slot in requested:
            self.results.put((slot, generation(snapshot["members"][slot]), cancel, failed))

    def refresh(self, rows):
        # Only the dispatcher mutates the streaks. Never carry a failure into a
        # new life, task board, user command, world or successful planning turn.
        keys = {slot: generation(row) for slot, row in rows.items()}
        self.scouted = {s: key for s, key in self.scouted.items() if s in keys and keys[s][:-1] == key}
        self.failures = {s: v for s, v in self.failures.items() if keys.get(s) == v[0]}
        while True:
            try:
                slot, key, cancel, failed = self.results.get_nowait()
            except Empty:
                break
            if keys.get(slot) != key or (cancel is not None and cancel.is_set()):
                continue
            if failed:
                self.failures[slot] = (key, self.failures.get(slot, (key, 0))[1] + 1)
            else:
                self.failures.pop(slot, None)
                self.scouted.pop(slot, None)
        return {s for s, (_, count) in self.failures.items() if count >= 2}


def survival_board(row, slot, restricted):
    from team_capabilities.execution.buddy_forage import choose, num

    o = row.get("observation") or {}
    b, w = o.get("buddy") or {}, o.get("world") or {}
    board = row.get("current_task_board") or {}
    hh = row.get("household") or {}
    if (not survival_goal(row) or (row.get("interaction") or {}).get("instruction")
            or row.get("paused") or not row.get("ready") or not row.get("version")
            or row.get("is_self") or o.get("is_self") or not o.get("bound")
            or o.get("buddy_id") != slot or not w.get("world_id") or b.get("dead")
            or row.get("active_task_id") or (o.get("action") or {}).get("status") == "running"
            or not num(b.get("hunger")) or not num(b.get("hunger_max")) or b["hunger_max"] <= 0
            or not 0 <= b["hunger"] <= .25 * b["hunger_max"]
            or danger(o) or o.get("guarding") or transfer_busy(hh, slot)):
        return
    tasks = board.get("tasks") or ()
    cancel = []
    for t in tasks:
        if t.get("status") in ("done", "expired", "failed", "cancelled"):
            continue
        # Never displace a delivery, scheduled job, dependency or active action.
        if (t.get("status") != "blocked" or (t.get("target") or {}).get("type") != "equip"
                or not (t.get("blocked_reason") or "").startswith("action_failed:")
                or any(t.get(k) for k in ("at", "deadline", "start_at", "end_at",
                                           "team_depends_on", "depends_on_team"))
                or any(t["id"] in (other.get("depends_on") or ()) for other in tasks)):
            return
        cancel.append(t["id"])

    phase = w.get("phase")
    if phase not in ("day", "dusk") and not (phase == "night" and (b.get("in_light") or by_fire(o))):
        return
    left = w.get("seconds_until_next_phase") or 0
    travel = phase in ("day", "dusk") and left >= 20
    caps = set(o.get("capabilities") or ()) - set(restricted)
    if "eat" not in caps:
        return
    skip = set(row.get("unsafe_products") or ())
    reserved = ((hh.get("members") or {}).get(slot) or {}).get("reserved") or {}
    skip.update(p for p, n in reserved.items() if n)
    safe = dict(o, foods=[f for f in o.get("foods") or () if f.get("prefab") not in skip])
    target = choose(safe, [], False, allow_forage=travel and "collect" in caps, skip_pick=skip)
    if not target and travel and not (o.get("perception") or {}).get("hazards"):
        pit = hearth(o)
        if pit and "visit_building" in caps and not pit.get("arrived"):
            distance = dist(pit, b.get("position"))
            if 5 < distance <= 150 and left > distance / 3 + 15:
                target = dict(type="visit_building", building_id=pit["id"])
        home = (o.get("places") or {}).get("home") or {}
        if not target and "home" in caps and home.get("id") and not home.get("arrived"):
            distance = dist(home, b.get("position"))
            if 5 < distance <= 150 and left > distance / 3 + 15:
                target = dict(type="return_home", home_id=home["id"])
        # A short daylight search only, never an open-ended expedition.
        if (not target and phase == "day" and left >= 60 and {"search", "collect"} <= caps
                and (o.get("perception") or {}).get("points")):
            if b.get("prefab") == "wathgrithr":
                target = dict(type="explore", cells=4, stop_on_products=[
                    "smallmeat", "meat", "froglegs", "drumstick", "cookedmeat", "cookedsmallmeat"])
            else:
                target = choose(safe, [], True, skip_pick=skip, skip_search=skip)
    if (not target or target["type"] in restricted
            or any(t.get("target") == target and t.get("status") in ("failed", "expired") for t in tasks)):
        return
    task = dict(id="0_snack_"+uuid4().hex[:12], title="自主补给", priority=1, focus=True, target=target)
    if target["type"] == "explore":
        task.update(search_budget_distance=24, search_budget_seconds=10)
    return dict(goal=row["interaction"].get("goal") or board.get("goal"), cancel_task_ids=cancel,
                tasks=[task])
