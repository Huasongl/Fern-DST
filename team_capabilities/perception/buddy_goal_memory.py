"""First science machine: remember responsibility, never replay a game command."""
from team_capabilities.paths import PROJECT_ROOT
import hashlib
import json
import logging
import queue
import sqlite3
import sys
import threading
from collections import Counter
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT_ROOT / "Fern-DST" / "python"))

from team_capabilities.camp.buddy_camp import materials
from team_capabilities.perception.buddy_experience import folder
from team_capabilities.camp.buddy_foundation import FINISHED, survival_goal
from team_capabilities.expedition.buddy_gather import STACK
from team_capabilities.perception.buddy_household import _counts, _valid, team_world

SLOTS = ("buddy2", "buddy3", "buddy1", "buddy4")
LABS = {"researchlab", "researchlab2"}
COST = Counter(goldnugget=1, rocks=4, log=4)
LOG = logging.getLogger("buddy.game_voice")


def _key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


class GoalJournal:
    """One bounded queue. A failed disk operation never delays the planning thread."""
    def __init__(self, path=None):
        self.path = path or folder() / "camp_goals.sqlite3"
        self.jobs = queue.Queue(maxsize=64)
        self.results = queue.SimpleQueue()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="CampGoalWriter", daemon=True)
        try:
            self.thread.start()
        except RuntimeError:
            self.stop.set()
            LOG.warning("goal journal thread unavailable")

    def send(self, world, record=None):
        if self.stop.is_set():
            return False
        try:
            self.jobs.put_nowait((world, record))
            return True
        except queue.Full:
            return False

    def close(self):
        self.stop.set()

    def _run(self):
        db = None
        try:
            while not self.stop.is_set() or not self.jobs.empty():
                try:
                    world, record = self.jobs.get(timeout=.25)
                except queue.Empty:
                    continue
                try:
                    if db is None:
                        self.path.parent.mkdir(parents=True, exist_ok=True)
                        db = sqlite3.connect(self.path, timeout=.5)
                        db.execute("PRAGMA journal_mode=WAL")
                        db.execute("CREATE TABLE IF NOT EXISTS goals (id INTEGER PRIMARY KEY, "
                                   "world TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP, state TEXT)")
                        db.execute("CREATE INDEX IF NOT EXISTS scoped ON goals(world,id)")
                    if record is None:
                        row = db.execute("SELECT state FROM goals WHERE world=? ORDER BY id DESC LIMIT 1",
                                         (world,)).fetchone()
                        self.results.put((world, json.loads(row[0]) if row else {}))
                    else:
                        with db:
                            db.execute("INSERT INTO goals(world,state) VALUES (?,?)",
                                       (world, json.dumps(record, ensure_ascii=False)))
                            db.execute("DELETE FROM goals WHERE world=? AND id <= "
                                       "(SELECT id FROM goals WHERE world=? ORDER BY id DESC LIMIT 1 OFFSET 512)",
                                       (world, world))
                except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
                    if db is not None:
                        db.close()
                        db = None
                    LOG.warning("goal journal unavailable %s", type(exc).__name__)
                    self.stop.wait(1)
                finally:
                    self.jobs.task_done()
        finally:
            if db is not None:
                db.close()


def _tasks(r):
    return (r.get("current_task_board") or {}).get("tasks") or ()


def _stock(row, slot):
    b = row["observation"].get("buddy") or {}
    m = ((row.get("household") or {}).get("members") or {}).get(slot) or {}
    if not m.get("verified") or b.get("dead") or not row["observation"].get("bound"):
        return Counter()
    return (_counts(m.get("stock")) & _counts(b.get("inventory"))) - _counts(m.get("reserved"))


def lab_known(rows):
    """A mapped station survives loss of sight, but not a missing report or a new world."""
    from team_capabilities.camp.buddy_supply import needs_lab
    for r in rows.values():
        o = r.get("observation") or {}
        hh = r.get("household") or {}
        world = (o.get("world") or {}).get("world_id")
        if ((world and hh.get("world_id")==world and LABS.intersection(hh.get("buildings") or ()))
                or not needs_lab(o,hh)):
            return True
    return False


