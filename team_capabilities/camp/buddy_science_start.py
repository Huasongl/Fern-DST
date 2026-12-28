"""Dispatch one native step per actor toward the camp's first science machine."""
from collections import Counter

from team_capabilities.camp.buddy_camp import PORTALS, materials, ratios
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.camp.buddy_foundation import FINISHED, _distance, _point, can_work_at_cap, foundation_hint, survival_goal
from team_capabilities.perception.buddy_household import KEEP, _counts, _qty, _valid, team_world
from team_capabilities.camp.buddy_supply import PACK_WARNING, expedition_risk, hunger_ready, needs_lab
from team_capabilities.expedition.buddy_gather import first_gold_shift, safe_work_health
from team_capabilities.expedition.buddy_gold19 import ORDER, mining_step, mining_active


LAB = "researchlab"
MATERIALS = ("goldnugget", "rocks", "log")
SLOTS = ("buddy2", "buddy3", "buddy1", "buddy4")


def _board(r):
    return (r.get("current_task_board") or {}).get("tasks") or ()


def _camp(r):
    home = (r["observation"].get("places") or {}).get("home")
    portal = r.get("camp_portal") or {}
    return home or (portal if portal.get("prefab") in PORTALS else None)


def _recipe(o, name):
    rec = (o.get("recipes") or {}).get(name) or {}
    if (rec.get("product") == name and rec.get("supported")
            and bool(rec.get("placement")) == (name == LAB)
            and (rec.get("buffered") or rec.get("ingredients"))):
        return rec


def _ineligible(slot, row, world, center, at_cap=False, *, onsite=False):
    o = row["observation"]
    b, w = o.get("buddy") or {}, o["world"]
    hh = row.get("household") or {}
    m = (hh.get("members") or {}).get(slot) or {}
    v = ratios(o)
    if not row.get("ready") or row.get("paused") or not o.get("bound"):
        return "未就绪或暂停"
    if not survival_goal(row) or not spectator(row) or (row.get("interaction") or {}).get("instruction"):
        return "非自主生存或玩家指令"
    if row.get("review_reason") in ("return_at_risk", "return_deadline_missed"):
        return "返程风险"
    if hh.get("world_id") != world or not m.get("verified"):
        return "库存未核实"
    if not _point(b.get("position")) or _distance(center, _camp(row)) > 8:
        return "营地不一致或位置未知"
    if b.get("dead") or b.get("freezing") or b.get("overheating") or (not onsite and expedition_risk(o)):
        return "遇险或温度异常"
    if not onsite and not hunger_ready(o, 0.50, min_raw=0.35, row=row):
        return "饱食不足"
    alert = hh.get("alerts", {}).get(slot)
    soft_alert = alert in (None, "先保命回血", "先解决口粮")
    hp_ok = at_cap or safe_work_health(b)
    if not onsite and ((not hp_ok or not soft_alert) or v.get("sanity", 0) <= .35):
        return "生命、理智或生存告警"
    if w.get("season") != "autumn" or not _qty(w.get("day")):
        return "不在首秋调度窗口"
    left = w.get("seconds_until_next_phase")
    if (w.get("phase") not in ("day","dusk") or not _valid(left) or left < 12
            or not light(o) and not (w["phase"] == "day" and left >= 55)):
        return "时段或照明不足"


def _step_to(o, dest, caps):
    pos = o["buddy"]["position"]
    if "move" in caps and "move_to" in caps and (_distance(pos, dest) <= 20 or "search" in caps):
        return dict(type="move_to", x=dest["x"], z=dest["z"], arrival_radius=2)
    home = (o.get("places") or {}).get("home") or {}
    if ("home" in caps and "return_home" in caps and home.get("id") and not home.get("arrived")
            and _distance(home, dest) <= 2):
        return dict(type="return_home", home_id=home["id"])


def _failed(row, target):
    return any(t.get("target")==target and t.get("status") in ("failed","blocked","expired")
               for t in _board(row))


def _meeting_step(row, dest, caps):
    o = row["observation"]
    w, b = o["world"], o["buddy"]
    distance = _distance(b["position"], dest)
    min_eff = min(0.95, 0.5 + distance / (15.0 * max(1.0, b.get("hunger_max") or 150.0)))
    if (w["phase"]=="dusk" and w["seconds_until_next_phase"] < 30+distance/3
            or distance>20 and (not light(o) or not hunger_ready(o, min_eff, min_raw=0.35, row=row))):
        return
    target = _step_to(o,dest,caps)
    if target and not _failed(row,target):
        return target


