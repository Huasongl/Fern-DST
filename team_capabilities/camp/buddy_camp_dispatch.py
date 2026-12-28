"""Local four-actor camp dispatch. Decisions use one snapshot, execution stays on native boards."""
import logging
from math import floor
from uuid import uuid4

from team_capabilities.camp.buddy_camp_pantry import (
    CampPantry, CAMP_RADIUS, CAMP_FIRE_HANDOFF_RADIUS, MEAL_STEP_LIMIT, PANTRY_FOODS, allowed_transfer, lit_camp_fire,
)
from team_capabilities.camp.buddy_camp_projects import CampProjects, _burnt_tree, _nearby, project_stock
from team_capabilities.camp.goal_queue import GoalQueue
from team_capabilities.camp.buddy_production_shift import can_tend_charcoal
from team_capabilities.combat.buddy_hunts import COOKED, guard_short
from team_capabilities.food.buddy_kitchen import idle_meal
from team_capabilities.camp.buddy_camp_steward import CampSteward, _allowed, local_target, needs_rescue, on_duty
from team_capabilities.runtime.buddy_config import DEFAULT_FORAGER_BLOCKED, DEFAULT_TRANSPLANTER_BLOCKED, DEFAULT_COMBAT_SCOUT_BLOCKED
from team_capabilities.survival.buddy_evening import spectator, tent_assignments
from team_capabilities.survival.buddy_light20 import stow_torch
from team_capabilities.camp.buddy_foundation import _distance, _point, FINISHED, survival_goal
from team_capabilities.perception.buddy_household import _counts, _valid, inventory_room, team_world, planning_sites
from team_capabilities.camp.buddy_science_start import ScienceStart
from team_capabilities.perception.buddy_goal_memory import ScienceMemory, prepare, spends_reserve
from team_capabilities.camp.buddy_stockpile import supplies_chest, PER_BUDDY
from team_capabilities.camp.buddy_warehouse import BATCH, CARRY
from executor.board_contract import validate_plan


DEFAULTS = {"buddy1": DEFAULT_FORAGER_BLOCKED, "buddy3": DEFAULT_TRANSPLANTER_BLOCKED,
            "buddy4": DEFAULT_COMBAT_SCOUT_BLOCKED}
SLOTS = frozenset(DEFAULTS) | {"buddy2"}
STORAGE = {"deposit","withdraw"}
CAMP_PREFIX = "0_camp_"
SCIENCE, PANTRY, STEWARD, STORE = "一本建设", "营地补给", "营地管理", "余料入箱"
REST, KITCHEN, GARDEN = "帐篷休息", "营地备餐", "营地农务"
LOG = logging.getLogger("buddy.game_voice")


def _hold_for_charcoal(miner, stage, denied):
    if stage not in ("burning", "burnt") or not can_tend_charcoal(miner):
        return False
    if stage == "burning":
        return True
    # A burnt neighbor can mask an active fire before it appears in work_targets.
    trees = (miner["observation"].get("camp_work") or {}).get("trees") or ()
    return (any(t.get("status") == "burning" for t in trees)
            and not (_nearby(miner, "charcoal") or _burnt_tree(miner, denied)))


def _charcoal_retreat(obs, tasks, denied):
    """Leave the heat without crossing another fire or losing sight of the burn."""
    pos = obs["buddy"].get("position")
    if (not _point(pos) or "move" not in (obs.get("capabilities") or ())
            or {"move", "move_to"}.intersection(denied)):
        return
    grid = obs.get("perception") or {}
    camp = obs.get("camp_work") or {}
    scan_radius = camp.get("charcoal_scan_radius")
    if scan_radius is None:
        scan_radius = 8
    if not _valid(scan_radius) or scan_radius <= 0:
        return
    # Keep the tree in the 15-unit work scan, outside the ten-unit heater.
    fallback_radius = 15
    trees = [t for t in camp.get("trees") or ()
             if _point(t) and t.get("status") == "burning"]
    fires = [(t, 4.5) for t in trees]
    for h in grid.get("hazards") or ():
        if _point(h) and h.get("kind") == "fire":
            radius = h.get("radius")
            fires.append((h, max(4.5, radius + .5) if _valid(radius) else 4.5))
    if not any(_distance(pos, f) <= max(10,limit) for f, limit in fires):
        return
    watch = trees or [h for h, _ in fires]

    # Sparse radial samples can miss the entire safe band around the tree.
    points = list(grid.get("points") or ())
    size = grid.get("cell_size", 4)
    if _valid(size) and 0 < size <= 8:
        gx, gz = (floor(pos[k] / size + .5) for k in ("x", "z"))
        points.extend(dict(c, x=c["gx"] * size, z=c["gz"] * size)
                      for c in grid.get("cells") or ()
                      if c.get("land") is True and _valid(c.get("gx")) and _valid(c.get("gz"))
                      and 0 < max(abs(c["gx"] - gx), abs(c["gz"] - gz)) <= 4)
    failed = [t["target"] for t in tasks if t.get("status") in ("failed", "expired", "blocked")
              and (t.get("target") or {}).get("type") == "move_to"]

    def safe(p):
        if (not _point(p) or p.get("reachable") is False or p.get("walkable") is False
                or _distance(pos, p) <= 1.5
                or any(_distance(p, old) < .1 for old in failed)
                or not any(_distance(p, f) <= fallback_radius for f in watch)):
            return False
        dx, dz = p["x"] - pos["x"], p["z"] - pos["z"]
        for fire, limit in fires:
            if _distance(p, fire) < max(limit + .5, min(10,_distance(pos,fire)+1)):
                return False
            # Never walk deeper into the fire to reach a safe endpoint.
            along = ((fire["x"] - pos["x"]) * dx + (fire["z"] - pos["z"]) * dz) / (dx*dx + dz*dz)
            if 0 < along < 1 and _distance(dict(x=pos["x"]+along*dx, z=pos["z"]+along*dz), fire) <= limit:
                return False
        return True

    def priority(p):
        clearance = min(_distance(p,f) for f,_ in fires)
        return (-min(clearance,12), _distance(pos, p))

    best = min(filter(safe, points), key=priority, default=None)
    if best:
        return dict(type="move_to", x=best["x"], z=best["z"], arrival_radius=1.5)