def prepare(rows, *, independent=False):
    """Allocate each physical item once. A reserved item may still go to the lab builder."""
    for row in rows.values():
        row.pop("_mapped_lab", None)
        row.pop("_lab_hold", None)
        row.pop("_lab_progress", None)
        row.pop("_resume_product", None)
    if set(rows) != set(SLOTS):
        return
    obs = [r.get("observation") or {} for r in rows.values()]
    world = team_world(obs)
    if not world or not any(survival_goal(r) for r in rows.values()):
        return
    if lab_known(rows):
        # Share the milestone, never synthetic visibility or crafting privileges.
        for row in rows.values():
            row["_mapped_lab"] = world
        return
    costs = COST.copy()
    for o in obs:
        recipes = o.get("recipes") or {}
        rec = recipes.get("researchlab") or {}
        if rec.get("buffered"):
            return
        if rec.get("supported") and rec.get("product") == "researchlab" and rec.get("ingredients"):
            costs = materials(rec, recipes, {})
    # Keep a complete physical kit together instead of reserving one piece
    # from an earlier slot and then asking that donor for another handoff.
    for k in sorted(SLOTS, key=lambda s:bool(costs - _stock(rows[s],s))):
        r = rows[k]
        if independent:
            from team_capabilities.combat.buddy_hunts import science_deferral
            if science_deferral(r):
                continue  # Do not lock materials while an offer is declined.
        if (r.get("household") or {}).get("world_id") == world and survival_goal(r):
            have = _stock(r, k) & costs
            r["_lab_hold"] = dict(have)
            costs -= have


def spends_reserve(row, targets):
    """Protect supplies across automated construction and crafting, never survival or user orders."""
    held = _counts(row.get("_lab_hold"))
    if not held or not survival_goal(row) or (row.get("interaction") or {}).get("instruction"):
        return False
    o = row["observation"]
    b, w = o.get("buddy") or {}, o.get("world") or {}
    recipes = o.get("recipes") or {}
    member = ((row.get("household") or {}).get("members") or {}).get(row.get("_camp_slot")) or {}
    free = _counts(b.get("inventory")) - held - _counts(member.get("reserved"))
    required = Counter()
    for t in targets:
        kind, p = t.get("type"), t.get("prefab")
        rid = t.get("recipe_id") or (p if kind == "structure" else None)
        if not rid or rid == "researchlab":
            continue
        if rid in ("campfire", "torch", "heatrock", "winterhat", "earmuffshat"):
            continue
        if rid == "firepit" and (b.get("freezing") or (_valid(b.get("temperature")) and b["temperature"] <= 10)
                                or w.get("phase") == "night"
                                or w.get("phase") == "dusk" and w.get("seconds_until_next_phase", 0) <= 62):
            continue
        rec = recipes.get(rid) or {}
        if rec.get("buffered"):
            continue
        # Count direct ingredients for every planned run first. Refined boards
        # and cut stone already in the bag must not cost raw materials twice.
        spend = materials(rec, {}, {})
        if not spend and rid == "firepit":
            spend = Counter(rocks=12, log=2)
        if kind == "inventory" and rec.get("ingredients"):
            need = max(0, (t.get("count") or 1) - _counts(b.get("inventory"))[p])
            output = max(1, rec.get("output_count") or 1)
            runs = (need + output - 1) // output
            spend = Counter({key:value*runs for key,value in spend.items()})
        required.update(spend)
    combined = dict(ingredients=[dict(prefab=p, count=n) for p,n in required.items()])
    return bool(materials(combined, recipes, free) & held)


