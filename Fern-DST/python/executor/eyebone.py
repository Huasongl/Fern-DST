"""A short, interruptible detour for Chester's eye bone. No replacement task board."""
import math

from common.gather_chain import autumn_night_mobile
from common.task_timing import number

BONE = "chester_eyebone"


def ground_bone(row):
    return (row.get("kind") == "pickup" and row.get("product") == row.get("prefab") == BONE
            and type(row.get("guid")) is int and row["guid"] > 0
            and all(number(row.get(k)) for k in ("x", "z"))
            and not any(row.get(k) for k in ("container_guid", "private", "owner", "owner_guid", "reserved")))


def _routine(board):
    if board.get("residence_constraint"):
        return False
    for task in board.get("tasks") or ():
        if task.get("status") in ("done", "failed", "expired", "cancelled"):
            continue
        t = task.get("target") or {}
        if (t.get("type") not in ("inventory", "explore", "move_to")
                or t.get("pickup_guid") or t.get("prefab") in (BONE, "torch", "abigail_flower")
                or task.get("title") in ("个人照明", "营地照明", "就近取暖", "回收遗物", "备火把材料")
                or any(task.get(k) for k in ("at", "deadline", "team_depends_on", "depends_on_team"))):
            return False
    return True


class EyeboneTrail:
    def __init__(self):
        self.key = self.mark = None
        self.retry = self.legs = 0

    def observe(self, o, session, masked=None):
        w, b = o.get("world") or {}, o.get("buddy") or {}
        key = (session, w.get("world_id"), b.get("guid"))
        if self.key != key:
            self.key, self.mark = key, None
            self.retry = self.legs = 0
        if not key[1] or (b.get("inventory") or {}).get(BONE):
            self.mark = None
            return
        # A full pack makes can_take false. Still remember the sighting.
        row = next((r for r in o.get("nearby") or () if ground_bone(r)), masked)
        if row:
            self.mark = {k:row[k] for k in ("guid", "x", "z")}
            self.legs = 0
        elif self.mark and o.get("resources_complete") is True:
            pos = b.get("position") or {}
            if (all(number(pos.get(k)) for k in ("x","z"))
                    and math.hypot(pos["x"]-self.mark["x"], pos["z"]-self.mark["z"]) <= 8):
                self.mark = None

    def step(self, o, board, search, now, exposed):
        m = self.mark
        if not m or now < self.retry or not _routine(board):
            return
        b, w = o["buddy"], o["world"]
        pos, caps = b.get("position") or {}, o.get("capabilities") or ()
        slots, left = b.get("free_slots"), w.get("seconds_until_next_phase")
        if ("collect" not in caps or type(slots) is not int or slots < 1
                or not all(number(pos.get(k)) for k in ("x","z"))
                or not number(left) or left < 12 or b["hunger"] <= .4*b["hunger_max"]
                or (b.get("health") or 0) < 40 or (b.get("sanity") or 0) < .35*(b.get("sanity_max") or 0)
                or m["guid"] in (o.get("_team_claimed_guids") or ())
                or BONE in (o.get("_team_claimed_products") or ()) or BONE in (o.get("_unsafe_products") or ())
                or (w["phase"] == "night" and not autumn_night_mobile(o))
                or (w["phase"] == "dusk" and left < 30)):
            return
        d = math.hypot(pos["x"]-m["x"], pos["z"]-m["z"])
        visible = next((r for r in o.get("nearby") or () if r.get("guid") == m["guid"]), None)
        if m["guid"] in exposed(dict(o, nearby=[m], work_targets=[])):
            return
        if visible:
            if (not ground_bone(visible) or visible.get("can_take") is not True
                    or d > (6 if w["phase"] == "night" else 15)
                    or search.shore_check(m["x"], m["z"])):
                return
            self.retry = now + 20
            return "collect", {"target_guid":m["guid"]}
        # One short return trip on connected land. An old GUID never authorizes a pickup.
        if (self.legs >= 2 or w["phase"] != "day" or left < 60 or "search" not in caps
                or not 12 < d <= 45 or b["hunger"] < .55*b["hunger_max"]):
            return
        point = search.select_waypoint(m["x"], m["z"], o, connected_only=True)
        if (not point or math.hypot(point["x"]-m["x"], point["z"]-m["z"]) >= d-1
                or m["guid"] in exposed(dict(o, nearby=[dict(m, x=point["x"], z=point["z"])], work_targets=[]))):
            return
        self.legs += 1
        self.retry = now + 2
        return "search", dict(point_id=point["id"], x=point["x"], z=point["z"],
                              products=[BONE], timeout_seconds=8)