def _axe_twigs(miner, views, occupied):
    """Pass spare twigs within reach before the charcoal scout and miner split up."""
    from team_capabilities.camp.buddy_production_shift import kitchen_gap, _burn_torch, _can_burn_here
    from team_capabilities.survival.buddy_ration20 import _idle
    from team_capabilities.planning.food_handoff import busy_for_sharing
    o=miner["observation"]
    b, w=o["buddy"],o["world"]
    home=(o.get("places") or {}).get("home") or miner.get("camp_portal")
    if (w.get("phase")!="day" or w.get("seconds_until_next_phase",0)<90 or not home
            or not _can_burn_here(miner) or _distance(b["position"],home)>CAMP_RADIUS
            or not _idle(miner,"buddy3",w["world_id"]) or not kitchen_gap(miner).get("首锅缺炭")
            or not inventory_room(b,"twigs") or not (o.get("recipes") or {}).get("axe",{}).get("supported")
            or any(t.get("usable") and "CHOP" in (t.get("tools") or ()) for t in o.get("equipment") or ())):
        return {}
    bag=_counts(b.get("inventory"))-_counts(miner["household"]["members"]["buddy3"].get("reserved"))
    if bag["twigs"] >= (1 if _burn_torch(o) else 3) or not bag["flint"] or bag["axe"]:
        return {}
    count = 3 - bag["twigs"]
    for slot in sorted(views.keys()-occupied-{"buddy3"}):
        donor=views[slot]
        obs=donor["observation"]
        db=obs["buddy"]
        if (busy_for_sharing(donor) or not _idle(donor,slot,w["world_id"])
                or "give_buddy" not in obs.get("capabilities",())
                or db["hunger"]<.5*db["hunger_max"] or _distance(db["position"],b["position"])>3
                or _distance(db["position"],home)>CAMP_RADIUS):
            continue
        member=donor["household"]["members"][slot]
        free=_counts(db.get("inventory"))-_counts(member.get("reserved"))
        if free["twigs"]>=10 and _counts(member.get("available"))["twigs"]>=count:
            return {slot:dict(type="give_buddy",prefab="twigs",count=count,target_buddy_id="buddy3")}
    return {}


def _tasks(row):
    return (row.get("current_task_board") or {}).get("tasks") or ()


def _low(task, *, finish_lab=False):
    target = task.get("target") or {}
    return (task.get("id","").startswith(("0_snack_", "bulk_")) and not task.get("at")
            and task.get("title") not in {"首金协作","矿区连采","回收遗物","个人照明","备火把材料","营地照明","肉食支援",
                                          "护卫备战","核实猎场","外出找猎场","拾取猎获","猎取蛙腿","猎取蛛丝"}
            and not target.get("pickup_guid") and not target.get("source_prefabs")
            and not {"goldnugget","rocks"}.intersection(target.get("stop_on_products") or ())
            and not task.get("depends_on") and not target.get("recipe_id")
            and (target.get("type") == "explore" or target.get("type") == "inventory"
                 and (target.get("prefab") in {"cutgrass","twigs","flint","carrot","berries","berries_juicy","seeds","petals"}
                      or finish_lab and task["id"].startswith("bulk_") and target.get("prefab") in {"log","rocks"})))


def _plain_rest(row,live):
    if len(live) != 1 or (row.get("current_task_board") or {}).get("residence_constraint"):
        return None
    t = live[0]
    if ((t.get("target") or {}).get("type") == "stay" and not t.get("at")
            and not t.get("depends_on") and not (row.get("interaction") or {}).get("instruction")):
        return t.get("id") or None


def _meal_preview(row,slot):
    """Allow a single pantry turn during camp idling or a blocked food search."""
    live=[t for t in _tasks(row) if t.get("status") not in FINISHED]
    if not live or (row.get("interaction") or {}).get("messages"):
        return
    area=(row.get("current_task_board") or {}).get("residence_constraint")
    if area:
        home=((row.get("observation") or {}).get("places") or {}).get("home") or {}
        stays={t.get("id") for t in live if (t.get("target") or {}).get("type")=="stay_home"}
        if (not area.get("holding") or not stays or set(area.get("task_ids") or ())!=stays
                or not home.get("id") or area.get("home_id")!=home["id"]):
            return
    ids={t.get("id") for t in live}
    if not all(ids) or any(t.get("at") or t.get("deadline") or t.get("team_depends_on")
                           or t.get("depends_on_team") or set(t.get("depends_on") or ())-ids for t in live):
        return
    for t in live:
        target=t.get("target") or {}
        if target.get("type") in ("stay","stay_home"):
            continue
        if (slot=="buddy4" and len(live)==1 and t.get("status")=="blocked"
                and t.get("id","").startswith("0_snack_") and target.get("type")=="equip"
                and target.get("prefab")=="torch" and lit_camp_fire(row)):
            continue
        if (len(live)==1 and row.get("_independent_cook") and t.get("status")=="blocked"
                and target.get("type")=="hunger_ratio"):
            # A stalled hunger goal can receive a meal in place, without cancelling the goal.
            continue
        if (t.get("status")!="blocked" or target.get("type") not in ("inventory","eat")
                or target.get("prefab") not in PANTRY_FOODS | {"seeds","seeds_cooked","acorn"}
                or target.get("recipe_id") or target.get("pickup_guid")):
            return
    hh=row.get("household") or {}
    members=hh.get("members") or {}
    me=members.get(slot) or {}
    if any(j.get("id") not in ids for j in me.get("jobs") or ()):
        return
    # Expose only a pantry preview. The live board retains its home constraint.
    view=dict(row,household=dict(hh,members={**members,slot:dict(me,jobs=[])}),
              current_task_board=dict(row.get("current_task_board") or {},tasks=[],residence_constraint=None))
    view=_preview(view,slot)
    if view:
        view["_meal_ids"]=ids
        view["_blocked_meal_step"] = all(
            t.get("status") == "blocked" and (t.get("target") or {}).get("type") in ("hunger_ratio","inventory","eat","equip")
            for t in live)
    return view


def _preview(row,slot,*,expedition=False):
    """Ignore only replaceable low-priority local work, never a running native action."""
    o = row.get("observation") or {}
    if (not row.get("ready") or row.get("paused") or row.get("active_task_id")
            or (o.get("action") or {}).get("status")=="running"
            or (row.get("interaction") or {}).get("instruction") or not spectator(row)
            or not survival_goal(row) or (o.get("buddy") or {}).get("dead")
            or row.get("review_reason") in ("return_at_risk","return_deadline_missed")):
        return None
    tasks = _tasks(row)
    live = [t for t in tasks if t.get("status") not in FINISHED]
    rest = None if expedition else _plain_rest(row,live)
    # A gap between two pickups does not make the scout idle. Keep routine
    # camp chores behind a healthy first expedition until the gold comes in.
    if not expedition and any(t.get("id","").startswith("bulk_") and t.get("status")!="blocked" for t in live):
        from team_capabilities.expedition.buddy_gather import first_gold_shift,safe_window
        if first_gold_shift(row) and safe_window(row) and not on_duty(row,slot):
            return None
    hh = row.get("household") or {}
    finish_lab = (not expedition and (hh.get("stock") or {}).get("goldnugget")
                  and not row.get("_mapped_lab")
                  and not {"researchlab","researchlab2"}.intersection(hh.get("buildings") or ()))
    if not rest and not all(_low(t,finish_lab=finish_lab) or not expedition and t.get("id","").startswith(CAMP_PREFIX)
               and t.get("status")=="blocked" for t in live):
        return None
    ids = {t["id"] for t in live}
    if any(ids.intersection(t.get("depends_on") or ()) for t in tasks):
        return None
    members = hh.get("members") or {}
    me = members.get(slot) or {}
    if not me.get("verified") or any(j.get("id") not in ids for j in me.get("jobs") or ()):
        return None
    view = dict(row, household=dict(hh,members={**members,slot:dict(me,jobs=[])}))
    if rest:
        view["_pantry_rest"] = rest
    view["current_task_board"] = dict(row.get("current_task_board") or {},tasks=[
        t if t.get("status") in {"done","failed","expired"} else dict(t,status="failed")
        for t in tasks if t not in live or not _low(t,finish_lab=finish_lab)])
    return view




