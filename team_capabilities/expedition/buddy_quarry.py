"""Keep the miner on an observed patch across native work and pickup jobs."""
from math import hypot, isfinite

from team_capabilities.survival.buddy_evening import light
from team_capabilities.perception.buddy_household import _counts, _valid
from team_capabilities.camp.buddy_stockpile import FIRST_TRIP, stockpile
from team_capabilities.camp.buddy_supply import PACK_WARNING, expedition_risk, needs_lab

MINER = "buddy3"
GOLD = "goldnugget"
ROCKS = "rocks"
ORE = {"rock2": GOLD, "rock1": ROCKS, "rock_flintless": ROCKS,
       "rock_flintless_med": ROCKS, "rock_flintless_low": ROCKS}
LABEL = "矿区连采"
GOLD_LOAD, STONE_LOAD = 8, 40
PATCH_RADIUS = 36


def point(row):
    return isinstance(row, dict) and all(_valid(row.get(k)) for k in ("x", "z"))


def distance(a, b):
    return hypot(a["x"] - b["x"], a["z"] - b["z"]) if point(a) and point(b) else float("inf")


def mineable(o):
    pos = (o.get("buddy") or {}).get("position")
    for t in o.get("work_targets") or ():
        if not isinstance(t, dict):
            continue
        kind = t.get("prefab")
        if (t.get("work") == "MINE" and kind in ORE and type(t.get("guid")) is int and t["guid"] > 0
                and ORE[kind] in (t.get("products") or ()) and distance(pos, t) <= 15.1
                and _valid(t.get("remaining", 1)) and t.get("remaining", 1) > 0
                and _valid(t.get("distance")) and 0 <= t["distance"] <= 15):
            yield t


