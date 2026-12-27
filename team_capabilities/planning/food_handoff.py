"""Autonomous food sharing is opportunistic. Never use dialogue as task intent."""
import re

from team_capabilities.combat.buddy_hunts import RATIONS, dist
from team_capabilities.perception.buddy_household import _qty, _valid

# Matches the native GIVE distance used by the camp pantry.
HANDOFF_DISTANCE = 3
_RESCUE = re.compile(r"送肉|接肉|取肉交接|接应送餐|送蛙腿|送口粮|送餐|送饭|送食|会合取肉|送肉食补给|救饥|(?:meat|food|leg|ration)[_ -]?(?:rescue|meet|delivery|handoff)|rescue[_ -]?(?:meat|food|leg|frog|ration)", re.I)


def busy_for_sharing(row):
    return (row.get("active_task_id") or row.get("paused") or row.get("ready") is False or
            (row.get("interaction") or {}).get("instruction") or
            ((row.get("observation") or {}).get("action") or {}).get("status") == "running" or
            any(t.get("status") not in {"done", "cancelled", "expired", "failed"}
                for t in (row.get("current_task_board") or {}).get("tasks") or ()))


def _urgent_kept_ration(actor, dest, account, target):
    """Release one travel ration for a starving guard, never a task reservation."""
    item = target["prefab"]
    return (target.get("target_buddy_id") == "buddy4" and dest.get("prefab") == "wathgrithr"
            and actor.get("prefab") != "wathgrithr"
            and _qty((account.get("keep") or {}).get(item)) > 0
            and _qty((actor.get("inventory") or {}).get(item)) > _qty((account.get("reserved") or {}).get(item))
            and all(_valid(b.get(key)) and _valid(b.get(key + "_max")) and b[key + "_max"] > 0
                    for b, key in ((dest, "hunger"), (actor, "hunger"), (actor, "health")))
            and 0 <= dest["hunger"] <= .20 * dest["hunger_max"]
            and actor["hunger"] > .50 * actor["hunger_max"]
            and actor["health"] > .45 * actor["health_max"])


def check_sharing(plan, slot, members):
    """Reject a food chase before accepting the board. Ignore reply text completely."""
    row = members[slot]
    control = row.get("interaction") or {}
    if control.get("mode") != "autonomous" or control.get("instruction") or control.get("messages"):
        return
    obs = row.get("observation") or {}
    actor = obs.get("buddy") or {}
    pos = actor.get("position")
    world = (obs.get("world") or {}).get("world_id")
    tasks = plan.get("tasks") or ()
    for task in tasks:
        target = task.get("target") or {}
        kind = target.get("type")
        # Never force an actor off a real job, even if the model labels a gift urgent.
        if kind == "give_buddy" and target.get("prefab") in RATIONS:
            peer = members.get(target.get("target_buddy_id")) or {}
            other = peer.get("observation") or {}
            dest = other.get("buddy") or {}
            account = (((row.get("household") or {}).get("members") or {}).get(slot) or {})
            item = target["prefab"]
            if (not world or world != (other.get("world") or {}).get("world_id")
                    or not account.get("verified")
                    or not ((account.get("available") or {}).get(item)
                            or _urgent_kept_ration(actor, dest, account, target))
                    or not (actor.get("inventory") or {}).get(item) or target.get("count", 1) != 1
                    or not other.get("bound") or dest.get("dead") or busy_for_sharing(peer) or busy_for_sharing(row)
                    or dist(pos, dest.get("position")) > HANDOFF_DISTANCE
                    or len(tasks) != 1 or plan.get("cancel_task_ids")):
                raise ValueError("No food courier trips. Continue personal work. Share spare food only when already together and idle.")
        if kind not in {"move_to", "follow", "return_home", "stay_home", "inventory", "receive_item"}:
            continue
        label = str(task.get("id", "")) + " " + str(task.get("title", ""))
        if _RESCUE.search(label) and not target.get("pickup_guid"):
            raise ValueError("Do not schedule a food rendezvous or wait for a delivery. Use local food or hunt independently.")
        if kind != "move_to":
            continue
        # A bare coordinate may be a peer's stale position. Protect real work
        # at a resource, a camp or a hunting site from this proximity check.
        home = (obs.get("places") or {}).get("home") or row.get("camp_portal")
        if dist(target, home) <= 8:
            continue
        hh = row.get("household") or {}
        if any(dist(target, p) <= 4 for key in ("hunt_marks", "gold_sites") for p in hh.get(key) or ()):
            continue
        for key, peer in members.items():
            other = peer.get("observation") or {}
            if key == slot or not world or world != (other.get("world") or {}).get("world_id"):
                continue
            buddy = other.get("buddy") or {}
            if dist(target, buddy.get("position")) > HANDOFF_DISTANCE:
                continue
            guard, donor = (actor, buddy) if actor.get("prefab") == "wathgrithr" else (buddy, actor)
            if (guard.get("prefab") == "wathgrithr" and guard.get("hunger_max")
                    and (guard.get("hunger") or 0) <= .5 * guard["hunger_max"]
                    and not any((guard.get("inventory") or {}).get(p) for p in RATIONS)
                    and any((donor.get("inventory") or {}).get(p) for p in RATIONS)):
                raise ValueError("Do not navigate to another actor for food. Continue independent hunting or gathering.")
