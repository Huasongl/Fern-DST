"""One farmer, one known shore, one native refill, then return to the field."""
import math
import re

from team_capabilities.camp.buddy_camp import ratios
from team_capabilities.survival.buddy_evening import light
from team_capabilities.camp.buddy_foundation import _distance, _point


def _point_ok(point):
    return _point(point) and max(abs(point["x"]), abs(point["z"])) <= 100000


def _eligible(row, observation):
    interaction = row.get("interaction") or {}
    board = row.get("current_task_board") or {}
    goal = (interaction.get("goal") or board.get("goal") or "").lower()
    return (row.get("ready") and observation.get("bound")
            and not (row.get("is_self") or observation.get("is_self") or row.get("paused"))
            and interaction.get("enabled") and interaction.get("mode") == "autonomous"
            and not (interaction.get("instruction") or interaction.get("messages")
                     or board.get("residence_constraint"))
            and (goal == "survive" or any(w in goal for w in ("生存", "经营", "种植", "过冬", "农田", "种田", "耕种", "种地")))
            and not any(w in goal for w in ("别", "不要", "禁止", "暂停", "停止", "不动", "只跟", "不种", "不出门", "不离开", "不取水")))


def _unsafe(o):
    b = o["buddy"]
    vitals = ratios(o)
    return (o.get("escape") or b.get("freezing") or b.get("overheating")
            or vitals.get("hunger", 0) <= .5 or vitals.get("health", 0) <= .45
            or vitals.get("sanity", 0) <= .45 or (o.get("perception") or {}).get("hazards")
            or any(e.get("targeting_buddy") or e.get("targeting_owner")
                   or e.get("hostile") or e.get("prefab") == "frog"
                   for e in o.get("enemies") or ()))


def _option(farm, op):
    for v in farm.get("options") or ():
        if (isinstance(v, dict) and v.get("action") == "farm_" + op
                and re.fullmatch(op + r"_[0-9]{1,16}", str(v.get("id")))):
            return v


def _move(point):
    return dict(type="move_to", x=point["x"], z=point["z"], arrival_radius=1)


