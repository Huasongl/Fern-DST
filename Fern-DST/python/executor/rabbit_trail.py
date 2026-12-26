"""Revisit personal rabbit traps between jobs, without waiting at the hole."""
import math

from common.task_timing import number


class RabbitTrail:
    def __init__(self):
        self.key = None
        self.sites = {}
        self.retry = 0

    def observe(self, o, session):
        b = o.get("buddy") or {}
        key = (session, (o.get("world") or {}).get("world_id"), b.get("guid"))
        if self.key != key:
            self.key, self.sites, self.retry = key, {}, 0
        camp = o.get("camp_work") or {}
        now = o.get("sampled_at")
        pos = b.get("position") or {}
        if (not key[1] or "rabbit_traps" not in camp or not number(now)
                or not all(number(pos.get(k)) for k in ("x", "z"))):
            return
        seen = set()
        for t in camp["rabbit_traps"] or ():
            guid = t.get("guid")
            if type(guid) is not int or not all(number(t.get(k)) for k in ("x","z","since")):
                continue
            seen.add(guid)
            old = self.sites.get(guid)
            if not old or old["since"] != t["since"]:
                self.sites[guid] = dict(t, legs=0, due=t["since"]+45)
            elif not t.get("ready") and now >= old["due"]:
                # Already in sight, no need to turn around for an empty trap.
                old.update(legs=0, due=now+120)
        for guid, t in list(self.sites.items()):
            if (now < t["since"] or now-t["since"] > 960 or
                    guid not in seen and math.hypot(pos["x"]-t["x"],pos["z"]-t["z"]) < 10):
                del self.sites[guid]

    def step(self, o, board, search):
        now = o.get("sampled_at")
        w, b = o.get("world") or {}, o.get("buddy") or {}
        caps, pos = o.get("capabilities") or (), b.get("position") or {}
        if (not self.sites or not number(now) or now < self.retry or "check_rabbit_trap" not in caps
                or not all(number(pos.get(k)) for k in ("x","z"))
                or w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0) < 15
                or (b.get("free_slots") or 0) < 1 or (b.get("health") or 0) < 50
                or (b.get("hunger") or 0) < .30*(b.get("hunger_max") or 150)
                or o.get("escape") or o.get("guarding") or (o.get("perception") or {}).get("hazards")
                or board.get("residence_constraint") or any(
                    task.get("status") not in ("done","expired","cancelled","failed")
                    for task in board.get("tasks") or ())):
            return
        visible = {t["guid"]:t for t in (o.get("camp_work") or {}).get("rabbit_traps") or ()
                   if t.get("guid") in self.sites and number(t.get("x")) and number(t.get("z"))}
        def distance(t):
            return math.hypot(pos["x"]-t["x"], pos["z"]-t["z"])
        for t in sorted(visible.values(), key=distance):
            if (t.get("ready") is True and distance(t) <= 15
                    and not search.shore_check(t["x"],t["z"])):
                self.retry = now+10
                return "check_rabbit_trap", dict(target_guid=t["guid"])
        if ("search" not in caps or w["seconds_until_next_phase"] < 40
                or b["hunger"] < .4*b["hunger_max"]):
            return
        # Only two short, connected legs per visit. Never dispatch a harvest from memory.
        for t in sorted(self.sites.values(), key=distance):
            if t["guid"] in visible or now < t["due"] or not 14 < distance(t) <= 45:
                continue
            point = search.select_waypoint(t["x"], t["z"], o, connected_only=True)
            if not point or math.hypot(point["x"]-t["x"], point["z"]-t["z"]) >= distance(t)-1:
                t.update(due=now+120, legs=0)
                continue
            t["legs"] += 1
            if t["legs"] >= 2:
                t.update(due=now+120, legs=0)
            self.retry = now+2
            return "search", dict(point_id=point["id"], x=point["x"], z=point["z"],
                                  products=[], timeout_seconds=8)