def _approaching(row, center):
    return any(t.get("status") not in FINISHED | {"blocked"}
               and t.get("id","").startswith("0_camp_")
               and (t.get("target") or {}).get("type") in ("return_home","move_to")
               and (t["target"]["type"]=="return_home" or _distance(t["target"],center)<=8)
               for t in _board(row))


def _wood(row, slot, caps, free, shortage, distance):
    o = row["observation"]
    w, b = o["world"], o["buddy"]
    bag = _counts(b.get("inventory"))
    local = slot == "buddy2" and w["day"] >= 4
    blocked = set(row.get("unsafe_products") or ())
    if (slot == "buddy4" or local and distance > 8 or "inventory" not in caps
            or "collect" not in caps or "log" in blocked or not 0 < shortage <= 90):
        return
    if (w.get("issnowing") or w.get("israining")
            or w["phase"] == "dusk" and w["seconds_until_next_phase"] < 30 + distance/3):
        return
    count = bag["log"] + shortage + max(0, KEEP["log"] - bag["log"])
    if count > 100:
        return
    space = max(len(bag), len(b.get("items") or [])) < PACK_WARNING
    if not space and not bag["log"]:
        return
    def nearby(p):
        return any(i.get("kind") == "pickup" and i.get("product") == p
                   and i.get("can_take") and i.get("guid") and _distance(i,b["position"]) <= 9
                   for i in o.get("nearby") or ())
    tree = any(i.get("work") == "CHOP" and "log" in (i.get("products") or ())
               and i.get("guid") and (not local or _distance(i, _camp(row)) <= 14)
               for i in o.get("work_targets") or ())
    if nearby("log"):
        return 0, dict(type="inventory",prefab="log",count=bag["log"]+1,allow_search=False)
    if not {"work", "equip"} <= caps:
        return
    member = row["household"]["members"][slot]
    axe = any(i.get("usable") and i.get("guid") and "CHOP" in (i.get("tools") or ())
              and not (member.get("reserved") or {}).get(i.get("prefab")) for i in o.get("equipment") or ())
    search = (not local and "search" in caps and w["phase"] == "day"
              and w["seconds_until_next_phase"] >= (55 if light(o) else 120))
    if axe:
        if tree or search:
            return (1 if tree else 3), dict(type="inventory",prefab="log",count=count,allow_search=search)
        return
    rec = _recipe(o, "axe")
    if not rec or bag["axe"] or not space or "craft" not in caps or not (tree or search):
        return
    gap = materials(rec, o["recipes"], free)
    if rec.get("ready") and not gap:
        return (2 if tree else 4), dict(type="inventory",prefab="axe",recipe_id="axe",count=1)
    if gap and set(gap) <= {"flint", "twigs"}:
        for p in ("flint", "twigs"):
            if gap[p] and p not in blocked and (nearby(p) or search):
                qty = max(KEEP.get(p, 0) - bag[p], 0) + gap[p] + bag[p]
                if qty <= 100:
                    return 5, dict(type="inventory",prefab=p,count=qty,allow_search=search)


