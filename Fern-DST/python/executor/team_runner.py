"""Deterministic multi-actor Task Executor runtime running inside the server process."""
from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import shutil
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timezone
from types import SimpleNamespace

from common.paths import DATA_DIR
from common.camp_work import pending_food, seed_snack_limit
from common.task_board import format_board
from common.task_timing import number
from common.gather_chain import PACKS, STAPLES, autumn_night_mobile, batch as gather_batch, public_node
from common.residence import inside
from common.game_rules import ROAST_ONLY_MEATS
from common.thermal import seasonal_gear_equip
from executor.board_contract import recent_exchanges, validate_reply, validate_team_plan
from executor.companion_tasks import (RETURN_ALERTS, CompanionTasks, capabilities, collection_prefab,
                                      _seasonal_gear_craft, _ready_recipe)
from executor.priority_board import idle_review_marker, idle_review_reason
from executor.world_graph import CELL, WorldGraph
from executor.eyebone import EyeboneTrail, ground_bone
from executor.rabbit_trail import RabbitTrail
from transport.metrics import TransportRecorder

AUTONOMY_REVIEW_SECONDS = 30
THERMAL_ALERTS = {"thermal_emergency_freezing", "thermal_emergency_overheating", "thermal_emergency_wet"}
URGENT_EXTERNAL_ALERTS = set(RETURN_ALERTS.values()) | THERMAL_ALERTS


def seasonal_alert_reason(observed, board=None):
    """Detect acute freezing, overheating, or unequipped wet-rain hazard not already covered by thermal_comfort."""
    if "thermal" not in capabilities(observed or {}):
        return None
    for task in ((board or {}).get("tasks") or []):
        if ((task.get("target") or {}).get("type") == "thermal_comfort"
                and task.get("status") not in {"done", "failed", "expired"}):
            return None
    buddy = (observed or {}).get("buddy") or {}
    world = (observed or {}).get("world") or {}
    temp = buddy.get("temperature")
    moisture = buddy.get("moisture")
    if buddy.get("freezing") or (number(temp) and temp <= 8.0):
        return "thermal_emergency_freezing"
    if buddy.get("overheating") or (number(temp) and temp >= 62.0):
        return "thermal_emergency_overheating"
    if (world.get("israining") and number(moisture) and moisture >= 35.0
            and seasonal_gear_equip(observed, "rain") is not None):
        return "thermal_emergency_wet"
    return None


class DirectBridgeClient:
    """In-process adapter invoking CompanionTeamBridge directly without MCP routing."""

    def __init__(self, bridge):
        self.bridge = bridge

    async def call_tool(self, name, arguments):
        args = arguments or {}
        buddy_id = args.get("buddy_id")
        try:
            if name == "buddy_observe":
                data = self.bridge.observe() if buddy_id is None else self.bridge.member_call("observe", buddy_id)
            elif name == "buddy_action":
                data = self.bridge.member_call("action", buddy_id, args["op"], args["observation_id"], args.get("args"))
            elif name == "buddy_result":
                data = self.bridge.member_call("result", buddy_id, args["action_id"])
            elif name == "buddy_reply":
                data = self.bridge.member_call(
                    "reply", buddy_id, args["text"], args["revision"], args["message_id"],
                    args.get("finish", False), args.get("dialogue_revision"), args.get("keep_mode", False),
                )
            else:
                raise ValueError(f"Unsupported direct bridge tool: {name}")
            return SimpleNamespace(is_error=False, structured_content=data, content=[])
        except ValueError as exc:
            return SimpleNamespace(is_error=True, structured_content=None, content=[SimpleNamespace(text=str(exc))])


class CycleDiagnostics:
    """Bound repeated connection errors during game pause; report recovery and counts."""

    def __init__(self, agent, *, clock=time.monotonic):
        self.agent, self.clock = agent, clock
        self.key = None
        self.started = 0.0
        self.last_report = 0.0
        self.count = 0
        self.suppressed = 0

    def error(self, exc):
        now = self.clock()
        key = (type(exc).__name__, str(exc)[:250])
        if key != self.key:
            self.recovered()
            self.key = key
            self.started = now
            self.last_report = -math.inf
            self.count = 0
        self.count += 1
        if "disconnected/stale" in key[1] and now - self.last_report < 30:
            self.suppressed += 1
            return
        print(f"companion_cycle_error type={key[0]} detail={key[1]} repeats={self.count}")
        if self.agent:
            self.agent.trace("cycle_error", kind=key[0], detail=key[1], repeats=self.count, suppressed=self.suppressed)
        self.last_report = now
        self.suppressed = 0

    def recovered(self):
        if self.key is not None and self.agent:
            self.agent.trace("cycle_error_end", kind=self.key[0], detail=self.key[1],
                             duration_seconds=round(self.clock() - self.started, 2), repeats=self.count, suppressed=self.suppressed)
        self.key = None
        self.suppressed = 0


def disposable_survival_board(control, observed, board):
    """Lost inventory and old search paths are no longer valid after a death."""
    if (not board or not control.get("enabled") or control.get("mode")!="autonomous"
            or not any(k in (control.get("goal") or "") for k in ("生存","过冬","建家","survive"))
            or control.get("instruction") or control.get("messages") or observed.get("is_self")
            or not (observed.get("buddy") or {}).get("dead") or board.get("residence_constraint")):
        return False
    tasks=board.get("tasks") or []
    return bool(tasks) and all(
        not (t.get("at") or t.get("deadline") or t.get("team_depends_on") or t.get("depends_on_team"))
        and (t.get("target") or {}).get("type") in {
            "explore","inventory","eat","heal","equip","unequip","hunger_ratio","health_ratio",
            "thermal_comfort","return_owner","return_home","move_to","stay","follow"}
        for t in tasks)


def supply_route_blocked(control, observed, task, record, action, now, *, routing=False):
    """Abandon a contested food search early when the actor is already hungry."""
    if record is None:return False
    actor = observed.get("buddy") or {}
    cap, hunger = actor.get("hunger_max"), actor.get("hunger")
    target = (task or {}).get("target") or {}
    foods = {"seeds","berries","berries_juicy","carrot","ice","acorn",
             "smallmeat","meat","froglegs","butterflywings","drumstick"}
    urgent_search = (routing and number(cap) and cap > 0 and number(hunger) and hunger <= .20*cap
                     and target.get("type") in ("inventory", "explore")
                     and (target.get("prefab") in foods
                          or bool(foods.intersection(target.get("stop_on_products") or ()))))
    # A waypoint is not the objective. Keep the recent encounters even when
    # the actor moves a few cells between chases. Actual collection resets it.
    travel = routing and target.get("type") in ("move_to","explore","inventory")
    if travel and action.get("status")=="completed" and action.get("reason")=="search_leg_arrived":
        return False
    previous=record.pop("recent_route_threats",())
    refuel_route = routing and ((task or {}).get("target") or {}).get("type") == "refuel"
    if (not task or action.get("status") not in ("interrupted","failed") or action.get("reason")!="enemy_targeting"
            or not control.get("enabled") or control.get("mode")!="autonomous"
            or control.get("messages") or control.get("instruction") or observed.get("is_self")
            or not any(k in (control.get("goal") or "") for k in ("生存","过冬","建家","survive"))
            or any(task.get(k) for k in ("at","deadline","team_depends_on","depends_on_team"))
            or (travel and task.get("start_at"))
            or (not refuel_route and (task.get("target") or {}).get("type") not in
                ("inventory","explore","move_to","visit_building","return_home"))):
        return False
    window = 45 if travel else 30
    recent=[t for t in previous if 0<=now-t<=window]
    # A short direct move bypasses waypoint routing. After an actual pursuit
    # give the actor one chance to step aside, then let the planner reroute.
    hungry_move = (target.get("type") == "move_to" and number(cap) and cap > 0
                   and number(hunger) and hunger <= .20 * cap)
    late_move = travel and target.get("type")=="move_to" and (observed.get("world") or {}).get("phase")=="dusk"
    if len(recent)>=(1 if urgent_search or hungry_move or late_move else 2):return True
    # The client may omit op on an interrupted move. A waypoint still has
    # an inflight search leg, so it must not be mistaken for direct travel.
    if (target.get("type") == "move_to" and not routing
            and action.get("op") in (None,"move") and (hungry_move or recent)):
        record["contested_move_until"] = now + 30
    record["recent_route_threats"]=[*recent,now]
    return False


def _verified_hearths(o):
    buddy = o.get("buddy") or {}
    fires = o.get("refueling") or {}
    hearths = set()
    if (fires.get("available") is True and buddy.get("taking_fire_damage") is False
            and buddy.get("overheating") is False and not o.get("escape")):
        hearths = {(f["guid"], f["prefab"]) for f in fires.get("targets") or ()
                   if f.get("prefab") in ("campfire", "firepit") and f.get("lit") is True
                   and type(f.get("guid")) is int and f["guid"] > 0}
    return hearths


def exposed_resources(o):
    """Block only the segment into a known hazard, not safe routes out of it."""
    buddy = o.get("buddy") or {}
    start = buddy.get("position") or {}
    if not all(number(start.get(k)) for k in ("x","z")):
        return set()
    x,z = start["x"],start["z"]
    hazards = [h for h in (o.get("perception") or {}).get("hazards") or ()
               if h.get("kind") in ("hostile","fire") and h.get("prefab") != "abigail"
               and number(h.get("x")) and number(h.get("z"))]
    # Perception includes a lit cooking fire in the same hazard list as
    # wildfires. Cross-check the actual fueled structure before clearing
    # only its own radius for a nearby ground pickup.
    hearths = _verified_hearths(o)
    blocked = set()
    for row in [*(o.get("nearby") or ()), *(o.get("work_targets") or ())]:
        if not row.get("guid") or not number(row.get("x")) or not number(row.get("z")):
            continue
        dx,dz = row["x"]-x,row["z"]-z
        for h in hazards:
            if (h.get("kind") == "fire" and (h.get("guid"), h.get("prefab")) in hearths
                    and row.get("kind") == "pickup" and row.get("can_take") is True
                    and dx*dx + dz*dz <= 16
                    and not any(row.get(k) for k in ("owner","owner_guid","private","reserved","container_guid"))):
                continue
            hx,hz = h["x"]-x,h["z"]-z
            dot = hx*dx+hz*dz
            if dot <= 0 and math.hypot(hx-dx,hz-dz) > (h.get("radius") or 8):
                continue
            f = min(1,max(0,dot/max(.001,dx*dx+dz*dz)))
            if math.hypot(hx-f*dx,hz-f*dz) <= (h.get("radius") or 8):
                blocked.add(row["guid"])
                break
    return blocked


ORE_ORDER = ("goldnugget","rocks","flint","nitre","ice")


def _rescan_charcoal(sweep, action):
    """Retry the drop, never the CHOP. Each dispatch still spends the original sweep budget."""
    if (action.get("status") != "failed" or action.get("reason") not in ("target_unavailable", "action_timeout")
            or not sweep or sweep.get("last_product") != "charcoal" or sweep["left"] <= 0
            or sweep.get("rescans", 0) >= 2 or time.monotonic() >= sweep["until"]):
        return False
    sweep["rescans"] = sweep.get("rescans", 0) + 1
    sweep["products"] = ("charcoal",)
    sweep["await_drop"] = True
    if sweep["rescans"] == 1:
        sweep["retry_guid"] = sweep.get("last_guid")
    return True


def _rescan_log(sweep, action, observed):
    """Keep the original sweep budget. Only a different, fresh drop may be tried."""
    if (not sweep or sweep.get("work") != "CHOP" or sweep.get("last_product") != "log"
            or action.get("reason") != "target_unavailable" or sweep.get("rescans")
            or sweep.get("left", 0) <= 0 or time.monotonic() >= sweep["until"]):
        return False
    buddy = (observed or {}).get("buddy") or {}
    if buddy.get("free_slots") == 0 and not (buddy.get("inventory") or {}).get("log"):
        return False
    sweep.update(products=("log",), rescans=1, await_drop=True)
    return True


def _next_loot(o, sweep, control):
    """Return (target, wait one tick). Fresh ground items outrank a failed target."""
    if not sweep or not sweep.get("rescans"):
        return nearby_loot(o, sweep), False
    if (control.get("instruction") or control.get("messages") or o.get("escape") or o.get("guarding")
            or (o.get("world") or {}).get("phase") == "night" or time.monotonic() >= sweep["until"]):
        return None, False
    guid = nearby_loot(o, sweep)
    if not guid and sweep.pop("await_drop", False) and (o.get("buddy") or {}).get("hunger", 0) > 25:
        return None, True
    sweep.pop("await_drop", None)
    last = sweep.pop("retry_guid", None)
    if not guid and last and any(r.get("guid") == last and r.get("can_take") is True
                                 for r in o.get("nearby") or ()):
        guid = nearby_loot(o, dict(sweep, seen=sweep["seen"] - {last}))
    return guid, False


def nearby_loot(o, sweep):
    b = o.get("buddy") or {}
    if (o.get("escape") or b.get("dead") or b.get("freezing") or b.get("overheating")
            or (o.get("world") or {}).get("phase") == "night"
            or "collect" not in (o.get("capabilities") or ()) or (b.get("health") or 0)<20):
        return
    inv = b.get("inventory") or {}
    if sweep:
        if (b.get("hunger") or 0)<12 or sweep["until"]<time.monotonic() or sweep["left"]<=0:
            return
        if sweep.get("products"):
            products = tuple(sweep["products"])
        else:
            products = ("log","charcoal","twigs","pinecone","acorn") if sweep.get("work")=="CHOP" else ORE_ORDER
    elif b.get("prefab")=="wendy" and number(b.get("hunger")):
        products = ("horn","tallbirdegg","gears","beefalowool","pigskin","silk","houndstooth","froglegs","drumstick","smallmeat","meat","spidergland","monstermeat")
        if b["hunger"] <= 12:
            products=("meat","smallmeat","froglegs","drumstick","seeds","monstermeat")
        if not inv.get("abigail_flower") and ((o.get("sister_commands") or {}).get("reason")=="flower_missing"
                or not (o.get("sister_summoned") or o.get("sister_ready") or o.get("sister_active"))):
            products=("abigail_flower",)+products
    elif b.get("prefab")=="wathgrithr":
        products = ("meat","smallmeat","froglegs","drumstick","drumstick_cooked")
    else:
        return
    blocked = exposed_resources(o) | set(o.get("_team_claimed_guids") or ())
    choices = []
    for r in o.get("nearby") or ():
        product,guid = r.get("product"),r.get("guid")
        if (r.get("kind")!="pickup" or product not in products or not guid or guid in blocked
                or any(r.get(k) for k in ("container_guid","private","owner","owner_guid","reserved"))
                or not number(r.get("distance")) or r["distance"]>(9 if sweep else 14) or r.get("can_take") is False):
            continue
        if not sweep and b.get("prefab")=="wendy" and b["hunger"]<=12 and (
                r["distance"]>10 or not r.get("can_take") or o.get("guarding")
                or (b.get("free_slots")==0 and not inv.get(product))):
            continue
        if sweep and (guid in sweep["seen"] or not number(r.get("x")) or not number(r.get("z"))
                or math.hypot(sweep["x"]-r["x"],sweep["z"]-r["z"])>5):
            continue
        if (sweep and (product == "charcoal" or product == "log" and sweep.get("rescans"))) or product in {"silk", "pigskin", "gears", "houndstooth", "ice", "horn", "beefalowool"}:
            if (b.get("free_slots") == 0 and not inv.get(product)
                    or product in (o.get("_unsafe_products") or ())
                    or product in (o.get("_team_claimed_products") or ())):
                continue
        choices.append((products.index(product),r["distance"],guid))
    if choices:
        return min(choices)[2]


TRAIL_ORES = {"goldnugget": 1, "rocks": 6}


def _resource_radius(o):
    """Older companions reported a 15-unit scan. Respect smaller room settings."""
    radius = (o.get("perception") or {}).get("resource_radius")
    return min(20, radius) if number(radius) and radius > 0 else 15


def _loose_ore(row, pos, radius=15):
    """Require a fresh, unowned ground stack within the native pickup scan."""
    guid = row.get("guid")
    return (row.get("kind") == "pickup" and row.get("can_take") is True
            and row.get("prefab") == row.get("product") and type(guid) is int and guid > 0
            and not any(row.get(k) for k in ("container_guid", "owner", "owner_guid", "private", "reserved"))
            and number(row.get("distance")) and 0 <= row["distance"] <= radius
            and all(number(point.get(k)) for point in (pos, row) for k in ("x", "z"))
            and math.hypot(pos["x"]-row["x"], pos["z"]-row["z"]) <= radius + .1)


