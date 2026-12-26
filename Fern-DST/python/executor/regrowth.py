"""Team plant observations in game days. Only a fresh local scan can authorize picking."""
from collections import OrderedDict
from math import hypot

from common.task_timing import number

PRODUCTS = dict(berrybush="berries", berrybush2="berries", berrybush_juicy="berries_juicy",
                grass="cutgrass", sapling="twigs")
LIMIT = 512


class Regrowth:
    def __init__(self):
        self.plants = OrderedDict()
        self.now = None
        self.season = None

    def observe(self, observed, sources):
        world = observed.get("world") or {}
        day, fraction = world.get("day"), world.get("time")
        if not (number(day) and number(fraction) and 0 <= fraction <= 1):
            return False
        now = day + fraction
        season = world.get("season")
        dirty = False
        if self.now is not None and now < self.now - .02:
            # Rolls back even when the save retains its world id.
            self.plants.clear()
            for s in sources.values():
                if s.get("prefab") in PRODUCTS:
                    s["available"] = False
            dirty = True
        if season == "winter" and self.season != season:
            for plant in self.plants.values():
                if plant["status"] == "growing":
                    plant["status"] = "paused"
                    plant.pop("due", None)
                    dirty = True
        self.now, self.season = now, season
        p = observed.get("perception") or {}
        pos = (observed.get("buddy") or {}).get("position") or {}
        px, pz, radius = pos.get("x"), pos.get("z"), p.get("growth_radius")
        keys = set()
        for r in p.get("growth") or ():
            if not isinstance(r, dict) or r.get("prefab") not in PRODUCTS:
                continue
            x, z, status = r.get("x"), r.get("z"), r.get("status")
            if not (number(x) and number(z) and status in
                    ("barren", "withered", "burnt", "paused", "ripe", "growing", "unknown")):
                continue
            key = (x, z)
            keys.add(key)
            if status != "ripe" and r.get("guid") in sources:
                sources[r["guid"]]["available"] = False
            item = dict(x=x, z=z, prefab=r["prefab"], product=PRODUCTS[r["prefab"]],
                        status=status, seen=round(now, 2))
            if type(r.get("cycles")) is int:
                item["cycles"] = r["cycles"]
            if status == "growing":
                if season == "winter":
                    item["status"] = "paused"
                elif number(r.get("days")) and 0 < r["days"] < 100:
                    item["due"] = round(now + r["days"], 3)
                else:
                    item["status"] = "unknown"
            dirty |= self.plants.get(key) != item
            self.plants[key] = item
            self.plants.move_to_end(key)
        if number(radius) and number(px) and number(pz):
            for key in list(self.plants):
                if key not in keys and hypot(key[0]-px, key[1]-pz) < radius - .1:
                    del self.plants[key]
                    dirty = True
        while len(self.plants) > LIMIT:
            self.plants.popitem(last=False)
        return dirty

    def candidates(self, product, origin):
        if self.now is None or not origin or product not in PRODUCTS.values():
            return
        for row in self.plants.values():
            if row["product"] != product:
                continue
            distance = hypot(row["x"]-origin[0], row["z"]-origin[1])
            if distance <= 14 or distance > 160:
                continue
            # Never travel to wait for growth. Recheck at destination.
            if ((row["status"] == "ripe" and self.now-row["seen"] <= 2) or
                    (row["status"] == "growing" and self.season != "winter"
                     and 0 <= self.now-row["due"] <= 2)):
                yield row

    def summary(self, origin):
        if self.now is None or not self.plants:
            return []
        best = {}
        for r in self.plants.values():
            status = r["status"]
            if status in ("unknown", "burnt") or self.now - r["seen"] > 16:
                continue
            eta = round(r["due"] - self.now, 3) if "due" in r else None
            if status == "ripe" or (eta is not None and eta <= 0):
                if self.now - r.get("due", r["seen"]) > 2:
                    continue
                status = "ripe_seen" if status == "ripe" else "recheck"
            key = (r["product"], status)
            dist = hypot(r["x"]-origin[0], r["z"]-origin[1]) if origin else 0
            score = (max(0, eta or 0), dist)
            if key not in best or score < best[key][0]:
                info = dict(product=r["product"], x=r["x"], z=r["z"], status=status)
                if "cycles" in r:
                    info["cycles_left"] = r["cycles"]
                if eta is not None and eta > 0:
                    info["est_days_left"] = eta
                best[key] = (score, info)
        return [info for _, info in sorted(best.values(), key=lambda pair: (
            pair[1]["status"] in ("paused", "withered", "barren"), pair[0]))[:8]]

    def dump(self):
        return dict(now=self.now, plants=list(self.plants.values()))

    def load(self, data):
        if not isinstance(data, dict) or not number(data.get("now")):
            return
        self.now = data["now"]
        for row in (data.get("plants") or [])[-LIMIT:]:
            if (isinstance(row, dict) and row.get("prefab") in PRODUCTS
                    and row.get("product") == PRODUCTS[row["prefab"]]
                    and row.get("status") in ("barren", "withered", "paused", "ripe", "growing")
                    and all(number(row.get(k)) for k in ("x", "z", "seen"))
                    and (row.get("status") != "growing" or number(row.get("due")))
                    and ("due" not in row or number(row["due"]))):
                self.plants[(row["x"], row["z"])] = row