def _blocked_planting(row):
    """A temporary charcoal turn may coexist with a fully stalled forestry chain."""
    board = row.get("current_task_board") or {}
    live = [t for t in _tasks(row) if t.get("status") not in FINISHED]
    if (not row.get("_independent_cook") or board.get("residence_constraint")
            or (row.get("interaction") or {}).get("messages")
            or row["observation"]["world"].get("phase") not in ("day","dusk")
            or not any(t["target"].get("type") == "deploy" and t["target"].get("prefab") in
                       ("acorn","pinecone") for t in live)):
        return
    ids = {t["id"] for t in live}
    for t in live:
        goal = t["target"]
        if (t.get("status") != "blocked" or t.get("at") or t.get("depends_on_team")
                or set(t.get("depends_on") or ()) - ids or goal.get("pickup_guid")
                or goal["type"] not in {"move_to","deploy","inventory","visit_building"}
                or goal.get("prefab") not in (None,"acorn","pinecone","twigs","flint","shovel")):
            return
    hh = row["household"]
    miner = hh["members"]["buddy3"]
    if any(j.get("id") not in ids for j in miner.get("jobs") or ()):
        return
    # Leave the real board and material reservations untouched.
    preview = dict(row, current_task_board=dict(board,tasks=[]),
                   household=dict(hh,members={**hh["members"],"buddy3":dict(miner,jobs=[])}))
    view = _preview(preview,"buddy3")
    if view:
        view["_forestry_gap"] = ids
    return view


def expedition_view(row,slot):
    """Preview one ordinary interruption. A real replacement is atomic on acceptance."""
    live=[t for t in _tasks(row) if t.get("status") not in FINISHED]
    if not live:
        return row
    if len(live)!=1 or not _low(live[0]):
        return row
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    if (b.get("hunger",0)<=.5*b.get("hunger_max",1) or o.get("escape")
            or b.get("freezing") or b.get("overheating") or not (o.get("world") or {}).get("world_id")):
        return row
    view=_preview(row,slot,expedition=True)
    if not view:
        return row
    view["_replace_id"]=live[0]["id"]
    return view


def local_permissions(slot,row,denied):
    # Standard remote planners cannot address containers. The local deposit/
    # withdrawal exception is only for the game-certified team bin, not custom roles.
    farm = (row["observation"].get("farm") or {})
    if (slot in DEFAULTS and set(denied)==set(DEFAULTS[slot])
            and farm.get("team_storage") is True and farm.get("shared_supplies") is True
            and supplies_chest(row["observation"])):
        return set(denied)-STORAGE
    return set(denied)


def stage_material(row,slot):
    o = row["observation"]
    b = o["buddy"]
    hh = row.get("household") or {}
    home = (o.get("places") or {}).get("home") or row.get("camp_portal")
    if (slot=="buddy2" or not (o.get("farm") or {}).get("team_storage") or "storage" not in o.get("capabilities",())
            or _distance(home,b.get("position"))>8 or hh.get("transfers") or hh.get("alerts",{}).get(slot)
            or (o.get("world") or {}).get("phase") not in ("day","dusk")
            or b.get("hunger",0) <= .5*b.get("hunger_max",1) or o.get("escape") or o.get("enemies")
            or (o.get("perception") or {}).get("hazards")):
        return
    chest = supplies_chest(o)
    if not chest or (chest.get("free_slots") or 0)<=1:
        return  # leave a free slot for food
    member = hh["members"][slot]
    free = _counts(member.get("available")) & _counts(b.get("inventory"))
    surplus = project_stock(row,free) - _counts(CARRY)
    for name,n in surplus.most_common():
        if name not in PER_BUDDY or n<3:
            continue
        if (name in {"goldnugget","log","rocks"} and not row.get("_mapped_lab")
                and not {"researchlab","researchlab2"}.intersection(hh.get("buildings") or ())):
            continue
        return dict(type="deposit",prefab=name,count=min(BATCH,n),container_guid=chest["guid"])


def duplicate_build(row,target):
    """Reject new autonomous placements against remembered sites, not player orders."""
    if (target.get("type")!="structure" or not survival_goal(row)
            or (row.get("interaction") or {}).get("instruction")):
        return False
    kind = target.get("prefab") or target.get("recipe_id")
    if not kind or kind in ("campfire","coldfire"):
        return False
    o = row.get("observation") or {}
    hh = row.get("household") or {}
    from team_capabilities.camp.buddy_foundation import camp_anchor
    home = camp_anchor(o, hh, row.get("camp_portal"))
    if not home or _distance(home,target)>14:
        return False
    sites = [v for v in planning_sites(o,hh) if _distance(v,home)<=14 and
             (v["prefab"]==kind or kind=="researchlab" and v["prefab"]=="researchlab2")]
    if not sites:
        return False
    # Intentional expansion is possible after a fresh check, including scoped bins.
    if any(v.get("status")=="unconfirmed" for v in sites):
        return True
    if kind=="treasurechest":
        return len(sites)>=2
    if kind=="cookpot":
        # A local expansion must re-prove the backlog, even at board validation.
        from team_capabilities.food.buddy_kitchen import needs_extra_pot
        from team_capabilities.perception.buddy_household import _counts
        slot = o.get("buddy_id")
        member = (hh.get("members") or {}).get(slot) or {}
        free = _counts(member.get("available")) & _counts((o.get("buddy") or {}).get("inventory"))
        if row.get("_duo_kitchen") or row.get("_independent_cook"):
            return row.get("_peer_building_pot") or not needs_extra_pot(row, free)
        # Compatibility with legacy team planning.
        return len(hh.get("members") or {})<3 or len(sites)>=2
    if kind in ("tent","meatrack"):
        size = len(hh.get("members") or {})
        return len(sites)>=(max(1,size) if kind=="tent" else (3 if size>=3 else 1))
    return any(_distance(v,target)<=target.get("radius",6) for v in sites) or kind in (
        "researchlab","researchlab2","firepit","coldfirepit","icebox","birdcage")


def camp_constraint(row,slot,target,*,independent_plan=False):
    if spends_reserve(row, [target]) or duplicate_build(row,target):
        return False
    # Independent AI plans passed check_sharing. The local steward's radius
    # and the pantry scheduling policy apply only to automatic chores.
    if independent_plan:
        return True
    if not row.get("_camp_team") or not survival_goal(row) or (row.get("interaction") or {}).get("instruction"):
        return True
    if target.get("type")=="give_buddy" and target.get("prefab") in PANTRY_FOODS:
        # Food movement is issued exclusively by the local, same-camp scheduler.
        return False
    return not on_duty(row,slot) or needs_rescue(row) or local_target(row,target)


