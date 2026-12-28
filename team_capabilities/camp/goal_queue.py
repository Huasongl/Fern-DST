"""Four-player goals live above the one-action executor. Never synthesize receipts."""
from dataclasses import dataclass, field
from team_capabilities.combat.hunt_goal import HuntGoal

from team_capabilities.camp.buddy_camp import materials
from team_capabilities.camp.buddy_camp_steward import _home
from team_capabilities.camp.buddy_foundation import _distance
from team_capabilities.camp.buddy_production_shift import OPENING, PARTS, _squad_goods
from team_capabilities.perception.buddy_household import ACTIVE, lost_site, planning_sites, _valid

BUILDINGS = ("researchlab", "cookpot", "firepit", "researchlab2", "tent")
FAILED = {"blocked", "expired", "interrupted", "failed", "cancelled"}


@dataclass
class Goal:
    owner: str = ""
    stage: str = "待安排"
    missing: dict = field(default_factory=dict)


def _estimate(cost):
    return dict(supported=True, ingredients=[dict(prefab=p, count=n) for p,n in cost.items()])


def _clock(obs):
    w = obs.get("world") or {}
    day, phase, left = w.get("day"), w.get("phase"), w.get("seconds_until_next_phase")
    if _valid(day) and phase in ("day","dusk","night") and _valid(left):
        return day, ("day","dusk","night").index(phase), -left