def idle_leg(o, slot, previous, *, search=None, managed_hunter=False):
    """Last resort after a finished local board failed to hand off to another job."""
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    pos=b.get("position") or {}
    caps=set(o.get("capabilities") or ())
    if (not o.get("bound") or b.get("dead") or o.get("escape") or o.get("is_self")
            or b.get("freezing") or b.get("overheating") or w.get("phase") not in ("day","dusk")
            or w.get("seconds_until_next_phase",0)<(50 if w.get("phase")=="dusk" else 12)
            or not all(number(pos.get(k)) for k in ("x","z"))
            or not number(b.get("hunger")) or not b.get("hunger_max")
            or any(e.get("targeting_buddy") for e in o.get("enemies") or ())):return
    bag=b.get("inventory") or {}
    hungry=b["hunger"]<=.5*b["hunger_max"]
    # Management and trips with a real destination are dispatched above this
    # fallback. A completed board must not send the steward off on a random leg.
    if (slot=="buddy2" and b.get("prefab") in ("wilson","wickerbottom")
            and ((o.get("places") or {}).get("home") or o.get("host_manager"))
            and number(w.get("day")) and (w["day"]>=4 or w["day"]==3 and w["phase"]=="dusk")
            and b["hunger"]>.25*b["hunger_max"]):
        return
    guard=b.get("prefab")=="wathgrithr"
    food=["smallmeat","froglegs","meat","drumstick"] if guard else ["berries","berries_juicy","carrot"]
    # trail_stop already checked gold and stones, including per-stack cooldowns.
    targets=food[:] if hungry else ["flint","log","cutgrass","twigs"]
    if hungry and not guard and b["hunger"]<=.20*b["hunger_max"]:targets.append("seeds")
    if not bag.get("torch") and not hungry:targets=["cutgrass","twigs"]+targets[:2]
    cap={"log":20,"cutgrass":40,"twigs":40,"flint":16}
    targets=[p for p in dict.fromkeys(targets) if bag.get(p,0)<cap.get(p,4)]
    hazards=list((o.get("perception") or {}).get("hazards") or ())
    hazards.extend(dict(e,kind="hostile",radius=10) for e in o.get("enemies") or () if e.get("hostile"))
    points=[dict(p,guid="point:"+str(p["id"])) for p in (o.get("perception") or {}).get("points") or ()
            if p.get("id") and number(p.get("x")) and number(p.get("z"))]
    vision=dict(o,perception={"hazards":hazards},work_targets=points)
    blocked=exposed_resources(vision) | set(o.get("_team_claimed_guids") or ())
    slots=b.get("free_slots")
    room=(slots+(b.get("pack_free_slots") or 0)>0 if type(slots) is int
          else len(b.get("items") or [])<14)
    if "collect" not in caps or not room:return
    targets=[p for p in targets if p not in (o.get("_team_claimed_products") or ())]
    if not targets:return
    mapped=search and (o.get("perception") or {}).get("cell_size")==CELL and w.get("world_id")
    if mapped:search.observe(o)
    near=[(targets.index(v["product"]),v["distance"],v["guid"]) for v in o.get("nearby") or ()
          if v.get("product") in targets and v.get("guid") and v["guid"] not in blocked
          and v.get("kind") in ("pick","pickup") and v.get("can_take") is not False
          and all(number(v.get(k)) for k in ("x","z","distance")) and 0<=v["distance"]<=_resource_radius(o)
          and not (mapped and search.shore_check(v["x"],v["z"]))]
    if near:return "collect",{"target_guid":min(near)[2]}
    # The trio planner chooses hunting grounds. A speculative idle leg can
    # move the actor away from the very position used for that decision.
    if managed_hunter and guard and hungry:return
    # Don't run past the cooker while holding a meal that requires it.
    if (hungry and any(bag.get(p) for p in ROAST_ONLY_MEATS)
            and any(f.get("lit") and not f.get("is_cold") and f.get("prefab") in ("campfire","firepit")
                    and number(f.get("distance")) and 0<=f["distance"]<=3
                    for f in (o.get("refueling") or {}).get("targets") or ())):
        return
    if "search" not in caps or (search and search.retry_deferred("@idle_supply")):return
    if mapped:
        offered=[p for p in points if p["guid"] not in blocked]
        leg=search.supply_leg(o,targets,offered,blocked)
        if not leg:return
        return "search",dict(point_id=leg["id"],x=leg["x"],z=leg["z"],
                             products=search.inventory_stops(targets),timeout_seconds=6)
    dx,dz={"buddy1":(1,0),"buddy2":(0,1),"buddy3":(-1,0),"buddy4":(0,-1)}.get(slot,(0,0))
    best=None
    for p in points:
        x,z=p["x"]-pos["x"],p["z"]-pos["z"]
        dist=math.hypot(x,z)
        if not 5<=dist<=20 or p["guid"] in blocked or (search and search.point_paused(p)):continue
        fresh=min([math.hypot(p["x"]-a,p["z"]-c) for a,c in previous]+[20])
        score=fresh+dist+.45*(x*dx+z*dz)
        if best is None or score>best[0]:best=score,p
    if best:
        p=best[1]
        return "search",dict(point_id=p["id"],x=p["x"],z=p["z"],products=[],timeout_seconds=6)


def transfer_paused(o, op, now, until):
    return op in {"give_buddy","give_owner","drop_item","deposit","receive_item"} and (
        now < until or o.get("guarding") or o.get("escape")
        or any(e.get("targeting_buddy") for e in o.get("enemies") or ()))


def _trail_clear(o):
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    return not (not o.get("bound") or b.get("dead") or o.get("is_self") or o.get("escape") or o.get("guarding")
            or b.get("freezing") or b.get("overheating") or w.get("phase") not in ("day","dusk","night")
            or not number(b.get("hunger")) or not number(b.get("hunger_max")) or b["hunger_max"]<=0
            or any(e.get("targeting_buddy") or (e.get("hostile") and (e.get("distance") or 0)<10)
                   for e in o.get("enemies") or ()))


def local_supplies(o, board, skip=()):
    """One safe nearby stop, including the gap after dusk clears a bulk board."""
    b,w=o.get("buddy") or {},o.get("world") or {}
    phase,left=w.get("phase"),w.get("seconds_until_next_phase")
    pos=b.get("position") or {}
    if (not _trail_clear(o) or board.get("residence_constraint") or not number(left)
            or phase not in ("day","dusk") or (b.get("health") or 0)<40
            or b["hunger"]<=.25*b["hunger_max"] or (o.get("action") or {}).get("status")=="running"
            or not all(number(pos.get(k)) for k in ("x","z"))):
        return
    live=[t for t in board.get("tasks") or () if t.get("status") not in ("done","expired","failed","cancelled")]
    if any((t.get("target") or {}).get("type") not in ("inventory","explore","move_to")
           or t.get("at") or t.get("deadline") or t.get("depends_on") or t.get("team_depends_on")
           or t.get("depends_on_team") or (t.get("target") or {}).get("pickup_guid")
           or t.get("title") in ("个人照明","营地照明","就近取暖","备火把材料","回收遗物")
           or (t.get("target") or {}).get("prefab") in ("charcoal","goldnugget","seeds")
           for t in live):
        return
    caps=set(o.get("capabilities") or ())
    bag=b.get("inventory") or {}
    lights=[i for i in o.get("equipment") or () if i.get("usable") and i.get("prefab")
            in ("torch","lantern","lighter","minerhat","molehat") and (i.get("fuel_percent",1) or 0)>0]
    late=phase=="dusk" and left<=50
    if late and live:
        return
    if any(h.get("kind") in ("hostile","fire") and h.get("prefab")!="abigail"
           for h in (o.get("perception") or {}).get("hazards") or ()):
        return
    if late and not lights and "craft" in caps and _ready_recipe(o,("torch",)):
        return "craft",dict(recipe_id="torch")
    if late and left<=7 and lights and "equip" in caps and not any(i.get("equipped") for i in lights):
        if lights[0].get("guid"):
            return "equip",dict(item_guid=lights[0]["guid"])
    if "collect" not in caps or left<7:
        return
    wants=[]
    if late and not lights:
        wants=[p for p in ("cutgrass","twigs") if bag.get(p,0)<2]
    else:
        if late:
            wants.append("charcoal")
            if b.get("prefab")=="wathgrithr":
                wants.extend(("meat","froglegs","smallmeat","drumstick"))
        if (b.get("prefab")=="wickerbottom" and bag.get("seeds",0)<12
                and (lights or phase=="day" and left>=45) and b["hunger"]>.40*b["hunger_max"]):
            wants.append("seeds")
        if late:
            wants.extend(p for p in ("log","flint","cutgrass","twigs") if bag.get(p,0)<8)
            if b.get("prefab")!="wathgrithr":
                wants.extend(("carrot","berries","berries_juicy"))
    if not wants:
        return
    blocked=set(skip)|set(o.get("_team_claimed_guids") or ())|exposed_resources(o)
    avoid=set(o.get("_unsafe_products") or ())|set(o.get("_team_claimed_products") or ())
    free=b.get("free_slots")
    choices=[]
    for row in o.get("nearby") or ():
        p=row.get("product")
        if p not in wants or p in avoid or row.get("guid") in blocked:
            continue
        if not bag.get(p) and (free<=1 if type(free) is int else len(bag)>=14):
            continue
        if not (_loose_ore(row,pos,_resource_radius(o)) or (late and p in ("twigs","cutgrass","berries","carrot","berries_juicy")
                                      and row.get("kind")=="pick" and public_node(row))):
            continue
        distance=math.hypot(row["x"]-pos["x"],row["z"]-pos["z"])
        if distance<=min(9 if not late else 7,2*(left-5)):
            choices.append((wants.index(p),distance,row["guid"]))
    if choices:
        return "collect",dict(target_guid=min(choices)[2])


def field_caps(o):
    """Wickerbottom can forage on the way. Raw caps never become an eat fallback."""
    b, w = o.get("buddy") or {}, o.get("world") or {}
    caps, bag = o.get("capabilities") or (), b.get("inventory") or {}
    if (b.get("prefab") != "wickerbottom" or not _trail_clear(o)
            or not all(number(b.get(k)) for k in ("sanity", "sanity_max", "health"))
            or b["health"] <= 35 or b["hunger"] < max(30,.3*b["hunger_max"])
            or b["sanity_max"]-b["sanity"] < 10 or o.get("enemies")
            or any(h.get("kind")!="fire" for h in (o.get("perception") or {}).get("hazards") or ())):
        return
    night = w.get("phase")=="night"
    if night and b.get("in_light") is not True:
        return
    fire = any(f.get("lit") and f.get("prefab") in ("campfire","firepit")
               and number(f.get("distance")) and 0<=f["distance"]<=3
               for f in (o.get("refueling") or {}).get("targets") or ())
    stock = ("green_cap_cooked","blue_cap_cooked","green_cap","blue_cap")
    if b["sanity"] <= .8*b["sanity_max"] and "eat" in caps:
        for p in stock:
            if not bag.get(p) or (not p.endswith("_cooked") and not fire):
                continue
            args = dict(prefab=p,total_count=1,task_key=uuid.uuid4().hex)
            if not p.endswith("_cooked"):
                args["roast_nearby"]=True
            return "eat",args
    if ("collect" not in caps or sum(bag.get(p,0) for p in stock)>=2 or b.get("free_slots")==0
            or (o.get("perception") or {}).get("hazards") or (w.get("seconds_until_next_phase") or 0)<15
            or night and not any(i.get("equipped") and i.get("usable") and i.get("prefab")=="torch"
                                 and (i.get("fuel_percent") or 0)>.25 for i in o.get("equipment") or ())):
        return
    candidates = (i for i in o.get("nearby") or () if i.get("can_take") is True
                  and i.get("product") in ("blue_cap","green_cap") and i.get("guid")
                  and number(i.get("distance")) and 0<=i["distance"]<=5
                  and (i.get("kind")=="pickup" or w.get("phase")==("night" if i["product"]=="blue_cap" else "dusk")))
    item=min(candidates,key=lambda i:i["distance"],default=None)
    if item:
        return "collect",dict(target_guid=item["guid"])


def wormhole_leg(o, target):
    """Scout an unknown portal only on free exploration. Use confirmed exits for long trips."""
    w,b=o.get("world") or {},o.get("buddy") or {}
    grid=o.get("perception") or {}
    if ("jump_wormhole" not in (o.get("capabilities") or ()) or not _trail_clear(o)
            or w.get("phase")!="day" or (w.get("seconds_until_next_phase") or 0)<90
            or o.get("enemies") or grid.get("hazards") or b["hunger"]<.5*b["hunger_max"]
            or not all(number(b.get(k)) and b[k]>0 for k in ("health","health_max","sanity","sanity_max"))
            or b["health"]<.6*b["health_max"] or b["sanity"]-15<.45*b["sanity_max"]
            or not any(i.get("prefab")=="torch" and i.get("usable") and (i.get("fuel_percent") or 0)>.25
                       for i in o.get("equipment") or ())):
        return
    kind=target.get("type")
    scout=kind=="explore" and not target.get("stop_on_products")
    goal=(o.get("places") or {}).get("home") if kind=="return_home" else target if kind=="move_to" else None
    def distance(a,c):
        if a and c and all(number(p.get(k)) for p in (a,c) for k in ("x","z")):
            return math.hypot(a["x"]-c["x"],a["z"]-c["z"])
        return math.inf
    position=b.get("position")
    direct=distance(position,goal)
    best, saving=None,40
    for entry in grid.get("pois") or ():
        approach=distance(position,entry)
        if entry.get("prefab")!="wormhole" or not entry.get("guid") or approach>10:
            continue
        dest=entry.get("exit")
        if not dest and scout:
            return {"target_guid":entry["guid"]}
        if dest and math.isfinite(direct):
            saved=direct-approach-distance(dest,goal)
            if saved>=saving:
                best,saving=entry["guid"],saved
    if best:
        return {"target_guid":best}


def wear_pack(o, board):
    """Only stow replaceable armour when the actor already owns a usable pack."""
    b = o.get("buddy") or {}
    if (not _trail_clear(o) or (o.get("world") or {}).get("phase") not in ("day", "dusk")
            or b.get("health", 0) < 45 or b["hunger"] < .4*b["hunger_max"]
            or o.get("enemies") or (o.get("perception") or {}).get("hazards")
            or board.get("residence_constraint") or "equip" not in (o.get("capabilities") or ())):
        return
    for job in board.get("tasks") or ():
        if job.get("status") in ("done","failed","expired","cancelled"):
            continue
        target = job.get("target") or {}
        if (target.get("type") not in ("inventory", "explore", "move_to")
                or target.get("prefab") in ("torch", "armorwood", "armorgrass", "abigail_flower")
                or job.get("deadline") or job.get("at")):
            return
    gear = o.get("equipment") or ()
    body = next((x for x in gear if x.get("slot")=="body" and x.get("equipped")), None)
    pack = next((x for x in gear if x.get("slot")=="body" and x.get("prefab") in PACKS
                 and x.get("guid") and x.get("usable") and not x.get("equipped")), None)
    if not pack:
        return
    if not body:
        return "equip", {"item_guid":pack["guid"]}
    if (body.get("prefab") in ("armorwood", "armorgrass") and body.get("can_unequip")
            and body.get("guid") and "unequip" in o.get("capabilities", ())):
        return "unequip", {"item_guid":body["guid"]}


NIGHT_GROUNDS = STAPLES | {"seeds"}
NIGHT_PICKS = {"cutgrass", "twigs", "berries", "berries_juicy", "carrot"}


def _dawn_errand(task, world):
    # A future material order is not a current job. Never borrow time
    # from an owner return, a stop, or an imminent phase change.
    start = task.get("start_at") or {}
    day = world.get("day")
    return (task.get("status") == "scheduled" and type(day) is int
            and start.get("day") == day + 1 and start.get("phase") == "day"
            and (task.get("target") or {}).get("type") in ("inventory", "explore", "move_to")
            and world["seconds_until_next_phase"] >= 15)