class ScienceMemory:
    """Owner is a tie-breaker for equally safe mining jobs, never permission to execute."""
    def __init__(self, journal=None):
        self.journal = journal
        self.world = self.owner = self.identity = None
        self.last = self.progress = None
        self.since = self.saved_at = 0
        self.state = {}
        self.personal = {}
        self.mining_plans = {}
        self.assigned_at = None

    def start(self, rows, now):
        ref = next((r["observation"] for r in rows.values() if r["observation"].get("world")), {})
        world = _key((ref.get("world") or {}).get("world_id"))
        day = (ref.get("world") or {}).get("day") or 0
        tick = ref.get("sampled_at")
        if (self.world != world or self.state.get("day", 0) > day or
                _valid(tick) and _valid(self.state.get("tick")) and self.state["tick"] > tick + 2):
            self.__init__(self.journal)
            self.world, self.since = world, now
            if self.journal:
                self.journal.send(world)
        self.day, self.tick = day, tick
        self.clock = tick if _valid(tick) else now
        self.identities = {k: _key(((r["observation"].get("buddy") or {}).get("guid"),
                                    r.get("intent_version"))) for k, r in rows.items()}
        if self.journal:
            while True:
                try:
                    scope, old = self.journal.results.get_nowait()
                except queue.Empty:
                    break
                if (scope != world or not isinstance(old, dict) or old.get("day") != self.day
                        or not _valid(old.get("tick")) or not _valid(self.tick) or not 0 <= self.tick - old["tick"] < 120):
                    continue
                k = old.get("owner")
                if not self.owner and k in SLOTS and old.get("identity") == self.identities[k]:
                    self.owner, self.identity = k, old["identity"]
                    self.assigned_at = old["tick"]
                if isinstance(old.get("personal"),dict):
                    for slot in SLOTS:
                        item = old["personal"].get(slot)
                        if (isinstance(item, dict) and item.get("identity") == self.identities[slot]
                                and isinstance(item.get("product"),str) and item["product"] in STACK):
                            self.personal.setdefault(slot, dict(identity=self.identities[slot], product=item["product"]))
                if isinstance(old.get("mining_plans"), dict):
                    for slot in SLOTS:
                        mp = old["mining_plans"].get(slot)
                        if (isinstance(mp, dict) and mp.get("identity") == self.identities[slot]
                                and mp.get("prefab") in ("rocks", "goldnugget")):
                            self.mining_plans.setdefault(
                                slot,
                                dict(identity=self.identities[slot], prefab=mp["prefab"], set_at=self.clock),
                            )
        self._collecting(rows)
        self._mining_resume(rows)
        if self.owner:
            r = rows[self.owner]
            if (self.identities[self.owner] != self.identity or (r["observation"].get("buddy") or {}).get("dead")
                    or not survival_goal(r) or (r.get("interaction") or {}).get("instruction")
                    or any(t.get("status") == "cancelled" and t.get("title") == "一本建设" for t in _tasks(r))):
                self.owner = self.identity = None
        return self.owner

    def rotation_due(self):
        return bool(self.owner and self.state.get("stalled") and self.assigned_at is not None
                    and self.clock - self.assigned_at >= 120)

    def _collecting(self, rows):
        """Remember a confirmed stack goal, never restore a GUID, path or command."""
        for k, r in rows.items():
            r.pop("_resume_product", None)
            b = r["observation"].get("buddy") or {}
            item = self.personal.get(k, {})
            if (b.get("dead") or (r.get("interaction") or {}).get("instruction")
                    or not survival_goal(r) or not b.get("guid") or not r.get("intent_version")):
                self.personal.pop(k, None)
                continue
            if item.get("identity") != self.identities[k]:
                item = {}
            for task in _tasks(r):
                target = task.get("target") or {}
                p = target.get("prefab")
                if (not task.get("id","").startswith("bulk_") or target.get("type") != "inventory"
                        or p not in STACK or target.get("count") != STACK[p]):
                    continue
                if task.get("status") in FINISHED:
                    if item.get("product") == p:
                        item = {}
                else:
                    item = dict(identity=self.identities[k], product=p)
                    break
            p = item.get("product")
            if not p or _counts(b.get("inventory"))[p] >= STACK[p]:
                self.personal.pop(k, None)
                continue
            self.personal[k] = item
            r["_resume_product"] = p

    def record_mining(self, slot, prefab, now=None):
        """Persist long-term construction mining intent across meal/avoidance interruptions."""
        if slot not in SLOTS or prefab not in ("rocks", "goldnugget"):
            return
        ident = (getattr(self, "identities", None) or {}).get(slot)
        clock = getattr(self, "clock", None)
        if not _valid(clock):
            clock = now if _valid(now) else 0
        self.mining_plans[slot] = dict(identity=ident, prefab=prefab, set_at=clock)

    def clear_mining(self, slot):
        self.mining_plans.pop(slot, None)

    def _mining_resume(self, rows):
        """Keep long-term mining intent alive through eating and temporary danger avoidance."""
        for k, r in rows.items():
            r.pop("_resume_mining", None)
            b = (r.get("observation") or {}).get("buddy") or {}
            plan = self.mining_plans.get(k)
            if (b.get("dead") or (r.get("interaction") or {}).get("instruction")
                    or not survival_goal(r) or not b.get("guid") or not r.get("intent_version")):
                self.mining_plans.pop(k, None)
                continue
            ident = self.identities.get(k)
            for task in _tasks(r):
                target = task.get("target") or {}
                p = target.get("prefab")
                if (task.get("status") not in FINISHED and target.get("type") == "inventory"
                        and p in ("rocks", "goldnugget")
                        and task.get("title") in ("营地建设", "一本建设", "矿区连采", "首金协作")):
                    plan = dict(identity=ident, prefab=p, set_at=self.clock)
                    self.mining_plans[k] = plan
                    break
            if not plan:
                continue
            if plan.get("identity") and plan["identity"] != ident:
                self.mining_plans.pop(k, None)
                continue
            set_at = plan.get("set_at")
            if _valid(set_at) and _valid(self.clock) and self.clock - set_at > 480:
                self.mining_plans.pop(k, None)
                continue
            r["_resume_mining"] = plan["prefab"]

    def record(self, rows, science, orders, now):
        hh = next((r["household"] for r in rows.values() if r.get("household")), {})
        built = lab_known(rows)
        # Physical custody remains visible even when the carrier can't act.
        # Do not confuse a temporarily ineligible carrier with missing supplies.
        costs = science.costs
        carriers = [s for s in SLOTS if not built and costs and (rows.get(s) or {}).get("observation")
                    and not (costs - _stock(rows[s],s))]
        willing = [s for s in carriers if s not in getattr(science, "declined", {})]
        builder = science.builder or (willing[0] if willing else "buddy2")
        member = (hh.get("members") or {}).get(builder) or {}
        on_hand = _stock(rows[builder], builder)
        for job in member.get("jobs") or ():
            if job.get("kind") == "structure" and job.get("prefab") == "researchlab":
                on_hand.update(_counts(job.get("reserved")))
        gap = dict(costs - on_hand) if not built else {}
        active = {k for k,r in rows.items() for t in _tasks(r)
                  if t.get("status") not in FINISHED and t.get("status") != "blocked"
                  and (t.get("title") == "一本建设" or (t.get("target") or {}).get("prefab") in LABS)}
        proposals = {k: t.get("prefab") or t["type"] for k, (label,t) in orders.items() if label == "一本建设"}
        if built or not gap.get("rocks"):
            self.owner = self.identity = None
        # Only real, usable inventory or a building changes progress, never a proposal.
        measured = (built, builder, tuple(sorted(gap.items())))
        clock = self.clock
        if measured != self.progress:
            self.since, self.progress = clock, measured
        overdue = not built and clock - self.since >= 120
        if built:
            stage = "已建成"
        elif active:
            stage = "执行中"
        elif proposals:
            stage = "待接单"
        elif science.waiting or hh.get("transfers"):
            stage = "等候交接"
        elif science.reasons.get("team") == "已有建造任务，等待建筑确认":
            stage = "等待建造确认"
        elif science.reasons.get("team") == "已见科技站或等待现场确认":
            stage = "等待现场核实"
        elif not gap or carriers:
            stage = "材料齐备待施工"
        else:
            stage = "等待补料"
        self.state = dict(day=self.day, tick=self.tick, stage=stage, builder=builder, gap=gap, carriers=carriers,
                          owner=self.owner, identity=self.identity, active=sorted(active), proposed=proposals,
                          blocked={} if built else dict(science.reasons), stalled=overdue,
                          personal=dict(self.personal),
                          mining_plans=dict(self.mining_plans),
                          held={k:r["_lab_hold"] for k,r in rows.items() if r.get("_lab_hold")})
        if not built:
            brief = dict(建造者=builder, 持齐者=carriers, 待补=gap, 补石负责人=self.owner, 状态=stage, 长时无进展=overdue)
            for r in rows.values():
                r["_lab_progress"] = brief
        self.save(now, force=built and (self.last or {}).get("stage") != "已建成")

    def receipt(self, slot, task, accepted, now):
        if not self.state or task.get("title") != "一本建设":
            return
        target = task.get("target") or {}
        if accepted and target.get("type") == "inventory" and target.get("prefab") == "rocks":
            if self.owner != slot:
                self.assigned_at = self.clock
            self.owner, self.identity = slot, self.identities[slot]
        if target.get("type")=="structure" and target.get("prefab")=="researchlab":
            self.state["stage"] = "建造任务已接单" if accepted else "建造任务被拒"
        self.state = dict(self.state, owner=self.owner, identity=self.identity,
                          receipt=[slot, target.get("prefab") or target.get("type"), bool(accepted)])
        self.save(now, force=True)

    def save(self, now, force=False):
        if not self.journal:
            return
        key = {k:v for k,v in self.state.items() if k != "tick"}
        if not force and (now - self.saved_at < 2 or key == self.last and now - self.saved_at < 45):
            return
        if self.journal.send(self.world, self.state):
            self.last, self.saved_at = key, now


def latest(path=None):
    """Read the most recent checkpoint for diagnostics, without creating a database."""
    path = path or folder() / "camp_goals.sqlite3"
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        row = db.execute("SELECT utc,state FROM goals ORDER BY id DESC LIMIT 1").fetchone()
    if row:
        utc, state = row[0], json.loads(row[1])
        return dict(记录时间UTC=utc, 游戏日=state["day"], 一本=state["stage"], 建造者=state["builder"],
                    待补=state["gap"], 持齐者=state.get("carriers",[]), 补石负责人=state["owner"], 已预留=state["held"],
                    执行中=state["active"], 提议=state["proposed"], 受阻原因=state["blocked"],
                    持续未推进=state["stalled"], 采集记忆={k:v["product"] for k,v in state["personal"].items()})


if __name__ == "__main__":
    print(json.dumps(latest() or "尚无四人营地记录", ensure_ascii=False, indent=2))