class ScienceStart:
    """Recount physical supplies every poll. A previous assignment only breaks ties."""
    def __init__(self):
        self.world = self.logger = None
        self.until = 0
        self.waiting = None
        self.preferred = None
        self.carrier_since = None
        self.stalled = False
        self.reasons = {}
        self.builder = None
        self.costs = Counter(log=4, rocks=4, goldnugget=1)

    def _rank_miner(self, slot):
        # Do not interrupt an active job. After a stalled trip prefer a different
        # equally safe volunteer when the next assignment is made.
        return bool(self.preferred) and (slot == self.preferred if self.stalled else slot != self.preferred)

    def _last_rocks(self, team, builder, need, center, ready, caps, free, distance):
        """Count only reachable donors. A travel order is never a delivery receipt."""
        out = {}
        b = team[builder]["observation"]["buddy"]
        if builder in ready and distance[builder]>8:
            home = _meeting_step(team[builder],center,caps[builder])
            if home:
                out[builder] = home
        room = (free[builder]["rocks"] or max(len(b.get("inventory") or {}),
                                              len(b.get("items") or ())) < PACK_WARNING)
        if not room:
            return out
        arrived = builder in ready and distance[builder]<=8
        deliveries = []
        incoming = False
        at_camp = []
        for k,r in team.items():
            if k==builder or not free[k]["rocks"] or "give_buddy" not in caps[k]:
                continue
            pos = r["observation"]["buddy"]["position"]
            d = _distance(pos,b["position"])
            if k not in ready:
                # Don't start a second trip while the donor is walking home.
                incoming |= _approaching(r,center)
                continue
            give = dict(type="give_buddy",target_buddy_id=builder,prefab="rocks",
                        count=min(need,free[k]["rocks"]))
            if _failed(r,give):
                continue
            if arrived and distance[k]<=8 and d<=3:
                deliveries.append((0,d,k,give))
            elif distance[k]>8 or arrived:
                dest = center if distance[k]>8 else b["position"]
                step = _meeting_step(r,dest,caps[k])
                if step:
                    deliveries.append((1,_distance(pos,dest),k,step))
            else:
                # Already at camp with the missing item. Wait for the builder.
                at_camp.append((distance[k],k))
        if at_camp:
            if builder in out or _approaching(team[builder],center):
                self.waiting = min(at_camp)[1]
            return out
        if deliveries and (not incoming or min(deliveries)[0]==0):
            _,_,k,step = min(deliveries)
            out[k] = step
            if arrived and step["type"]!="give_buddy":
                self.waiting = builder
            return out
        if incoming:
            if arrived:
                self.waiting = builder
            return out
        # An unavailable, dead, stranded or restricted carrier cannot cover
        # the gap. Let one safe actor obtain the exact missing amount.
        if any(r.get("_quarry_pending") for r in team.values()) or any(t.get("status") not in FINISHED | {"blocked"}
               and (t.get("target") or {}).get("type")=="inventory"
               and t["target"].get("prefab") in ("rocks","pickaxe")
               for r in team.values() for t in _board(r)):
            self.reasons["team"] = "已有采矿或制镐任务"
            return out
        choices = []
        for k in ready:
            if k!=builder and ("give_buddy" not in caps[k] or free[k]["rocks"]):
                self.reasons[k] = "无法交付或已有石料"
                continue
            job = mining_step(team[k],k,caps[k],"rocks",need)
            if not job:
                self.reasons[k] = "缺工具、受限或无安全采矿路线"
                continue
            score,target = job
            # The carrier can finish the kit at a visible vein before
            # returning, but must not start a new exploration on that leg.
            if k==builder and distance[k]>8 and (target["prefab"]!="rocks" or target.get("allow_search")):
                continue
            if (k=="buddy2" and team[k]["observation"]["world"]["day"]>=4
                    and (k!=builder or target["prefab"]!="rocks")):
                continue
            if not _failed(team[k],target):
                choices.append((score,self._rank_miner(k),k==builder,ORDER.index(k),k,target))
            else:
                self.reasons[k] = "同一补石任务已受阻"
        if choices:
            *_,k,target = min(choices)
            out[k] = target
        return out

    def orders(self, rows, now, restrictions, busy=()):
        from team_capabilities.combat.buddy_hunts import science_deferral
        self.declined = {}
        # Rank everybody first. Ask the selected actors before committing a
        # trip or material handoff. Each refusal shrinks just this round.
        while True:
            before = self.logger, self.until, self.carrier_since
            proposed = self._propose(rows, now, restrictions, busy, self.declined)
            participants = set(proposed) | {self.builder, self.waiting}
            participants.update(t.get("target_buddy_id") for t in proposed.values())
            refusals = {}
            for slot in SLOTS:
                row = rows.get(slot) or {}
                if slot in participants and slot not in self.declined and row.get("_independent_cook"):
                    reason = science_deferral(row)
                    if reason:
                        refusals[slot] = reason
            if not refusals:
                self.reasons.update(self.declined)
                return proposed
            self.logger, self.until, self.carrier_since = before
            self.declined.update(refusals)

    def _propose(self, rows, now, restrictions, busy, declined):
        self.waiting = None
        self.reasons = {}
        self.builder = None
        self.costs = Counter(log=4, rocks=4, goldnugget=1)
        local = {k:r for k,r in rows.items() if k in SLOTS and r.get("observation")
                 and not (r["observation"].get("buddy") or {}).get("dead")}
        snapshots = {k:r["observation"] for k,r in local.items()}
        world = team_world(r.get("observation") or {} for k,r in rows.items() if k in SLOTS)
        if not world or self.world != world:
            self.carrier_since = None
            self.logger, self.until = None, 0
            self.world = world
        if not world:
            return {}
        center = next((_camp(local[k]) for k in SLOTS if k in local and _point(_camp(local[k]))), None)
        for k, o in snapshots.items():
            hh = local[k].get("household") or {}
            if not _point(center):
                self.reasons["team"] = "尚未确认营地"
                return {}
            if not needs_lab(o,hh) or {LAB,"researchlab2"}.intersection(hh.get("buildings") or ()):
                self.reasons["team"] = "已见科技站或等待现场确认"
                return {}
            if any(t.get("prefab") in MATERIALS for t in hh.get("transfers") or ()):
                self.reasons["team"] = "交接中，等待双方库存核对"
                return {}
            if any(t.get("status") not in {"expired","cancelled","failed","interrupted","blocked"}
                           and (t.get("target") or {}).get("type") == "structure"
                           and t["target"].get("prefab") in (LAB,"researchlab2") for t in _board(local[k])):
                self.reasons["team"] = "已有建造任务，等待建筑确认"
                return {}
        # A declined proposal cannot reserve the builder or any of its donors.
        # Keep all actors' observations above for world and duplicate checks.
        for k in declined:
            local.pop(k, None)
        # Only a single verified placement gets the on-site window. Keep the
        # stricter expedition rules for gathering, travelling and deliveries.
        for k in SLOTS:
            if k not in local or k in busy:
                continue
            row, o = local[k], snapshots[k]
            if (row.get("active_task_id") or (o.get("action") or {}).get("status")=="running"
                    or any(t.get("status") not in FINISHED | {"blocked"} for t in _board(row))
                    or {"place","structure"}.intersection(restrictions.get(k,()))
                    or _ineligible(k,row,world,center,onsite=True)):
                continue
            rec = _recipe(o,LAB)
            if not rec or not rec.get("ready"):
                continue
            target = foundation_hint(row,k,onsite=True).get("候选动作") or {}
            if target.get("type")=="structure" and target.get("prefab")==LAB:
                self.builder = k
                self.costs = materials(rec,o["recipes"],{})
                return {k:target}
        # Give a confirmed local carrier a short opportunity to finish a meal
        # or escape. Never pin the job to a dead actor or wait indefinitely.
        carrier = None
        for k in SLOTS:
            if k not in local or {"place","structure"}.intersection(restrictions.get(k,())):
                continue
            o = snapshots[k]
            rec = _recipe(o,LAB)
            held = _counts(local[k].get("_lab_hold"))
            if not rec or not held or _distance(o["buddy"].get("position"),center)>8:
                continue
            cost = materials(rec,o["recipes"],{})
            if cost and not cost - held:
                carrier = k
                break
        if carrier is None:
            self.carrier_since = None
        else:
            identity = (carrier,snapshots[carrier]["buddy"].get("guid"),local[carrier].get("intent_version"))
            if not self.carrier_since or self.carrier_since[0]!=identity or now<self.carrier_since[1]:
                self.carrier_since = identity,now
            if now-self.carrier_since[1]<30:
                self.builder = carrier
                self.costs = cost
                self.reasons[carrier] = (_ineligible(carrier,local[carrier],world,center)
                                         or "持料者忙碌或现场暂不可放置")
                return {}
        # After a portal penalty the full-health carrier may only receive
        # supplies and build at home. Never assign this carrier a donation.
        capped = {k for k,r in local.items() if can_work_at_cap(r,k)
                  and (r.get("household") or {}).get("alerts",{}).get(k)=="先保命回血"
                  and _distance(snapshots[k]["buddy"].get("position"),center)<=8
                  and (snapshots[k]["buddy"].get("inventory") or {}).get("goldnugget")}
        team = {}
        for k,r in local.items():
            reason = _ineligible(k,r,world,center,k in capped)
            if reason:
                self.reasons[k] = reason
            else:
                team[k] = r
        for k in rows.keys() - local.keys():
            self.reasons.setdefault(k, "阵亡或缺少观测")
        caps, free, distance, ready, recipes = {}, {}, {}, set(), {}
        for k,r in team.items():
            o = snapshots[k]
            b = o["buddy"]
            member = r["household"]["members"][k]
            free[k] = _counts(member.get("available")) & _counts(b.get("inventory"))
            if k in capped or r["household"].get("alerts", {}).get(k) in ("先保命回血", "先解决口粮"):
                free[k] = ((_counts(member.get("stock")) & _counts(b.get("inventory")))
                           - _counts(member.get("reserved")) - _counts(member.get("keep")))
            distance[k] = _distance(b["position"], center)
            caps[k] = (set(o.get("capabilities") or ()) | {"inventory","structure","return_home","move_to"}) - set(restrictions.get(k, ()))
            if k in capped:
                caps[k] &= {"place","structure"}
            if (k not in busy and not r.get("active_task_id")
                    and not any(t.get("status") not in FINISHED | {"blocked"} for t in _board(r))
                    and (o.get("action") or {}).get("status") != "running"):
                ready.add(k)
            else:
                self.reasons[k] = "执行其他任务或处于冷却"
            rec = _recipe(o, LAB)
            if rec and {"structure","place"} <= caps[k]:
                recipes[k] = rec
        if not team:
            return {}
        total = sum(free.values(), Counter())
        # A carrier with the entire recipe can build in place. Otherwise prefer
        # the manager unless transferring wood would consume another personal reserve.
        def rank(k):
            gap = materials(recipes[k], snapshots[k]["recipes"], free[k])
            reserve = (team[k]["household"]["members"][k].get("keep") or {}).get("log",0)
            extra = max(0, KEEP["log"] - reserve) if gap["log"] else 0
            last_rocks = set(gap)=={"rocks"} and free[k]["goldnugget"]
            return (bool(gap), not gap and (k not in ready or not recipes[k].get("ready")),
                    not last_rocks, gap["rocks"] if last_rocks else 0,
                    k not in capped, bool(extra and total["log"] and total["log"] < gap["log"]+extra),
                    k != "buddy2", sum(gap.values()), distance[k], k)
        builder = min(recipes,key=rank) if recipes else None
        self.builder = builder
        if builder:
            costs = materials(recipes[builder], snapshots[builder]["recipes"], {})
            self.costs = costs
            gap = costs - free[builder]
            if not gap:
                if builder not in ready:
                    return {}
                target = (_meeting_step(team[builder],center,caps[builder]) if distance[builder] > 8
                          else foundation_hint(team[builder],builder).get("候选动作"))
                return {builder:target} if target and target["type"] in caps[builder] else {}
            if set(gap)=={"rocks"} and free[builder]["goldnugget"]:
                return self._last_rocks(team,builder,gap["rocks"],center,ready,caps,free,distance)
        else:
            # Missing recipe telemetry may not authorize a build, but the
            # team can still gather an opening batch and bring home the ore.
            costs = gap = Counter(log=4, rocks=4, goldnugget=1)
        out = {}
        shortage = costs["log"] - total["log"]
        working = {k for k,r in local.items() if not (r["observation"].get("buddy") or {}).get("dead")
                   for t in _board(r) if (t.get("target") or {}).get("type") == "inventory"
                   and t["target"].get("prefab") in ("log","axe")
                   and t.get("status") not in FINISHED | {"blocked"}}
        # A pause between native chops is not a reason to pull the logger
        # home with a partial stack. Let the current inventory target finish.
        ready.difference_update(working)
        # Remote stock is not a handoff. A miner already at home may finish
        # the kit from visible logs/trees, one short step before rechecking.
        if not any(distance[k] <= 32 and free[k]["log"] for k in team):
            for k in sorted(ready & recipes.keys(),key=lambda who:distance[who]):
                if distance[k]>8 or snapshots[k]["world"]["phase"]!="day" or k in capped:
                    continue
                need = materials(recipes[k],snapshots[k]["recipes"],free[k])
                if set(need)!={"log"} or not free[k]["goldnugget"] or not free[k]["rocks"]:
                    continue
                local_wood = _wood(team[k],k,caps[k]-{"search"},free[k],need["log"],distance[k])
                if local_wood and local_wood[0]<=2:
                    self.builder = k
                    return {k:local_wood[1]}
        from team_capabilities.camp.buddy_production_shift import opening_bill, opening_logs
        state = next(iter(team.values()))["household"]
        bill = state["opening_bill"] if "opening_bill" in state else opening_bill(rows)
        extra = _counts(bill.get("首趟待补"))["log"]
        # Never hold a funded lab for reserve wood. A partial load may stay
        # out while the team still needs ore, but never with the only gold.
        if not working and (shortage > 0 or extra and costs-total):
            choices = []
            held = self.logger in team and now < self.until
            candidates = ready if not held or self.logger in ready else ()
            for k in candidates:
                batch = (opening_logs(team[k],k,distance[k],caps[k],extra)
                         if extra and not free[k]["goldnugget"] and not
                         (k=="buddy3" and not total["goldnugget"] and first_gold_shift(team[k])) else None)
                job = ((0,batch) if batch and batch["count"] >= shortage
                       else _wood(team[k],k,caps[k],free[k],shortage,distance[k]))
                if not job:
                    continue
                score,target = job
                if any(t.get("target")==target and t.get("status") in ("failed","expired","blocked")
                       for t in _board(team[k])):
                    continue
                # Prefer another viable logger on the first expedition. Keep
                # the current logger's lease and allow a sole candidate to work.
                miner = (k=="buddy3" and snapshots[k]["world"]["day"]<=3
                         and first_gold_shift(team[k]) and not total["goldnugget"])
                choices.append((held and k != self.logger, miner, score, bool(free[k]["goldnugget"]),
                                distance[k], SLOTS.index(k), k, target))
            if choices:
                *_,k,target = min(choices)
                self.logger, self.until = k,now+25
                out[k] = target
        # A single gold vein does not guarantee four rocks. Complete the
        # shortfall from fresh observations before recalling the stone carrier.
        # A hungry carrier keeps their kit. Count it only for sizing another
        # actor's stone trip, never for placing, donating or consuming it.
        kit = total.copy()
        for k in local.keys()-team.keys():
            h = local[k].get("household") or {}
            m = (h.get("members") or {}).get(k) or {}
            if (h.get("world_id")==world and m.get("verified")
                    and (h.get("alerts") or {}).get(k)=="先解决口粮"):
                held = (_counts(m.get("stock")) & _counts(snapshots[k]["buddy"].get("inventory"))) - _counts(m.get("reserved"))
                if held["goldnugget"]:
                    kit.update(held)
        missing = costs["rocks"] - kit["rocks"]
        if (missing > 0 and kit["goldnugget"] and not any(r.get("_quarry_pending") or mining_active(r) or any(
                t.get("status") not in FINISHED | {"blocked"} and
                (t.get("target") or {}).get("prefab")=="rocks" for t in _board(r)) for r in local.values())):
            choices = []
            for k in ready-out.keys():
                # The steward can finish her own kit instead of waiting at
                # camp for a miner who may be hungry, dead or out of tools.
                steward = k=="buddy2" and snapshots[k]["world"]["day"]>=4
                if steward and not (k==builder and free[k]["goldnugget"] and
                                    free[k]["log"]>=costs["log"] and k not in capped):
                    continue
                job = mining_step(team[k],k,caps[k],"rocks",missing)
                if job:
                    score,target = job
                    if steward and target.get("prefab")!="rocks":
                        continue
                    if any(t.get("target")==target and t.get("status") in ("failed","expired","blocked")
                           for t in _board(team[k])):
                        continue
                    choices.append((score,self._rank_miner(k),bool(free[k]["goldnugget"]),ORDER.index(k),k,target))
            if choices:
                *_,k,target = min(choices)
                out[k] = target
        # One contribution per material. Only hand off at home, in native reach.
        if builder in ready and distance[builder] > 8 and builder not in out and (total["goldnugget"] or
                snapshots[builder]["world"]["day"] >= 4):
            out[builder] = _step_to(snapshots[builder],center,caps[builder])
        sent = False
        for p in MATERIALS:
            if not gap[p]:
                continue
            choices = [k for k in ready if k != builder and free[k][p] and k not in out
                       and "give_buddy" in caps[k]]
            if not choices:
                continue
            src = min(choices,key=lambda k:(distance[k],-free[k][p],k))
            if distance[src] > 8:
                out[src] = _step_to(snapshots[src],center,caps[src])
                continue
            if sent or builder not in ready or builder in out or distance[builder]>8:
                continue
            target = snapshots[builder]["buddy"]
            if _distance(snapshots[src]["buddy"]["position"],target["position"])>3.8:
                out[src] = _step_to(snapshots[src],target["position"],caps[src])
            elif (target.get("inventory") or {}).get(p) or max(len(target.get("inventory") or {}),
                                                               len(target.get("items") or [])) < PACK_WARNING:
                # A builder receiving her first logs has a personal reserve
                # of her own. Its current part has already been deducted.
                kept = team[builder]["household"]["members"][builder].get("keep") or {}
                reserve = max(0, KEEP.get(p,0) - kept.get(p,0))
                out[src] = dict(type="give_buddy",target_buddy_id=builder,prefab=p,
                                count=min(gap[p]+reserve,free[src][p]))
                sent = True
        return {k:v for k,v in out.items() if v}
