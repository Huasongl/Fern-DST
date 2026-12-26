"""Keep the miner on an observed patch across native work and pickup jobs."""
from math import hypot, isfinite

from team_capabilities.survival.buddy_evening import light
from team_capabilities.perception.buddy_household import _counts, _valid
from team_capabilities.camp.buddy_stockpile import FIRST_TRIP, stockpile
from team_capabilities.camp.buddy_supply import PACK_WARNING, expedition_risk, hunger_ready, needs_lab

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


def approach_deposit(o, site, max_step):
    """Give the native waypoint search the real destination, never a guess at the shoreline."""
    if "search" in (o.get("capabilities") or ()) and (o.get("perception") or {}).get("cell_size"):
        return dict(type="move_to",x=round(site["x"],2),z=round(site["z"],2),arrival_radius=4)
    # Older clients without a terrain grid only accept a bounded move.
    pos=o["buddy"]["position"]
    d=distance(pos,site)
    fraction=min(max_step,d-6)/d
    return dict(type="move_to",**{k:round(pos[k]+(site[k]-pos[k])*fraction,2) for k in ("x","z")})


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

    def offer(self, rows, excluded, restrictions, slot=MINER, *, stone_gap=0):
        from team_capabilities.expedition.buddy_gold19 import idle, has_pick, science_safe, mining_step
        from team_capabilities.runtime.buddy_config import is_wendy_host
        row = rows.get(slot) or {}
        solo = set(rows)=={slot} and is_wendy_host(row,slot)
        # A solo builder carries tools and materials together. Keep the team
        # warning for bulk trips; a specific stone order can use a spare slot.
        pack_limit = 15 if solo and stone_gap else PACK_WARNING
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
        if (slot in excluded or not idle(row, slot, solo_host=solo)
                or not science_safe(row,stack_limit=max(14,pack_limit)) or not light(o)):
            return
        reserved = hh["members"][slot].get("reserved") or {}
        if reserved.get("pickaxe") or reserved.get("goldenpickaxe"):
            return
        caps = set(o.get("capabilities") or ()) | {"inventory", "move_to", "return_home"}
        caps.difference_update(restrictions.get(slot, ()))
        pos = b.get("position")
        home = (o.get("places") or {}).get("home") or row.get("camp_portal") or {}
        back = distance(pos, home)
        # Before placing a science machine the portal is a known coordinate,
        # not yet a native home ID. Only the solo host may use that route.
        bound_home = bool(home.get("id") and {"home","return_home"} <= caps)
        portal_route = (solo and home.get("prefab") in ("multiplayer_portal","multiplayer_portal_moonrock")
                        and {"move","move_to"} <= caps and not home.get("id"))
        if not isfinite(back) or not (bound_home or portal_route):
            return
        bag = _counts(b.get("inventory"))
        left = w.get("seconds_until_next_phase", 0)
        lab = not needs_lab(o,hh if solo else None) or bool({"researchlab", "researchlab2"}.intersection(hh.get("buildings") or ()))
        camp = _counts((hh["members"].get("buddy2") or {}).get("stock"))
        want = _counts(stockpile(rows).get("待补"))
        cargo = bool(bag[ROCKS] or bag[GOLD])
        if back <= 7 or self.anchor and distance(self.anchor, pos) > PATCH_RADIUS + 15:
            self.anchor = self.last_move = None
            self.delivery_since = None
        # Before science the builder needs even one nugget. Afterwards a
        # partial stack is normal working inventory, not a permanent camp job.
        if not solo and back <= 7 and ((cargo and not lab) or (hh.get("camp_exchange") or {}).get(slot)):
            return
        homeward = None
        if cargo and back > 7:
            homeward = (dict(type="return_home", home_id=home["id"]) if bound_home else
                        dict(type="move_to",x=home["x"],z=home["z"],arrival_radius=4))
        # The solo miner is also the builder. No courier or partial deliveries.
        # Finish a visible patch in small jobs, then leave time to gather wood.
        if solo:
            from team_capabilities.expedition.buddy_detour20 import loose_material
            want[GOLD]=0 if stone_gap else max(0,GOLD_LOAD-bag[GOLD])
            want[ROCKS]=stone_gap or max(0,16-bag[ROCKS])
            if {"collect","inventory"} <= caps and max(len(bag),len(b.get("items") or ()))<pack_limit:
                for _,take in loose_material(row,slot,bag,hh.get("stock") or {}):
                    if take["prefab"] in (GOLD,ROCKS) and want[take["prefab"]]:
                        return take
            if not lab and bag[GOLD] and bag[ROCKS]>=4 and back<=7:
                return
            if not has_pick(o):
                if stone_gap or (not lab and (not bag[GOLD] or bag[ROCKS]<4)):
                    step=mining_step(row,slot,caps,ROCKS if stone_gap or bag[GOLD] else GOLD,pack_limit=pack_limit)
                    if step:return step[1]
                return
        due = not solo and self.delivery_due(bag, camp, lab, hh.get("firepits"))
        # A building being affordable is not a stop order for a productive patch.
        strategy=row.get("_strategy") or {}
        if strategy.get("job")=="mine" and not stone_gap:
            for key in (GOLD,ROCKS):
                want[key]=max(want[key],(strategy.get("needs") or {}).get(key,0))
        continuous = (not stone_gap and strategy.get("job") in ("mine","local","scout") and back>8 and has_pick(o)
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
        if not solo and not continuous and self.anchor and cargo and back>8 and w.get("day") in (1,2,3):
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
                or max(len(bag), len(b.get("items") or ())) >= pack_limit
                or w.get("israining") or w.get("issnowing")
                or left < 50 + back / 3 or not {"inventory", "collect", "work", "equip"} <= caps):
            return homeward if self.anchor else None

        deny = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
        if solo:
            deny.update((hh.get("blocked") or {}).get(slot) or ())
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
        if solo and not lab and bag[GOLD] and bag[ROCKS]>=4:
            return homeward if bag["log"]>=6 else None
        if {"move", "move_to"} <= caps:
            sites = {g: s for g, s in self.sites.items()
                     if g not in claimed and g not in self.cool and s["kind"] in demand}
            move = self.find_patch(o, home, sites, demand, need, lab,solo=solo,
                                   building=bool(stone_gap))
            if move:
                return move
            if (strategy.get("job")=="mine" and "search" in caps and demand and not self.anchor
                    and w.get("phase")=="day" and b["hunger"]>=.6*b["hunger_max"]
                    and (o.get("perception") or {}).get("cell_size")):
                for site in sorted(strategy.get("mineral_scouts",()), key=lambda s:distance(pos,s)):
                    key="scout:"+site["id"]
                    d=distance(pos,site)
                    if (key in self.cool or not 10<d<=300
                            or d+distance(site,home)>3*(left-55)):continue
                    move=approach_deposit(o,site,72)
                    self.last_move=(key,move)
                    return move
        if solo and (not lab or stone_gap):
            # Only search for the first missing mineral after checking known sites.
            # Search runs under the board's normal time/distance budget.
            missing=ROCKS if stone_gap else GOLD if not bag[GOLD] else ROCKS if bag[ROCKS]<4 else None
            if missing:
                if missing not in deny and not local and not self.cool and "search" in caps:
                    step=mining_step(row,slot,caps,missing,min(6,stone_gap) if stone_gap else 1,pack_limit=pack_limit)
                    if step and step[1] not in failures:return step[1]
                return
        return homeward if self.anchor else None

    def find_patch(self, o, home, sites, demand, need, lab, *, solo=False, building=False):
        """Prefer clusters, never use a remote marker to order a mining action."""
        b, w = o["buddy"], o["world"]
        short = not self.anchor and not hunger_ready(o, 0.60, min_raw=0.35)
        if not self.anchor and w["phase"] != "day":
            return
        if short and not (solo and building and need == ROCKS and hunger_ready(o, 0.50, min_raw=0.35)):
            return
        pos = b["position"]
        travel = 3 * (w["seconds_until_next_phase"] - 55)
        if short:
            # After a snack, reuse a known local deposit before scouting.
            # Bound both legs together, including the trip back to camp.
            travel = min(travel, 90)
        choices = []
        for g, site in sites.items():
            d = distance(pos, site)
            if not 15 < d <= (300 if lab else 180) or d + distance(site, home) > travel:
                continue
            if self.anchor and distance(self.anchor, site) > PATCH_RADIUS:
                continue
            cluster = [v for v in sites.values() if distance(site, v) <= 26]
            if short and demand[site["kind"]] != ROCKS:
                continue
            if d > 180 and len(cluster) < 2:
                continue
            if not self.anchor and len(cluster) < 2 and (not lab or site["kind"] != "rock2") and not (
                    solo and demand[site["kind"]]==need):
                continue
            score = d - 12 * min(5, len(cluster)) - 24 * any(demand[v["kind"]] == need for v in cluster)
            choices.append((score, d, g))
        if choices:
            _, d, g = min(choices)
            target = approach_deposit(o,sites[g],72)
            self.last_move = (g, target)
            return target

    def accepted(self, row, target):
        # Planning alone must never commit a trip.
        if self.last_move and target==self.last_move[1] and str(self.last_move[0]).startswith("scout:"):
            self.cool[self.last_move[0]]=row["observation"]["sampled_at"]+120
        if (target["type"] == "inventory" and self.anchor is None and not target.get("allow_search")
                and any(src in ORE for src in target.get("source_prefabs") or ())):
            self.anchor = dict(row["observation"]["buddy"]["position"])
