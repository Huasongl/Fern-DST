"""Revisit personal rabbit traps between jobs, without waiting at the hole."""
import math

from common.task_timing import number


class RabbitTrail:
    def __init__(self):
        self.key = None
        self.sites = {}
        self.retry = 0
        self.place_retry = 0

    def observe(self, o, session):
        b = o.get("buddy") or {}
        key = (session, (o.get("world") or {}).get("world_id"), b.get("guid"))
        if self.key != key:
            self.key, self.sites, self.retry, self.place_retry = key, {}, 0, 0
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

    def opportunity(self, o, board, search):
        """One nearby trap action between ordinary forage legs. Never wait for a catch."""
        b, w = o.get("buddy") or {}, o.get("world") or {}
        pos, bag = b.get("position") or {}, b.get("inventory") or {}
        camp, now = o.get("camp_work") or {}, o.get("sampled_at")
        caps = set(o.get("capabilities") or ())
        left = w.get("seconds_until_next_phase")
        if (not self.key or not self.key[0] or not w.get("world_id") or not b.get("guid")
                or self.key[1:] != (w["world_id"], b["guid"])
                or not number(now) or now < self.retry or b.get("prefab") != "wathgrithr"
                or not o.get("bound") or o.get("is_self") or o.get("escape") or o.get("guarding")
                or b.get("dead") or b.get("freezing") or b.get("overheating")
                or w.get("phase") not in ("day", "dusk") or not number(left) or left < 30
                or (w.get("phase") == "dusk" and not (bag.get("torch") or bag.get("lantern")))
                or board.get("residence_constraint") or (o.get("perception") or {}).get("hazards")
                or any(e.get("hostile") or e.get("targeting_buddy") or e.get("targeting_owner")
                       for e in o.get("enemies") or ())
                or not all(number(pos.get(k)) for k in ("x", "z"))
                or not all(number(b.get(k)) for k in ("health", "health_max", "hunger", "hunger_max", "sanity"))
                or b["health_max"] <= 0 or b["health"] < .45*b["health_max"]
                or b["hunger_max"] <= 0 or b["sanity"] <= 0
                or any(bag.get(p) for p in ("rabbit", "meat", "smallmeat", "froglegs", "drumstick",
                       "plantmeat", "meatballs", "cookedsmallmeat", "cookedmeat", "tallbirdegg"))):
            return
        forage = {"smallmeat", "meat", "froglegs", "drumstick", "cookedmeat", "cookedsmallmeat",
                  "plantmeat", "monstermeat", "petals"}
        catch_only = False
        for task in board.get("tasks") or ():
            if task.get("status") in ("done", "cancelled", "failed", "expired"):
                continue
            t = task.get("target") or {}
            if (any(task.get(k) for k in ("at", "deadline", "depends_on", "team_depends_on", "depends_on_team"))
                    or t.get("pickup_guid") or t.get("recipe_id") or t.get("source_prefabs")
                    or t.get("allow_search") is False or t.get("stop_on_pois")):
                return
            # A catch within a few steps can interrupt ordinary gathering,
            # but never send a gatherer away to set or revisit an empty trap.
            if (t.get("type") == "inventory" and t.get("prefab") in {"cutgrass", "twigs"}
                    and b["hunger"] < .35*b["hunger_max"] and bag.get("torch") and w["phase"] == "day"):
                catch_only = True
                continue
            if not (t.get("type") == "inventory" and t.get("prefab") in forage
                            or t.get("type") == "explore" and t.get("stop_on_products")
                            and set(t["stop_on_products"]) <= forage):
                return
        # Real food in sight outranks setting a trap that may still be empty tonight.
        if any(t.get("can_take") and t.get("product") in forage - {"petals"}
               for t in o.get("nearby") or ()):
            return

        def nearby(rows, radius):
            valid = []
            for t in rows or ():
                guid = t.get("guid")
                if (type(guid) is not int or guid <= 0 or guid in (o.get("_team_claimed_guids") or ())
                        or not number(t.get("x")) or not number(t.get("z"))):
                    continue
                distance = math.hypot(t["x"]-pos["x"], t["z"]-pos["z"])
                if distance <= radius and not search.shore_check(t["x"], t["z"]):
                    valid.append((distance, t))
            return [t for _, t in sorted(valid, key=lambda pair: pair[0])]

        if ("check_rabbit_trap" in caps and (b.get("free_slots") or 0) > 0):
            # A newly placed trap can spring within seconds. Check it before
            # leaving scan range, even while repeat placement is throttled.
            for t in nearby(camp.get("rabbit_traps"), 6 if catch_only else 15):
                if t.get("ready") is True and t["guid"] in self.sites:
                    self.retry = now + 10
                    return "check_rabbit_trap", dict(target_guid=t["guid"])
        # Placing a trap frees a slot. No backpack-size or flower-gathering prerequisite.
        if (catch_only or now < self.place_retry or not bag.get("trap")
                or not {"move", "deploy_structure_item", "check_rabbit_trap"} <= caps
                or w.get("season") not in ("autumn", "summer", "winter")
                or b["hunger"] < .15*b["hunger_max"]):
            return
        for hole in nearby(camp.get("rabbit_holes"), 8):
            if not hole.get("occupied") and not hole.get("collapsed"):
                self.place_retry = now + 15
                return "deploy_structure_item", dict(prefab="trap", x=hole["x"], z=hole["z"])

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