def night_pickup(o, board, skip=()):
    """One observed pickup during an idle interval. Never replace or extend a home order."""
    if "collect" not in (o.get("capabilities") or ()):
        return
    # A verified lit campfire need not cancel the whole scan. Keep the
    # original hazards for exposed_resources to check each actual path.
    probe = o
    grid = o.get("perception") or {}
    if grid.get("hazards"):
        known = _verified_hearths(o)
        if known:
            hazards = [h for h in grid["hazards"] if h.get("kind") != "fire"
                       or (h.get("guid"), h.get("prefab")) not in known
                       or not all(number(h.get(k)) for k in ("x","z"))]
            probe = dict(o, perception=dict(grid, hazards=hazards))
    if not autumn_night_mobile(probe):
        return
    area = board.get("residence_constraint")
    live = [t for t in board.get("tasks") or ()
            if t.get("status") not in ("done", "expired", "failed", "cancelled")
            and not _dawn_errand(t, o["world"])]
    b = o["buddy"]
    pos = b.get("position") or {}
    slots = b.get("free_slots")
    if (type(slots) is not int or slots < 1 or not all(number(pos.get(k)) for k in ("x","z"))
            or (o.get("action") or {}).get("status") == "running"):
        return
    if live or area:
        # Only a dawn-bounded overnight shelter may do work within its radius.
        if not (area and area.get("holding") and len(live) == 1 and
                live[0].get("id") in (area.get("task_ids") or ()) and
                (live[0].get("target") or {}).get("type") == "stay_home" and
                (live[0].get("end_at") or {}).get("phase") == "day" and
                number(area.get("radius")) and inside(pos, area, .5)):
            return
    inv = b.get("inventory") or {}
    blocked = exposed_resources(o) | set(o.get("_team_claimed_guids") or ()) | set(skip)
    avoid = set(o.get("_unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    choices = []
    for r in o.get("nearby") or ():
        p = r.get("product")
        if ((o.get("world") or {}).get("isfullmoon") is True and r.get("prefab")=="statueglommer"
                and r.get("kind")=="pick" and p=="glommerflower" and r.get("can_take") is True
                and type(r.get("guid")) is int and r["guid"]>0 and r["guid"] not in blocked
                and p not in avoid and not inv.get(p) and not area and not r.get("reserved")
                and all(number(r.get(k)) for k in ("x","z"))
                and math.hypot(pos["x"]-r["x"],pos["z"]-r["z"])<=6):
            return {"target_guid":r["guid"]}
        if (not public_node(r, products=NIGHT_GROUNDS) or r["guid"] in blocked or p in avoid
                or r.get("set_aside") or (slots == 1 and not inv.get(p))):
            continue
        staple = p in ("cutgrass", "twigs")
        if staple and inv.get(p, 0) >= 40:
            continue
        if r["kind"] == "pick" and p not in NIGHT_PICKS:
            continue
        d = math.hypot(pos["x"]-r["x"], pos["z"]-r["z"])
        if d > 6 or (area and not inside(pos, area, d+2)):
            continue
        choices.append((not (staple and inv.get(p,0)<2), d, r["guid"]))
    if choices:
        return {"target_guid": min(choices)[2]}


def trail_staples(o, tasks, task_id, skip=()):
    """At most one close native batch after a completed search leg. No new board."""
    if not _trail_clear(o) or "collect" not in (o.get("capabilities") or ()):
        return
    b, w = o["buddy"], o["world"]
    slots = b.get("free_slots")
    left = w.get("seconds_until_next_phase")
    if (type(slots) is not int or slots < 1
            or (w["phase"] == "night" and not autumn_night_mobile(o))
            or not number(left) or left < (50 if w["phase"] == "dusk" else 15)
            or b["hunger"] <= .5*b["hunger_max"] or (b.get("health") or 0) < 40
            or (b.get("sanity") or 0) <= .35*(b.get("sanity_max") or 0)):
        return
    if w["phase"] == "dusk" and not any(t.get("usable") and t.get("prefab") in
            ("torch","lantern","minerhat","lighter","molehat") for t in o.get("equipment") or ()):
        return
    task = next((t for t in tasks if t.get("id") == task_id), None)
    if not task or task.get("status") not in ("ready","in_progress"):
        return
    target = task.get("target") or {}
    if (target.get("type") not in ("inventory","explore") or target.get("recipe_id")
            or target.get("pickup_guid") or task.get("title") in ("个人照明","营地照明","就近取暖","回收遗物","备火把材料")
            or any(t.get("deadline") or t.get("at") for t in tasks)):
        return
    wanted = set(target.get("stop_on_products") or ())
    wanted.add(target.get("prefab"))
    wanted.discard(None)
    near = o.get("nearby") or ()
    if (any(r.get("product") in wanted for r in near)
            or any(wanted.intersection(r.get("products") or ()) for r in o.get("work_targets") or ())):
        return
    blocked = exposed_resources(o) | set(o.get("_team_claimed_guids") or ()) | set(skip)
    avoid = set(o.get("_unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    pos = b.get("position") or {}
    if not all(number(pos.get(k)) for k in ("x","z")):
        return
    bag = b.get("inventory") or {}
    # Stock the pick, spear and a field fire between mining legs; no separate trip.
    mine=(b.get("prefab")=="wathgrithr" and w.get("day")==1 and w["phase"]!="night"
          and wanted.intersection({"goldnugget","flint","rocks"}))
    caps={"twigs":6,"cutgrass":5,"flint":4,"log":2} if mine else {"twigs":40,"cutgrass":40}
    choices = []
    for r in near:
        p = r.get("product")
        if (p not in caps or p in avoid or not public_node(r)
                or r["guid"] in blocked or bag.get(p,0) >= caps[p] or (slots == 1 and not bag.get(p))):
            continue
        d = math.hypot(pos["x"]-r["x"], pos["z"]-r["z"])
        if d <= (7 if mine else 4):
            priority=0 if mine and p=="twigs" and bag.get(p,0)<4 else 1
            choices.append((priority,d,bag.get(p,0),r["guid"],r))
    if not choices:
        return
    # Keep one free slot for the main objective. Never chase a fourth plant.
    nodes = []
    remaining = {p:n-bag.get(p,0) for p,n in caps.items()}
    for *_,r in sorted(choices, key=lambda entry:entry[:-1]):
        p = r["product"]
        if remaining[p] > 0:
            nodes.append(r)
            remaining[p] -= 1
        if len(nodes) == 3:
            break
    first = nodes[0]
    return gather_batch(dict(o, nearby=nodes), {"target_guid":first["guid"]}, blocked,
                        target=dict(type="inventory", prefab=first["product"], count=caps[first["product"]]))


def _trail_ores(o, tasks):
    """Only opportunistic stops. Leave explicit pickups and deadlines to the board."""
    if not tasks or not _trail_clear(o) or "collect" not in (o.get("capabilities") or ()):
        return ()
    b, w = o["buddy"], o["world"]
    bag = b.get("inventory") or {}
    left = w.get("seconds_until_next_phase")
    light = any(i.get("usable") and i.get("prefab") in ("torch","lantern","minerhat","lighter","molehat")
                for i in o.get("equipment") or ())
    if (b["hunger"] <= .50*b["hunger_max"] or not number(b.get("health")) or b["health"] < 40
            or (number(b.get("sanity")) and b["sanity"] <= .35*(b.get("sanity_max") or 0))
            or w["phase"] == "night" or not number(left) or left < 15
            or (w["phase"] == "dusk" and (left < 50 or not light))
            or not all(number((b.get("position") or {}).get(k)) for k in ("x","z"))):
        return ()
    live = [t for t in tasks if t.get("status") not in ("done","expired","failed","cancelled")]
    avoid = set(o.get("_team_claimed_products") or ())
    for t in live or tasks:
        target = t.get("target") or {}
        if (not t.get("id","").startswith(("bulk_","0_snack_"))
                or target.get("type") not in ("inventory","explore","move_to")
                or target.get("recipe_id") or target.get("pickup_guid")
                or any(t.get(k) for k in ("at","deadline","depends_on","team_depends_on","depends_on_team"))
                or t.get("title") in ("个人照明","营地照明","就近取暖","回收遗物")
                or (t.get("title") == "备火把材料" and not light)):
            return ()
        if live:
            if target.get("prefab") == "goldnugget":
                return ()
            avoid.add(target.get("prefab"))
    slots = max(len(b.get("items") or ()),len(bag))
    wanted = TRAIL_ORES
    if b.get("prefab") == "wickerbottom":
        wanted = {**wanted, "tomato_seeds": 8, "potato_seeds": 8, "seeds": 12, "cutreeds": 16,
                  "glommerfuel": 3, "spoiled_fish_small": 2, "spoiled_fish": 1, "guano": 1, "poop": 5}
    return tuple(p for p,cap in wanted.items() if p not in avoid
                 and bag.get(p,0) < cap and (bag.get(p) or slots < 14))


def trail_stop(o, slot, tasks, *, ores=None, ore_skip=()):
    """One native action between route legs. Never start a second board."""
    if not _trail_clear(o):
        return
    b,w=o["buddy"],o["world"]
    caps=set(o.get("capabilities") or ())
    live=[t for t in tasks if t.get("status") not in ("done","expired","failed","cancelled")]
    # Take one observed meal between legs without replacing the route.
    rescue=(b["hunger"]<=.2*b["hunger_max"] and all(
        (t.get("target") or {}).get("type") in ("move_to","explore","stay","stay_home","return_home")
        or (t.get("status")=="blocked" and (t.get("target") or {}).get("type") in ("eat","inventory")
            and (t.get("target") or {}).get("prefab") in ("seeds","berries","berries_juicy","carrot","acorn"))
        for t in live))
    recovering=(number(b.get("sanity")) and number(b.get("sanity_max")) and b["sanity_max"]>0
                and b["sanity"]<=.65*b["sanity_max"])
    distressed=(recovering and b["sanity"]<=.45*b["sanity_max"]
                and not (o.get("perception") or {}).get("hazards"))
    detour=distressed and all((t.get("target") or {}).get("type") in ("explore","move_to")
                              and not t.get("at") for t in live)
    if not rescue and not detour and any(not t.get("id","").startswith(("0_snack_","bulk_")) or
           (t.get("target") or {}).get("type") not in ("explore","inventory","move_to")
           or (t.get("target") or {}).get("recipe_id") or t.get("at") for t in live):
        return
    bag=b.get("inventory") or {}
    foods=o.get("foods") or []
    ratio=b["hunger"]/b["hunger_max"]
    def edible(f):
        return (not f.get("container_guid") and bag.get(f.get("prefab"),0)>0
                and f.get("count",1)>0 and not f.get("spoiled") and not f.get("stale") and f.get("freshness") not in ("stale","spoiled")
                and f.get("health_delta",-1)>=0 and f.get("hunger_delta",0)>0)
    if ratio<=.20 and "eat" in caps:
        slots_free=b.get("free_slots")
        room=(slots_free+(b.get("pack_free_slots") or 0)>0 if type(slots_free) is int
              else max(len(b.get("items") or ()),len(bag))<12)
        can_roast=(not o.get("is_self") and room
                   and any(f.get("lit") and not f.get("is_cold") and f.get("prefab") in ("campfire","firepit")
                           and number(f.get("distance")) and 0<=f["distance"]<=3
                           for f in (o.get("refueling") or {}).get("targets") or ()))
        protected = pending_food(o,tasks)
        # Preserve up to one pot of fillers while carrying meat or finishing
        # a visibly loaded pot. An explicit recipe already counts filled slots.
        meat = ("monstermeat","smallmeat","meat","froglegs")
        fillers = ("ice","acorn","berries","berries_juicy","carrot")
        slots = 3 if any(bag.get(p) for p in meat) else 0
        for pot in (o.get("camp_work") or {}).get("fixtures",()):
            if pot.get("prefab")!="cookpot" or not pot.get("contents_known"):continue
            items = pot.get("items") or ()
            if any(i.get("prefab") in meat for i in items):
                slots = max(0,4-sum(i.get("count",1) for i in items))
                break
        if ratio > .1 and not protected and not o.get("_meal_filtered"):
            for p in fillers:
                qty = min(slots,bag.get(p,0))
                if qty:protected[p]=qty
                slots -= qty
        choices=[]
        for f in foods:
            p=f.get("prefab")
            if ratio > .1 and protected[p] and bag.get(p,0)<=protected[p]:continue
            if (not p or p == "acorn" or not edible(f) or "monster" in p or p.endswith("_seeds")
                    or p in ("seeds","seeds_cooked") and ratio>seed_snack_limit(o)):continue
            if p in ROAST_ONLY_MEATS:
                if not can_roast:continue
            elif f.get("sanity_delta",-1)<0:continue
            # Ice is emergency food of last resort. Preserve pot fillers if we
            # can roast a spare portion immediately, even with a full main bag.
            rank=2 if p=="ice" else int(p in ROAST_ONLY_MEATS or p in ("seeds","seeds_cooked"))
            choices.append((rank,-f["hunger_delta"],p))
        if (can_roast and o.get("can_roast_acorn") is True and not o.get("_nut_reserved")
                and bag.get("acorn",0)>protected["acorn"]
                and not any((t.get("target") or {}).get("prefab")=="acorn" for t in live)):
            # Native cook first. Prefer a spare nut over planting stock and ice.
            choices.append((1,0,"acorn"))
            choices = [(3,y,p) if p in ("seeds","seeds_cooked") else (x,y,p) for x,y,p in choices]
        if choices:return "eat",min(choices)[2]
    if ores is None:
        ores = _trail_ores(o,tasks)
    if ores:
        hazards = list((o.get("perception") or {}).get("hazards") or ())
        hazards.extend(dict(e,kind="hostile",radius=10) for e in o.get("enemies") or () if e.get("hostile"))
        blocked = exposed_resources(dict(o,perception={"hazards":hazards})) | set(o.get("_team_claimed_guids") or ())
        choices = [(ores.index(r["product"]),r["distance"],r["guid"]) for r in o.get("nearby") or ()
                   if r.get("product") in ores and _loose_ore(r,b["position"],_resource_radius(o))
                   and (r["product"] in TRAIL_ORES or r["distance"] <= 5)
                   and r["guid"] not in blocked and r["guid"] not in ore_skip]
        if choices:
            return "collect",min(choices)[2]
    if (not recovering and (slot!="buddy2" or b.get("prefab")!="wilson") or w.get("phase")=="night"
            or (w.get("seconds_until_next_phase") or 0)<25 or ratio<=(.30 if distressed else .50)
            or not number(b.get("health")) or b["health"]<35 or (not tasks and not distressed)
            or (o.get("perception") or {}).get("hazards")
            or any(t.get("deadline") or (t.get("target") or {}).get("pickup_guid")
                   or (t.get("target") or {}).get("prefab")=="petals"
                   or t.get("title") in ("个人照明","营地照明","就近取暖","回收遗物","备火把材料") for t in live)):
        return
    if not detour and not any(t.get("id","").startswith(("0_snack_","bulk_")) and
               (t.get("target") or {}).get("type") in ("inventory","explore","move_to") for t in tasks):return
    hp=b.get("health_cap") or b.get("health_max") or b["health"]
    hurt=hp-b["health"]>=1
    # A native craft consumes petals. Wait for a new snapshot before equipping
    # the actual item, and never remove head armour, light or weather gear.
    gear=o.get("equipment") or ()
    if (recovering and "equip" in caps and not any(
            g.get("equipped") and g.get("slot")=="head" for g in gear)):
        hat=next((g for g in gear if g.get("prefab")=="flowerhat"),None)
        if hat and hat.get("usable") and not hat.get("equipped") and hat.get("guid"):
            return "equip",hat["guid"]
        recipe=(o.get("recipes") or {}).get("flowerhat") or {}
        if (not hat and not bag.get("flowerhat") and bag.get("petals",0)>=12
                and "craft" in caps and recipe.get("product")=="flowerhat"
                and recipe.get("supported") and recipe.get("ready") and not recipe.get("placement")
                and (bag["petals"]==12 or max(len(b.get("items") or ()),len(bag))<14)):
            return "craft","flowerhat"
    if not recovering and hurt and bag.get("petals") and "eat" in caps:
        stacks=[f for f in foods if f.get("prefab")=="petals"]
        if stacks and all(f.get("health_delta",0)>0 and f.get("sanity_delta",-1)>=0 and not f.get("container_guid") for f in stacks):
            return "eat","petals"
    low_san=number(b.get("sanity")) and (b.get("sanity_max") or 0)-b["sanity"]>=5
    if ("collect" not in caps or not (low_san or hurt) or bag.get("petals",0)>=(40 if distressed else 12 if recovering else 3)
            or (not bag.get("petals") and max(len(b.get("items") or []),len(bag))>=13)):return
    blocked=exposed_resources(o) | set(o.get("_team_claimed_guids") or ())
    flowers=[(e["distance"],e["guid"]) for e in o.get("nearby") or ()
             if e.get("kind")=="pick" and e.get("prefab")=="flower" and e.get("product")=="petals"
             and e.get("guid") and e["guid"] not in blocked and e.get("can_take") is not False
             and number(e.get("distance")) and 0<=e["distance"]<=(8 if distressed else 3.5)]
    if flowers:return "collect",min(flowers)[1]


def field_heat(o, tasks, now, last_build, warming=False):
    """One autonomous step between jobs. Never infer heat from an old waypoint."""
    b=o.get("buddy") or {}
    temp=b.get("temperature")
    caps=set(o.get("capabilities") or ())
    if (not number(temp) or temp>=(20 if warming else 10) or not o.get("bound")
            or b.get("dead") or o.get("is_self") or o.get("guarding") or o.get("escape")
            or "thermal" not in caps or (o.get("perception") or {}).get("hazards")
            or any(e.get("targeting_buddy") or e.get("hostile") and (e.get("distance") or 0)<10
                   for e in o.get("enemies") or ())):return
    live=[t.get("target") or {} for t in tasks if t.get("status") in ("ready","in_progress")]
    if any(t.get("type")=="thermal_comfort" for t in live):return
    gear=seasonal_gear_equip(o,"winter")
    if gear is not None:return "equip",dict(item_guid=gear)
    sites={p.get("id"):p for p in (o.get("places") or {}).get("buildings") or ()
           if p.get("id") and p.get("status")=="observed"}
    fires=[f for f in (o.get("refueling") or {}).get("targets") or ()
           if f.get("prefab") in ("campfire","firepit") and number(f.get("distance"))
           and 0<=f["distance"]<=15]
    bag=b.get("inventory") or {}
    reserve={p.get("prefab") for p in live if p.get("type") in ("give_buddy","deposit","give_owner","cook_load")}
    for fire in sorted(fires,key=lambda f:(not f.get("lit"),f["distance"])):
        fid=fire.get("building_id")
        fuel=next((p for p in ("pinecone","twiggy_nut","log","twigs","cutgrass")
                   if bag.get(p,0)>0 and p not in reserve),None)
        if not fire.get("lit") and not (fuel and "refuel" in caps and fid in sites):continue
        if fire["distance"]>3:
            if "visit_building" in caps and fid in sites:return "visit_building",dict(building_id=fid)
            if "move" in caps and all(number(fire.get(k)) for k in ("x","z")):
                return "move",dict(x=fire["x"],z=fire["z"])
            continue
        if fire.get("lit"):
            return "warm",{}
        return "refuel",dict(building_id=fid,fuel_prefab=fuel,total_count=1,task_key=uuid.uuid4().hex)
    if (not fires and "place" in caps and (last_build is None or not 0<=now-last_build<45)
            and not any(t.get("type")=="structure" and t.get("prefab") in ("campfire","firepit") for t in live)
            and _ready_recipe(o,("campfire",),placement=True)):
        p=b.get("position") or {}
        if number(p.get("x")) and number(p.get("z")):
            return "place",dict(recipe_id="campfire",x=p["x"],z=p["z"],radius=2.5)
    recipe=_seasonal_gear_craft(o,"winter")
    if recipe:return "craft",dict(recipe_id=recipe)


def pickup_view(o, tasks):
    """Narrow automatic detours only. Leave explicit actions and the AI observation intact."""
    b = o.get("buddy") or {}
    slots = b.get("free_slots")
    if isinstance(slots,int):
        slots += b.get("pack_free_slots") or 0
    ready = any(p.get("prefab") == "cookpot" and p.get("phase") == "ready"
                for p in (o.get("camp_work") or {}).get("fixtures") or ())
    collecting = any((t.get("target") or {}).get("type") == "harvest_meal" or t.get("meal_started")
                     for t in tasks if t.get("status") not in ("done","failed","expired","cancelled"))
    if slots == 0 or slots == 1 and (ready or collecting):
        # Even an existing stack may be full. Let the planner choose the next pickup.
        return dict(o, nearby=[], resources_complete=False)
    return o


def _emergency_pick(o, skip):
    """One public, unclaimed bite within a few steps. Never start a search."""
    b, w = o["buddy"], o["world"]
    pos = b.get("position") or {}
    if (b.get("prefab") not in ("wickerbottom", "wendy", "wilson")
            or "collect" not in o.get("capabilities", ())
            or w.get("phase") not in ("day", "dusk")
            or (w.get("seconds_until_next_phase") or 0) < 12
            or (o.get("perception") or {}).get("hazards")
            or not all(number(pos.get(k)) for k in ("x", "z"))):
        return
    blocked = set(skip) | set(o.get("_team_claimed_guids") or ()) | exposed_resources(o)
    avoid = set(o.get("_team_claimed_products") or ()) | set(o.get("_unsafe_products") or ())
    options = []
    room = (b.get("free_slots") or 0) + (b.get("pack_free_slots") or 0) > 0
    snacks = {"carrot", "berries", "berries_juicy", "butterflywings"}
    if b["hunger"] <= .10*b["hunger_max"]:
        snacks.update(("seeds", "ice"))
    for item in o.get("nearby") or ():
        p = item.get("product")
        if (p in avoid or not public_node(item, products=snacks) or item["guid"] in blocked
                or item.get("spoiled") or item.get("stale") or item.get("freshness") in ("stale","spoiled")
                or not number(item.get("distance")) or not 0 <= item["distance"] <= 6
                or (not room and not (b.get("inventory") or {}).get(p))):
            continue
        distance = math.hypot(item["x"] - pos["x"], item["z"] - pos["z"])
        if distance <= 6:
            options.append((p in ("seeds", "ice"), distance, item["guid"]))
    if options:
        return "collect", dict(target_guid=min(options)[2])


def _cooking_radius(o):
    """Allow outer rings only on a safe daylight cooking stop."""
    b = o.get("buddy") or {}
    if (b.get("prefab") == "wathgrithr" and (o.get("world") or {}).get("phase") == "day"
            and _trail_clear(o) and not (o.get("perception") or {}).get("hazards")
            and b["hunger"] <= .25*b["hunger_max"]
            and any((b.get("inventory") or {}).get(k) for k in ROAST_ONLY_MEATS)):
        return 5
    return 2.5


def _guard_bite(b, food):
    """Allow one fresh non-damaging portion before starvation, with sanity in reserve."""
    if (b.get("prefab") != "wathgrithr" or food.get("prefab") not in ROAST_ONLY_MEATS
            or not 0 <= b["hunger"] <= .15*b["hunger_max"]
            or food.get("freshness") != "fresh" or food.get("stale") or food.get("spoiled")
            or food.get("container_guid") or not (b.get("inventory") or {}).get(food["prefab"])
            or food.get("count", 1) <= 0):
        return False
    sanity, maximum = b.get("sanity"), b.get("sanity_max")
    cost = food.get("sanity_delta")
    # Match the native bite guard. At imminent starvation accept a smaller
    # reserve, but never spend the last sanity points on a speculative meal.
    floor = .15 if b["hunger"] <= .05*b["hunger_max"] else .30
    affordable = (number(sanity) and number(maximum) and maximum > 0 and number(cost)
                  and sanity + min(0, cost) >= floor*maximum)
    return ((affordable or b["hunger"] == 0) and food.get("health_delta", -1) >= 0
            and food.get("hunger_delta", 0) > 0)


def _leaf_sanity_ok(b, food):
    sanity, maximum, delta = b.get("sanity"), b.get("sanity_max"), food.get("sanity_delta")
    return (number(sanity) and number(maximum) and maximum > 0 and number(delta)
            and sanity + min(0,delta) >= .30*maximum)


def _kitchen_shortcut(plan, task, observed, *, stalled=False):
    """Only bypass a redundant rendezvous on an autonomous personal cooking trip."""
    b = observed.get("buddy") or {}
    if (not task or task["target"]["type"] not in ("return_owner", "follow")
            or observed.get("is_self") or not _trail_clear(observed)
            or b["hunger"] > .35 * b["hunger_max"] or plan.get("residence_constraint")):
        return
    rows = plan["tasks"]
    if any(t.get(k) for t in rows for k in ("at","deadline","team_depends_on","depends_on_team")):
        return
    if any(t["target"]["type"] in ("give_owner","give_buddy","receive_item","defend_owner") for t in rows):
        return
    linked = [t for t in rows if task["id"] in t.get("depends_on", ())]
    if len(linked) != 1 or task.get("depends_on"):
        return
    visit = linked[0]
    target = visit["target"]
    if target["type"] != "visit_building" or visit["depends_on"] != [task["id"]]:
        return
    building_id = target["building_id"]
    if not any(t["target"]["type"] == "cook_meal" and t["target"].get("building_id") == building_id
               and visit["id"] in t.get("depends_on", ())
               and any((b.get("inventory") or {}).get(p) for p in t["target"].get("ingredients", ()))
               for t in rows):
        return
    pot = next((p for p in (observed.get("places") or {}).get("buildings") or ()
                if p.get("id") == building_id and p.get("status") in ("observed","unconfirmed","known")), None)
    if not pot or not all(number(pot.get(k)) for k in ("x","z")):
        return
    owner = (observed.get("owner") or {}).get("position") or {}
    if not stalled and (not all(number(owner.get(k)) for k in ("x","z"))
                        or math.hypot(owner["x"]-pot["x"], owner["z"]-pot["z"]) <= 12):
        return
    # Remove only the rendezvous, never fake a successful arrival or a meal.
    return dict(plan, tasks=[dict(t, depends_on=[]) if t is visit else t
                             for t in rows if t["id"] != task["id"]])


def _failed_fire_nearby(pos, now, failed):
    if failed is None or not 0 <= now-failed[0] < 35:
        return False
    return (all(number(pos.get(k)) for k in ("x","z"))
            and math.hypot(pos["x"]-failed[1], pos["z"]-failed[2]) <= 6)


def _field_monster_roast(o, tasks, need):
    """Only consider a single cooked portion, never raw monster meat."""
    b = o["buddy"]
    bag = b.get("inventory") or {}
    if (b.get("prefab") != "wathgrithr" or bag.get("monstermeat",0) <= need["monstermeat"]
            or not number(b.get("health")) or b["health"] <= 10
            or not number(b.get("sanity")) or b["sanity"] < (25 if b["hunger"]==0 else 30)
            or (o["world"]["phase"] != "day" and not b.get("in_light"))
            or any(bag.get(p) for p in (*ROAST_ONLY_MEATS, "plantmeat", "plantmeat_cooked", "cookedmonstermeat"))
            or any((t.get("target") or {}).get("prefab") == "monstermeat"
                   and t["target"].get("type") in ("give_buddy","give_owner","deposit","drop_item","drop_item_stack")
                   and t.get("status") not in ("done","cancelled","canceled","failed","expired") for t in tasks)):
        return False
    stacks = [f for f in o.get("foods") or () if f.get("prefab")=="monstermeat" and not f.get("container_guid")]
    if not stacks or any(f.get("freshness")!="fresh" or f.get("spoiled") or f.get("stale")
                         or f.get("count",1)<=0 or f.get("hunger_delta",0)<=0 for f in stacks):
        return False
    # Keep a complete local pot recipe. A distant remembered kitchen is not a meal.
    work = o.get("camp_work") or {}
    pos = b.get("position") or {}
    pots = {p.get("building_id"):p for p in work.get("fixtures") or () if p.get("prefab")=="cookpot"}
    for site in (o.get("places") or {}).get("buildings") or ():
        if site.get("prefab")!="cookpot" or site.get("status")!="observed":
            continue
        pot = pots.get(site.get("id")) or {}
        if (not work.get("available") or "cook_meal" not in o.get("capabilities",())
                or not pot.get("contents_known") or pot.get("phase") not in ("open","closed")
                or pot.get("items") or pot.get("product")):
            continue
        dist = site.get("distance")
        if not number(dist) and all(number(v.get(k)) for k in ("x","z") for v in (pos,site)):
            dist = math.hypot(site["x"]-pos["x"],site["z"]-pos["z"])
        if not site.get("arrived") and not (number(dist) and 0 <= dist <= 6):
            continue
        for recipe in work.get("meals") or ():
            parts = recipe.get("ingredients") or ()
            if len(parts)==4 and "monstermeat" in parts and not (Counter(parts)-Counter(bag)):
                return False
    return True


def _field_fuel(o, skip):
    """One missing log, on site only. Never start a distant timber search."""
    b, w = o["buddy"], o["world"]
    bag, pos = b.get("inventory") or {}, b.get("position") or {}
    caps = o.get("capabilities") or ()
    if (bag.get("log") != 1 or bag.get("cutgrass",0)<3 or "collect" not in caps or "place" not in caps
            or w["phase"] not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<12
            or (o.get("perception") or {}).get("hazards")
            or "log" in (o.get("_team_claimed_products") or ()) or "log" in (o.get("_unsafe_products") or ())
            or not all(number(pos.get(k)) for k in ("x","z"))):
        return
    blocked = set(skip) | set(o.get("_team_claimed_guids") or ()) | exposed_resources(o)
    def close(item):
        return (item.get("guid") and item["guid"] not in blocked and number(item.get("distance"))
                and 0<=item["distance"]<=6 and number(item.get("x")) and number(item.get("z"))
                and math.hypot(item["x"]-pos["x"],item["z"]-pos["z"])<=6)
    logs = [(i["distance"],i["guid"]) for i in o.get("nearby") or ()
            if public_node(i,products={"log"}) and close(i)]
    if logs:
        return "collect", dict(target_guid=min(logs)[1])
    if ("work" in caps and w["phase"]=="day" and w["seconds_until_next_phase"]>=30
            and any(i.get("usable") and i.get("equipped") and "CHOP" in (i.get("tools") or ())
                    for i in o.get("equipment") or ())):
        trees = [(i["distance"],i["guid"]) for i in o.get("work_targets") or ()
                 if i.get("work")=="CHOP" and "log" in (i.get("products") or ()) and close(i)
                 and not i.get("reserved") and i.get("prefab") in ("evergreen","evergreen_sparse","deciduoustree")]
        if trees:
            return "work", dict(target_guid=min(trees)[1],work="CHOP",continuous=True)


def field_meal(o, tasks, now, last_build, retry, *, has_teammates=False, skip=(), failed_fire=None):
    """Interrupt chores for a safe meal, even when the model requested the fire."""
    if now<retry or "eat" not in o.get("capabilities",()):return
    b=o["buddy"]
    # At a confirmed fire warming and eating can happen together.
    if b.get("freezing") and any(f.get("lit") and f.get("prefab") in ("campfire","firepit")
            and number(f.get("distance")) and 0<=f["distance"]<=3
            for f in (o.get("refueling") or {}).get("targets") or ()):
        o=dict(o,buddy=dict(b,freezing=False))
    if not _trail_clear(o) or (o.get("action") or {}).get("status") == "running":return
    fires=[f for f in (o.get("refueling") or {}).get("targets") or ()
           if f.get("lit") and not f.get("is_cold") and f.get("prefab") in ("campfire","firepit")
           and number(f.get("distance")) and f["distance"] >= 0]
    near_fire=any(0<=f["distance"]<=3 for f in fires)
    done_fire=(last_build is not None and 0<=now-last_build<15
               and any(t.get("status")=="done" and (t.get("target") or {}).get("type")=="structure"
                       and (t.get("target") or {}).get("prefab") in ("campfire","firepit") for t in tasks))
    recent=(last_build is not None and 0<=now-last_build<6) or done_fire
    solo_roast=bool(not has_teammates and o.get("host_manager") and b.get("prefab")=="wendy" and (done_fire or near_fire))
    bag = b.get("inventory") or {}
    urgent = b["hunger"] <= (.15 if b.get("prefab") == "wathgrithr" else .10) * b["hunger_max"]
    hearths = [f for f in (o.get("refueling") or {}).get("targets") or ()
               if f.get("prefab")=="firepit" and not f.get("is_cold")
               and number(f.get("distance")) and 0<=f["distance"]<=3]
    before_trip = (b.get("prefab")=="wathgrithr" and bag.get("monstermeat")
                   and (near_fire or hearths) and b["hunger"]<=.25*b["hunger_max"])
    nut = bool(bag.get("acorn") and o.get("can_roast_acorn") is True)
    retry_cooking = (failed_fire is not None and 0 <= now-failed_fire[0] < 35
                     and b["hunger"] <= .30*b["hunger_max"] and any(bag.get(p) for p in ROAST_ONLY_MEATS))
    if solo_roast:
        if b["hunger"]>=.6*b["hunger_max"]:return
    elif not before_trip and not retry_cooking and b["hunger"]>(.4 if recent or (near_fire and nut) else .2)*b["hunger_max"]:
        return
    live=[t.get("target") or {} for t in tasks if t.get("status") in ("ready","in_progress")]
    # A planned bite that needs an absent delivery or an unlit fire cannot
    # suppress a real emergency meal. Leave runnable meals to their own receipt.
    for t in live:
        if t.get("type") not in ("eat", "hunger_ratio"):
            continue
        item = t.get("prefab")
        if (t.get("type") == "eat" and (item in ROAST_ONLY_MEATS or item=="monstermeat") and bag.get(item)
                and not near_fire and not recent and has_teammates
                and b.get("prefab") == "wathgrithr" and t.get("count",1) == 1):
            # A pending single meat order without a cooker cannot suppress
            # the fire preparation needed to execute that order.
            continue
        if not urgent or t["type"] == "hunger_ratio" or (bag.get(item)
                and (near_fire or (item != "acorn" and item not in ROAST_ONLY_MEATS))):
            return
    reserved={t.get("prefab") for t in live if t.get("type") in ("give_owner","give_buddy","deposit","drop_item","drop_item_stack","cook_load")}
    need=pending_food(o,tasks)
    eligible=[f for f in o.get("foods") or () if f.get("prefab") not in reserved
              and f.get("freshness") not in ("stale","spoiled")]
    foods=[f for f in eligible if not need[f.get("prefab")] or bag.get(f["prefab"],0)>need[f["prefab"]]]
    # Don't wait for a future pot when the trip itself is blocked. Keep
    # active recipes, deliveries and seed stock reserved.
    if need and (retry_cooking or b["hunger"] <= .20*b["hunger_max"]):
        # A pot just a few steps away is still a better use of the ingredients.
        close = {p.get("id") for p in (o.get("places") or {}).get("buildings") or ()
                 if p.get("status") == "observed" and (p.get("arrived")
                 or number(p.get("distance")) and 0 <= p["distance"] <= 12)}
        protected = pending_food(o, [t for t in tasks if t.get("status") != "blocked"
                                    or (t.get("target") or {}).get("type") != "cook_meal"
                                    or t["target"].get("building_id") in close])
        foods.extend(f for f in eligible if f.get("prefab") in ROAST_ONLY_MEATS and f not in foods
                     and bag.get(f["prefab"],0) > protected[f["prefab"]])
    if need and b["hunger"]<=.1*b["hunger_max"] and not any(
            f.get("hunger_delta",0)>0 and f.get("health_delta",-1)>=0 and f.get("sanity_delta",-1)>=0
            and not f.get("container_guid") and bag.get(f.get("prefab")) for f in foods):
        foods=eligible  # last-resort bite, not a standing exception for all low hunger
    nut_reserved = "acorn" in reserved or (need["acorn"] > 0 and bag.get("acorn",0) <= need["acorn"])
    choice=trail_stop(dict(o,foods=foods,_meal_filtered=bool(need),_nut_reserved=nut_reserved),None,[],ores=())
    if choice and choice[0]=="eat":
        p=choice[1]
    else:
        # A return-to-camp dependency must not cost a starving guard her
        # carried meal. Raw leafy meat costs sanity, so keep safer meals first.
        if (has_teammates and b.get("prefab")=="wathgrithr" and urgent
                and ((o.get("world") or {}).get("phase")!="night" or b.get("in_light"))
                and bag.get("plantmeat",0)>need["plantmeat"]):
            leaves=[f for f in foods if f.get("prefab")=="plantmeat" and not f.get("container_guid")]
            critical=b["hunger"]<=.05*b["hunger_max"]
            if leaves and all(f.get("freshness")=="fresh" and not f.get("spoiled") and not f.get("stale")
                              and f.get("count",1)>0 and f.get("health_delta",-1)>=0
                              and f.get("hunger_delta",0)>0 and (critical or _leaf_sanity_ok(b,f))
                              for f in leaves):
                return "eat",dict(prefab="plantmeat",total_count=1,roast_nearby=True,task_key=uuid.uuid4().hex)
        # Still request the native roast. The server checks for a real fire
        # first, then rechecks health, sanity and freshness at the bite.
        # No distant fire should hide a local cooking opportunity.
        fires = [f for f in fires if f["distance"] <= 12]
        free_slots=b.get("free_slots")
        no_space=(free_slots+(b.get("pack_free_slots") or 0)<=0 if type(free_slots) is int
                  else max(len(b.get("items") or ()),len(b.get("inventory") or {}))>=12)
        can_light = (not no_space and not _failed_fire_nearby(b.get("position") or {}, now, failed_fire)
                     and "place" in o["capabilities"]
                     and (last_build is None or now-last_build>=45)
                     and not any(t.get("type")=="structure" for t in live)
                     and not (o.get("perception") or {}).get("hazards")
                     and _ready_recipe(o,("campfire",),placement=True))
        if (not near_fire and not recent and not any(f["distance"] <= 6 for f in fires)
                and not (can_light and b["hunger"] > .05*b["hunger_max"])
                and ((o.get("world") or {}).get("phase") != "night" or b.get("in_light"))):
            bite = next((f for f in foods if _guard_bite(b, f)), None)
            if bite:
                return "eat", dict(prefab=bite["prefab"], total_count=1,
                                   roast_nearby=True, task_key=uuid.uuid4().hex)
        p=next((f["prefab"] for f in foods if f.get("prefab") in ROAST_ONLY_MEATS
                and (b.get("inventory") or {}).get(f["prefab"]) and not f.get("container_guid")
                and not f.get("spoiled") and not f.get("stale") and f.get("count",1)>0
                and f.get("hunger_delta",0)>0 and f.get("health_delta",-1)>=0),None)
        if not p and near_fire and has_teammates and b.get("prefab") == "wathgrithr":
            # Native COOK can use stale meat. Lua rejects the raw bite if
            # the cooker disappears, so never extend the raw-food exception.
            p=next((f["prefab"] for f in o.get("foods") or ()
                    if f.get("prefab") in ROAST_ONLY_MEATS and f["prefab"] not in reserved
                    and bag.get(f["prefab"],0)>need[f["prefab"]] and f.get("freshness")=="stale"
                    and not f.get("spoiled") and not f.get("container_guid") and f.get("count",1)>0
                    and f.get("health_delta",-1)>=0 and f.get("hunger_delta",0)>0),None)
        if (not p and not no_space and (urgent or before_trip) and "monstermeat" not in reserved
                and _field_monster_roast(o,tasks,need)):
            p="monstermeat"
            if not near_fire and not recent and not fires and hearths:
                known={s.get("id") for s in (o.get("places") or {}).get("buildings") or ()
                       if s.get("status")=="observed" and s.get("prefab")=="firepit"}
                pit=next((f["building_id"] for f in hearths if f.get("lit") is False
                          and f.get("building_id") and f["building_id"] in known),None)
                fuel=next((p for p in ("pinecone","twiggy_nut","log") if bag.get(p) and p not in reserved),None)
                if (pit and "refuel" in o["capabilities"] and fuel
                        and not (o.get("perception") or {}).get("hazards")
                        and not any(t.get("type")=="refuel" for t in live)):
                    return "refuel",dict(building_id=pit,fuel_prefab=fuel,total_count=1,task_key=uuid.uuid4().hex)
                return
            if (urgent and not fires and not recent and not can_light and "log" not in reserved
                    and (last_build is None or now-last_build>=45)
                    and not _failed_fire_nearby(b.get("position") or {},now,failed_fire)
                    and not any(t.get("type")=="structure" for t in live)):
                return _field_fuel(o,skip)
        if not p and nut and not nut_reserved:
            p = "acorn"
        if b["hunger"] <= .20*b["hunger_max"] and not (p and (near_fire or recent)):
            pick = _emergency_pick(o, skip)
            if pick:
                return pick
        if p == "acorn" and not near_fire:
            if ((o.get("world") or {}).get("phase") == "night"
                    or (o.get("perception") or {}).get("hazards")):
                if not recent:
                    return
                fires = []  # only the native in-place roast may verify a fresh build
        if not p or no_space:return
        if fires:
            pit=min(fires,key=lambda f:f["distance"])
            if pit["distance"]>3:
                if pit["distance"]>12 or "move" not in o["capabilities"]:return
                target=next((r for r in (o.get("places") or {}).get("buildings") or ()
                             if pit.get("building_id") and r.get("id")==pit["building_id"]
                             and r.get("status")=="observed" and r.get("prefab")==pit["prefab"]
                             and number(r.get("x")) and number(r.get("z"))),None)
                if target:return "move",dict(x=target["x"],z=target["z"])
                if number(pit.get("x")) and number(pit.get("z")):
                    return "move",dict(x=pit["x"],z=pit["z"])
                return
        elif not recent:
            if can_light:
                pos=b.get("position") or {}
                if number(pos.get("x")) and number(pos.get("z")):
                    # Native placement tries 2 and 2.5 first, then the next
                    # rings in this same request. Do not widen a player order.
                    radius = _cooking_radius(o) if p in ROAST_ONLY_MEATS else 2.5
                    return "place",dict(recipe_id="campfire",x=pos["x"],z=pos["z"],radius=radius)
            return
    args=dict(prefab=p,total_count=1,task_key=uuid.uuid4().hex)
    if p in ROAST_ONLY_MEATS or p in ("acorn","monstermeat"):args["roast_nearby"]=True
    return "eat",args


def _field_meal_task(runtime, args):
    """Reuse the failed single roast's receipt key so dependent tasks can run."""
    if not args.get("roast_nearby") or args.get("total_count") != 1:
        return
    for task in (runtime.plan or {}).get("tasks", ()):
        target = task.get("target") or {}
        record = runtime.goals.records.get(task["id"]) or {}
        if (target.get("type") == "eat" and target.get("prefab") == args.get("prefab")
                and target.get("count") == 1 and record.get("transfer_key")
                and record.get("blocked") == record.get("companion_deferred") == "action_failed:need_lit_fire"
                and not record.get("camp_count")):
            args["task_key"] = record["transfer_key"]
            return task["id"]


class ActorRunner:
    def __init__(self, client, planner, *, execute=False, log_path=None, buddy_id=None, external_board=False,
                 world_graph=None, team_completed_provider=None, team_positions_provider=None):
        self.client, self.planner, self.execute = client, planner, execute
        self.buddy_id = buddy_id
        self.side_meal = None
        self.pending_work = self.sweep = None
        self.pack_retry = self.loot_retry = self.trail_retry = 0
        self.transfer_until=self.meal_retry=0
        self.heat_retry=self.warm_until=0
        self.failed_fire=self.field_built=self.build_action=None
        self.ore_retry = {}
        self.eyebone = EyeboneTrail()
        self.rabbit_trail = RabbitTrail()
        self.supply_leg = None
        self.supply_after = 0
        self.idle_since=None
        self.idle_points=[]
        self.external_board = external_board
        self.world_graph = world_graph
        self.team_completed_provider = team_completed_provider
        self.team_positions_provider = team_positions_provider
        self.external_review_reason = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="companion-ds")
        self.future = None
        self.cancel = None
        self.basis = None
        self.dialogue_revision = None
        self.plan = self.previous = None
        self.tasks = CompanionTasks(
            clock=lambda: self.task_time(), graph=self.world_graph,
            team_completed_provider=self.team_completed_provider,
            team_positions_provider=self.team_positions_provider,
        )
        self.observed = None
        self.sampled_at = None
        self.idle_marker = None
        self.history = []
        self.active = None
        self.reason = "player_message"
        self.pending_context = None
        self.failures = 0
        self.planning_unavailable = False
        self.retry_at = 0.0
        self.finished_basis = None
        self.reviews = 0
        self.waiting_at = None
        self.waiting_position = None
        self.events = TransportRecorder(log_path)
        self.last_failure = ("action", "unknown")
        self.observation_marker = None
        self.prerequisite_replans = 0
        self.storage_wait_marker = None
        self.stay_ack = None
        self.thermal_alert_sent = None
        if hasattr(planner, "set_error_handler"):
            planner.set_error_handler(lambda stage, detail: self.trace("planning_detail", stage=stage, detail=detail))
        if hasattr(planner, "set_query_handler"):
            loop = asyncio.get_running_loop()

            def query(args, context, cancel):
                future = asyncio.run_coroutine_threadsafe(self.rpc(
                    "buddy_recipes", **args,
                    revision=context["interaction"]["revision"], binding_token=context["observation"]["token"],
                ), loop)
                try:
                    for _ in range(100):
                        if cancel.is_set():
                            raise RuntimeError("Planning superseded by newer player intent")
                        try:
                            return future.result(timeout=.1)
                        except FutureTimeout:
                            continue
                    raise RuntimeError("Companion recipe query timed out")
                finally:
                    if not future.done():
                        future.cancel()

            planner.set_query_handler(query)

    def trace(self, event, **fields):
        if event == "action_queued":
            self._action_evidence = None
            args = fields.get("args") or {}
            guid = args.get("target_guid")
            source = {"collect":"nearby", "attack":"enemies", "work":"work_targets"}.get(fields.get("op"))
            if guid and source:
                obs = self.observed or {}
                target = next((r for r in obs.get(source) or () if r.get("guid") == guid), {})
                product = target.get("product")
                facts = {"target_guid":guid, **{k:target[k] for k in ("prefab","product","x","z") if k in target}}
                if product:
                    facts["before"] = ((obs.get("buddy") or {}).get("inventory") or {}).get(product, 0)
                fields["evidence"] = facts
                self._action_evidence = fields["action_id"], facts
        self.events.write({"timestamp_utc": datetime.now(timezone.utc).isoformat(), "event": event,
                           "revision": self.basis[2] if self.basis else None,
                           **({"buddy_id": self.buddy_id} if self.buddy_id else {}), **fields})

    def failed(self, kind, reason):
        self.failures += 1
        self.last_failure = (kind, reason)
        self.trace("failure", kind=kind, reason=reason, count=self.failures)

    async def rpc(self, name, **args):
        result = await self.client.call_tool(name, args)
        if result.is_error:
            raise RuntimeError("; ".join(getattr(block, "text", "") for block in result.content)[:300])
        if not isinstance(result.structured_content, dict):
            raise RuntimeError("Companion tool returned no structured result")
        return result.structured_content

    def task_time(self):
        return self.sampled_at if self.sampled_at is not None else time.monotonic()

    def direct_kitchen_route(self, task, observed):
        # A moving actor can still be losing ground to a moving owner. Keep
        # this check on the current task record, never across world changes.
        record = self.tasks.goals.records[task["id"]]
        now = self.task_time()
        distance = (observed.get("buddy") or {}).get("owner_distance")
        since, best = record.get("meal_follow_check", (now, None))
        if number(distance) and (best is None or distance < best - 1):
            since, best = now, distance
        record["meal_follow_check"] = (since, best)
        direct = _kitchen_shortcut(self.plan, task, observed, stalled=now-since >= 10)
        if direct is None:
            return False
        self.tasks.goals.adopt(direct)
        self.plan = self.tasks.plan = direct
        self.waiting_at = self.waiting_position = None
        self.trace("meal_route_shortened", task_id=task["id"])
        return True

    def holding_stay(self, task, op, observed, control):
        """Keep polling observations, but don't resend a confirmed autonomous stop."""
        # A scheduled or dependent stop is only acknowledged for this exact
        # task record, after its trigger. Never borrow a prior board's stop.
        records = getattr(getattr(getattr(self, "tasks", None), "goals", None), "records", {})
        record = records.get(task["id"]) if task else None
        if (op != "stay" or not task or task["target"]["type"] != "stay"
                or not self.external_board or control.get("mode") != "autonomous"
                or control.get("instruction")
                or ((task.get("at") or task.get("depends_on")) and
                    (not record or record.get("confirmed_stop") != self.stay_ack))
                or not self.stay_ack or task["id"] != self.stay_ack[0]):
            self.stay_ack = None
            return False
        age = self.task_time() - self.stay_ack[1]
        if age < 0 or (observed.get("mode") != "stay" and age >= 15):
            self.stay_ack = None
            return False
        b = observed.get("buddy") or {}
        hunger, limit = b.get("hunger"), b.get("hunger_max")
        if self.external_review_reason in (None, "autonomous_waiting"):
            if number(hunger) and number(limit) and limit > 0 and hunger <= .35 * limit:
                self.external_review_reason = "hunger_low_find_safe_food_when_lit"
            elif age >= 15:
                self.external_review_reason = "autonomous_waiting"
        return True

    def board(self):
        if not self.plan:
            return self.previous
        return self.tasks.view(self.observed)

    async def steer_escape(self, observed, observation_id):
        """Allow a directed retreat or an equipped counter against a pursuing hound."""
        escape = observed.get("escape")
        if (not self.plan or observed.get("guarding") or not isinstance(escape, dict)
                or escape.get("fire") or escape.get("threat_prefab") not in {"hound", "firehound", "icehound"}):
            return
        buddy = observed.get("buddy") or {}
        if not buddy.get("health_max") or (buddy.get("health") or 0) < .25 * buddy["health_max"]:
            return
        board = self.tasks.view(observed)
        ready = board.get("execution_task_ids") or []
        if not ready:
            return
        first = next((t for t in board["tasks"] if t["id"] == ready[0]), None)
        if not first:
            return
        target = first["target"]
        if target["type"] == "attack":
            gear = [i for i in observed.get("equipment") or () if i.get("equipped") and i.get("usable")]
            if ((observed.get("world") or {}).get("phase") not in ("day", "dusk")
                    or buddy["health"] < max(.5, target.get("min_health_ratio") or 0) * buddy["health_max"]
                    or not any(i.get("armor") for i in gear)
                    or not any((i.get("damage") or 0) > 10 for i in gear)
                    or not any(e.get("guid") == target.get("target_guid") and e.get("guid")
                               and e.get("prefab") == escape["threat_prefab"] and e.get("targeting_buddy")
                               for e in observed.get("enemies") or ())):
                return
        elif target["type"] != "kite_to_landmark":
            return
        task, op, args = self.tasks.next_action(observed)
        if op != target["type"] or task["id"] != first["id"]:
            return
        action = await self.rpc("buddy_action", op=op, observation_id=observation_id, args=args)
        self.tasks.note_action(task, op, args)
        self.active = (action["id"], task["id"], task["target"]["type"])
        self.trace("action_queued", action_id=action["id"], task_id=task["id"], op=op, args=args)

    async def reply(self, text, revision, finish=False, *, keep_mode=False):
        scope = {} if self.dialogue_revision is None else {"dialogue_revision": self.dialogue_revision}
        if keep_mode:
            scope["keep_mode"] = True
        result = await self.rpc("buddy_reply", text=text[:256], revision=revision,
                                message_id=uuid.uuid4().hex, finish=finish, **scope)
        if finish:
            self.finished_basis = self.basis
        self.trace("reply_queued", finish=finish, text_chars=len(text))
        return result

    def wait_for_autonomous_review(self, reason):
        self.previous, self.plan = self.board(), None
        self.reason = reason
        self.retry_at = time.monotonic() + AUTONOMY_REVIEW_SECONDS

    def continue_other_tasks(self, task_id, reason, *, keep_blocked=False):
        self.tasks.defer_task(task_id, reason)
        board = self.board()
        if board["execution_task_ids"] or any(t["status"] == "scheduled" for t in board["tasks"]):
            self.waiting_at = self.waiting_position = None
            self.trace("task_deferred", task_id=task_id, reason=reason)
            return True
        if not keep_blocked:
            self.tasks.clear_task_deferrals(task_id)
        return False

    def cancel_planning(self):
        if self.cancel:
            self.cancel.set()
        if self.future:
            self.future.cancel()
        self.future = None

    def request_plan(self, control, observed, reason):
        if self.external_board:
            self.reason = reason
            return
        board = self.board()
        self.pending_context = {"interaction": control, "observation": observed,
                                "current_task_board": board, "replan_reason": reason,
                                "supported_capabilities": capabilities(observed)}
        if self.active:
            self.pending_context["active_task_id"] = self.active[1]
        if control.get("mode") == "autonomous":
            self.pending_context["long_term_goal"] = control.get("goal")
        self.cancel = threading.Event()
        self.future = self.executor.submit(self.planner, copy.deepcopy(self.pending_context), list(self.history), self.cancel)
        self.trace("plan_requested", reason=reason, current_tasks=(board or {}).get("tasks", []))
        print(f"companion_plan_requested revision={control['revision']} reason={reason}")

    async def cycle(self):
        packet = await self.rpc("buddy_observe")
        state = packet["state"]
        if state.get("paused"):
            return
        control, observed = state["control"], state.get("companion") or {}
        sampled_at = observed.get("sampled_at")
        if number(sampled_at):
            self.sampled_at = sampled_at
        autonomous = control.get("mode") == "autonomous"
        goal = control.get("goal") if autonomous else None
        basis = (packet["session_id"], observed.get("token"), control["revision"], autonomous, goal)
        supply_leg, self.supply_leg = self.supply_leg, None
        if basis != self.basis:
            supply_leg = None
            self.supply_after = 0
            self.transfer_until=self.meal_retry=0
            self.heat_retry=self.warm_until=0
            self.failed_fire=self.field_built=self.build_action=None
            self.stay_ack = None
            self.pending_work = self.sweep = None
            self.loot_retry = 0
            self.ore_retry.clear()
            self.cancel_planning()
            self.dialogue_revision = None
            same_actor = self.basis is not None and self.basis[:2] == basis[:2]
            same_goal = same_actor and self.basis[3:] == basis[3:]
            self.tasks.pause_search()
            # The new message can arrive with the first observation of an item
            # just collected. Refresh facts before preserving the old board.
            self.previous = self.tasks.view(observed) if same_goal and self.tasks.plan else None
            if same_goal:
                self.tasks.clear_task_deferrals()
            else:
                self.tasks = CompanionTasks(
                    clock=lambda: self.task_time(), graph=self.world_graph,
                    team_completed_provider=self.team_completed_provider,
                    team_positions_provider=self.team_positions_provider,
                )
                self.history = []
            self.plan, self.active = None, None
            self.basis = basis
            self.idle_since=None
            self.idle_points.clear()
            self.reason = "autonomous_goal" if autonomous else "player_message"
            self.external_review_reason = None
            self.failures, self.retry_at = 0, 0.0
            self.planning_unavailable = False
            self.finished_basis, self.reviews, self.waiting_at = None, 0, None
            self.waiting_position = None
            self.idle_marker = None
            self.prerequisite_replans = 0
            self.storage_wait_marker = None
            self.thermal_alert_sent = None
        self.observed = observed
        self.rabbit_trail.observe(observed, packet["session_id"])
        self.eyebone.observe(observed, packet["session_id"], packet.get("_masked_eyebone"))
        self.tasks.search.autonomous_travel = bool(
            autonomous and control.get("enabled") and not control.get("instruction")
            and not control.get("messages") and not (self.plan or {}).get("residence_constraint"))
        self.tasks.survival_autonomy = bool(
            self.tasks.search.autonomous_travel and not observed.get("is_self")
            and any(term in (goal or "") for term in ("生存", "过冬", "建家", "survive")))
        self.tasks.search.watch_supply = bool(
            self.external_board and self.buddy_id and autonomous and control.get("enabled")
            and not control.get("instruction") and not control.get("messages")
            and not observed.get("escape") and not (self.plan or {}).get("residence_constraint")
            and not any(t.get("at") or t.get("deadline") or t.get("team_depends_on") or t.get("depends_on_team")
                        for t in (self.plan or {}).get("tasks", ()) if t.get("target", {}).get("type") == "inventory")
            and any(term in (goal or "") for term in ("生存", "过冬", "建家", "survive")))
        if not self.tasks.search.watch_supply:
            self.tasks.search.break_supply_run()
        self.tasks.view(observed)
        products = {}
        for row in observed.get("nearby") or []:
            product = row.get("product", "unknown")
            products[product] = products.get(product, 0) + 1
        diagnostic = {"enabled": control["enabled"], "ready": state.get("ready"), "mode": observed.get("mode"),
                      "buddy_guid": (observed.get("buddy") or {}).get("guid"),
                      "dead": bool((observed.get("buddy") or {}).get("dead")),
                      "escape": observed.get("escape"),
                      "inventory": (observed.get("buddy") or {}).get("inventory") or {}, "available_products": products}
        if (observed.get("buddy") or {}).get("prefab") == "wathgrithr":
            camp = observed.get("camp_work") or {}
            diagnostic["rabbit_sites"] = dict(open_holes=len(camp.get("rabbit_holes") or ()),
                ready=sum(t.get("ready") is True for t in camp.get("rabbit_traps") or ()))
        if observed.get("buddy",{}).get("prefab")=="wendy":
            diagnostic["sister"]={k:observed.get("sister_"+k) for k in
                                  ("summoned","ready","active","target","starts","hits")}
            diagnostic["quarry"]=sorted({e["prefab"] for e in observed.get("enemies") or []
                                         if e.get("prefab") in ("frog","spider")})
        buildings = (observed.get("places") or {}).get("buildings", [])
        diagnostic["known_building_count"] = len(buildings)
        diagnostic["cooking_fire"] = sorted({(f.get("prefab"),bool(f.get("lit")),
            "near" if number(f.get("distance")) and f["distance"]<=3 else "far")
            for f in (observed.get("refueling") or {}).get("targets") or ()
            if f.get("prefab") in ("firepit","campfire")})
        diagnostic["recent_buildings"] = [{k: row.get(k) for k in ("id", "prefab", "x", "z", "status", "arrived")}
                                          for row in buildings[-8:]]
        marker = json.dumps({"revision": control["revision"], **diagnostic}, sort_keys=True)
        if marker != self.observation_marker:
            self.observation_marker = marker
            self.trace("observation", **diagnostic)
        if not self.execute or not (control["enabled"] or self.external_board and (self.plan or self.active)) or not state.get("ready"):
            return
        dialogue_revision = control.get("dialogue_revision")
        if dialogue_revision is not None and dialogue_revision != self.dialogue_revision:
            self.pending_work = self.sweep = None
            self.cancel_planning()
            self.dialogue_revision = dialogue_revision
            self.planning_unavailable = False
            self.finished_basis = None
            self.request_plan(control, observed, "player_dialogue")
        pending_reason = self.pending_context["replan_reason"] if self.future is not None else None
        dialogue_pending = pending_reason == "player_dialogue"
        return_advisory = pending_reason in RETURN_ALERTS.values()
        if self.finished_basis == basis:
            return
        if (observed.get("buddy") or {}).get("dead"):
            self.failed_fire=self.field_built=self.build_action=None
            self.heat_retry=self.warm_until=0
            self.pending_work = self.sweep = None
            self.cancel_planning()
            if self.external_board:
                self.active = None
                self.tasks.pause_search()
                if self.buddy_id and disposable_survival_board(control, observed, self.board()):
                    # The next observation re-plans the same goal. No map/history
                    # reset and no cancellation of transfers or construction.
                    self.tasks = CompanionTasks(
                        clock=lambda: self.task_time(), graph=self.world_graph,
                        team_completed_provider=self.team_completed_provider,
                        team_positions_provider=self.team_positions_provider,
                    )
                    self.previous = self.plan = self.finished_basis = None
                    self.trace("death_supply_reset")
                self.external_review_reason = "buddy_dead"
            else:
                await self.reply("伙伴已死亡，已停止指令执行。", control["revision"], True)
            return
        if self.external_board and self.plan:
            alert = self.tasks.next_return_alert(self.board())
            if alert:
                self.external_review_reason = alert[1]
            seasonal_alert = seasonal_alert_reason(observed, self.board())
            if seasonal_alert and seasonal_alert != self.thermal_alert_sent:
                self.thermal_alert_sent = seasonal_alert
                self.external_review_reason = seasonal_alert
                self.trace("seasonal_alert", reason=seasonal_alert)
        if self.active:
            action = await self.rpc("buddy_result", action_id=self.active[0])
            if action["status"] not in {"completed", "failed", "interrupted"}:
                return
            finished_id, task_id, kind = self.active
            if action.get("reason")=="enemy_targeting":
                self.transfer_until=self.task_time()+3
            if self.build_action==finished_id:
                self.build_action=None
                if action["status"]=="completed" and action.get("reason")=="new_structure_observed":
                    self.field_built=self.task_time()
                    self.failed_fire = None
                    self.meal_retry=0
                elif action.get("reason") == "no_safe_placement_site":
                    pos = (observed.get("buddy") or {}).get("position") or {}
                    if all(number(pos.get(k)) for k in ("x","z")):
                        self.failed_fire = (self.task_time(), pos["x"], pos["z"])
            if task_id=="field_meal" and action["status"]!="completed":
                self.meal_retry=self.task_time()+(0 if action.get("reason")=="no_safe_placement_site" else 6)
            if task_id=="field_heat" and action["status"]!="completed":
                self.heat_retry=self.task_time()+5
            meal = {}
            if action.get("reason")=="food_eaten" and isinstance(action.get("data"),dict):
                eaten = action["data"].get("eaten_prefab")
                if isinstance(eaten,str) and re.fullmatch(r"[a-z0-9_]{1,60}",eaten):
                    meal["eaten_prefab"] = eaten
            data = action.get("data") or {}
            evidence = {k:data[k] for k in ("target_guid","target_prefab","actor_hits","sister_hits",
                        "initial_hp","remaining_hp") if isinstance(data,dict) and k in data}
            prior = getattr(self, "_action_evidence", None)
            if prior and prior[0] == finished_id:
                evidence = {**prior[1], **evidence}
                actor = observed.get("buddy") or {}
                pos = actor.get("position") or {}
                evidence.update({f"actor_{k}":pos[k] for k in ("x","z") if k in pos})
                if "before" in evidence and "inventory" in actor:
                    evidence["observed_after"] = (actor["inventory"] or {}).get(evidence["product"], 0)
            self.trace("action_result", action_id=finished_id, status=action["status"], reason=action.get("reason"),
                       task_id=task_id, **({"evidence":evidence} if evidence else {}), **meal)
            self.active = None
            if kind == "stay" and action["status"] == "completed":
                self.stay_ack = (task_id, self.task_time())
                record = self.tasks.goals.records.get(task_id)
                world = observed.get("world") or {}
                if (record is not None and self.external_board and control.get("mode") == "autonomous"
                        and not control.get("instruction") and not control.get("messages")):
                    record["confirmed_stop"] = self.stay_ack
                    if (world.get("phase") in ("night","dusk") and type(world.get("day")) is int
                            and any(w in (control.get("goal") or "") for w in ("生存","建家","过冬","survive"))):
                        record.setdefault("rest_night", world["day"])
            if self.pending_work:
                if (action["status"]=="completed" and action.get("reason")=="work_finished"
                        and self.pending_work["id"]==finished_id):
                    self.sweep = dict(self.pending_work,until=time.monotonic()+24,left=10,seen=set())
                self.pending_work = None
            if kind == "loose_pickup":
                pending, self.side_meal = self.side_meal, None
                if pending and pending[0] == finished_id:
                    self.tasks.credit_side_meal(pending[1], pending[2], action)
                if self.sweep and task_id in ("chop_loot","mine_loot","dig_loot"):
                    extra=set((action.get("data") or {}).get("picked") or ()) - self.sweep["seen"]
                    self.sweep["left"]-=len(extra)
                    self.sweep["seen"].update(extra)
                if action["status"]!="completed" and task_id!="trail_ore":
                    if (task_id == "mine_loot" and self.sweep and self.sweep.get("last_product") == "ice"
                            and action.get("reason") == "target_unavailable" and self.sweep["left"] > 0
                            and not self.sweep.get("rescans") and time.monotonic() < self.sweep["until"]):
                        self.sweep.update(products=("ice",), rescans=1, await_drop=True)
                        self.loot_retry = 0
                        return
                    if task_id == "chop_loot" and _rescan_log(self.sweep, action, observed):
                        self.loot_retry = 0
                        return
                    if task_id == "chop_loot" and _rescan_charcoal(self.sweep, action):
                        self.loot_retry = 0
                        self.trace("charcoal_rescan", attempt=self.sweep["rescans"])
                        return
                    self.loot_retry = time.monotonic()+5
                    self.sweep = None
                return
            if action.get("reason") == "game_resumed_refresh":
                self.tasks.pause_search()
                return
            if kind == "stop":
                return
            leg = self.tasks.search.inflight
            locally_handled = self.tasks.on_result(task_id, action, observed)
            review = self.tasks.search.last_leg_result
            if leg and leg["task_id"] == task_id and review:
                if control.get("mode") == "autonomous" and review.get("objective"):
                    key = review["objective"]
                    if key in (observed.get("_unsafe_products") or ()):
                        review["source_filter"] = "hazard"
                    elif key in (observed.get("_team_claimed_products") or ()):
                        review["source_filter"] = "claimed"
                    elif review.get("reason") == "resource_found" and key not in products:
                        review["source_filter"] = "not_in_nearby"
                if (autonomous and self.external_board and self.plan and action["status"] == "completed"
                        and action.get("reason") == "search_leg_arrived"):
                    self.supply_leg = (self.plan, task_id, time.monotonic())
                self.trace("search_leg_review", action_id=finished_id, task_id=task_id, **review)
            if kind == "idle_search":
                return
            if self.external_board and self.buddy_id and autonomous and self.plan:
                task=next((t for t in self.plan.get("tasks",()) if t["id"]==task_id),None)
                if not self.plan.get("residence_constraint") and supply_route_blocked(
                        control,observed,task,self.tasks.goals.records.get(task_id),action,self.task_time(),
                        routing=bool(leg and leg["task_id"] == task_id) or action.get("op") == "search"):
                    # Keep the job visible. Do not drop other jobs or interrupt the escape reflex.
                    reason="repeated_enemy_targeting"
                    self.tasks.defer_task(task_id,reason)
                    if self.external_review_reason not in URGENT_EXTERNAL_ALERTS:
                        self.external_review_reason=reason
                    self.trace("supply_route_blocked",task_id=task_id,reason=reason)
                    return
            if action["status"] != "completed" and not locally_handled:
                reason = action.get("reason", "unknown")
                if self.continue_other_tasks(task_id, "action_failed:" + reason, keep_blocked=self.external_board) or self.external_board:
                    return
                self.failed("action", reason)
                self.previous = self.board()
                self.plan = None
                self.reason = "action_failed:" + reason
            else:
                self.prerequisite_replans = 0
                if action["status"] == "completed" and (action.get("reason") in {
                        "one_item_transferred", "one_item_dropped", "inventory_increased", "equipped", "unequipped",
                        "work_progressed", "work_finished", "new_structure_observed", "arrived", "building_arrived",
                        "target_killed", "combat_progressed", "rabbit_trap_set", "pot_loaded", "pot_started", "tree_ignited", "fish_caught",
                        "water_refilled","weed_removed","mound_levelled","giant_split","farm_loot_stored","giant_on_ground","tended","fertilized_soil","watered","plow_deployed", "tilled", "sown", "produce_in_inventory", "food_eaten", "healed", "fuel_added"}
                        or str(action.get("reason") or "").startswith("meal_harvested:")):
                    self.failures = 0  # Only real progress breaks a consecutive failure streak.
            # The result may arrive after the observation read at the start of this cycle.
            # Read a new snapshot next cycle before selecting another target or verifying completion.
            return
        elif (observed.get("action") or {}).get("status") == "running":
            # A restarted local host may observe an action issued by its prior
            # process. Wait for its real result before planning competing work.
            return
        if observed.get("escape") or observed.get("guarding"):
            self.sweep = None
            self.waiting_at = self.waiting_position = None
            if not dialogue_pending:
                await self.steer_escape(observed, packet["observation_id"])
            return
        if (autonomous and self.external_board and self.buddy_id and not dialogue_pending
                and not control.get("instruction") and not control.get("messages")
                and not (self.plan or {}).get("residence_constraint")
                and any(t in (goal or "") for t in ("生存","过冬","建家","survive"))):
            meal=field_meal(observed,(self.board() or {}).get("tasks") or (),self.task_time(),
                            self.field_built,self.meal_retry,failed_fire=self.failed_fire,
                            skip=(g for g,end in self.ore_retry.items() if end > time.monotonic()),
                            has_teammates=bool(self.team_positions_provider and
                                               any(k != self.buddy_id for k in self.team_positions_provider())))
            if meal:
                op,args=meal
                self.meal_retry=self.task_time() + (1 if op == "collect" else 3)
                if op in ("collect","work"):
                    self.ore_retry[args["target_guid"]] = time.monotonic() + 30
                resume = _field_meal_task(self.tasks, args) if op == "eat" else None
                action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                if resume:
                    self.tasks.clear_task_deferrals(resume)
                elif op == "eat":
                    self.side_meal = (action["id"], args["prefab"], args["task_key"])
                self.active=(action["id"],resume or "field_meal","eat" if resume else "loose_pickup")
                if op=="place":self.build_action=action["id"]
                self.trace("action_queued",action_id=action["id"],task_id=resume or "field_meal",op=op,args=args)
                return
            now=self.task_time()
            if self.execute and control.get("enabled") and now>=self.heat_retry:
                tasks=(self.board() or {}).get("tasks") or ()
                heat=field_heat(observed,tasks,now,self.field_built,now<self.warm_until)
                if heat:
                    op,args=heat
                    if op=="warm":
                        # Recheck every tick, release on danger, hunger or loss of heat.
                        b=observed["buddy"]
                        if b.get("hunger",0)>0 and not any((t.get("target") or {}).get("type") in
                                ("eat","hunger_ratio") and t.get("status") in ("ready","in_progress") for t in tasks):
                            if not self.warm_until:self.warm_until=now+25
                            if now<self.warm_until:return
                            self.heat_retry=now+5
                            self.warm_until=0
                    else:
                        self.heat_retry=now+2
                        action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                        self.active=(action["id"],"field_heat","loose_pickup")
                        if op=="place":self.build_action=action["id"]
                        self.trace("action_queued",action_id=action["id"],task_id="field_heat",op=op,args=args)
                        return
                else:self.warm_until=0
        if (self.tasks.search.watch_supply and self.execute and not dialogue_pending
                and self.external_review_reason not in URGENT_EXTERNAL_ALERTS and not self.sweep
                and time.monotonic() >= max(self.loot_retry, self.pack_retry)
                and any(i.get("prefab") in PACKS and not i.get("equipped") for i in observed.get("equipment") or ())):
            step = wear_pack(observed, self.board() or {})
            if step:
                op, args = step
                self.pack_retry = time.monotonic() + (1 if op == "unequip" else 10)
                action = await self.rpc("buddy_action", op=op, observation_id=packet["observation_id"], args=args)
                self.active = (action["id"], "wear_pack", "loose_pickup")
                self.trace("action_queued", action_id=action["id"], task_id="wear_pack", op=op, args=args)
                return
        if (self.tasks.search.watch_supply and self.execute and not dialogue_pending
                and self.external_review_reason not in URGENT_EXTERNAL_ALERTS and not self.sweep
                and _trail_clear(observed) and time.monotonic() >= self.loot_retry):
            camp = observed.get("camp_work") or {}
            step = None
            if (self.buddy_id == "buddy4" and (camp.get("rabbit_holes") or camp.get("rabbit_traps"))
                    and self.team_positions_provider
                    and set(self.team_positions_provider()) == {"buddy1", "buddy2", "buddy4"}):
                step = self.rabbit_trail.opportunity(observed, self.board() or {}, self.tasks.search)
            if not step and self.rabbit_trail.sites:
                step = self.rabbit_trail.step(observed, self.board() or {}, self.tasks.search)
            if step:
                op, args = step
                action = await self.rpc("buddy_action", op=op, observation_id=packet["observation_id"], args=args)
                self.active = (action["id"], "rabbit_trail", "loose_pickup")
                self.trace("action_queued", action_id=action["id"], task_id="rabbit_trail", op=op, args=args)
                return
        if (self.eyebone.mark and self.tasks.search.watch_supply and self.execute and not dialogue_pending
                and self.external_review_reason not in URGENT_EXTERNAL_ALERTS and not self.sweep
                and _trail_clear(observed) and time.monotonic() >= self.loot_retry):
            step = self.eyebone.step(observed, self.board() or {}, self.tasks.search,
                                     time.monotonic(), exposed_resources)
            if step:
                op, args = step
                action = await self.rpc("buddy_action", op=op, observation_id=packet["observation_id"], args=args)
                self.active = (action["id"], "eyebone", "loose_pickup")
                self.trace("action_queued", action_id=action["id"], task_id="eyebone", op=op, args=args)
                return
        ores = ()
        side_trip = (autonomous and self.execute and self.buddy_id and not dialogue_pending and not self.sweep
                     and control.get("enabled") and not control.get("instruction") and not control.get("messages")
                     and self.external_review_reason not in URGENT_EXTERNAL_ALERTS
                     and not (self.board() or {}).get("residence_constraint"))
        full_observation=observed
        observed=pickup_view(observed,(self.board() or {}).get("tasks") or ())
        if side_trip and self.tasks.search.watch_supply and time.monotonic()>=self.loot_retry:
            now=time.monotonic()
            self.ore_retry={g:end for g,end in self.ore_retry.items() if end>now}
            board=self.board() or {}
            step=local_supplies(observed,board,self.ore_retry)
            if step:
                op,args=step
                if op=="collect":
                    self.ore_retry[args["target_guid"]]=now+20
                self.loot_retry=now+(2 if op=="collect" else 4)
                label="dusk_local" if observed["world"]["phase"]=="dusk" else "trail_seed"
                action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                if op == "eat":
                    self.side_meal = (action["id"], args["prefab"], args["task_key"])
                self.active=(action["id"],label,"loose_pickup")
                self.trace("action_queued",action_id=action["id"],task_id=label,op=op,args=args)
                return
            if (not board.get("tasks") and (observed.get("world") or {}).get("phase")=="dusk"
                    and not self.external_review_reason):
                self.external_review_reason="no_actionable_tasks"
        if side_trip and time.monotonic() >= getattr(self,"cap_retry",0):
            step=field_caps(observed)
            if step:
                op,args=step
                self.cap_retry=time.monotonic()+12
                action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                self.active=(action["id"],"wicker_sanity","loose_pickup")
                self.trace("action_queued",action_id=action["id"],task_id="wicker_sanity",op=op,args=args)
                return
        # Night gathering is single-step: recheck light and threats after every action.
        if (autonomous and self.external_board and self.execute and self.buddy_id and not dialogue_pending
                and control.get("enabled") and not control.get("instruction") and not control.get("messages")
                and any(t in (goal or "") for t in ("生存","过冬","建家","survive"))
                and (observed.get("world") or {}).get("phase") == "night"
                and self.external_review_reason not in URGENT_EXTERNAL_ALERTS
                and time.monotonic() >= self.loot_retry and not self.sweep):
            now = time.monotonic()
            self.ore_retry = {g:end for g,end in self.ore_retry.items() if end > now}
            args = night_pickup(observed, self.board() or {}, self.ore_retry)
            if args:
                self.loot_retry = now + 2
                self.ore_retry[args["target_guid"]] = now + 30
                action = await self.rpc("buddy_action", op="collect", observation_id=packet["observation_id"], args=args)
                self.active = (action["id"], "night_pickup", "loose_pickup")
                self.trace("action_queued", action_id=action["id"], task_id="night_pickup", op="collect", args=args)
                return
        if (autonomous and self.buddy_id and not observed.get("is_self") and not dialogue_pending
                and time.monotonic()>=self.loot_retry and not (self.plan or {}).get("residence_constraint")
                and self.external_review_reason not in URGENT_EXTERNAL_ALERTS):
            sweep = self.sweep
            if sweep and sweep["world"] != (observed.get("world") or {}).get("world_id"):
                self.sweep = None
            else:
                guid, wait_for_drop = _next_loot(observed, sweep, control)
                if wait_for_drop:
                    return
                if guid:
                    args = {"target_guid":guid}
                    if sweep and not sweep.get("rescans"):
                        args=gather_batch(observed,args,exposed_resources(observed) |
                                          set(observed.get("_team_claimed_guids") or ()),sweep=sweep)
                    self.loot_retry = time.monotonic()+.5
                    action = await self.rpc("buddy_action",op="collect",observation_id=packet["observation_id"],args=args)
                    task_id = ("chop_loot" if sweep.get("work")=="CHOP" else "dig_loot" if sweep.get("work")=="DIG" else "mine_loot") if sweep else "hunt_loot"
                    self.active = (action["id"],task_id,"loose_pickup")
                    self.trace("action_queued",action_id=action["id"],task_id=task_id,op="collect",args=args)
                    if sweep:
                        sweep["last_guid"] = guid
                        sweep["last_product"] = next((r.get("product") for r in observed.get("nearby") or ()
                                                       if r.get("guid") == guid), None)
                        sweep["seen"].add(guid)
                        sweep["left"] -= 1
                        self.loot_retry = 0
                    return
                self.sweep = None
            if (not sweep and control.get('enabled') and self.external_board and self.execute and time.monotonic()>=self.trail_retry
                    and not control.get("instruction") and not control.get("messages")
                    and any(term in (goal or "") for term in ("生存","过冬","建家","survive"))):
                tasks=(self.board() or {}).get("tasks") or []
                terminal=(tasks and all(t.get("status") in ("done","failed","expired","cancelled") and
                          t.get("id","").startswith(("bulk_","0_snack_")) for t in tasks))
                if not terminal:self.idle_since=None
                elif self.idle_since is None:self.idle_since=time.monotonic()
                ores = _trail_ores(observed,tasks)
                now = time.monotonic()
                self.ore_retry = {g:end for g,end in self.ore_retry.items() if end > now}
                stop=trail_stop(observed,self.buddy_id,tasks,ores=ores,ore_skip=self.ore_retry)
                if (not stop and supply_leg and supply_leg[0] is self.plan
                        and now >= self.supply_after and now - supply_leg[2] < 3):
                    args = trail_staples(observed, tasks, supply_leg[1], self.ore_retry)
                    if args:
                        self.supply_after = now + 6
                        for guid in (args["target_guid"], *args.get("follow_guids", ())):
                            self.ore_retry[guid] = now + 30
                        action = await self.rpc("buddy_action", op="collect", observation_id=packet["observation_id"], args=args)
                        self.active = (action["id"], "trail_staples", "loose_pickup")
                        self.trace("action_queued",action_id=action["id"],task_id="trail_staples",op="collect",args=args)
                        return
                if stop:
                    op,value=stop
                    if op in ("craft","equip"):
                        label="trail_garland"
                        args={"recipe_id":value} if op=="craft" else {"item_guid":value}
                    elif op=="collect":
                        label,args="trail_flower",{"target_guid":value}
                    else:
                        label="trail_flower" if value=="petals" else "emergency_meal"
                        args={"prefab":value,"total_count":1,"task_key":uuid.uuid4().hex}
                        if value in ROAST_ONLY_MEATS or value=="acorn":
                            args["roast_nearby"]=True
                    if op=="collect" and any(r.get("guid")==value and r.get("product") in ores
                                             for r in observed.get("nearby") or ()):
                        # Also cover an RPC rejected before an action ID is assigned.
                        label="trail_ore"
                        self.ore_retry[value]=now+30
                    else:
                        self.trail_retry=now+(12 if value=="petals" else 3)
                    action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                    if op == "eat":
                        self.side_meal = (action["id"], args["prefab"], args["task_key"])
                    self.active=(action["id"],label,"loose_pickup")
                    self.trace("action_queued",action_id=action["id"],task_id=label,op=op,args=args)
                    self.idle_since=None
                    return
                if terminal and time.monotonic()-self.idle_since>=6:
                    self.idle_since=time.monotonic()
                    trio = (self.buddy_id == "buddy4" and self.team_positions_provider
                            and set(self.team_positions_provider()) == {"buddy1","buddy2","buddy4"})
                    step=idle_leg(observed,self.buddy_id,self.idle_points,search=self.tasks.search,
                                  managed_hunter=bool(trio))
                    if step:
                        op,args=step
                        action=await self.rpc("buddy_action",op=op,observation_id=packet["observation_id"],args=args)
                        self.active=(action["id"],"idle_supply","idle_search" if op=="search" else "loose_pickup")
                        if op=="search":
                            if not args.get("products") and not self.tasks.search.strategy:
                                self.tasks.search.strategy="idle_supply"
                            self.tasks.search.start_leg("idle_supply",args,target={"type":"idle_supply"})
                            self.idle_points=(self.idle_points+[(args["x"],args["z"])])[-12:]
                        self.trace("action_queued",action_id=action["id"],task_id="idle_supply",op=op,args=args)
                        return
        observed=full_observation
        if self.failures >= 3 and not dialogue_pending and not self.external_board:
            kind, reason = self.last_failure
            if kind == "planning" and self.plan and any(
                    task.get("at")
                    and task["status"] in {"scheduled", "ready", "in_progress"}
                    for task in self.board()["tasks"]):
                self.planning_unavailable = True
                self.failures = 0
                await self.reply("规划多次失败，已安排的返程会继续。", control["revision"])
                return
            label = "规划" if kind == "planning" else "伙伴动作"
            await self.reply(f"{label}多次失败，最后原因为 {reason[:100]}。已结束本轮并返回跟随。", control["revision"], True)
            return
        if self.future and self.future.done():
            future, self.future = self.future, None
            try:
                plan = future.result()
                if return_advisory:
                    response = validate_reply(plan, {"interaction": control})
                    if not response or response["outcome"] != "reply":
                        raise ValueError("Return timing advisory requires a reply")
                    await self.reply(response["reply"], control["revision"])
                    return
                if plan.get("kind") == "agent_reply":
                    current = self.tasks.view(observed)
                    plan = validate_reply(plan, {"interaction": control, "current_task_board": current})
                    has_work = current and any(t["status"] != "done" for t in current["tasks"])
                    if dialogue_pending:
                        # A conversation can answer or reject a new request while prior work continues.
                        finish = not autonomous and (plan["outcome"] == "completed" or self.plan is None)
                        keep_mode = finish and plan["outcome"] != "completed"
                    else:
                        finish = not autonomous and (plan["outcome"] in {"completed", "blocked"} or not has_work)
                        keep_mode = False
                    await self.reply(plan["reply"], control["revision"], finish, keep_mode=keep_mode)
                    self.history = recent_exchanges([*self.history,
                        (json.dumps(self.pending_context, ensure_ascii=False), json.dumps(plan, ensure_ascii=False))])
                    if dialogue_pending:
                        return
                    if autonomous and (plan["outcome"] == "blocked" or not has_work):
                        self.wait_for_autonomous_review("autonomous_waiting")
                    elif not finish and self.tasks.plan:
                        self.plan = self.tasks.plan
                    else:
                        self.finished_basis = basis
                    return
                for task in plan["tasks"]:
                    target = task["target"]
                    if target["type"] == "inventory":
                        canonical = collection_prefab(target["prefab"], observed)
                        if canonical != target["prefab"]:
                            self.trace("prefab_normalized", task_id=task["id"], source=target["prefab"], product=canonical)
                            target["prefab"] = canonical
                # Merge against fresh facts at the action boundary, then commit
                # only if the bridge still accepts this dialogue's version.
                runtime = copy.deepcopy(self.tasks) if dialogue_pending else self.tasks
                adopted = runtime.adopt(plan, observed)
                await self.reply(plan.get("reply") or plan["goal"], control["revision"])
                self.tasks, self.plan = runtime, adopted
                self.waiting_at, self.waiting_position = None, None
                self.trace("plan_adopted", tasks=plan["tasks"])
                if dialogue_pending:
                    self.failures, self.retry_at = 0, 0.0
                    self.prerequisite_replans, self.reviews = 0, 0
                    self.idle_marker = None
                self.history = recent_exchanges([*self.history,
                    (json.dumps(self.pending_context, ensure_ascii=False), json.dumps(plan, ensure_ascii=False))])
                board = self.board()
                name = observed.get("buddy_name") or self.buddy_id or "伙伴"
                width = shutil.get_terminal_size((100, 24)).columns
                print(f"[{name}]\n{format_board(board, width)}")
                if autonomous and board["status"] == "completed":
                    self.retry_at = time.monotonic() + AUTONOMY_REVIEW_SECONDS
            except Exception as exc:
                detail = (getattr(exc, "safe_detail", None) or
                          (str(exc) if isinstance(exc, (ValueError, TypeError, KeyError)) else type(exc).__name__))[:1000]
                if hasattr(exc, "code"):
                    detail += ":" + str(exc.code)
                if getattr(exc, "http_status", None) == 402:
                    self.planning_unavailable = True
                    self.trace("planning_unavailable", reason=detail, http_status=402)
                    finish = dialogue_pending and not autonomous and self.plan is None
                    await self.reply("DeepSeek API 余额不足（HTTP 402）。请检查余额后再发送消息。",
                                     control["revision"], finish, keep_mode=finish)
                    return
                if return_advisory:
                    self.trace("return_advisory_failed", reason=detail)
                    return
                if dialogue_pending:
                    self.trace("dialogue_plan_failed", reason=detail)
                    finish = not autonomous and self.plan is None
                    await self.reply("这次没能处理你的消息，请再说一次。", control["revision"], finish, keep_mode=finish)
                    return
                self.failed("planning", detail)
                self.retry_at = time.monotonic() + 5
                self.reason = "planning_retry"
                print(f"companion_plan_error type={type(exc).__name__} reason={' '.join(detail.split())[:220]}")
        background_planning = self.future is not None and (dialogue_pending or return_advisory)
        if ((self.future and not background_planning) or time.monotonic() < self.retry_at) and not (
                self.plan and self.tasks.due_returns(self.board())):
            return
        if self.thermal_alert_sent:
            buddy_snap = observed.get("buddy") or {}
            snap_temp = buddy_snap.get("temperature")
            if (seasonal_alert_reason(observed, None) is None
                    and not buddy_snap.get("freezing") and not buddy_snap.get("overheating")
                    and (not number(snap_temp) or 12 <= snap_temp <= 58)):
                self.thermal_alert_sent = None
                if self.external_review_reason in THERMAL_ALERTS:
                    self.external_review_reason = None
        if self.plan:
            if self.future is None and not self.planning_unavailable and not self.external_board:
                seasonal_alert = seasonal_alert_reason(observed, self.board())
                if seasonal_alert and seasonal_alert != self.thermal_alert_sent:
                    self.thermal_alert_sent = seasonal_alert
                    self.previous, self.plan = self.board(), None
                    self.reason = seasonal_alert
                    self.trace("seasonal_alert", reason=seasonal_alert)
                    self.request_plan(control, observed, seasonal_alert)
                    return
                alert = self.tasks.next_return_alert(self.board())
                if alert:
                    task_id, reason, timing = alert
                    self.trace("return_timing_alert", task_id=task_id, reason=reason, **timing)
                    self.request_plan(control, observed, reason)
                    background_planning = True
            task, op, args = self.tasks.next_action(observed)
            if (self.external_board and self.tasks.search.autonomous_travel and not dialogue_pending
                    and op in ("follow", "waiting") and task
                    and task["target"]["type"] in ("return_owner","follow")
                    and self.direct_kitchen_route(task, observed)):
                task, op, args = self.tasks.next_action(observed)
            if self.holding_stay(task, op, observed, control):
                return
            if (side_trip and task and op in ("move","visit_building","search")
                    and time.monotonic()>=getattr(self,"jump_retry",0)):
                portal=wormhole_leg(observed, task.get("target") or {})
                if portal:
                    self.jump_retry=time.monotonic()+65
                    action=await self.rpc("buddy_action",op="jump_wormhole",observation_id=packet["observation_id"],args=portal)
                    self.active=(action["id"],"wormhole","loose_pickup")
                    self.trace("action_queued",action_id=action["id"],task_id="wormhole",op="jump_wormhole",args=portal)
                    return
            if (background_planning or self.planning_unavailable) and op in {"completed", "idle", "blocked", "unsupported", "needs_replan"}:
                return
            if self.external_board and op in {"completed", "idle", "blocked", "unsupported", "needs_replan"}:
                self.external_review_reason = args.get("reason", op)
                if task:
                    self.tasks.defer_task(task["id"], self.external_review_reason)
                return
            if op == "waiting_storage":
                marker = (task["id"], args["container_guid"])
                if self.storage_wait_marker != marker:
                    self.trace("storage_wait", task_id=task["id"], **args)
                    self.storage_wait_marker = marker
                return
            if op in {"awaiting_items", "waiting_resource"}:
                return  # Player gives voluntarily; no polling-driven model calls.
            if op == "waiting":
                if (task or {}).get("target", {}).get("type") != "return_owner":
                    self.waiting_at = self.waiting_position = None
                    return
                point = (observed.get("buddy") or {}).get("position") or {}
                position = tuple(point[k] for k in ("x", "z")) if all(number(point.get(k)) for k in ("x", "z")) else None
                progressed = position is not None and (self.waiting_position is None or
                    math.hypot(position[0] - self.waiting_position[0], position[1] - self.waiting_position[1]) >= .5)
                now = self.task_time()
                if self.waiting_at is None or progressed:
                    self.waiting_at, self.waiting_position = now, position
                if now - self.waiting_at < 20 or dialogue_pending:
                    return
                if self.continue_other_tasks(task["id"], "return_owner_stalled", keep_blocked=self.external_board) or self.external_board:
                    return
                self.failed("action", "return_owner_stalled")
                self.previous, self.plan = self.board(), None
                self.reason, self.waiting_at = "return_owner_stalled", None
                self.waiting_position = None
            elif op == "completed":
                if autonomous:
                    self.reason = "autonomous_milestone_complete"
                else:
                    self.reason = "milestone_complete_verify_original_instruction"
                    self.reviews += 1
                    if self.reviews > 3:
                        await self.reply("当前看板步骤已完成，但尚无法确认完整要求，已结束本轮并返回跟随。", control["revision"], True)
                        return
            elif op == "idle":
                view = self.board()
                if view["execution_task_ids"]:
                    return  # Search budget exhaustion can release a focused branch this cycle.
                marker = idle_review_marker(view)
                if marker == self.idle_marker:
                    return
                self.idle_marker = marker
                self.reason = idle_review_reason(view) or "no_actionable_tasks"
            elif op == "unsupported":
                if self.continue_other_tasks(task["id"], args["reason"], keep_blocked=True):
                    return
                await self.reply("当前伙伴能力不可用：" + args["reason"], control["revision"], True)
                return
            elif op == "needs_replan":
                if self.continue_other_tasks(task["id"], "prerequisite_required:" + args["reason"]):
                    return
                self.prerequisite_replans += 1
                if self.prerequisite_replans > 3:
                    await self.reply("当前前置条件仍未满足：" + args["reason"] + "。已停止本轮并返回跟随。", control["revision"], True)
                    return
                self.previous, self.plan = self.board(), None
                self.reason = "prerequisite_required:" + args["reason"]
                self.trace("prerequisite_blocked", task_id=task["id"], **args)
            elif op == "blocked":
                # No native action was attempted. Replanning the same empty
                # resource set three times only burns tokens and mislabels it.
                details = {}
                if args["reason"] == "no_safe_unsearched_frontier":
                    perception = observed.get("perception") or {}
                    details = {"search_diagnostics": {
                        "position": (observed.get("buddy") or {}).get("position"),
                        "walkable_points": perception.get("walkable_points"),
                        "offered_points": len(perception.get("points", [])),
                        "hazards": len(perception.get("hazards", [])),
                        "paused_points": len(self.tasks.search.paused),
                        "observed_cells": len(self.tasks.search.cells),
                    }}
                self.trace("resource_blocked", task_id=task["id"], **args, available_products=products, **details)
                if self.continue_other_tasks(task["id"], args["reason"], keep_blocked=True):
                    return
                labels = {"cutgrass": "草", "twigs": "树枝", "berries": "浆果", "carrot": "胡萝卜", "cutreeds": "芦苇"}
                product = args["prefab"]
                name = labels.get(product, product)
                if autonomous:
                    message = f"附近暂时找不到{name}（{product}），我会稍后重新查看。"
                    await self.reply(message, control["revision"])
                    self.wait_for_autonomous_review("autonomous_resource_unavailable")
                    return
                if args["reason"] == "no_safe_unsearched_frontier":
                    message = f"当前感知范围内没有找到{name}（{product}），也没有可安全继续搜索的新落点。已停止本轮并返回跟随。"
                else:
                    message = f"在附近{_resource_radius(observed):g}个单位内，没有可采集的{name}（{product}）。当前任务或模组未开启搜索，请靠近对应资源后重试，已返回跟随。"
                await self.reply(message, control["revision"], True)
                return
            else:
                self.waiting_at = None
                self.waiting_position = None
                self.idle_marker = None
                if self.external_review_reason not in URGENT_EXTERNAL_ALERTS:
                    self.external_review_reason = None
                if op=="search" and ores and args.get("products") and not self.tasks.search.sightings:
                    # Lua may also stop for a mineable boulder. Never arm a visible
                    # source or the leg immediately following resource_found.
                    seen = {r.get("product") for r in observed.get("nearby") or ()}
                    seen.update(p for r in observed.get("work_targets") or () for p in r.get("products") or ())
                    extra = [p for p in ores if p not in seen and p not in args["products"]]
                    args = dict(args, products=(args["products"]+extra)[:6])
                if (op == "search" and self.tasks.search.watch_supply and task["target"]["type"] == "inventory"
                        and args.get("products") and observed.get("_unsafe_products")):
                    # Lua sees these masked resources too. Do not stop for the same
                    # inaccessible object on every leg. Recheck on the next scan.
                    unsafe = observed["_unsafe_products"]
                    args = dict(args, products=[p for p in args["products"] if p not in unsafe])
                if transfer_paused(observed,op,self.task_time(),self.transfer_until):
                    return
                field_fire=autonomous and op=="place" and args.get("recipe_id")=="campfire"
                if field_fire and not observed.get("is_self"):
                    pos=(observed.get("buddy") or {}).get("position") or {}
                    if (number(pos.get("x")) and number(pos.get("z"))
                            and math.hypot(pos["x"]-args["x"],pos["z"]-args["z"])<=.25):
                        args=dict(args,radius=min(_cooking_radius(observed),args["radius"]))
                if (field_fire and self.tasks.search.autonomous_travel and not dialogue_pending
                        and _failed_fire_nearby(args, self.task_time(), self.failed_fire)):
                    self.continue_other_tasks(task["id"],"no_safe_placement_site",keep_blocked=True)
                    self.external_review_reason="no_safe_placement_site"
                    return
                if field_fire and self.field_built is not None and 0<=self.task_time()-self.field_built<45:
                    self.continue_other_tasks(task["id"],"field_fire_already_placed",keep_blocked=True)
                    self.external_review_reason="field_fire_already_placed"
                    return
                if autonomous and self.buddy_id and not observed.get("is_self") and not dialogue_pending:
                    if op=="work" and args.get("work") in ("MINE","CHOP"):
                        args=dict(args,continuous=True)
                    elif op=="collect" and not (self.plan or {}).get("residence_constraint"):
                        missed = (self.tasks.goals.records.get(task["id"]) or {}).get("missing_logs")
                        if not missed:
                            args=gather_batch(observed,args,exposed_resources(observed) |
                                              set(observed.get("_team_claimed_guids") or ()),target=task["target"])
                action = await self.rpc("buddy_action", op=op, observation_id=packet["observation_id"], args=args)
                if field_fire:self.build_action=action["id"]
                if op in {"deposit", "withdraw"} and self.storage_wait_marker == (task["id"], args["container_guid"]):
                    self.trace("storage_resume", task_id=task["id"], container_guid=args["container_guid"])
                    self.storage_wait_marker = None
                if autonomous and self.buddy_id and op=="work" and (args.get("work") in ("MINE","CHOP") or (args.get("work")=="DIG" and args.get("nursery"))):
                    source = next((r for r in observed.get("work_targets") or ()
                                 if r.get("guid")==args.get("target_guid")), {})
                    if number(source.get("x")) and number(source.get("z")):
                        extra = {}
                        if args["work"] == "CHOP" and "charcoal" in (source.get("products") or ()):
                            extra["products"] = ("charcoal",)
                        if args.get("work") == "DIG":
                            dig_harvest = {"grass": "cutgrass", "sapling": "twigs",
                                           "berrybush": "berries", "berrybush2": "berries",
                                           "berrybush_juicy": "berries_juicy"}
                            prods = list(source.get("products") or ())
                            harvest = dig_harvest.get(source.get("prefab"))
                            if harvest and harvest not in prods:
                                prods.append(harvest)
                            if prods:
                                extra["products"] = tuple(prods)
                        self.pending_work = dict(id=action["id"],work=args["work"],x=source["x"],z=source["z"],
                                           world=(observed.get("world") or {}).get("world_id"),**extra)
                self.tasks.note_action(task, op, args)
                self.active = (action["id"], task["id"], task["target"]["type"])
                self.trace("action_queued", action_id=action["id"], task_id=task["id"], op=op, args=args)
                return
        if self.future is None and not self.planning_unavailable:
            self.request_plan(control, observed, self.reason)

    async def close(self):
        if self.cancel:
            self.cancel.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        if self.execute:
            try:
                packet = await self.rpc("buddy_observe")
                if packet["state"].get("ready") and (not self.external_board or self.active):
                    await self.rpc("buddy_action", op="stop", observation_id=packet["observation_id"])
            except Exception:
                pass


CompanionAgent = ActorRunner


class Ticket:
    def __init__(self, identity, context, cancel):
        self.identity, self.context, self.cancel = identity, context, cancel
        self.at = time.monotonic()
        self.event = threading.Event()
        self.result = None
        self.error = None

    def finish(self, result=None, error=None):
        self.result, self.error = result, error
        self.event.set()


class PlanningProxy:
    """Local actor requests are tickets, not independent model calls."""

    def __init__(self, host, identity):
        self.host, self.identity = host, identity

    def __call__(self, context, history, cancel):
        ticket = Ticket(self.identity, context, cancel)
        with self.host.lock:
            self.host.pending[self.identity] = ticket
        while not ticket.event.wait(.1):
            if cancel.is_set() or self.host.closed:
                raise RuntimeError("Planning superseded by newer player intent")
        if ticket.error:
            raise ticket.error
        return ticket.result


class ActorClient:
    def __init__(self, host, identity):
        self.host, self.identity = host, identity

    async def call_tool(self, name, args):
        args = {**args, "buddy_id": self.identity}
        claim = None
        extras = []
        if name == "buddy_action" and args.get("op") in {"collect", "work"}:
            claim = (args.get("args") or {}).get("target_guid")
            if not self.host.claim(self.identity, claim):
                raise RuntimeError("Resource is being worked by a teammate")
            if args["op"]=="collect" and args["args"].get("follow_guids"):
                extras=[g for g in args["args"]["follow_guids"] if g!=claim and self.host.claim(self.identity,g)]
                args["args"]=dict(args["args"],follow_guids=extras)
        try:
            result = await self.host.client.call_tool(name, args)
        except Exception:
            if claim is not None:
                self.host.release(self.identity)
            raise
        if claim is not None:
            if result.is_error:
                self.host.release(self.identity)
            else:
                for guid in [claim,*extras]:
                    row=self.host.claims.get(guid)
                    if row and row["owner"]==self.identity:
                        row.update(action_id=result.structured_content["id"],op=args["op"])
                        if guid!=claim:row["extra"]=True
                        if args["args"].get("continuous"):row["until"]=time.monotonic()+18
        if name == "buddy_result" and not result.is_error and result.structured_content.get("status") in {"completed", "failed", "interrupted"}:
            self.host.finish_claim(self.identity, args["action_id"], result.structured_content)
        if name == "buddy_observe" and not result.is_error:
            packet = copy.deepcopy(result.structured_content)
            observed = packet["state"].get("companion") or {}
            busy = {guid for guid, row in self.host.claims.items() if row["owner"] != self.identity and row["until"] > time.monotonic()}
            # A contested resource may be worth waiting for. A dangerous
            # one is different: mask only that GUID and let search continue.
            world = (observed.get("world") or {}).get("world_id")
            unsafe = self.host.unsafe_guids(world) if getattr(self.host,"unsafe_nodes",None) else set()
            if self.identity!="self" and (packet["state"].get("control") or {}).get("mode")=="autonomous":
                unsafe.update(exposed_resources(observed))
            if busy or unsafe:
                products = {r.get("product") for r in observed.get("nearby", []) if r.get("guid") in busy}
                for row in observed.get("work_targets", []):
                    if row.get("guid") in busy:
                        products.update(row.get("products", []))
                # Keep only a location hint for after danger clears, outside the model snapshot.
                if unsafe:
                    bone = next((r for r in observed.get("nearby", []) if r.get("guid") in unsafe
                                 and r.get("guid") not in busy and ground_bone(r)), None)
                    if bone:
                        packet["_masked_eyebone"] = {k:bone[k] for k in ("guid", "x", "z")}
                busy.update(unsafe)
                if unsafe:
                    masked = {r.get("product") for r in observed.get("nearby", []) if r.get("guid") in unsafe}
                    for row in observed.get("work_targets", []):
                        if row.get("guid") in unsafe:
                            masked.update(row.get("products", []))
                    observed["_unsafe_products"] = sorted(p for p in masked if p)
                observed["_team_claimed_guids"] = list(busy)
                observed["_team_claimed_products"] = list(products)
                observed["nearby"] = [row for row in observed.get("nearby", []) if row.get("guid") not in busy]
                observed["work_targets"] = [row for row in observed.get("work_targets", []) if row.get("guid") not in busy]
                observed["resources_complete"] = False
            return SimpleNamespace(is_error=False, structured_content=packet)
        return result


class TeamRunner:
    """Unified server-side Task Executor host managing self and buddy1..buddy4 slots."""

    def __init__(self, client, planner=None, *, execute=False, log_path=None):
        self.client, self.planner, self.execute = client, planner, execute
        self.log_path = log_path
        self.events = TransportRecorder(log_path)
        self.agents = {}
        self.pending = {}
        self.lock = threading.RLock()
        self.closed = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="team-deepseek")
        self.future = None
        self.cancel = None
        self.inflight = {}
        self.context = None
        self.basis = None
        self.state = None
        self.history = []
        self.claims = {}
        self.unsafe_nodes = {}
        self.interrupt_history = {}
        self.member_bases = {}
        self.completed_team_tasks = set()
        self.dispatched_revision = None
        self.world_graph = WorldGraph(persist_root=DATA_DIR / "agent_memory")
        if hasattr(planner, "set_error_handler"):
            planner.set_error_handler(lambda stage, detail: self.trace("planning_detail", stage=stage, detail=detail))
        if hasattr(planner, "set_query_handler"):
            loop = asyncio.get_running_loop()

            def query(args, context, cancel):
                args = dict(args)
                identity = args.pop("buddy_id")
                actor = context["members"][identity]
                future = asyncio.run_coroutine_threadsafe(self.rpc(
                    "buddy_recipes", buddy_id=identity, **args,
                    revision=actor["interaction"]["revision"], binding_token=actor["observation"]["token"],
                ), loop)
                try:
                    for _ in range(100):
                        if cancel.is_set():
                            raise RuntimeError("Planning superseded by newer player intent")
                        try:
                            return future.result(timeout=.1)
                        except FutureTimeout:
                            continue
                    raise RuntimeError("Companion recipe query timed out")
                finally:
                    if not future.done():
                        future.cancel()

            planner.set_query_handler(query)

    def trace(self, event, **fields):
        self.events.write({"timestamp_utc": datetime.now(timezone.utc).isoformat(), "event": event,
                           "team_revision": self.basis[1] if self.basis else None, **fields})

    async def rpc(self, name, **args):
        result = await self.client.call_tool(name, args)
        if result.is_error:
            raise RuntimeError("; ".join(getattr(c, "text", "") for c in result.content)[:300])
        return result.structured_content

    def release(self, identity, action_id=None):
        self.claims = {g: r for g, r in self.claims.items() if not (r["owner"] == identity and (action_id is None or r.get("action_id") == action_id))}

    def unsafe_guids(self, world):
        now = time.monotonic()
        self.unsafe_nodes = {key: until for key, until in self.unsafe_nodes.items() if until > now}
        return {guid for (wid, guid) in self.unsafe_nodes if wid == world}

    def finish_claim(self, identity, action_id, result):
        for guid, row in list(self.claims.items()):
            if row["owner"] != identity or row.get("action_id") != action_id:
                continue
            if row.get("extra") and guid not in ((result.get("data") or {}).get("picked") or ()):
                self.claims.pop(guid)
                continue
            if result.get("reason") == "enemy_targeting" and row.get("world_id"):
                key = (row["world_id"], guid)
                now = time.monotonic()
                self.interrupt_history = {k:v for k,v in self.interrupt_history.items() if now-v[0]<180}
                count = min(3,self.interrupt_history.get(key,(0,0))[1]+1)
                self.interrupt_history[key] = now,count
                if len(self.interrupt_history)>128:
                    del self.interrupt_history[min(self.interrupt_history,key=self.interrupt_history.get)]
                buddy = getattr(self,"agents",{}).get(identity)
                obs = getattr(buddy,"observed",None) or {}
                moving = any(h.get("prefab") in ("frog","hound","spider","killerbee")
                             for h in (obs.get("perception") or {}).get("hazards") or ())
                self.unsafe_nodes[key] = now + (0,10 if moving else 15,30,60)[count]
                if len(self.unsafe_nodes)>128:
                    del self.unsafe_nodes[min(self.unsafe_nodes,key=self.unsafe_nodes.get)]
            # Other members can still be on a pre-pick snapshot for one poll.
            # Only suppress the GUID actually collected, never an entire product.
            if (row.get("op") == "collect" and result.get("status") == "completed"
                    and result.get("reason") == "inventory_increased"):
                source = self.world_graph.sources.get(guid)
                if source:
                    source["available"] = False
                row.pop("action_id")
                row["until"] = time.monotonic() + 1.5
            else:
                self.claims.pop(guid)

    def claim(self, identity, guid):
        now = time.monotonic()
        row = self.claims.get(guid)
        if row and row["owner"] != identity and row["until"] > now:
            return False
        world = self.world_graph.world_id
        if world and guid in self.unsafe_guids(world):
            return False
        self.claims[guid] = {"owner": identity, "until": now + 12, "world_id":world}
        return True

    def abort_plan(self):
        if self.cancel:
            self.cancel.set()
        if self.future:
            self.future.cancel()
        with self.lock:
            for identity, ticket in self.inflight.items():
                if not ticket.cancel.is_set():
                    self.pending.setdefault(identity, ticket)
        self.future = None
        self.inflight = {}

    def update(self, packet):
        state = packet["state"]
        roster = tuple(sorted((identity, (entry.get("companion") or {}).get("token")) for identity, entry in state["members"].items()))
        basis = (packet["session_id"], state["control"]["revision"], roster)
        if self.basis != basis:
            if self.basis and self.basis[0] != basis[0]:
                self.history = []
                self.claims.clear()
                self.unsafe_nodes.clear()
                self.interrupt_history.clear()
                self.dispatched_revision = None
            self.abort_plan()
            self.basis = basis
        self.state = state
        for identity, entry in state["members"].items():
            actor_basis = ((entry.get("companion") or {}).get("token"), entry["control"]["revision"])
            if self.member_bases.get(identity) != actor_basis:
                self.release(identity)
            self.member_bases[identity] = actor_basis
        for row in self.claims.values():
            actor = self.agents.get(row["owner"])
            if actor and actor.active and actor.active[0] == row.get("action_id") and state["members"].get(row["owner"], {}).get("ready"):
                row["until"] = time.monotonic() + 12
        self.claims = {g: r for g, r in self.claims.items() if r["until"] > time.monotonic() and r["owner"] in state["members"]}

    def build_context(self, requests):
        members = {}
        names = {r["id"]: r["name"] for r in self.state["roster"]}
        for identity, entry in self.state["members"].items():
            observed = copy.deepcopy(entry.get("companion") or {})
            runtime = self.agents.get(identity)
            members[identity] = {"name": names[identity], "interaction": copy.deepcopy(entry["control"]), "observation": observed,
                "current_task_board": runtime.board() if runtime else None, "supported_capabilities": capabilities(observed)}
            if identity in requests:
                members[identity]["replan_reason"] = requests[identity].context.get("replan_reason")
            if runtime and runtime.active:
                members[identity]["active_task_id"] = runtime.active[1]
        control = copy.deepcopy(self.state["control"])
        return {"interaction": control, "long_term_goal": control.get("goal") if control["mode"] == "autonomous" else None,
                "members": members, "request_ids": sorted(requests),
                "replan_reasons": {i: t.context.get("replan_reason") for i, t in requests.items()},
                "resource_claims": [{"guid": g, "buddy_id": r["owner"]} for g, r in self.claims.items()]}

    async def flush(self):
        if self.future and self.future.done():
            future, self.future = self.future, None
            requests, self.inflight = self.inflight, {}
            try:
                result = future.result()
                catalogs = result.get("_catalogs")
                clean = validate_team_plan(result, self.context, catalogs)
                # All assignments are checked before any actor is released to execute.
                for item in clean["assignments"]:
                    identity = item["buddy_id"]
                    ticket = requests[identity]
                    current = self.state["members"].get(identity) or {}
                    control = current.get("control", {})
                    requested = ticket.context["interaction"]
                    if (ticket.cancel.is_set() or control.get("revision") != requested["revision"]
                            or control.get("dialogue_revision") != requested.get("dialogue_revision")
                            or (current.get("companion") or {}).get("token") != ticket.context["observation"].get("token")):
                        raise RuntimeError("Planning superseded by newer player intent")
                for item in clean["assignments"]:
                    requests[item["buddy_id"]].finish(item["plan"])
                self.history = recent_exchanges([*self.history, (json.dumps(self.context, ensure_ascii=False), result.get("_assistant_message") or json.dumps(clean, ensure_ascii=False))])
                self.trace("team_plan_adopted", buddy_ids=list(requests), outcome=clean["outcome"])
            except Exception as exc:
                for ticket in requests.values():
                    ticket.finish(error=exc)
            return
        if self.future or not self.execute or self.planner is None:
            return
        with self.lock:
            requests = {}
            for identity, ticket in list(self.pending.items()):
                entry = self.state["members"].get(identity) or {}
                if ticket.cancel.is_set() or not entry.get("control", {}).get("enabled"):
                    self.pending.pop(identity, None)
                    ticket.finish(error=RuntimeError("Planning cancelled"))
                    continue
                current = entry["control"]
                requested = ticket.context["interaction"]
                if ((entry.get("companion") or {}).get("token") != ticket.context["observation"].get("token")
                        or current["revision"] != requested["revision"]
                        or current.get("dialogue_revision") != requested.get("dialogue_revision")):
                    self.pending.pop(identity, None)
                    ticket.finish(error=RuntimeError("Planning superseded"))
                    continue
                if entry.get("ready"):
                    requests[identity] = ticket
            if not requests or time.monotonic() - min(t.at for t in requests.values()) < .1:
                return
            c = self.state["control"]
            if self.dispatched_revision != c["revision"] and c.get("request_kind") in {"message", "autonomy"}:
                expected = {i for i in c["target_ids"] if self.state["members"].get(i, {}).get("control", {}).get("enabled")}
                if not expected <= set(requests):
                    return
            for identity in requests:
                self.pending.pop(identity, None)
            self.inflight = requests
        self.context = self.build_context(requests)
        self.cancel = threading.Event()
        self.future = self.executor.submit(self.planner, copy.deepcopy(self.context), list(self.history), self.cancel)
        self.dispatched_revision = self.state["control"]["revision"]
        self.trace("team_plan_requested", buddy_ids=list(requests), reasons=self.context["replan_reasons"])

    def member_positions(self):
        positions = {}
        for mid, entry in ((self.state or {}).get("members") or {}).items():
            pos = ((entry.get("companion") or {}).get("buddy") or {}).get("position") or {}
            if number(pos.get("x")) and number(pos.get("z")):
                positions[mid] = (float(pos["x"]), float(pos["z"]))
        return positions

    def _refresh_completed_team_tasks(self):
        done = set()
        for mid, agent in self.agents.items():
            board = agent.board()
            if not board:
                continue
            for task in board.get("tasks") or []:
                if task.get("status") == "done" and isinstance(task.get("id"), str):
                    done.add(f"{mid}:{task['id']}")
        self.completed_team_tasks = done

    async def cycle(self):
        packet = await self.rpc("buddy_observe")
        if packet["state"].get("team") is not True:
            raise ValueError("Companion team snapshot required; update Fern-DST: Team Capabilities")
        self.update(packet)
        if self.state.get("paused"):
            return
        for identity in list(self.agents):
            if identity not in self.state["members"]:
                agent = self.agents.pop(identity)
                await agent.close()
                self.release(identity)
        for identity in self.state["members"]:
            if identity not in self.agents:
                self.agents[identity] = ActorRunner(ActorClient(self, identity), PlanningProxy(self, identity) if self.planner else None, execute=self.execute,
                                                    log_path=self.log_path, buddy_id=identity, external_board=self.planner is None,
                                                    world_graph=self.world_graph,
                                                    team_completed_provider=lambda: self.completed_team_tasks,
                                                    team_positions_provider=self.member_positions)
        self._refresh_completed_team_tasks()
        results = await asyncio.gather(*(agent.cycle() for agent in self.agents.values()), return_exceptions=True)
        self._refresh_completed_team_tasks()
        for identity, result in zip(self.agents, results):
            if isinstance(result, Exception):
                self.trace("member_cycle_error", buddy_id=identity, kind=type(result).__name__, detail=str(result)[:250])
        self.update(await self.rpc("buddy_observe"))
        await self.flush()

    async def close(self):
        self.closed = True
        self.abort_plan()
        with self.lock:
            for ticket in self.pending.values():
                ticket.finish(error=RuntimeError("Team host stopped"))
            self.pending.clear()
        await asyncio.gather(*(a.close() for a in self.agents.values()), return_exceptions=True)
        self.world_graph.save()
        self.executor.shutdown(wait=False, cancel_futures=True)


CompanionTeamAgent = TeamRunner