class QuarryTrip:
    """Use markers only for travel. Only a fresh local scan can authorize mining."""
    def __init__(self):
        self.world = None
        self.sites = {}
        self.cool = {}
        self.anchor = None
        self.actor = None
        self.last_move = None
        self.delivery_since = None

    def observe(self, rows, world, now):
        if world != self.world:
            self.__init__()
            self.world = world
        self.sites = {g: t for g, t in self.sites.items() if 0 <= now - t["at"] <= 960}
        self.cool = {g: t for g, t in self.cool.items() if now < t}
        for member in rows.values():
            o = member.get("observation") or {}
            b = o.get("buddy") or {}
            if not o.get("bound") or b.get("dead") or (o.get("world") or {}).get("world_id") != world:
                continue
            seen = set()
            unsafe = expedition_risk(o)
            for t in mineable(o):
                g = t["guid"]
                seen.add(g)
                self.sites[g] = dict(x=t["x"], z=t["z"], at=now, kind=t["prefab"])
                if unsafe:
                    self.cool[g] = now + 40
            if o.get("work_targets_complete"):
                for g, site in list(self.sites.items()):
                    if g not in seen and distance(b.get("position"), site) <= 7:
                        del self.sites[g]
        if len(self.sites) > 96:
            self.sites = dict(sorted(self.sites.items(), key=lambda x: -x[1]["at"])[:96])

    @staticmethod
    def delivery_due(bag, camp, lab, firepit):
        if bag[ROCKS] >= STONE_LOAD or bag[GOLD] >= GOLD_LOAD:
            return True
        if lab:
            return False
        # Expedite a partial delivery if it fills the manager's last mineral gap.
        if camp[GOLD] and 0 < 4 - camp[ROCKS] <= bag[ROCKS]:
            return True
        if not camp[GOLD] and bag[GOLD] and camp[ROCKS] >= 4:
            return True
        if firepit and camp[GOLD] + bag[GOLD] >= 1 and camp[ROCKS] + bag[ROCKS] >= 4:
            return True
        # Ordinary first trip: lab plus firepit stone, or a gold-rich first batch.
        return (bag[ROCKS] >= 16 and bag[GOLD] + camp[GOLD] >= 1
                or bag[GOLD] >= 4 and bag[ROCKS] >= 4)

    def offer(self, rows, excluded, restrictions, slot=MINER):
        from team_capabilities.expedition.buddy_gold19 import idle, has_pick, science_safe
        row = rows.get(slot) or {}
        o = row.get("observation") or {}
        b, w = o.get("buddy") or {}, o.get("world") or {}
        hh = row.get("household") or {}
        world, now = w.get("world_id"), o.get("sampled_at")
        if not world or not _valid(now) or world != hh.get("world_id"):
            return
        self.observe(rows, world, now)
        identity = (b.get("guid"), row.get("intent_version"))
        if self.actor != identity or b.get("dead") or (row.get("interaction") or {}).get("instruction"):
            self.anchor = self.last_move = None
            self.delivery_since = None
            self.actor = identity
        if slot in excluded or not idle(row, slot) or not science_safe(row) or not light(o):
            return
        reserved = hh["members"][slot].get("reserved") or {}
        if reserved.get("pickaxe") or reserved.get("goldenpickaxe"):
            return
        caps = set(o.get("capabilities") or ()) | {"inventory", "move_to", "return_home"}
        caps.difference_update(restrictions.get(slot, ()))
        pos = b.get("position")
        home = (o.get("places") or {}).get("home") or row.get("camp_portal") or {}
        back = distance(pos, home)
        if not isfinite(back) or not home.get("id") or not {"home", "return_home"} <= caps:
            return
        bag = _counts(b.get("inventory"))
        left = w.get("seconds_until_next_phase", 0)
        lab = not needs_lab(o) or bool({"researchlab", "researchlab2"}.intersection(hh.get("buildings") or ()))
        camp = _counts((hh["members"].get("buddy2") or {}).get("stock"))
        want = _counts(stockpile(rows).get("待补"))
        cargo = bool(bag[ROCKS] or bag[GOLD])
        if back <= 7 or self.anchor and distance(self.anchor, pos) > PATCH_RADIUS + 15:
            self.anchor = self.last_move = None
            self.delivery_since = None
        # Before science the builder needs even one nugget. Afterwards a
        # partial stack is normal working inventory, not a permanent camp job.
        if back <= 7 and ((cargo and not lab) or (hh.get("camp_exchange") or {}).get(slot)):
            return
        homeward = dict(type="return_home", home_id=home["id"]) if cargo and back > 7 else None
        due = self.delivery_due(bag, camp, lab, hh.get("firepits"))
        # A building being affordable is not a stop order for a productive patch.
        strategy=row.get("_strategy") or {}
        continuous = (strategy.get("job") in ("mine","local","scout") and back>8 and has_pick(o)
                      and w.get("phase")=="day" and left>=50+back/3
                      and b["hunger"]>=.55*b["hunger_max"] and not w.get("israining")
                      and not w.get("issnowing") and max(len(bag),len(b.get("items") or ()))<PACK_WARNING
                      and not (o.get("escape") or expedition_risk(o)))
        if continuous:
            # Team reserves are a floor. A remaining vein still pays for
            # the trip if there is space in this miner's working load.
            want[GOLD]=max(want[GOLD],max(0,24-bag[GOLD]))
            want[ROCKS]=max(want[ROCKS],max(0,40-bag[ROCKS]))
            if bag[GOLD]>=24 or bag[ROCKS]>=80:return homeward
            due=False
        if not continuous and self.anchor and cargo and back>8 and w.get("day") in (1,2,3):
            from team_capabilities.camp.buddy_production_shift import opening_bill
            bill = hh["opening_bill"] if "opening_bill" in hh else opening_bill(rows)
            left_to_collect = _counts(bill.get("首趟待补"))
            if "首趟目标" in bill and not (left_to_collect[GOLD] or left_to_collect[ROCKS]):
                return homeward
        if not cargo:
            self.delivery_since = None
        if due:
            from team_capabilities.camp.buddy_production_shift import batch_window, opening_bill
            if not self.anchor or not batch_window(row,back):
                return homeward
            if self.delivery_since is None:
                self.delivery_since = now
            # Give a proven patch more time early on, not another search.
            # Day three shortens the window for the first camp rendezvous.
            window = 120 if w["day"]<3 else 35
            if not 0 <= now - self.delivery_since < window:
                return homeward
            bill = hh["opening_bill"] if "opening_bill" in hh else opening_bill(rows)
            want &= _counts(bill.get("首趟待补"))
        if (not (want[GOLD] or want[ROCKS]) or not has_pick(o)
                or max(len(bag), len(b.get("items") or ())) >= PACK_WARNING
                or w.get("israining") or w.get("issnowing")
                or left < 50 + back / 3 or not {"inventory", "collect", "work", "equip"} <= caps):
            return homeward if self.anchor else None

        deny = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
        claimed = set(o.get("_team_claimed_guids") or ())
        previous = (row.get("current_task_board") or {}).get("tasks") or ()
        failures = [t.get("target") for t in previous if t.get("status") in ("failed", "expired")]
        if self.last_move and self.last_move[1] in failures:
            self.cool[self.last_move[0]] = now + 45
            self.last_move = None

        # Gold veins also supply stone once gold is stocked. Only request a
        # product that the current scan says the source can actually yield.
        demand = {kind: GOLD if p == GOLD and want[GOLD] else ROCKS for kind, p in ORE.items()}
        demand = {kind: p for kind, p in demand.items() if p not in deny and want[p]}
        need = GOLD if not lab and not camp[GOLD] and not bag[GOLD] else ROCKS
        if continuous or due or lab or bag[ROCKS] >= 16:
            need = GOLD if want[GOLD] else ROCKS
        local = list(mineable(o))
        # The executor chooses a source by prefab. Exclude the entire family
        # when an ambiguous same-kind target is unsafe or already claimed.
        skip = {t["prefab"] for t in local if t["guid"] in claimed or t["guid"] in self.cool}
        candidates = []
        for t in local:
            product = demand.get(t["prefab"])
            if not product or t["prefab"] in skip or product not in t["products"]:
                continue
            if self.anchor and distance(self.anchor, t) > PATCH_RADIUS:
                continue
            candidates.append((product != need, t["distance"], t["guid"], t["prefab"]))
        if candidates:
            kind = min(candidates)[-1]
            product = demand[kind]
            nodes = sum(src == kind for _, _, _, src in candidates)
            limit = (24 if product==GOLD else 80) if continuous else (
                FIRST_TRIP[product] if due else (GOLD_LOAD if product == GOLD else STONE_LOAD))
            # Counts are units in the bag, not swings or an assumed loot yield.
            amount = min(3, nodes, want[product], limit - bag[product])
            if amount <= 0:
                return homeward
            if not continuous and not due and not lab and camp[GOLD] and product == ROCKS:
                amount = 1
            target = dict(type="inventory", prefab=product, count=bag[product] + amount,
                          source_prefabs=[kind], allow_search=False)
            return homeward if target in failures else target

        if due:
            return homeward
        if {"move", "move_to"} <= caps:
            sites = {g: s for g, s in self.sites.items()
                     if g not in claimed and g not in self.cool and s["kind"] in demand}
            move = self.find_patch(o, home, sites, demand, need, lab)
            if move:
                return move
        return homeward if self.anchor else None

    def find_patch(self, o, home, sites, demand, need, lab):
        """Prefer clusters, never use a remote marker to order a mining action."""
        b, w = o["buddy"], o["world"]
        if not self.anchor and (w["phase"] != "day" or b["hunger"] < .6 * b["hunger_max"]):
            return
        pos = b["position"]
        travel = 3 * (w["seconds_until_next_phase"] - 55)
        choices = []
        for g, site in sites.items():
            d = distance(pos, site)
            if not 15 < d <= (300 if lab else 180) or d + distance(site, home) > travel:
                continue
            if self.anchor and distance(self.anchor, site) > PATCH_RADIUS:
                continue
            cluster = [v for v in sites.values() if distance(site, v) <= 26]
            if d > 180 and len(cluster) < 2:
                continue
            if not self.anchor and len(cluster) < 2 and (not lab or site["kind"] != "rock2"):
                continue
            score = d - 12 * min(5, len(cluster)) - 24 * any(demand[v["kind"]] == need for v in cluster)
            choices.append((score, d, g))
        if choices:
            _, d, g = min(choices)
            fraction = min(72, d - 6) / d
            point = {k: round(pos[k] + (sites[g][k] - pos[k]) * fraction, 2) for k in ("x", "z")}
            target = dict(type="move_to", **point)
            self.last_move = (g, target)
            return target

    def accepted(self, row, target):
        # Planning alone must never commit a trip.
        if target["type"] == "inventory" and self.anchor is None:
            self.anchor = dict(row["observation"]["buddy"]["position"])