class CampDispatch:
    def __init__(self, journal=None):
        from team_capabilities.camp.solo_nursery import Nursery
        self.nursery=Nursery()
        self.memory = ScienceMemory(journal)
        self.science = ScienceStart()
        self.projects = CampProjects()
        self.goals = GoalQueue()
        self.steward = CampSteward()
        self.pantry = CampPantry()
        self.receivers = set()
        self.enabled = False
        self.orders = {}
        self.views = {}
        self._recent = {}
        self._garden_turns = {}
        self.solo_quarry = None

    @staticmethod
    def _identity(row):
        obs = row["observation"]
        return (obs["world"].get("world_id"),obs["buddy"].get("guid"),row.get("intent_version"))

    def accepted(self,slot,row,task,now):
        """Only accepted boards spend a turn. Inventory still comes from observation."""
        title = task.get("title")
        target = task.get("target") or {}
        if row.get("_goal_queue") and title in (SCIENCE, "营地建设"):
            self.goals.accepted(slot, task)
        if title in ("营地建设", SCIENCE, "矿区连采", "首金协作") and target.get("type") == "inventory":
            if target.get("prefab") in ("rocks", "goldnugget"):
                self.memory.record_mining(slot, target["prefab"], now)
        if title=="营地移栽":
            self.nursery.accepted(task["target"])
            return
        if title=="营地建设":
            self.projects.shift.accepted(slot,row,task,now)
            if self.solo_quarry and slot=="buddy1" and (len(self.views)==1 or self.views.get(slot,{}).get("_duo_kitchen")):
                self.solo_quarry.accepted(row,task["target"])
            return
        if title == SCIENCE:
            self.memory.receipt(slot, task, True, now)
            return
        if title not in (GARDEN,KITCHEN):
            return
        key = self._identity(row)
        self._recent[slot,title] = (key,task["target"],now)
        if title == GARDEN:
            self._garden_turns[slot] = (key,self._turns(slot,row,now)[-1:] + [now])

    def _turns(self,slot,row,now):
        key,times = self._garden_turns.get(slot,(None,()))
        return [t for t in times if 0 <= now-t < 45] if key == self._identity(row) else []

    def _beds(self,rows,limits,busy,cfg,original):
        from team_capabilities.execution.buddy_forage import first_guard
        # Keep the live boards of sleepers visible even when they cannot accept a new order.
        candidates = {s:dict(r,ready=False) if s in busy or "sleep_in_tent" in limits[s] else r
                      for s,r in rows.items()}
        seats = tent_assignments(candidates,cfg)
        orders = {}
        for slot,r in rows.items():
            # Forager's fallback and the model must use these same assignments.
            for member in (original[slot],r):
                if member.get("household"):
                    member["household"]["tent_assignments"]=seats
            if slot not in seats or slot in busy:
                continue
            target = first_guard(r,slot,limits[slot])
            if target and target["type"] == "sleep_in_tent":
                orders[slot] = target
        return orders

    def _immediate_crop(self,slot,row,target,now):
        # Give carried seedlings and ripe crops a short turn before another mining run.
        if (slot=="buddy2" and row.get("_independent_cook")
                and row["observation"]["buddy"].get("prefab")=="wickerbottom"):
            return True
        if len(self._turns(slot,row,now)) >= 2:
            return False
        if slot == "buddy3":
            return target["type"] in ("deploy","fertilize")
        if target["type"] != "farm_plot":
            return False
        options = (row["observation"].get("farm") or {}).get("options") or ()
        return any(p.get("id")==target["plot_id"] and p.get("action") in ("farm_pick","farm_gather")
                   for p in options)

    def _duo_pot_delivery(self, host, peer, denied):
        """Pass spare materials to the builder only when both are free, close and at home."""
        from team_capabilities.camp.solo_kitchen import stage
        from team_capabilities.camp.buddy_foundation import camp_anchor
        from team_capabilities.camp.buddy_production_shift import OPENING
        from team_capabilities.survival.buddy_ration20 import _idle
        hh = host.get("household") or {}
        world = hh.get("world_id")
        if (not hh.get("complete") or not world or stage(host) != "build"
                or "give_buddy" in denied or "give_buddy" not in peer["observation"].get("capabilities", ())
                or not _idle(host,"buddy1",world) or not _idle(peer,"buddy2",world)):
            return False
        o = host["observation"]
        home = camp_anchor(o,hh,host.get("camp_portal"))
        if not home or ((o.get("recipes") or {}).get("cookpot") or {}).get("buffered"):
            return False
        builder, donor = o["buddy"], peer["observation"]["buddy"]
        if (any(b["hunger"] < .45*b["hunger_max"] or _distance(b.get("position"),home)>8
                for b in (builder, donor)) or _distance(builder.get("position"),donor.get("position"))>3):
            return False
        available = [_counts(hh["members"][slot].get("available")) & _counts(b.get("inventory"))
                     for slot,b in (("buddy1",builder),("buddy2",donor))]
        for item in ("charcoal","cutstone","twigs"):
            count = min(OPENING["cookpot"][item] - available[0][item], available[1][item], BATCH)
            if count <= 0 or (not (builder.get("inventory") or {}).get(item) and not builder.get("free_slots")):
                continue
            target = dict(type="give_buddy",target_buddy_id="buddy1",prefab=item,count=count)
            if not camp_constraint(peer,"buddy2",target):
                continue
            self.enabled = True
            self.receivers.add("buddy1")
            self.views["buddy2"] = peer
            self.orders["buddy2"] = ("营地建设",target)
            return True
        return False

    def _solo_plan(self,row,now,denied,cfg):
        from team_capabilities.camp.solo_kitchen import propose
        shift=self.projects.shift
        allow_fire=(not cfg.get("_ai_ignition") and cfg.get("controlled_charcoal",True) is True
                    and "ignite_tree" not in denied)
        self.nursery.observe(row["observation"])
        # Finding a tree ends the native search. Allow a fresh local action to
        # replace only that blocked camp job, never a player or model assignment.
        live = [t for t in _tasks(row) if t.get("status") not in FINISHED]
        if allow_fire and len(live) == 1:
            job = live[0]
            previous = job.get("target") or {}
            if (job.get("id","").startswith(CAMP_PREFIX) and job.get("status")=="blocked"
                    and previous.get("type")=="inventory" and previous.get("prefab")=="charcoal"
                    and not job.get("at") and not job.get("depends_on")
                    and not (row.get("current_task_board") or {}).get("residence_constraint")):
                row = _preview(row,"buddy1") or row
        nursery = self.nursery
        if row.get("_duo_kitchen"):
            from team_capabilities.camp.solo_kitchen import stage
            # The host can tend the garden after the first pot. Do not double-book
            # a site while Wilson is working on plants or placing a building.
            if stage(row) != "meals" or row.get("_peer_planting"):
                nursery = None
        target=propose(row,denied,self.solo_quarry,shift,now,allow_fire,nursery)
        if not target or target["type"] in denied or not camp_constraint(row,"buddy1",target):
            return
        if any(t.get("status") in ("expired","failed") and t.get("target")==target for t in _tasks(row)):
            return
        title={"eat":PANTRY,"cook_meal":KITCHEN}.get(target["type"],"营地建设")
        if target is self.nursery.offer:
            title="营地移栽"
        self.enabled=True
        self.views["buddy1"]=dict(row,_local_charcoal=allow_fire)
        self.orders["buddy1"]=(title,target)

    def plan(self,rows,now,restrictions,busy=(),*,after_science=None,cfg=None,handoff_only=frozenset()):
        self.orders, self.views, self.receivers = {}, {}, set()
        self.enabled = set(rows)==SLOTS
        prepare(rows, independent=(cfg or {}).get("independent_squad", False))
        for row in rows.values():
            row.pop("_camp_team",None)
            row.pop("_camp_slot",None)
            row.pop("_goal_queue",None)
            for key in ("_claimed_pots","_peer_building_pot","_peer_planting","_duo_kitchen","_independent_cook","_guard_short"):
                row.pop(key,None)
        if not self.enabled:
            duo = set(rows)=={"buddy1","buddy2"} and (cfg or {}).get("duo_wendy")
            if duo:
                peer = rows["buddy2"]
                peer_building = any((t.get("target") or {}).get("prefab")=="cookpot"
                                    and t.get("status") not in FINISHED for t in _tasks(peer))
                # Reserve this specific appliance immediately, including offers
                # made in this tick before the household ledger is refreshed.
                if "buddy2" not in busy:
                    meal = idle_meal(peer,"buddy2",restrictions.get("buddy2",()))
                    if meal and camp_constraint(peer,"buddy2",meal):
                        self.enabled=True
                        self.views["buddy2"]=peer
                        self.orders["buddy2"]=(KITCHEN,meal)
            if self.solo_quarry and (duo or set(rows)=={"buddy1"} and (cfg or {}).get("solo_wendy")):
                host = rows["buddy1"]
                denied = restrictions.get("buddy1", ())
                if duo:
                    planting = any(t.get("status") not in FINISHED and
                                   (t.get("target") or {}).get("type") in ("deploy", "fertilize", "farm_plot", "structure")
                                   for t in _tasks(peer))
                    taken = {self.orders["buddy2"][1]["building_id"]} if "buddy2" in self.orders else set()
                    host.update(_duo_kitchen=True, _peer_planting=planting,
                                _peer_building_pot=peer_building, _claimed_pots=sorted(taken))
                world = ((rows["buddy1"].get("observation") or {}).get("world") or {}).get("world_id")
                if world:
                    self.projects.shift.observe(world,rows,now)
                    from team_capabilities.camp.solo_kitchen import observe_charcoal
                    observe_charcoal(host, self.projects.shift)
                if "buddy1" not in busy:
                    if (duo and "buddy2" not in busy and "buddy2" not in self.orders and not peer_building
                            and self._duo_pot_delivery(host, peer, restrictions.get("buddy2",()))):
                        return self.orders
                    self._solo_plan(host,now,denied,cfg)
            return self.orders
        world = team_world(r.get("observation") or {} for r in rows.values())
        if not world:
            self.enabled=False
            return {}
        occupied = set(busy)
        claimed = set()
        independent = (cfg or {}).get("independent_squad")
        if independent and self.goals.begin(world, rows):
            # Same world, earlier save. Never carry a later fire reservation back.
            self.projects = CampProjects()
        self.projects.shift.observe(world,rows,now)
        if independent:
            self.goals.observe(rows, self.projects.shift)
        bank_busy = False
        planned = {}
        limits = {}
        emergency = any(b.get("hunger_max") and b.get("hunger") is not None
                        and not b.get("dead") and b["hunger"]<=(.5 if b.get("prefab")=="wathgrithr" else .20)*b["hunger_max"]
                        for b in (r["observation"].get("buddy") or {} for r in rows.values()))
        for k,r in rows.items():
            r["_camp_team"]=True
            r["_camp_slot"]=k
            if (cfg or {}).get("independent_squad"):
                r["_independent_cook"]=True
                if k=="buddy1":
                    r["_guard_short"]=guard_short(rows["buddy4"])
            for task in _tasks(r):
                target=task.get("target") or {}
                if task.get("status") in FINISHED or task.get("status")=="blocked":
                    continue
                if target.get("type") in STORAGE:
                    bank_busy=True
                if target.get("type")=="give_buddy":
                    dst = target.get("target_buddy_id")
                    sender = r["observation"].get("buddy") or {}
                    receiver = (rows.get(dst,{}).get("observation") or {}).get("buddy")
                    if not sender or sender.get("dead") or not receiver or receiver.get("dead"):
                        continue
                    if ((task.get("id") or "").startswith(CAMP_PREFIX) or task.get("status")=="in_progress"
                            or task.get("status")=="ready" and _distance(sender.get("position"),receiver.get("position"))<=6):
                        self.receivers.add(dst)
            view = _preview(r,k)
            if view is None and k == "buddy3" and k not in occupied:
                view = _blocked_planting(r)
            if not view and emergency:
                view = _meal_preview(r,k)
            limits[k]=local_permissions(k,r,restrictions.get(k,()))
            if independent and r.get("_goal_queue") and cfg.get("controlled_charcoal",True) is True:
                from team_capabilities.camp.buddy_production_shift import local_charcoal
                opportunity = local_charcoal(r,limits[k])
                if opportunity:
                    r["_goal_queue"]["附近可收炭"] = opportunity
            if view is None:
                occupied.add(k)
            else:
                self.views[k] = view
            planned[k]=view if view and not view.get("_forestry_gap") else r
            # Local fire recovery remains available when the model owns ignition.
            if view is not None and (cfg or {}).get("controlled_charcoal",True) is True:
                standard = set(DEFAULTS.get(k, ()))
                denied = set(restrictions.get(k, ()))
                normal = denied == standard or (r.get("_independent_cook") and
                                                denied == standard - STORAGE - {"inspect_storage"})
                if k == "buddy1" and denied == {"give_owner", "receive_item", "defend_owner", "farm_plot"}:
                    normal = True  # Wendy with the standard shared storage preset.
                if normal and r.get("_independent_cook"):
                    view["_night_charcoal"] = True
                if normal and not (cfg or {}).get("_ai_ignition") and (k == "buddy3" or view.get("_night_charcoal")):
                    view["_local_charcoal"] = True
        occupied.update(self.receivers)
        self.science.preferred = self.memory.start(rows, now)
        self.science.stalled = self.memory.rotation_due()
        for k, r in rows.items():
            if k in planned and planned[k] is not r:
                if r.get("_resume_mining"):
                    planned[k]["_resume_mining"] = r["_resume_mining"]
                else:
                    planned[k].pop("_resume_mining", None)
        tending = any((t.get("target") or {}).get("type") in ("deploy","fertilize")
                      and t.get("status") in ("ready","in_progress","scheduled")
                      for r in rows.values() for t in _tasks(r))

        def take(title,targets):
            nonlocal bank_busy
            for slot,t in targets.items():
                if slot in occupied or slot not in self.views or not t:
                    continue
                if independent and (slot in handoff_only or t.get("target_buddy_id") in handoff_only):
                    from team_capabilities.execution.buddy_autonomy import urgent_intervention
                    if not urgent_intervention(rows[slot], title, t, rows):
                        continue
                if independent and t["type"] in ("deploy","fertilize") and (
                        tending or any(order["type"] in ("deploy","fertilize") for _,order in self.orders.values())):
                    continue
                r=self.views[slot]
                if r.get("_forestry_gap") and (title != "营地建设" or t != r.get("_charcoal_turn")):
                    continue
                if r.get("_meal_ids"):
                    if title!=PANTRY or t["type"] not in ("eat","give_buddy","withdraw","move_to"):
                        continue
                    if t["type"]=="move_to":
                        home=(r["observation"].get("places") or {}).get("home") or r.get("camp_portal")
                        day = r["observation"]["world"].get("phase")=="day"
                        short_step = (slot=="buddy4" and r.get("_blocked_meal_step") and home
                                      and _distance(t,home)<=CAMP_FIRE_HANDOFF_RADIUS
                                      and _distance(t,r["observation"]["buddy"]["position"])<=(5 if day else MEAL_STEP_LIMIT))
                        if not home or (not short_step and _distance(t,home)>2 and _distance(t,lit_camp_fire(r))>.1):
                            continue
                if t["type"]=="ignite_tree":
                    from team_capabilities.camp.buddy_production_shift import isolated_tree
                    if title!="营地建设" or not r.get("_local_charcoal") or t!=self._ignition(r):
                        continue
                elif t["type"] in limits[slot]:
                    continue
                if r.get("_pantry_rest") and (title != PANTRY or t["type"] not in
                        {"eat","give_buddy","withdraw","return_home","move_to","inventory","refuel"}):
                    continue
                if spends_reserve(r, [t]):
                    continue
                if title in (REST,KITCHEN,GARDEN):
                    if not _allowed(r,t,limits[slot]) or slot=="buddy2" and not local_target(r,t):
                        continue
                    last = self._recent.get((slot,title))
                    if (last and last[:2]==(self._identity(r),t)
                            and 0 <= now-last[2] < (12 if title==KITCHEN else 3)):
                        continue
                if t["type"] in STORAGE:
                    if bank_busy:
                        continue
                    if title==STEWARD and t["type"]=="deposit" and t["prefab"] in self.projects.protected:
                        continue
                    if title==PANTRY and not allowed_transfer(t,r,slot):
                        continue
                    bank_busy=True
                if t["type"]=="give_buddy":
                    if r.get("_independent_cook") and r["observation"]["buddy"].get("prefab")=="wathgrithr":
                        from team_capabilities.combat.buddy_hunts import GUARD_KIT, guard_needs_protein
                        b = r["observation"]["buddy"]
                        gear = {g.get("prefab") for g in r["observation"].get("equipment") or () if g.get("usable")}
                        if (guard_needs_protein(r) and b.get("hunger",0) <= .65*(b.get("hunger_max") or 120)
                                or not GUARD_KIT <= gear and t.get("prefab") in ("goldnugget","pickaxe")):
                            continue
                    dst=t["target_buddy_id"]
                    if dst in occupied or dst not in self.views:
                        continue
                    self.receivers.add(dst)
                    occupied.add(dst)
                self.orders[slot]=(title,t)
                if t["type"]=="cook_meal":
                    claimed.add(t["building_id"])
                occupied.add(slot)

        def issue(title, make_orders):
            try:
                take(title, make_orders())
                if title==SCIENCE and self.science.waiting in self.views and self.science.waiting not in occupied:
                    # Reserve only a safe, current rendezvous. Recheck the donor next tick.
                    self.receivers.add(self.science.waiting)
                    occupied.add(self.science.waiting)
            except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError) as exc:
                LOG.warning("camp dispatch skipped %s %s",title,type(exc).__name__)

        def work(source):
            return source.orders(planned,now,limits,busy=occupied)

        def kitchen_order(slot, *, meat_only=False):
            view = planned[slot]
            view["_claimed_pots"] = sorted(claimed)
            meal = idle_meal(view,slot,limits[slot])
            if meal and (not meat_only or meal["product"] in COOKED):
                return {slot:meal}
            return {}

        # Protect complete meat dishes before a snack or roast spends a filler.
        hunter = self.views.get("buddy4")
        hb = hunter["observation"]["buddy"] if hunter else {}
        cooks = ("buddy2","buddy1","buddy3","buddy4") if (cfg or {}).get("independent_squad") else ("buddy2",)
        if (cfg or {}).get("independent_squad"):
            for cook in ("buddy4","buddy2","buddy1","buddy3"):
                if cook in occupied or cook in handoff_only:
                    continue
                b = planned[cook]["observation"]["buddy"]
                if b.get("hunger") is None or not b.get("hunger_max"):
                    continue
                if cook=="buddy4" and b["hunger"] > .70*b["hunger_max"]:
                    continue
                if cook!="buddy4" and b["hunger"] <= .20*b["hunger_max"]:
                    continue
                issue(KITCHEN,lambda:kitchen_order(cook,meat_only=True))
            # Pantry shortages must refer to a pot that is still free.
            for cook in set(cooks)-occupied:
                planned[cook]["_claimed_pots"] = sorted(claimed)
        # The mine's last gold pickup is a short crafting opportunity. A local
        # return order otherwise wins before the hunter's own turn even runs.
        if (hunter and hunter.get("_independent_cook") and "buddy4" not in occupied|handoff_only
                and hb.get("hunger", 0) >= .40*(hb.get("hunger_max") or 120)):
            from team_capabilities.combat.guard_equipment import first_guard
            kit = first_guard(hunter, "buddy4", limits["buddy4"])
            if kit and kit.get("recipe_id") in ("spear_wathgrithr", "wathgrithrhat") and not any(
                    t.get("target")==kit and t.get("status") in ("failed","expired","blocked")
                    for t in _tasks(hunter)):
                take("护卫备战", {"buddy4":kit})
        # Accept personal meals now, but let production and survival claim
        # either participant before an optional food gift.
        gifts = {}
        starving = (hunter and "buddy4" not in occupied and hb.get("hunger_max")
                    and hb.get("hunger") is not None and hb["hunger"]<=.20*hb["hunger_max"])
        def pantry_orders():
            if not (cfg or {}).get("independent_squad"):
                return work(self.pantry)
            return self.pantry.orders(planned, now, limits, busy=occupied if starving else occupied|handoff_only,
                                      deferred_gifts=gifts, handoff_only=handoff_only)
        issue(PANTRY,pantry_orders)
        # An in-reach emergency meal precedes ordinary camp assignments.
        # Never interrupt existing work, a direct pickup, or a player's order.
        if gifts and starving and "buddy4" not in occupied:
            from team_capabilities.planning.food_handoff import busy_for_sharing
            from team_capabilities.camp.buddy_camp_pantry import _lit_meal_step
            for donor,gift in list(gifts.items()):
                if gift.get("target_buddy_id")!="buddy4":
                    continue
                gap = _distance(hb["position"],planned[donor]["observation"]["buddy"]["position"])
                if gap>3 or (hunter["observation"]["world"].get("phase")!="day"
                             and not _lit_meal_step(hunter,planned[donor],gap)):
                    del gifts[donor]  # Deferred gifts must obey the same light and camp checks.
                    continue
                if (donor not in occupied
                        and (not busy_for_sharing(rows[donor]) or planned[donor].get("_blocked_meal_step"))
                        and (not busy_for_sharing(rows["buddy4"]) or hunter.get("_meal_ids"))):
                    take(PANTRY,{donor:gift})
                    break
        # A stalled local torch task beside a verified flame can also receive food.
        waiting_for_food = {k for k,v in self.views.items() if k not in occupied|handoff_only and v.get("_meal_ids")
                            and any(t.get("id") in v["_meal_ids"] and t.get("status") == "blocked"
                                    and (t.get("target") or {}).get("type") in ("hunger_ratio","equip")
                                    for t in _tasks(rows[k]))}
        occupied.update(k for k,v in self.views.items() if v.get("_pantry_rest") or v.get("_meal_ids"))
        miner=self.views.get("buddy3")
        if (miner and "buddy3" not in occupied
                and not (miner.get("interaction") or {}).get("messages")
                and _hold_for_charcoal(miner, self.projects.shift.charcoal_stage(miner, now), limits["buddy3"])):
            # The preview can hide pending chores. Only act on a truly idle board.
            tasks = _tasks(rows["buddy3"])
            if not any(t.get("status") not in FINISHED for t in tasks):
                obs = miner["observation"]
                caps = set(obs.get("capabilities") or ()) - limits["buddy3"]
                step = _charcoal_retreat(obs, tasks, limits["buddy3"]) or stow_torch(obs, caps, tasks, tending=True)
                if step:
                    issue("营地建设", lambda: {"buddy3": step})
            # Receivers skip order submission. Hold position if no order was issued.
            if "buddy3" not in self.orders:
                self.receivers.add("buddy3")
            occupied.add("buddy3")
        if miner and miner.get("_local_charcoal") and miner.get("_independent_cook") and "buddy3" not in occupied:
            issue("营地建设",lambda:_axe_twigs(miner,self.views,occupied))
        # Keep every other assignment, including optional gifts, behind model review.
        occupied.update(handoff_only)
        # Every lit field buddy can light a different nearby tree. No team rendezvous.
        from team_capabilities.camp.buddy_production_shift import dawn_charcoal, kitchen_gap
        reserved_fires = set()
        shift = self.projects.shift
        def pot_priority(slot):
            row = self.views[slot]
            bag = row["observation"]["buddy"].get("inventory") or {}
            owns = any((t.get("target") or {}).get("prefab") == "cookpot"
                       and t.get("status") not in FINISHED for t in _tasks(rows[slot]))
            return (not owns, slot != shift.pot_lead,
                    -min(6,bag.get("charcoal",0)), -min(9,bag.get("rocks",0)+3*bag.get("cutstone",0)),
                    -min(6,bag.get("twigs",0)), slot)
        eligible = sorted((s for s,v in self.views.items() if v.get("_night_charcoal")), key=pot_priority)
        for slot in eligible:
            view = self.views[slot]
            if slot in occupied or not view.get("_night_charcoal"):
                continue
            phase = view["observation"]["world"].get("phase")
            # Winona already resolves heat, stowing and nearby burnt trees in
            # _hold_for_charcoal / early_squad_charcoal, including mixed clusters.
            if phase == "day" and slot != "buddy3" and independent and can_tend_charcoal(view):
                # Finish the daylight fire step before replacing it with bulk work.
                o = view["observation"]
                own = [m for m in shift.overnight.values() if m.get("slot")==slot
                       and m.get("confirmed") and m["day"]==o["world"]["day"] and "day_left" in m]
                if own:
                    tasks = _tasks(rows[slot])
                    caps = set(o.get("capabilities") or ()) - set(limits[slot])
                    step = _charcoal_retreat(o, tasks, limits[slot])
                    if (not step and any(m.get("stow_pending") for m in own)
                            and not _burnt_tree(view, limits[slot])):
                        step = stow_torch(o,caps,tasks,tending=True)
                    if step:
                        issue("营地建设", lambda: {slot:step})
                        if slot in occupied:
                            continue
            if phase in ("day","dusk") and (slot != "buddy3" or phase=="dusk"):
                issue("营地建设", lambda: {slot: dawn_charcoal(view, shift, limits[slot], now=now)})
                if slot in occupied:
                    continue
            if phase == "night" and view.get("_local_charcoal"):
                view["_reserved_fires"] = frozenset(reserved_fires)
                issue("营地建设", lambda: {slot: self._ignition(view)})
                if slot in self.orders:
                    reserved_fires.add(self.orders[slot][1]["tree_guid"])
            elif phase in ("day","dusk") and not reserved_fires:
                o = view["observation"]
                if slot == "buddy3" and phase == "day":
                    # Let Winona's specialist route resolve recovery, a ready axe
                    # and the opening science vein before choosing a fresh tree.
                    if (_nearby(view,"charcoal") or _burnt_tree(view,limits[slot])
                            or any(m["confirmed"] and m["slot"] == slot for m in shift.overnight.values())
                            or ((o.get("recipes") or {}).get("axe") or {}).get("ready")
                            or any(v.get("product")=="goldnugget" or v.get("prefab")=="rock2"
                                   for v in [*(o.get("nearby") or ()), *(o.get("work_targets") or ())])):
                        continue
                gap_info = kitchen_gap(view)
                if not gap_info.get("待建") or "cookpot" not in gap_info["待建"]:
                    continue
                if phase == "day" and slot != "buddy3" and can_tend_charcoal(view):
                    local = None
                    if gap_info.get("首锅缺炭"):
                        local = _nearby(view, "charcoal") or _burnt_tree(view, limits[slot])
                    if not local and slot == shift.pot_lead:
                        if gap_info.get("首锅还缺原石"):
                            local = _nearby(view,"rocks")
                        if not local and (view["observation"]["buddy"].get("inventory") or {}).get("twigs",0) < 6:
                            local = _nearby(view,"twigs")
                    if local:
                        issue("营地建设",lambda:{slot:local})
                        if slot in occupied:
                            continue
                if not view.get("_local_charcoal"):
                    continue
                view["_pot_errand"] = True
                issue("营地建设", lambda: {slot:self._ignition(view)})
                if slot in self.orders:
                    reserved_fires.add(self.orders[slot][1]["tree_guid"])
                else:
                    view.pop("_pot_errand",None)
        if any((r["observation"].get("world") or {}).get("phase") in ("dusk","night")
               for r in planned.values()):
            issue(REST,lambda:self._beds(planned,limits,occupied,cfg or {"buddies":{}},rows))
        # Collect confirmed charcoal before an expedition. In daylight a new
        # ignition can wait for a ready science handoff, but not for gold discovery.
        charcoal = None
        if not reserved_fires and miner and miner.get("_local_charcoal") and miner.get("_independent_cook") and "buddy3" not in occupied:
            from team_capabilities.camp.buddy_production_shift import early_squad_charcoal
            charcoal = early_squad_charcoal(miner, self.projects.shift, limits["buddy3"], now)
            if charcoal:
                miner["_charcoal_turn"] = charcoal
                obs = miner["observation"]
                fresh_day_fire = charcoal["type"]=="ignite_tree" and obs["world"]["phase"]=="day"
                gold_at_hand = (obs["buddy"].get("inventory") or {}).get("goldnugget") or any(
                    v.get("product")=="goldnugget" or v.get("prefab")=="rock2"
                    for v in [*(obs.get("nearby") or ()), *(obs.get("work_targets") or ())])
                if (fresh_day_fire or charcoal["type"]=="explore" or charcoal.get("recipe_id")=="axe" and not self.projects.shift.overnight) and gold_at_hand and obs["world"]["phase"]=="day" and obs["world"].get("day",1)==1:
                    from team_capabilities.camp.buddy_supply import trail_stop
                    stop = trail_stop(miner,"buddy3",limits["buddy3"])
                    if stop and stop.get("prefab") in ("goldnugget","pickaxe"):
                        issue("营地建设",lambda:{"buddy3":stop})
                else:
                    issue("营地建设",lambda:{"buddy3":charcoal})
                    charcoal = None
        issue(SCIENCE,lambda:work(self.science))
        if charcoal and "buddy3" not in occupied:
            issue("营地建设",lambda:{"buddy3":charcoal})
        self.memory.record(rows, self.science, self.orders, now)
        for cook in cooks:
            if cook in occupied:
                continue
            issue(KITCHEN,lambda:kitchen_order(cook))
        building_pot = any((task.get("target") or {}).get("prefab")=="cookpot"
                           and task.get("status") not in FINISHED for r in rows.values() for task in _tasks(r))
        for k in set(cooks)-occupied:
            for view in (rows[k],planned[k]):
                view["_claimed_pots"]=sorted(claimed)
                view["_peer_building_pot"]=building_pot
        if not building_pot and "buddy1" in self.views and "buddy1" not in occupied:
            from team_capabilities.camp.buddy_camp_projects import kitchen_stone
            issue("营地建设", lambda: {"buddy1": kitchen_stone(
                planned["buddy1"], limits["buddy1"], self.projects.shift, rows=rows)})
        if after_science:
            occupied.update(after_science(set(occupied)))

        # Compute farm proposals once. Short maintenance can precede a long
        # expedition, but building, making tools and mining must get a turn.
        later = {}
        def maintenance():
            from team_capabilities.food.buddy_agriculture import agriculture_orders
            immediate = {}
            for k,t in agriculture_orders(planned,limits,set(occupied)).items():
                if self._immediate_crop(k,planned[k],t,now):
                    immediate[k] = t
                else:
                    later[k] = t
            return immediate

        if {"buddy2","buddy3"} - occupied:
            issue(GARDEN,maintenance)
        if (cfg or {}).get("independent_squad"):
            from team_capabilities.camp import squad_garden
            issue("分区移栽",lambda:squad_garden.orders(rows,self.views,occupied,limits))
        if (cfg or {}).get("independent_squad") and not building_pot:
            from team_capabilities.food.buddy_kitchen import expand_squad_kitchen
            def expansion():
                for k in ("buddy1","buddy2","buddy3","buddy4"):
                    if k not in occupied and k in self.views:
                        target=expand_squad_kitchen(self.views[k],k,limits[k])
                        if target:
                            return {k:target}
                return {}
            issue("营地建设",expansion)
        issue("营地建设",lambda:work(self.projects))
        if later:
            issue(GARDEN,lambda:later)
        issue(STEWARD,lambda:work(self.steward))
        if not bank_busy:
            for slot in sorted(self.views.keys()-occupied):
                take(STORE,{slot:stage_material(self.views[slot],slot)})
                if bank_busy:
                    break
        if gifts:
            from team_capabilities.planning.food_handoff import busy_for_sharing
            # Check live rows: a meal preview can hide a task already underway.
            idle = {s for s in self.views if s not in occupied and not busy_for_sharing(rows[s])}
            occupied.difference_update(waiting_for_food)
            take(PANTRY, {s:t for s,t in gifts.items() if s in idle and
                          t["target_buddy_id"] in (idle | waiting_for_food)})
        return self.orders

    def _ignition(self,row):
        from team_capabilities.camp.buddy_production_shift import squad_night_tree
        if row.get("_pot_errand") or row["observation"]["world"].get("phase") == "night":
            return squad_night_tree(row,self.projects.shift)
        return self.projects.shift.squad_tree(row)

    def board(self,slot,row):
        title,target=self.orders[slot]
        gap = self.views.get(slot,{}).get("_forestry_gap")
        if gap:
            current = _blocked_planting(row)
            if not current or current["_forestry_gap"] != gap or target != self.views[slot].get("_charcoal_turn"):
                return
        if target["type"]=="ignite_tree":
            from team_capabilities.camp.buddy_production_shift import isolated_tree
            solo=slot=="buddy1" and self.solo_quarry is not None and (set(self.views)=={"buddy1"} or self.views[slot].get("_duo_kitchen"))
            night_helper = (self.views[slot].get("_night_charcoal")
                            and (self.views[slot].get("_pot_errand") or row["observation"]["world"].get("phase") == "night"))
            fresh = _preview(row, slot)
            if ((slot!="buddy3" and not solo and not night_helper) or not self.views[slot].get("_local_charcoal")
                    or not gap and not fresh):
                return
            if solo and self.views[slot].get("_duo_kitchen"):
                row = dict(row, _duo_kitchen=True)
            if solo and row["observation"]["world"].get("phase") == "night":
                from team_capabilities.camp.solo_kitchen import night_tree
                if night_tree(row, self.projects.shift) != target:
                    return
            elif not solo:
                current = dict(fresh or row, _local_charcoal=True,
                               _pot_errand=self.views[slot].get("_pot_errand"),
                               _independent_cook=self.views[slot].get("_independent_cook"),
                               _night_charcoal=night_helper, _reserved_fires=self.views[slot].get("_reserved_fires", ()))
                if self._ignition(current)!=target:
                    return
            elif isolated_tree(row,solo=True)!=target:
                return
        ids=[t["id"] for t in _tasks(row)
             if t.get("id","").startswith((CAMP_PREFIX,"0_snack_","bulk_"))]
        if gap:
            ids = [identity for identity in ids if identity not in gap]
        rest = self.views.get(slot,{}).get("_pantry_rest")
        if rest:
            current = _preview(row,slot)
            if title != PANTRY or not current or current.get("_pantry_rest") != rest:
                return
            if rest not in ids:
                ids.append(rest)
        meal_ids=self.views.get(slot,{}).get("_meal_ids")
        if meal_ids:
            current=_meal_preview(row,slot)
            if title!=PANTRY or not current or current.get("_meal_ids")!=meal_ids:
                return
            # Keep the residence timer. The only move permitted here is to camp.
            ids=sorted(t["id"] for t in _tasks(row) if t.get("id") in meal_ids
                       and (t.get("target") or {}).get("type") not in {"stay_home","hunger_ratio"})
        if any(t.get("id") not in (meal_ids or ()) and set(t.get("depends_on") or ()).intersection(ids) for t in _tasks(row)):
            return
        travel=target["type"] in ("move_to","return_home")
        long_action = travel or target["type"] == "cook_meal"
        # The native meal executor checks the local snack prefix before roasting.
        prefix = "0_snack_" if title==PANTRY and target["type"]=="eat" else CAMP_PREFIX
        short_trip=(slot=="buddy3" and target["type"]=="explore") or (slot=="buddy1" and self.solo_quarry is not None and len(self.views)==1
                    and (target.get("allow_search") or target["type"]=="explore"))
        task=dict(id=prefix+uuid4().hex[:12],title=title,target=target,priority=1,focus=True,
                  search_budget_distance=90 if short_trip else 700 if travel else 160,
                  search_budget_seconds=32 if short_trip else 180 if long_action else 55)
        if (title=="营地建设" and slot=="buddy1" and self.views[slot].get("_independent_cook")
                and target.get("prefab")=="rocks" and target.get("allow_search")
                and "rock2" in (target.get("source_prefabs") or ())):
            # A mapped rock belt can be over 200 units from camp. Leave daylight to return.
            left = row["observation"]["world"].get("seconds_until_next_phase",0)
            seconds = max(1,min(120,int((left-35)/2)))
            task.update(search_budget_seconds=seconds,search_budget_distance=min(440,4.5*seconds))
        board=dict(goal=row["interaction"].get("goal") or "自主合作生存",tasks=[task],cancel_task_ids=ids)
        from team_capabilities.execution.buddy_forage import fit_focus_budget
        fit_focus_budget(board,row)
        validate_plan(board,row)
        return board