class WaterTrip:
    """Returns a single task target when idle. No direct access to game state.

    Input ponds are prefiltered against the shared map and teammate reservations.
    The controller reserves .pond only while outbound; .active includes the return.
    Local watering jobs remain available on older servers without water_trip.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self._key = None
        self._blocked = {}
        self._retry = 0
        self._origin = None
        self.pond = None

    @property
    def active(self):
        return self._origin is not None

    def _end(self, now, delay):
        self._origin = self.pond = None
        self._retry = now + delay

    def _turn(self, now, failed):
        if failed:
            self._blocked[self.pond["id"]] = now + 120
        self.pond = None
        self._leg_start = now
        self._attempts = 0
        self._last_issue = -math.inf

    def _issue(self, now, target):
        # Suppress repeats across identical snapshots and back off on rejected
        # orders. Navigation itself is handled by the existing waypoint executor.
        if now - self._last_issue < 3:
            return
        self._last_issue = now
        self._attempts += 1
        return target

    def _available(self, p, world, now):
        return (_point_ok(p) and p.get("prefab") == "pond" and isinstance(p.get("id"), str)
                and p["id"] and p.get("world_id", world) == world
                and not (p.get("frozen") or p.get("danger") or p.get("unsafe"))
                and p.get("available") is not False and now >= self._blocked.get(p["id"], 0))

    @staticmethod
    def _candidate(p, pos, remaining, caps):
        bank = p.get("approach")
        distance = _distance(pos, bank)
        return (_point_ok(bank) and 2.5 <= _distance(bank, p) <= 6.5
                and 1 < distance <= 120 and (distance <= 20 or "search" in caps)
                and remaining >= 30 + distance * .75)

    def target(self, slot, row, now, ponds):
        if slot != "buddy2":
            return
        o = row.get("observation") or {}
        b = o.get("buddy") or {}
        w = o.get("world") or {}
        home = (o.get("places") or {}).get("home")
        pos = b.get("position")
        caps = o.get("capabilities") or ()
        if (not w.get("world_id") or not _point_ok(pos) or not _point_ok(home)
                or b.get("dead") or b.get("prefab") not in {"wilson", "wickerbottom"}
                or not _eligible(row, o) or "move" not in caps or "farm_plot" not in caps):
            self.reset()
            return
        key = (w["world_id"], b.get("guid"), home.get("anchor_id"), home["x"], home["z"])
        if key != self._key:
            self.reset()
            self._key = key
        farm = o.get("farm") or {}
        state = farm.get("water_trip")
        remaining = w.get("seconds_until_next_phase") or 0
        daytime = w.get("phase") == "day"
        safe = not _unsafe(o)
        dry_weather = w.get("season") in ("spring", "summer", "autumn") and not w.get("israining")
        candidates = [p for p in (ponds or ()) if self._available(p, w["world_id"], now)]
        if self.active and (now < self._leg_start or now - self._leg_start > 90):
            if self.pond:
                self._turn(now, failed=True)
            else:
                self._end(now, 60)
                return
        if self.pond:
            # A newly observed charged can is proof of supply. Never infer
            # a successful refill from having reached the shore or sent a task.
            if state == "filled":
                self._turn(now, failed=False)
            elif (not safe or not daytime or not dry_weather or not light(o)
                  or not farm.get("empty_can") or state != "empty"
                  or remaining < 10 or not any(p["id"] == self.pond["id"] and _distance(p, self.pond) <= 1
                                             for p in candidates)):
                self._turn(now, failed=True)
        if (not safe or w.get("phase") not in ("day", "dusk")
                or (not daytime and (remaining < 12 or not light(o)))
                or row.get("active_task_id") or (o.get("action") or {}).get("status") == "running"
                or any(t.get("status") not in ("done", "failed", "cancelled", "expired")
                       for t in (row.get("current_task_board") or {}).get("tasks") or ())):
            return
        if not self.active:
            if (now < self._retry or not daytime or not dry_weather or not light(o)
                    or not farm.get("near_home") or not farm.get("empty_can") or state != "empty"
                    or farm.get("hazardous_weed") or (farm.get("dry") or 0) <= 0
                    or _distance(pos, home) > 8 or _option(farm, "fill")):
                return  # nearby refills stay with idle_farm
            self._blocked = {k: v for k, v in self._blocked.items() if v > now}
            valid = (p for p in candidates if self._candidate(p, pos, remaining, caps))
            choice = min(valid, key=lambda p: (_distance(pos, p["approach"]), p["id"]), default=None)
            if not choice:
                return
            self.pond = dict(choice, approach=dict(choice["approach"]))
            self._origin = dict(pos)
            self._leg_start = now
            self._attempts = 0
            self._last_issue = -math.inf
        if self.pond:
            fill = _option(farm, "fill")
            if (fill and fill.get("product") == "pond" and _distance(fill, self.pond) <= 1
                    and _distance(pos, fill) <= 8 and self._attempts < 4):
                return self._issue(now, dict(type="farm_plot", plot_id=fill["id"]))
            if _distance(pos, self.pond["approach"]) > 1 and self._attempts < 2:
                return self._issue(now, _move(self.pond["approach"]))
            self._turn(now, failed=True)
        # Return to the spot where the farmer actually saw the dry plant,
        # even if the pond froze, the can vanished or rain made water redundant.
        if _distance(pos, self._origin) > 1 and self._attempts < 2:
            return self._issue(now, _move(self._origin))
        water = _option(farm, "water")
        if (farm.get("near_home") and state == "filled" and water and self._attempts < 4
                and (farm.get("dry") or 0) > 0 and not farm.get("hazardous_weed")):
            return self._issue(now, dict(type="farm_plot", plot_id=water["id"]))
        self._end(now, 30)