class GoalQueue:
    """Intent is persistent within a run. Only current observations grant permission."""
    def __init__(self):
        self.world = self.clock = None
        self.pending = {}
        self.built = set()
        self.exploring = {}
        self.interrupted = {}
        self.steps = {}
        self.review = set()
        self.streak = {}
        self.hunts = {}

    def begin(self, world, rows):
        clock = _clock((rows.get("buddy2") or {}).get("observation") or {})
        rewind = bool(clock and self.clock and (clock[:2] < self.clock[:2] or
                      clock[:2] == self.clock[:2] and clock[2] < self.clock[2]-2))
        if world != self.world or rewind:
            self.__init__()
            self.world = world
        self.clock = clock or self.clock
        return rewind

    def accepted(self, slot, task):
        """A successful submission can establish responsibility, never completion."""
        target = task.get("target") or {}
        name = target.get("recipe_id") or target.get("prefab")
        if target.get("type") == "ignite_tree" or name == "charcoal":
            name = "cookpot"
        elif task.get("title") == "一本建设" and name not in BUILDINGS:
            name = "researchlab"
        if name not in self.pending:
            return
        goal = self.pending[name]
        if not goal.owner or target.get("type") == "structure":
            goal.owner = slot
        self.steps[slot] = (task.get("id"), name)
        self.streak[slot] = self.streak.get(slot, 0) + 1

    def reviewed(self, slot):
        self.review.discard(slot)
        self.streak.pop(slot, None)

    def _release(self, slot):
        self.steps.pop(slot, None)
        for goal in self.pending.values():
            if goal.owner == slot:
                goal.owner = ""

    def _observe_actor(self, slot, row):
        buddy = row["observation"].get("buddy") or {}
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        if buddy.get("dead"):
            self._release(slot)
            self.exploring.pop(slot, None)
            self.interrupted.pop(slot, None)
            self.reviewed(slot)
            return
        active = [t for t in tasks if t.get("status") in ACTIVE]
        # Only an actual replacement board releases a worker. Waiting for a
        # reply or temporarily losing sight of a tree is not a refusal.
        replacement = next((t for t in active if (t.get("target") or {}).get("type") == "explore"
                            and not (t.get("id") or "").startswith(("0_camp_", "bulk_"))), None)
        if replacement:
            self._release(slot)
            self.reviewed(slot)
        if slot in self.exploring and not any(t.get("id")==self.exploring[slot] for t in tasks):
            self.exploring.pop(slot)
        for task in tasks:
            target = task.get("target") or {}
            status = task.get("status")
            if status in ACTIVE and target.get("type") == "explore":
                self.exploring[slot] = task.get("id")
                self.interrupted.pop(slot, None)
            elif slot in self.exploring and task.get("id") == self.exploring[slot]:
                if status == "done" or status == "cancelled":
                    self.exploring.pop(slot)
                elif status in FAILED:
                    self.exploring.pop(slot)
                    self.interrupted[slot] = list(target.get("stop_on_products") or ())[:4]
                    self.review.add(slot)
            if status in ACTIVE and target.get("type") == "structure" and target.get("prefab") in self.pending:
                self.pending[target["prefab"]].owner = slot
            step = self.steps.get(slot)
            if step and task.get("id") == step[0] and status in FAILED | {"done"}:
                self.steps.pop(slot)
                if status in FAILED:
                    self.review.add(slot)
                    if step[1] in self.pending and self.pending[step[1]].owner == slot:
                        self.pending[step[1]].owner = ""
        if self.streak.get(slot, 0) >= 3 and not row.get("active_task_id"):
            self.review.add(slot)

    def observe(self, rows, shift):
        # Count visible structures, never a submitted order, a buffer or a stale location.
        live = [r for r in rows.values() if (r["observation"].get("world") or {}).get("world_id")==self.world
                and not (r["observation"].get("buddy") or {}).get("dead")]
        if not live:
            return
        leader = rows.get("buddy2")
        row = leader if any(r is leader for r in live) else live[0]
        home = _home(row)
        recipes = {p: _estimate(cost) for p,cost in PARTS.items()}
        seen, uncertain = set(), set()
        for r in live:
            o = r["observation"]
            for name, rec in (o.get("recipes") or {}).items():
                if isinstance(rec,dict) and rec.get("supported") and (rec.get("ingredients") or rec.get("buffered")):
                    if not (recipes.get(name) or {}).get("buffered"):
                        recipes[name] = rec
            if home:
                for site in planning_sites(o, r.get("household")):
                    if site.get("prefab") in BUILDINGS and _distance(site,home) <= 14:
                        (seen if site.get("status")=="observed" else uncertain).add(site["prefab"])
        if home:
            self.built.difference_update({p for p in self.built if any(lost_site(r,p,home) for r in live)})
        self.built.update(seen)
        complete = self.built.copy()
        if "researchlab2" in complete:
            complete.add("researchlab")
        hh = row.get("household") or {}
        stock = (_squad_goods(row) if hh.get("world_id")==self.world and hh.get("complete")
                 and not hh.get("transfers") else None)
        for name in BUILDINGS:
            if name in complete:
                self.pending.pop(name, None)
                continue
            if name not in recipes and name not in OPENING and name not in self.pending:
                continue
            goal = self.pending.setdefault(name, Goal())
            recipe = recipes.get(name) or _estimate(OPENING.get(name,{}))
            goal.missing = dict(materials(recipe,recipes,stock)) if stock is not None else {}
            goal.stage = ("待核实建筑" if name in uncertain else "待放置" if recipe.get("buffered")
                          else "待核实材料" if stock is None or not recipe.get("ingredients")
                          else "备料" if goal.missing else "核对科技和施工条件")
        for slot,r in rows.items():
            self._observe_actor(slot,r)
        # Legacy charcoal ordering and the shared queue must agree on ownership.
        if "cookpot" in self.pending:
            shift.pot_lead = self.pending["cookpot"].owner or None
        else:
            shift.pot_lead = None
        marks = [m for m in shift.overnight.values() if m.get("confirmed")]
        summary = {p:dict(状态=g.stage, 负责人=g.owner or None, 单项目估缺=g.missing)
                   for p,g in self.pending.items()}
        for slot,r in rows.items():
            r["_goal_queue"] = dict(建造=summary, 探索中=sorted(self.exploring),
                                    本人中断的探索物资=self.interrupted.get(slot),
                                    本人点燃待复查=sum(m.get("slot")==slot for m in marks))
            if not any(r is current for current in live):
                self.hunts.pop(slot, None)
                continue
            if slot not in self.hunts:
                self.hunts[slot] = HuntGoal()
            goal = self.hunts[slot].observe(r)
            if goal:
                r["_goal_queue"]["大肉"] = goal
