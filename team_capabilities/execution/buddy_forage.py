"""Local autonomous foraging for Fern-DST. No extra server, keyboard input or cloud API.
Session assembly lives in runtime.controller. Fern lifecycle hooks live in execution.fern_client.
"""

import math
from team_capabilities.perception.safety import danger, safe_pick
from team_capabilities.expedition.loose_items import loose_supply
from team_capabilities.combat.guard_equipment import first_guard, guard_rest, opening_spear, gold_regions
import re
from team_capabilities.camp.buddy_camp import LIMIT, ratios, remedy, seed_allowed, reserved as reserved_items
from team_capabilities.runtime.buddy_config import buddy_slots, camp_manager_slots, load_config, restricted_actions_for
from team_capabilities.camp.buddy_foundation import idle_foundation, survival_goal, can_work_at_cap
from team_capabilities.survival.buddy_evening import at_camp, light, spare_torch, spectator
from team_capabilities.runtime.buddy_roles import Router
from team_capabilities.food.buddy_fields import field_plan, near_farm
from team_capabilities.expedition.buddy_ponds import PondDispatch, TITLES as POND_TITLES
from team_capabilities.combat.buddy_hunts import field_food, guard_needs_protein, guard_short, optional_watch, sister_window, wait_for_frog
from team_capabilities.camp.buddy_camp_dispatch import CAMP_PREFIX, CampDispatch, camp_constraint, duplicate_build, on_duty, needs_rescue, expedition_view
from team_capabilities.perception.buddy_goal_memory import GoalJournal, prepare as prepare_goal, spends_reserve
from team_capabilities.execution.team_orders import FIELD_TITLES
import time
from uuid import uuid4

from common.camp_work import SAFE_MEALS
from common.game_rules import ROAST_ONLY_MEATS, SAFE_FOOD_PREFABS
from executor.board_contract import validate_plan
from executor.priority_board import BoardCapacityError
from common.task_timing import TIME_FIELDS

_FOCUS_KEEP_FIELDS = (
    "id", "title", "priority", "target", "depends_on", "action_hints", "reason",
    "start_at", "duration", "end_at", "at",
    "search_budget_distance", "search_budget_seconds",
)


def fit_focus_budget(patch, row, *, protected=None):
    """Demote excess retained focused tasks so merged boards stay within MAX_FOCUS_TASKS (2)."""
    if not isinstance(patch, dict) or not isinstance(patch.get("tasks"), list):
        return patch
    prot = protected if protected is not None else PROTECTED
    all_tasks = ((row or {}).get("current_task_board") or {}).get("tasks") or []
    patch_tasks = list(patch["tasks"])
    cancelled = set(patch.get("cancel_task_ids") or ())
    patch_ids = {t.get("id") for t in patch_tasks if isinstance(t, dict) and isinstance(t.get("id"), str)}
    required_deps = {
        d for t in patch_tasks if isinstance(t, dict)
        for d in (t.get("depends_on") or ()) if isinstance(d, str)
    }
    required_deps.update(
        d for t in all_tasks
        if isinstance(t, dict) and t.get("id") not in cancelled and t.get("id") not in patch_ids
        for d in (t.get("depends_on") or ()) if isinstance(d, str)
    )
    kept_focused = [
        t for t in all_tasks
        if isinstance(t, dict)
        and t.get("id") not in cancelled
        and t.get("id") not in patch_ids
        and t.get("focus") is True
        and not t.get("timing_error")
        and (t.get("status") != "done" or t.get("id") in required_deps)
    ]
    new_focused = sum(
        1 for t in patch_tasks
        if isinstance(t, dict) and t.get("focus") is True and not t.get("timing_error")
    )
    overflow = len(kept_focused) + new_focused - 2
    if overflow > 0 and kept_focused:
        order = sorted(
            kept_focused,
            key=lambda t: (
                0 if t.get("status") in ("done", "failed", "expired") else (1 if t.get("status") == "blocked" else 2),
                1 if (t.get("target") or {}).get("type") in prot else 0,
                -(t.get("priority") if isinstance(t.get("priority"), int) else 3),
            ),
        )
        for demote in order[:overflow]:
            cleaned = {k: demote[k] for k in _FOCUS_KEEP_FIELDS if k in demote and demote[k] is not None}
            cleaned["focus"] = False
            patch_tasks.append(cleaned)
        patch["tasks"] = patch_tasks
    return patch


WILD_CLUTTER_ORDER = (
    "spoiled_food", "rottenegg", "petals", "ash", "stinger",
    "pinecone", "twiggy_nut", "acorn", "seeds",
)


def clear_pack_clutter(row, slot, restricted):
    """Eat stray petals before they rot or drop disposable clutter when wild pack is full."""
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    w = o.get("world") or {}
    c = row.get("interaction") or {}
    if (not o.get("bound") or b.get("dead") or c.get("instruction")
            or not spectator(row) or not survival_goal(row)
            or danger(o) or o.get("escape")):
        return None
    phase = w.get("phase")
    if phase not in ("day", "dusk") and not lit_here(o):
        return None
    inv = b.get("inventory") or {}
    if not isinstance(inv, dict) or not inv:
        return None
    slots = b.get("free_slots")
    if not isinstance(slots, int):
        slots = max(0, 15 - max(len(inv), len(b.get("items") or ())))
    if type(b.get("pack_free_slots")) is int:
        slots += max(0, b["pack_free_slots"])
    caps = set(o.get("capabilities") or ())
    all_tasks = (row.get("current_task_board") or {}).get("tasks") or []
    hh = row.get("household") or {}
    reserved = set(((hh.get("members") or {}).get(slot) or {}).get("reserved") or ())
    reserved.update(reserved_items(all_tasks))
    reserved.update(row.get("unsafe_products") or ())

    # 1. Stray petals (1..3): eat for +1 HP and free a pack slot instead of letting them rot.
    petals_qty = int(inv.get("petals") or 0)
    if (1 <= petals_qty <= 3 and "petals" not in reserved
            and b.get("prefab") != "wathgrithr"
            and "eat" in caps and "eat" not in restricted):
        has_sisturn = any(
            obj.get("prefab") == "sisturn" and obj.get("status", "observed") != "missing"
            for obj in [*(o.get("structures") or ()), *((o.get("places") or {}).get("buildings") or ())]
        )
        if not has_sisturn:
            petal_food = next(
                (f for f in (o.get("foods") or ()) if f.get("prefab") == "petals" and not f.get("container_guid")),
                None,
            )
            stale_petals = bool(petal_food and (
                _is_food_stale_or_spoiled(petal_food)
                or (num(petal_food.get("perish_percent")) and petal_food["perish_percent"] <= 0.5)
            ))
            if slots <= 3 or stale_petals:
                return ("吃花瓣腾格", dict(type="eat", prefab="petals", count=1))

    # 2. Full pack in the wild (<=1 free slot): drop truly disposable clutter to make room for meat/ore.
    home = (o.get("places") or {}).get("home") or row.get("camp_portal")
    pos = b.get("position")
    at_home = bool(
        isinstance(home, dict) and isinstance(pos, dict)
        and num(home.get("x")) and num(home.get("z")) and num(pos.get("x")) and num(pos.get("z"))
        and math.hypot(pos["x"] - home["x"], pos["z"] - home["z"]) <= 8
    )
    if (slots <= 1 and "storage" in caps and not {"storage","deposit"}.intersection(restricted)
            and (hh.get("members", {}).get(slot) or {}).get("verified")
            and hh.get("world_id") and hh["world_id"] == w.get("world_id")
            and not row.get("active_task_id") and not row.get("paused")
            and not hh.get("transfers") and not (hh.get("alerts") or {}).get(slot)
            and not any(j.get("kind") in ("deposit","withdraw","give_buddy")
                        for m in hh["members"].values() for j in m.get("jobs",()))):
        from team_capabilities.camp.buddy_warehouse import warehouse_hint
        from team_capabilities.camp.buddy_camp_dispatch import stage_material
        target = (warehouse_hint(row,slot).get("候选动作") if slot == "buddy2"
                  else stage_material(row,slot))
        if target and target["type"] == "deposit" and target["prefab"] not in reserved:
            return "余料入公箱", target
    if near_farm(o) or row.get("_near_team_farm") or not pos:
        return None
    if slots <= 1 and not at_home and "drop_item" in caps and "drop_item" not in restricted:
        needs_fert = bool(inv.get("dug_berrybush") or inv.get("dug_grass"))
        hunger_ratio = (b.get("hunger", 0) / b["hunger_max"]) if b.get("hunger_max") else 1.0
        has_other_food = any(
            f.get("prefab") not in ("seeds", "petals", "spoiled_food")
            and int(inv.get(f.get("prefab"), 0) or 0) > 0
            and (f.get("hunger_delta") or 0) > 0
            for f in (o.get("foods") or ()) if not f.get("container_guid")
        )
        for prefab in WILD_CLUTTER_ORDER:
            qty = int(inv.get(prefab) or 0)
            if qty <= 0 or prefab in reserved:
                continue
            if prefab == "spoiled_food" and (needs_fert or b.get("prefab")=="wickerbottom"):
                continue
            if prefab == "seeds" and (b.get("prefab") == "wickerbottom" or (hunger_ratio < 0.50 and not has_other_food)):
                continue
            return ("丢杂物腾格", dict(type="drop_item", prefab=prefab, count=min(40, qty)))
    return None


def _obsolete_food_route(patch, row):
    """Retire one stranded, self-contained food route only for urgent local relief."""
    control = row.get("interaction") or {}
    obs = row.get("observation") or {}
    buddy = obs.get("buddy") or {}
    if (control.get("mode") != "autonomous" or not control.get("enabled")
            or control.get("instruction") or control.get("messages") or row.get("active_task_id")
            or row.get("paused") or (obs.get("action") or {}).get("status") == "running"
            or not num(buddy.get("hunger_max")) or buddy["hunger_max"] <= 0
            or not num(buddy.get("hunger")) or buddy["hunger"] > .25 * buddy["hunger_max"]
            or len(patch["tasks"]) != 1):
        return []
    job = patch["tasks"][0]
    target = job["target"]
    foods = set(SAFE_FOOD_PREFABS) | set(ROAST_ONLY_MEATS) | {"acorn", "acorn_cooked"}
    kind = target["type"]
    if not (kind == "eat" or kind == "inventory" and target.get("prefab") in foods
            or kind == "explore" and target.get("stop_on_products")
            and set(target["stop_on_products"]) <= foods):
        return []
    tasks = (row.get("current_task_board") or {}).get("tasks") or []
    protected = set(patch.get("cancel_task_ids") or ()) | set(job.get("depends_on") or ()) | {job["id"]}
    for root in tasks:
        if (root["target"]["type"] not in {"move_to", "inventory", "explore"}
                or root.get("blocked_reason") not in {"distant_move_to_unreachable", "search_budget_exhausted"}
                or root.get("depends_on")):
            continue
        # Follow all dependents, including indirect users and shared prerequisites.
        ids = {root["id"]}
        while True:
            more = {t["id"] for t in tasks if ids.intersection(t.get("depends_on") or ())} - ids
            if not more:
                break
            ids.update(more)
        branch = [t for t in tasks if t["id"] in ids]
        if protected & ids or not any(t["target"]["type"] == "eat" for t in branch):
            continue
        for t in branch:
            goal = t["target"]
            travel = t is root and goal["type"] in {"move_to", "explore"}
            if (t.get("status") != "blocked" or any(k in t for k in TIME_FIELDS)
                    or t.get("team_depends_on") or t.get("depends_on_team")
                    or not set(t.get("depends_on") or ()) <= ids
                    or not travel and (
                        goal["type"] not in {"eat", "inventory"} or goal.get("prefab") not in foods
                        or goal.get("recipe_id"))):
                break
        else:
            return [t["id"] for t in branch]
    return []


def _validate_patch(patch, row):
    original = list(patch["tasks"])
    fit_focus_budget(patch, row)
    try:
        return validate_plan(patch, row)
    except BoardCapacityError:
        retry = dict(patch, tasks=original)
        obsolete = _obsolete_food_route(retry, row)
        if not obsolete:
            raise
        retry["cancel_task_ids"] = list(patch.get("cancel_task_ids") or ()) + obsolete
        fit_focus_budget(retry, row)
        result = validate_plan(retry, row)
        patch.update(retry)
        return result

SLOT = "buddy1"
PREFIX = "0_snack_"
START, FORAGE_STOP, EAT_STOP = 0.50, 0.75, 0.85
STOP = EAT_STOP
OVERFLOW_MARGIN = 12.5
CARRIED_SAFE_FOODS = set(SAFE_FOOD_PREFABS) | (SAFE_MEALS - {"taffy"}) | {
    "meat_dried",
    "smallmeat_dried",
    "cactus_meat_cooked",
    "cookedgreen_cap",
    "froglegs_cooked",
    "drumstick_cooked",
    "fishmeat_small_cooked",
}
SEARCH_FOR = ["berries", "berries_juicy", "carrot"]
CARNIVORE_INEDIBLE_PLANTS = frozenset({
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "carrot",
    "carrot_cooked",
    "seeds",
    "seeds_cooked",
    "ratatouille",
    "vegstinger",
    "trailmix",
    "dragonpie",
    "red_cap", "green_cap", "blue_cap",
    "potato", "potato_cooked", "tomato", "tomato_cooked",
    "corn", "corn_cooked", "pumpkin", "pumpkin_cooked",
    "cactus_meat_cooked",
    "cookedgreen_cap",
})
_REDACT_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{4,}"
    r"|Bearer\s+\S+"
    r"|(?:api_?key|token|secret|password)\s*[:=]\s*\S+"
    r"|[A-Za-z]:\\[^\s'\"]+"
    r"|/(?:Users|home|tmp|var|etc|opt|mnt)/[^\s'\"]+)",
    re.IGNORECASE,
)


def _sanitize_exc_msg(exc, limit=90):
    raw = str(exc or "").splitlines()
    first = raw[0] if raw else ""
    cleaned = " ".join(_REDACT_RE.sub("[redacted]", first).split())
    return cleaned[:limit]
DUE = {"return_at_risk", "return_deadline_missed"}
HUNT_TITLES = {"带肉返营","外出找猎场","分享猎获","核实猎场","单鸟狩猎","近猎野兔","猎取蛙腿","猎取蛛丝","拾取猎获","补野炊材料"}
BUSY = {"ready", "in_progress", "maintaining"}
PROTECTED = {
    "return_owner",
    "return_home",
    "stay_home",
    "equip",
    "refuel",
    "thermal_comfort",
    "health_ratio",
    "receive_item",
    "give_owner",
    "give_buddy",
    "defend_owner",
}
LIGHT = {"torch", "lantern", "minerhat", "campfire", "firepit", "lighter"}


def num(v):
    return type(v) in (int, float) and math.isfinite(v)


def autonomous(s, slot=SLOT):
    allowed = set(buddy_slots())
    if s.get("paused") or slot not in (s.get("members") or {}) or not set(s['members']) <= allowed or any(x.get('is_self') or (x.get('observation') or {}).get('is_self') for x in s['members'].values()):
        return None
    r = s["members"][slot]
    o, c = r.get("observation") or {}, r.get("interaction") or {}
    b = o.get("buddy") or {}
    if (
        not r.get("ready")
        or not r.get("version")
        or not r.get("intent_version")
        or not c.get("enabled")
        or c.get("mode") != "autonomous"
        or r.get("is_self")
        or o.get("is_self")
        or not o.get("bound")
        or b.get("dead")
        or not num(b.get("hunger"))
        or not num(b.get("hunger_max"))
        or b["hunger_max"] <= 0
    ):
        return None
    return r


def pick_food(foods, o):
    """Pick a carried food that fills hunger without wasting large meals."""
    if not foods:
        return None
    b = o.get("buddy") or {}
    hunger, hunger_max = b.get("hunger"), b.get("hunger_max")
    if not (num(hunger) and num(hunger_max) and hunger_max > 0):
        return max(foods, key=lambda f: f["hunger_delta"])
    ratio = hunger / hunger_max
    if ratio >= EAT_STOP:
        return None
    deficit = max(0.0, hunger_max - hunger)
    exact = [f for f in foods if f["hunger_delta"] <= deficit]
    if exact:
        return max(exact, key=lambda f: f["hunger_delta"])
    near = [f for f in foods if f["hunger_delta"] <= deficit + OVERFLOW_MARGIN]
    if near:
        return min(near, key=lambda f: f["hunger_delta"])
    if ratio <= START:
        return min(foods, key=lambda f: f["hunger_delta"])
    return None


def choose(o, tasks, search_ok, attempt=0, *, allow_forage=True, skip_search=(), skip_pick=()):
    """Single observed action only. Food effects are rechecked after collecting."""
    caps = set(o.get("capabilities") or [])
    if "eat" not in caps:
        return
    reserved = {
        t["target"].get("prefab") or t["target"].get("product")
        for t in tasks
        if t["target"]["type"]
        in {"give_owner", "give_buddy", "deposit", "cook_meal", "drop_item"}
    }
    from team_capabilities.survival.buddy_triage import unsafe_carried
    from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
    reserved.update(reserved_items(tasks,o))
    roastable = [p for p in ROAST_ONLY_MEATS if p not in reserved]
    reserved.update(unsafe_carried(o))
    is_carnivore = (o.get("buddy") or {}).get("prefab") == "wathgrithr"
    if not seed_allowed(o):reserved.update(('seeds','seeds_cooked'))
    foods = [
        f
        for f in o.get("foods") or []
        if f.get("prefab") in CARRIED_SAFE_FOODS
        and (not is_carnivore or f.get("prefab") not in CARNIVORE_INEDIBLE_PLANTS)
        and f["prefab"] not in reserved
        and f.get("hunger_delta", 0) > 0
        and f.get("health_delta", -1) >= 0
        and f.get("sanity_delta", -1) >= 0
        and f.get("count", 1) > 0
    ]
    best = pick_food(foods, o)
    if best:
        return {"type": "eat", "prefab": best["prefab"], "count": 1}
    if (roastable and not o.get("is_self") and not danger(o)
            and any(t.get("lit") and t.get("prefab") in ("campfire","firepit")
                    and t.get("distance",99)<=3 for t in (o.get("refueling") or {}).get("targets") or ())):
        for p in roastable:
            stacks=[f for f in o.get("foods") or () if f.get("prefab")==p]
            if stacks and all(f.get("count",1)>0 and not f.get("container_guid")
                              and not _is_food_stale_or_spoiled(f) for f in stacks):
                # Local snack tasks require a native cook before eating any raw meat.
                return dict(type="eat",prefab=p,count=1)
    if not allow_forage or "collect" not in caps:
        return
    nearest = {}
    for item in sorted(o.get("nearby") or [], key=lambda i: i["distance"]):
        nearest.setdefault(item["product"], item)
    # Picking up dropped meat/eggs for cooking beats walking for low-value carrots.
    if not danger(o):
        for product in ("meat","tallbirdegg","smallmeat","froglegs","drumstick"):
            item=nearest.get(product)
            if (item and item.get("kind")=="pickup" and item.get("guid")
                    and item.get("can_take") is not False and not _is_food_stale_or_spoiled(item)
                    and item.get("guid") not in (o.get("_team_claimed_guids") or ())
                    and product not in reserved and product not in skip_pick
                    and (not is_carnivore or not (o["buddy"].get("inventory") or {}).get(product))
                    and (o["buddy"].get("inventory") or {}).get(product,0)<100
                    and 0<=item["distance"]<=12 and safe_pick(o,item)):
                cnt=(o["buddy"].get("inventory") or {}).get(product,0)
                return dict(type="inventory",prefab=product,count=cnt+1,allow_search=False)
    for product,item in sorted(nearest.items(),key=lambda p:(p[0] in ('seeds','seeds_cooked'),p[0]=='carrot',p[1]['distance'])):
        if (
            product in SAFE_FOOD_PREFABS
            and item.get("can_take") is not False and not _is_food_stale_or_spoiled(item)
            and item.get("guid") not in (o.get("_team_claimed_guids") or ())
            and (not is_carnivore or product not in CARNIVORE_INEDIBLE_PLANTS)
            and product not in skip_pick
            and product not in reserved
            and item["distance"] <= 15
            and safe_pick(o, item)
        ):
            count = (o["buddy"].get("inventory") or {}).get(product, 0)
            if count < 100:
                return {
                    "type": "inventory",
                    "prefab": product,
                    "count": count + 1,
                    "allow_search": False,
                }
    if search_ok and "search" in caps and (o.get("perception") or {}).get("points"):
        day = ((o.get("world") or {}).get("day") or 1)
        b_now = o.get("buddy") or {}
        h_ratio = (b_now.get("hunger", 0) / b_now["hunger_max"]) if b_now.get("hunger_max") else 0.0
        # From Day 3+ when not critically hungry (>33%), avoid long-range carrot hunts
        # (+12.5 hunger even roasted); search berries (Crock Pot Meatball fillers) first
        # and keep carrot as emergency fallback only.
        search_pool = ["berries", "berries_juicy"] if (day >= 3 and h_ratio > 0.33) else SEARCH_FOR
        products = [
            x
            for x in search_pool
            if (not is_carnivore or x not in CARNIVORE_INEDIBLE_PLANTS)
            and x not in reserved
            and x not in nearest
            and x not in skip_search
        ]
        if not products and search_pool is not SEARCH_FOR:
            products = [
                x
                for x in SEARCH_FOR
                if (not is_carnivore or x not in CARNIVORE_INEDIBLE_PLANTS)
                and x not in reserved
                and x not in nearest
                and x not in skip_search
            ]
        if products:
            return {"type": "explore", "cells": 5, "stop_on_products": products,
                    **({"direction":"west"} if attempt==1 else {})}


def need_light_supplies(o):
    # A partially burned torch is still usable. Carry ingredients so that
    # darkness_reflex can replace it on depletion, without crafting in advance.
    from team_capabilities.execution.buddy_craft_guard import _at_lit_pit
    if _at_lit_pit(o):return False
    if not light(o):return True
    inv=(o.get("buddy") or {}).get("inventory") or {}
    if any(inv.get(k,0) for k in ("lantern","minerhat","lighter","molehat")):return False
    gear=[i for i in o.get("equipment") or [] if i.get("usable")]
    if any(i.get("prefab") in {"lantern","minerhat","lighter","molehat"} for i in gear):return False
    torches=[i for i in gear if i.get("prefab")=="torch"]
    if not torches:return False
    if len(torches)>1 or inv.get("torch",0)>1:
        from team_capabilities.survival.buddy_evening import torch_reserve
        return (torch_reserve(o)<.85 and
                (inv.get("cutgrass",0)<2 or inv.get("twigs",0)<2))
    fuel=torches[0].get("fuel_percent")
    if num(fuel):return 0<=fuel<.85
    return (o.get("world") or {}).get("day",1)>1


def lit_here(o):
    from team_capabilities.perception.safety import by_fire
    from team_capabilities.execution.buddy_craft_guard import _at_lit_pit
    return by_fire(o) or _at_lit_pit(o) or any(
        e.get("equipped") and e.get("usable")
        and e.get("prefab") in {"torch","lantern","minerhat","lighter","molehat"}
        and (not num(e.get("fuel_percent")) or e["fuel_percent"]>.07)
        for e in o.get("equipment") or [])


def blocked_fruit(row, live, restricted):
    """Complete a stranded eat request with one fresh, local pick. Leave scheduled lights alone."""
    o=row["observation"]
    b=o["buddy"]
    w=o.get("world") or {}
    if (not live or any(t.get("status") not in {"scheduled","blocked"} for t in live)
            or b.get("dead") or o.get("escape") or danger(o) or not light(o)
            or b.get("freezing") or b.get("overheating") or b.get("free_slots")==0
            or w.get("phase") not in ("day","dusk") or (w.get("seconds_until_next_phase") or 0)<15
            or {"eat","inventory","collect"}.intersection(restricted)):
        return
    need={t["target"].get("prefab") for t in live if t["status"]=="blocked"
          and t["target"]["type"]=="eat" and not t.get("at") and t["target"].get("count",1)==1}
    need.intersection_update({"berries","berries_juicy","carrot"})
    if not need or any((b.get("inventory") or {}).get(p) for p in need):return
    nearby=[i for i in o.get("nearby") or () if i.get("product") in need and 0<=i.get("distance",99)<=6]
    if not nearby:return
    snack=choose(dict(o,nearby=nearby),live,False,skip_pick=row.get("unsafe_products",()))
    if snack and snack["type"]=="inventory" and snack["prefab"] in need:return snack


def nearby_ration(row,live):
    """Reserve one nearby non-seed ration without searching or disturbing active work."""
    o=row["observation"]
    if (live or not spectator(row) or not survival_goal(row)
            or (o.get("world") or {}).get("phase")!="day" or danger(o)
            or (o.get("foods") or []) or not light(o)):
        return
    snack=choose(o,live,False,skip_pick=set(row.get("unsafe_products",()))|{"seeds","seeds_cooked"})
    if (snack and snack["type"]=="inventory" and snack["count"]==1
            and any(i.get("product")==snack["prefab"] and i.get("distance",100)<=8
                    for i in o.get("nearby") or [])):
        return snack


def lighting_batch(o, product, have):
    """At a dense patch, take a small reserve rather than burning the only tools tonight."""
    w=o.get("world") or {}
    b=o["buddy"]
    if (w.get("phase")!="day" or (w.get("seconds_until_next_phase") or 0)<80
            or b.get("hunger",0)<=.50*b.get("hunger_max",150)):
        return have+1
    ids=set()
    claimed=set(o.get("_team_claimed_guids") or ())
    for item in sorted((i for i in o.get("nearby") or [] if i.get("product")==product),
                       key=lambda i:i.get("distance",999)):
        if item.get("can_take") is False or item.get("guid") in claimed:
            continue
        if (item.get("distance",999)>10 or not item.get("guid") or item.get("kind") not in ("pick","pickup")
                or not safe_pick(o,item)):
            break
        ids.add(item["guid"])
    return min(4,have+max(1,len(ids)))


def opening_light(row,live,extra_search=True):
    """Use free time between independent plans for one bounded lighting task."""
    o=row["observation"]
    w=o.get("world") or {}
    b=o["buddy"]
    if (not w.get("day") or w.get("phase") not in ("day","dusk")
            or not survival_goal(row) or not spectator(row) or danger(o) or not need_light_supplies(o)
            or not o.get("bound") or b.get("dead") or row.get("active_task_id")
            or (b.get("hunger",0)<=.25*b.get("hunger_max",150) and w.get("phase")!="dusk")
            or any(t.get("status") in BUSY for t in live)):
        return
    if not light(o) and (w.get("seconds_until_next_phase") or 0)>=22:
        loose=loose_supply(row,{"torch":1},12)
        if loose:return loose
    torch=spare_torch(row,daytime=True)
    if torch:
        return torch
    caps=o.get("capabilities") or []
    if not ((o.get("recipes") or {}).get("torch") or {}).get("supported"):return
    if "collect" not in caps or (w.get("seconds_until_next_phase") or 0)<22:
        return
    inv=b.get("inventory") or {}
    need=[k for k in ("cutgrass","twigs") if inv.get(k,0)<2 and k not in row.get('unsafe_products',())]
    if not need:return
    for item in sorted(o.get("nearby") or [],key=lambda r:r.get("distance",999)):
        k=item.get("product")
        if k not in need or item.get("can_take") is False or item.get("guid") in (o.get("_team_claimed_guids") or ()):continue
        if not safe_pick(o,item):
            need.remove(k)
            continue
        return dict(type="inventory",prefab=k,count=lighting_batch(o,k,inv.get(k,0)),allow_search=False)
    from team_capabilities.survival.dusk_camp import avoid_light_search
    if need and extra_search and not avoid_light_search(o) and b.get("hunger",0)>.25*b.get("hunger_max",150) and "search" in caps and (w.get("seconds_until_next_phase") or 0)>=44:
        return dict(type="inventory",prefab=min(need,key=lambda k:inv.get(k,0)),count=2,allow_search=True)


def idle_farm(row, live):
    """Short, observed maintenance actions only. Never start new fields or move stored goods."""
    if row.get("_camp_team"):
        return  # The four-person arbiter owns field timing, reserves and chest access.
    o=row["observation"]
    ctrl=row["interaction"]
    board=row.get("current_task_board") or {}
    farm=o.get("farm") or {}
    goal=(ctrl.get("goal") or board.get("goal") or "").strip().lower()
    if not (goal=="survive" or any(w in goal for w in ("生存","农田","种植","种地","耕种","过冬","种田","经营"))):
        return
    if (live or board.get("residence_constraint") or ctrl.get("messages") or
            any(w in goal for w in ("不要","别","禁止","停止","暂停","只跟","不要动","不种")) or
            not farm.get("near_home") or farm.get("hazardous_weed") or o.get("enemies") or
            (o.get("perception") or {}).get("hazards") or o["buddy"].get("prefab") not in ("wickerbottom","wilson") or
            "farm_plot" not in (o.get("capabilities") or []) or not farm.get("options")):
        return
    target=field_plan(o,{}).get("下一步") or {}
    if target.get("type")!="farm_plot":return
    option=next((v for v in farm["options"] if v.get("id")==target["plot_id"]),None)
    if option and option.get("action") in {
        "farm_fill","farm_water","farm_feed","farm_tend","farm_gather",
        "farm_split","farm_weed","farm_level","farm_pick","farm_sow","farm_till"
    }:return target


def _camp_before_bulk(row, slot, dispatch):
    """Leave new supply runs to the project or meal planner while a handoff is pending."""
    from team_capabilities.camp.buddy_camp_pantry import CAMP_RADIUS
    from team_capabilities.camp.buddy_production_shift import kitchen_gap
    from team_capabilities.combat.buddy_hunts import COOKED, RATIONS, dist
    o = row["observation"]
    bag = o["buddy"].get("inventory") or {}
    if slot=="buddy1":
        gap = kitchen_gap(row)
        if gap.get("待建") and (bag.get("rocks",0)>=6 or gap.get("锅和石火坑合计还缺原石",0)>0):
            return True
    home = (o.get("places") or {}).get("home") or row.get("camp_portal")
    hh = row.get("household") or {}
    guard = (hh.get("members") or {}).get("buddy4") or {}
    if (slot=="buddy4" or not guard.get("verified") or not hh.get("world_id")
            or hh["world_id"]!=o["world"].get("world_id") or dist(o["buddy"].get("position"),home)>CAMP_RADIUS
            or not any(bag.get(p) for p in RATIONS)):
        return False
    peer = getattr(dispatch,"views",{}).get("buddy4")
    if peer:
        return guard_short(peer)
    # A busy guard may be absent from the idle dispatch views.
    return ((hh.get("alerts") or {}).get("buddy4")=="先解决口粮"
            and not any((guard.get("stock") or {}).get(p) for p in COOKED))


class Forager:
    def __init__(self, slot=SLOT):
        self.slot = slot
        self.key = None
        self.scout_extent = 0.
        self.hungry = False
        self.cooldown = self.search_at = self.dodge_until = 0
        self.wake = False
        self.last_phase = None
        self.owned = set()
        self.voice_until = 0
        self.dusk_food_day = self.hunt_day = None
        self.hunt_trips = 0
        self.hunted_rabbits = set()
        self.hunt_after = 0
        self.resupply_after = 0
        self.resupply_failures = set()
        self.sister_wait = {}
        self.frog_wait = {}
        self.last_food_leg = None
        from team_capabilities.expedition.buddy_gather import GatherQueue
        self.gather=GatherQueue()
        self.gather_retry=0
        self.routine_turn=0
        self.routine_after=0
        self.returned_food = {}
        self.deferred = False
        self.last_dialogue = None
        self.alerts = set()
        self.search_count=0
        self.search_day=None
        self.farm_backoff={}
        self.build_after=0.0
        self.cook_fire_until=0.0
        self.fire_check_until=0.0
        self.placed_pot=None
        self.rest_day=None
        self.rest_after=0.0
        self.light_after=0.0
        self.stock_after=0.0
        self.blocked_batch=None
        self.cargo_after=0.0
        self.local_berry=None
        self.last_food_search=None

    def prepare_rest(self,row,now):
        o=row.get("observation") or {}
        w,b=o.get("world") or {},o.get("buddy") or {}
        same_life=self.key==(w.get("world_id"),b.get("guid"),row.get("intent_version"))
        row["_rest_done"]=same_life and (now<self.rest_after or (
            self.rest_day is not None and self.rest_day==w.get("day")))

    def accepted_rest(self,row,now):
        o=row["observation"]
        self.rest_day=o["world"].get("day")
        self.rest_after=now+40

    def patch(self, row, now, *, manager=None, restricted=()):
        o, control = row["observation"], row["interaction"]
        world, b = o.get("world") or {}, o["buddy"]
        # Reuse the hunter's checked hunt/cook routes, without changing camp roles.
        if row.get("_trio_hunter"):
            row = dict(row, _independent_cook=True)
        key = (world.get("world_id"), b.get("guid"), row["intent_version"])
        if self.key != key:
            self.__init__(self.slot)
            self.key = key
        if row.get("gold_regions"):
            from team_capabilities.combat.buddy_hunts import dist
            checked=[(until,p) for until,p in getattr(self,"ore_visits",[]) if until>now]
            for p in gold_regions(row):
                if dist(p,b.get("position"))<=15 and not any(dist(p,q)<16 for _,q in checked):
                    checked.append((now+100,p))
            self.ore_visits=checked[-12:]
            row=dict(row,_checked_ore=[p for _,p in self.ore_visits])
        # Keep a preference for the local berry variety, never a stale location.
        # Clear it with the actor/world key on rebind. A teammate may have
        # observed the food before this actor ran short of supplies.
        seen = {i.get("product") for i in o.get("nearby") or ()}
        seen.update((b.get("inventory") or {}).keys())
        seen.update(row.get("_team_berries", ()))
        varieties = seen & {"berries","berries_juicy"}
        if len(varieties)==1:
            self.local_berry=next(iter(varieties))
        phase = world.get("phase")
        from team_capabilities.camp.buddy_foundation import _distance
        camp=(o.get("places") or {}).get("home") or row.get("camp_portal")
        distance=_distance(b.get("position"),camp)
        if self.slot=="buddy3" and not b.get("dead") and math.isfinite(distance):
            self.scout_extent=max(self.scout_extent,distance)
        # A carried reserve is not a new catch. Drop the baseline when eaten or handed over.
        if b.get("dead"):
            self.returned_food.clear()
        elif b.get("prefab") in ("wendy","wathgrithr"):
            from team_capabilities.combat.buddy_hunts import MEAT
            if self.hunt_day!=world.get("day"):
                self.hunt_day=world.get("day")
                self.hunt_trips=0
                self.hunted_rabbits.clear()
            bag=b.get("inventory") or {}
            for item in (*MEAT,"monstermeat","tallbirdegg"):
                count=bag.get(item,0)
                self.returned_food[item]=count if distance<=8 else min(count,self.returned_food.get(item,0))
        if 16<=distance<math.inf:self.left_camp=True
        if distance<=10 and getattr(self,"left_camp",False):self.returned=True
        ratio = b["hunger"] / b["hunger_max"]
        board = row.get("current_task_board") or {}
        all_tasks = board.get("tasks") or []
        if b.get("prefab") == "wathgrithr":
            # The same blocked task can appear in many successive snapshots.
            failures = {t["id"] for t in all_tasks
                        if t.get("title") == "补野炊材料" and t.get("status") in ("blocked", "failed")
                        and (t.get("blocked_reason") == "search_budget_exhausted"
                             or (t.get("blocked_reason") or "").startswith("no_nearby_source_for_"))}
            if failures - self.resupply_failures:
                self.resupply_after = now + 60
            self.resupply_failures = failures
        live = [
            t for t in all_tasks if t.get("status") not in ("done", "expired", "failed")
        ]
        carried_snack = choose(o, live, False, self.search_count, allow_forage=False) if self.hungry and ratio < EAT_STOP else None
        done_eating = ratio >= EAT_STOP or (ratio >= FORAGE_STOP and not carried_snack)
        # A hungry host can eat on the job. Once above the work threshold,
        # don't keep replacing a live supply run with new food searches.
        if self.hungry and START < ratio < FORAGE_STOP and not carried_snack:
            from team_capabilities.runtime.buddy_config import is_wendy_host
            if (is_wendy_host(row,self.slot)
                    and (row.get("_duo_kitchen") or set((row.get("household") or {}).get("members") or {})=={self.slot})):
                # Between the meal receipt and the next dispatch there may be
                # no live job. Re-derive the project from this world's buildings
                # instead of replaying a stale mining order or searching until 75%.
                from team_capabilities.camp.solo_kitchen import stage
                if (world.get("phase") == "day" and not live and not row.get("_urgent_offers")
                        and not danger(o) and stage(row) == "build"):
                    done_eating = True
                for task in live:
                    if task.get("status") not in BUSY:continue
                    target=task.get("target") or {}
                    if ((target.get("type")=="inventory" and target.get("prefab") in ("rocks","goldnugget","charcoal"))
                            or (task.get("id","").startswith(CAMP_PREFIX)
                                and target.get("type") in ("inventory","move_to","ignite_tree","structure","explore"))):
                        done_eating=True
                        break
        if self.search_day!=world.get('day') or done_eating:
            self.last_food_search=None
            self.search_day=world.get('day')
            self.search_count=0
        if done_eating:
            self.hungry = self.wake = False
        elif ratio <= START and not self.hungry:
            self.hungry = self.wake = True
        if self.hungry and self.last_phase != phase:
            self.wake = True
        alarms={k for k,v in ratios(o).items() if v<=LIMIT[k] and k!='hunger'}
        if alarms-self.alerts:self.wake=True
        self.alerts=alarms
        self.last_phase = phase
        if (
            control.get("dialogue_revision")
            and control["dialogue_revision"] != self.last_dialogue
        ):
            self.last_dialogue = control["dialogue_revision"]
            self.voice_until = now + 30
        from team_capabilities.survival.buddy_evening import torch_reserve
        # An idle hunter can use the last daylight and early dusk even while
        # a planner is pending. Preserve scheduled lighting and all active work.
        left=world.get("seconds_until_next_phase") or 0
        # A single checked urgent action may run before a fresh planning turn.
        # Keep lighting, player commands and the ordinary board validator in charge.
        meal = row.get("_trio_meal")
        if (meal and not live and not carried_snack and not row.get("_ai_turn")
                and not row.get("_offer") and not row.get("_pond_offer")
                and not row.get("active_task_id") and not row.get("paused") and not danger(o)
                and not board.get("residence_constraint") and not control.get("instruction")
                and not control.get("messages") and row.get("review_reason") not in DUE
                and now >= max(self.voice_until,self.cooldown,self.dodge_until)
                and meal["type"] not in restricted and not (row.get("_urgent_offers") or {}).get("营地照明")
                and (phase=="day" or light(o) and b.get("in_light"))):
            task=dict(id=PREFIX+uuid4().hex[:12],title="肉食支援",priority=1,focus=True,target=meal,
                      search_budget_distance=90 if meal["type"]=="return_home" else 48,search_budget_seconds=25)
            patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                       cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
            _validate_patch(patch,row)
            return patch
        late_day=phase=="day" and 30<=left<60 and ratio<=.20 and not live
        if ((phase=="dusk" or late_day) and self.slot=="buddy4" and b.get("prefab")=="wathgrithr" and row.get("_independent_cook")
                and ratio<=.25 and guard_needs_protein(row) and not alarms and not carried_snack
                and (not live or (len(live)==1 and live[0].get("status")=="scheduled"
                     and live[0].get("target")==dict(type="equip",prefab="torch")))
                and not row.get("active_task_id") and not row.get("paused") and not b.get("dead")
                and not board.get("residence_constraint") and row.get("review_reason") not in DUE
                and not control.get("instruction") and not control.get("messages") and o.get("bound")
                and spectator(row) and survival_goal(row) and not danger(o) and not o.get("escape")
                and (o.get("action") or {}).get("status")!="running" and not b.get("freezing")
                and not b.get("overheating") and not world.get("israining") and not world.get("issnowing")
                and world.get("season")=="autumn" and left>=35
                and torch_reserve(o)>=.85 and now>=max(self.cooldown,self.dodge_until,self.voice_until)):
            from team_capabilities.combat.buddy_hunts import guard_loot
            step=guard_loot(row,restricted)
            title="拾取猎获"
            if not step and ((late_day or left>=75) and now>=self.search_at
                    and (self.search_count<3 if late_day else self.dusk_food_day!=world.get("day"))
                    and not o.get("enemies") and not world.get("frog_rain")
                    and (o.get("perception") or {}).get("points") and not (o.get("perception") or {}).get("hazards")
                    and {"search","move"}<=set(o.get("capabilities") or ())
                    and not {"search","move","explore"}.intersection(restricted)):
                step=dict(type="explore",cells=4,stop_on_products=["smallmeat","meat","froglegs","drumstick"])
                if distance>24 and math.isfinite(distance):
                    pos=b["position"]
                    dx,dz=camp["x"]-pos["x"],camp["z"]-pos["z"]
                    step["direction"]=("east" if dx>0 else "west") if abs(dx)>abs(dz) else ("north" if dz>0 else "south")
                title="黄昏找肉"
            if step and (step.get("type")=="explore" or step.get("prefab") in MEAT):
                task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=step,
                          search_budget_distance=32,search_budget_seconds=12)
                patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],cancel_task_ids=[])
                _validate_patch(patch,row)
                return patch
        if (ratio<FORAGE_STOP and not alarms and not row.get("active_task_id") and not row.get("paused")
                and not board.get("residence_constraint") and row.get("review_reason") not in DUE
                and not control.get("instruction") and not control.get("messages")
                and spectator(row) and survival_goal(row) and (o.get("action") or {}).get("status")!="running"
                and now>=max(self.cooldown,self.dodge_until,self.voice_until)):
            pick=blocked_fruit(row,live,restricted)
            if pick and not any(t.get("target")==pick and t.get("status") in ("blocked","expired","failed") for t in all_tasks):
                task=dict(id=PREFIX+uuid4().hex[:12],title="就地摘果",priority=1,focus=True,target=pick)
                patch=dict(goal=control.get("goal") or board.get("goal") or "自主生存",tasks=[task],cancel_task_ids=[])
                _validate_patch(patch,row)
                return patch
        if (b.get("prefab")=="wathgrithr" and ratio<=.25 and row.get("_independent_cook")
                and live and all(t.get("status")=="blocked" and not t.get("at") and
                    (t["target"].get("prefab") in ("frog","froglegs","smallmeat","meat","drumstick","campfire"))
                    for t in live)
                and not alarms and not carried_snack and row.get("review_reason") not in DUE
                and now>=max(self.voice_until,self.cooldown,self.dodge_until,getattr(self,"hunt_after",0))):
            from team_capabilities.combat.buddy_hunts import route
            step=route(row,self.slot,restricted)
            if (step and step["type"]=="move_to" and not danger(o)
                    and not any(t.get("target")==step for t in all_tasks)):
                task=dict(id=PREFIX+uuid4().hex[:12],title="核实猎场",priority=1,focus=True,target=step,
                          search_budget_distance=120,search_budget_seconds=45)
                patch=dict(goal=control.get("goal") or board.get("goal") or "自主生存",tasks=[task],cancel_task_ids=[])
                _validate_patch(patch,row)
                return patch
        if (b.get("prefab")=="wathgrithr" and ratio<=.5 and live
                and all(t.get("status")=="blocked" and not t.get("at") for t in live)
                and row.get("review_reason")=="search_or_prerequisite_blocked"
                and not (row.get("paused") or row.get("active_task_id") or board.get("residence_constraint")
                         or control.get("instruction") or control.get("messages") or carried_snack)
                and phase in ("day","dusk") and (world.get("seconds_until_next_phase") or 0)>20
                and spectator(row) and survival_goal(row) and light(o)
                and (o.get("action") or {}).get("status")!="running"
                and now>=max(self.voice_until,self.cooldown,self.dodge_until,getattr(self,"hunt_retry_at",0))):
            from team_capabilities.combat.buddy_hunts import blocked_hunt_step
            previous=[p for until,p in getattr(self,"hunt_steps",[]) if until>now]
            detours=[t for t in getattr(self,"hunt_detours",()) if 0<=now-t<=90]
            target=blocked_hunt_step(row,live,restricted,previous)
            if target and target.get("type")=="move_to" and len(detours)>=3:
                target=None
            # A stalled local approach can finish in attack range. Require
            # a fresh legal target, never use an old waypoint as permission.
            if (not target and len(live)==1 and live[0].get("id","").startswith(PREFIX)
                    and live[0].get("title")=="核实猎场" and live[0]["target"]["type"]=="move_to"
                    and live[0].get("blocked_reason")=="move_arrival_without_progress"
                    and row.get("_independent_cook") and not alarms and now>=self.hunt_after
                    and "attack" not in restricted):
                from team_capabilities.combat.buddy_hunts import route
                step=route(row,self.slot,restricted,tried=self.hunted_rabbits)
                if (step and step["type"]=="attack" and any(e.get("prefab")=="frog"
                        and e.get("guid")==step["target_guid"] for e in o.get("enemies") or ())):
                    target=step
            if target:
                title={"inventory":"拾取猎获","attack":"猎取蛙腿","move_to":"核实猎场"}[target["type"]]
                task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=target)
                replaced=[t["id"] for t in live if t.get("id","").startswith(PREFIX)
                          and t.get("title") in ("拾取猎获","核实猎场")]
                patch=dict(goal=control.get("goal") or board.get("goal") or "自主生存",
                           tasks=[task],cancel_task_ids=replaced)
                _validate_patch(patch,row)
                return patch
        if (not live and not row.get("active_task_id") and row.get("review_reason") not in DUE
                and not (o.get("action") or {}).get("status")=="running"
                and now>=max(self.voice_until,self.cooldown,getattr(self,"warm_after",0))):
            from team_capabilities.survival.buddy_fire import seek_warmth
            warm=seek_warmth(row,self.slot,restricted)
            if warm and warm["type"]=="inventory" and any(
                    t.get("target")==warm and t.get("status") in ("failed","expired") for t in all_tasks):
                return
            if warm and not any(set(t.get("depends_on") or []) & self.owned for t in all_tasks):
                task=dict(id=PREFIX+uuid4().hex[:12],title="就近取暖",priority=1,focus=True,target=warm)
                patch=dict(goal=control.get("goal") or board.get("goal") or "自主生存",
                           tasks=[task],cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch,row)
                return patch
        if (not live and now>=self.voice_until
                and row.get("review_reason") not in DUE):
            if ("_urgent_offers" in row and now>=max(self.cooldown,self.dodge_until)
                    and not any(set(t.get("depends_on") or []) & self.owned for t in all_tasks)):
                urgent=survival_step(dict(row,_no_field_fire=now<max(self.cook_fire_until,self.build_after),
                                          _check_placed_fire=now<self.fire_check_until),self.slot,restricted)
                # Daylight detours for a spare kit must not consume the hunter's
                # window or delay an already reachable pile of minerals.
                if (urgent and urgent[0]=="个人照明" and phase=="day" and light(o)
                        and not (ratio<=.25 and urgent[1].get("allow_search"))
                        and urgent[1].get("prefab") in ("cutgrass","twigs")
                        and (b.get("prefab")=="wathgrithr" or row.get("_offer") or row.get("_guard_needs_meat"))):
                    urgent=None
                if urgent:
                    title,target=urgent
                    task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=target,
                              search_budget_distance=90 if target["type"]=="return_home" else 32,
                              search_budget_seconds=32 if target["type"]=="return_home" else 12)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            # Eat one safe portion, then recheck real stats before the next trip.
            if (ratio<EAT_STOP and distance<=10 and phase in ("day","dusk","night")
                    and (phase=="day" or phase=="dusk" and light(o) or lit_here(o)) and not danger(o) and spectator(row)
                    and not control.get("instruction") and survival_goal(row) and "eat" not in restricted
                    and not row.get("active_task_id") and not row.get("paused") and not alarms
                    and (o.get("action") or {}).get("status")!="running"
                    and now>=max(self.cooldown,self.dodge_until)):
                meal=choose(o,[],False,allow_forage=False)
                if meal and not any(t.get("target")==meal and t.get("status") in ("failed","expired") for t in all_tasks):
                    task=dict(id=PREFIX+uuid4().hex[:12],title="营地用餐",priority=1,focus=True,target=meal)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            # Rest and finish a ready camp shelter before discretionary trips.
            shelter=first_guard(row,self.slot,restricted) if distance<=10 and not row.get("paused") else None
            if (shelter and shelter.get("prefab") in ("tent","rope")
                    and now>=max(self.cooldown,self.dodge_until,getattr(self,"guard_after",0))
                    and not any(t.get("target")==shelter and t.get("status") in ("failed","expired") for t in all_tasks)
                    and (shelter["type"]!="sleep_in_tent" or
                         now>=getattr(self,"rest_after",0) and getattr(self,"rest_day",None)!=world.get("day"))):
                title={"sleep_in_tent":"帐篷休息","structure":"搭建帐篷","inventory":"搓帐篷绳"}[shelter["type"]]
                task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=shelter)
                patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                           cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch,row)
                return patch
            # The site is only a hint. Each leg is revalidated, and a pickup
            # always names a visible inventory entity, never a plant or recipe.
            offer=row.get("_offer")
            if (offer and offer[0]=="回收遗物" and not danger(o) and not control.get("instruction")
                    and not control.get("messages") and not board.get("residence_constraint")
                    and not row.get("active_task_id") and not row.get("paused") and survival_goal(row)
                    and spectator(row) and (o.get("action") or {}).get("status")!="running"
                    and now>=max(self.cooldown,self.dodge_until)
                    and not (self.hungry and choose(o,[],False,allow_forage=False))):
                target=offer[1]
                if (target["type"] not in restricted and
                        (target["type"]!="inventory" or "collect" not in restricted)
                        and not any(t.get("target")==target and t.get("status") in ("failed","expired")
                                    for t in all_tasks)):
                    task=dict(id=PREFIX+uuid4().hex[:12],title=offer[0],priority=1,focus=True,target=target,
                              search_budget_distance=90,search_budget_seconds=32)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            # A fresh, isolated bird can feed a hungry spear carrier immediately.
            # Do not divert to a rod, a helmet trip or another material offer.
            if (b.get("prefab")=="wathgrithr" and row.get("_independent_cook") and not row.get("_urgent_offers")
                    and not (alarms-{"health"}) and phase=="day" and not carried_snack
                    and now>=max(self.cooldown,self.dodge_until,self.hunt_after)
                    and any(e.get("prefab")=="tallbird" for e in o.get("enemies") or ())):
                from team_capabilities.combat.buddy_hunts import route
                bird=route(row,self.slot,restricted,returned=self.returned_food)
                if (bird and bird["type"]=="attack" and any(e.get("prefab")=="tallbird"
                        and e.get("guid")==bird["target_guid"] for e in o["enemies"])
                        and not any(t.get("target")==bird and t.get("status") in ("failed","expired","blocked") for t in all_tasks)):
                    task=dict(id=PREFIX+uuid4().hex[:12],title="单鸟狩猎",priority=1,focus=True,target=bird)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            # Native fill/cast must win over a new patrol, never over an emergency.
            pond = row.get("_pond_offer")
            sister_cover=(b.get("prefab")=="wendy" and o.get("sister_ready")
                          and alarms=={"health"} and b.get("health",0)>=45)
            covered_cast=(pond and sister_cover and pond[1]["type"] in ("pond_fish","return_home")
                          and not o.get("sister_target") and distance<=20 and phase=="day")
            if (pond and (not alarms or covered_cast) and not danger(o) and not row.get("active_task_id")
                    and not row.get("paused") and not control.get("instruction")
                    and survival_goal(row) and spectator(row) and ratio > START
                    and now >= max(self.cooldown, self.dodge_until)
                    and (o.get("action") or {}).get("status") != "running"
                    and pond[1]["type"] not in restricted
                    and not (pond[1].get("recipe_id") and "craft" in restricted)
                    and not any(set(t.get("depends_on") or ()) & self.owned for t in all_tasks)):
                task = dict(id=PREFIX+uuid4().hex[:12], title=pond[0], target=pond[1],
                            priority=1, focus=True, search_budget_distance=160, search_budget_seconds=50)
                patch = dict(goal=control.get("goal") or "自主生存", tasks=[task],
                             cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch, row)
                return patch
            # A confirmed kit step must win over generic rabbit and hunting surveys.
            guard=first_guard(row,self.slot,restricted)
            if guard and any(t.get("target")==guard and t.get("status") in ("failed","expired","blocked") for t in all_tasks):
                guard=None
            # Take a verified close rabbit or safe food drop before searching
            # for more gear. A ready craft still wins over a speculative trip.
            opportunistic=(guard and (row.get("_guard_needs_meat") or guard_needs_protein(row)) and not guard.get("recipe_id")
                           and guard["type"] in ("inventory","move_to"))
            bird_help = row.get("_quarry_hunt") and o.get("sister_summoned") and any(
                e.get("prefab")=="tallbird" for e in o.get("enemies") or ())
            supplies_only=(alarms=={"health"} and b.get("prefab")=="wathgrithr"
                           and row.get("_independent_cook") and not danger(o))
            if ((not guard or opportunistic) and (not offer or bird_help) and (not alarms or sister_cover or supplies_only)
                    and (not danger(o) or b.get("prefab")=="wathgrithr" or bird_help)
                    and not row.get("active_task_id") and not row.get("paused")
                    and not control.get("instruction") and not board.get("residence_constraint")
                    and (o.get("action") or {}).get("status")!="running" and spectator(row) and survival_goal(row)
                    and now>=max(self.cooldown,self.dodge_until,getattr(self,"hunt_after",0))):
                from team_capabilities.combat.buddy_hunts import route
                hh=row.get("household") or {}
                hunt=None if row.get("_independent_cook") else (hh.get("hunt_share") or {}).get(self.slot)
                if (not supplies_only and not hunt and not (hh.get("camp_exchange") or {}).get(self.slot)
                        and not (self.hungry and choose(o,[],False,skip_pick=row.get("unsafe_products",())))):
                    silk=(row.get("_strategy") or {}).get("job")=="silk" and self.slot=="buddy1" and not row.get("_quarry_hunt")
                    hunt=route(row,self.slot,restricted,returned=self.returned_food,
                               attempt=self.hunt_trips,tried=self.hunted_rabbits,silk_run=silk)
                    if not hunt and silk:
                        hunt=route(row,self.slot,restricted,returned=self.returned_food,
                                   attempt=self.hunt_trips,tried=self.hunted_rabbits)
                if (opportunistic and hunt and hunt["type"] not in ("attack","return_home","inventory")
                        and not (hunt["type"]=="move_to" and ratio<=.65 and guard_needs_protein(row))):
                    hunt=None
                # A spear-gold route wins over a speculative pond detour.
                # Real prey and loot stay actionable.
                bag=b.get("inventory") or {}
                gold_run=(opportunistic and row.get("_independent_cook")
                          and b.get("prefab")=="wathgrithr"
                          and (guard.get("prefab")=="goldnugget" or guard["type"]=="move_to")
                          and (hh.get("gold_sites") or gold_regions(row) or (b.get("hunger",0)>=40 and bag.get("twigs",0)>=2 and bag.get("flint",0)>=2
                                                        and guard["type"]=="inventory")))
                if (gold_run and hunt and hunt["type"]=="move_to"
                        and not any(e.get("prefab")=="frog" and _distance(e,hunt)<=12 for e in o.get("enemies") or ())):
                    hunt=None
                # Only the validated guard attack can override the generic proximity alarm.
                if danger(o) and (not hunt or hunt["type"]!="attack"):hunt=None
                # Keep Wendy available for the next kitchen_stone dispatch between
                # camp orders. A real target or an urgent guard hunt still wins.
                if (hunt and hunt["type"]=="explore" and self.slot=="buddy1" and row.get("_independent_cook")
                        and phase=="day" and world.get("day",0)>=4 and not row.get("_guard_short")):
                    from team_capabilities.expedition.buddy_gold19 import has_pick
                    from team_capabilities.camp.buddy_production_shift import kitchen_gap
                    if has_pick(o) and kitchen_gap(row).get("锅和石火坑合计还缺原石",0)>0:
                        return
                # After spending our last logs, prepare the next meal before
                # another blind patrol. Visible prey and drops still win.
                # A distant pond check may be offered even without a cooking kit.
                # Keep direct approaches to seen prey and fresh sightings intact.
                bank_trip=(self.slot=="buddy4" and hunt and hunt["type"]=="move_to" and phase=="day"
                           and _distance(b.get("position"),hunt)>24
                           and any(m.get("kind")=="pond" and _distance(hunt,m)<=14
                                   for m in hh.get("hunt_marks") or ())
                           and not any((m.get("kind")=="frog" and m.get("age",99)<8 or m.get("recent_frogs"))
                                       and _distance(hunt,m)<=20 for m in hh.get("hunt_marks") or ()))
                at_fire=any(fire.get("prefab")=="campfire" and fire.get("lit") is True
                            and isinstance(fire.get("distance"),(int,float)) and 0<=fire["distance"]<=5
                            for fire in (o.get("refueling") or {}).get("targets") or ())
                def valid_hunt(target):
                    return (target and target["type"] not in restricted and not any(t.get("target")==target
                            and t.get("status") in ("failed","expired","blocked") for t in all_tasks))

                hunt_first=(ratio<=.45 and not at_fire and guard_needs_protein(row)
                            and valid_hunt(hunt) and hunt["type"] in ("explore","move_to","attack","inventory"))
                opening_run=(opportunistic and opening_spear(row) and not at_fire
                             and now>=self.cook_fire_until and not carried_snack
                             and (ratio>.5 or bag.get("goldnugget",0)>=2)
                             and (guard["type"]=="move_to" or guard.get("prefab") in {"twigs","flint","goldnugget","pickaxe"}))
                if (b.get("prefab")=="wathgrithr" and row.get("_independent_cook")
                        and not gold_run and not hunt_first and not opening_run
                        and (bag.get("log",0)<2 or bank_trip or now<self.cook_fire_until or at_fire)
                        and not danger(o) and not carried_snack and not control.get("messages")
                        and (not hunt or hunt["type"]=="explore" or bank_trip)
                        and now>=self.resupply_after):
                    from team_capabilities.survival.buddy_ration20 import replenish_fire_kit
                    from team_capabilities.combat.buddy_hunts import guard_loot
                    loot=guard_loot(row,restricted)
                    fuel=None
                    if loot and loot["prefab"] in MEAT:
                        hunt=loot
                    else:
                        fuel=replenish_fire_kit(row,restricted)
                    if fuel and not any(t.get("target")==fuel and t.get("status") in ("failed","expired","blocked")
                                        for t in all_tasks):
                        task=dict(id=PREFIX+uuid4().hex[:12],title="补野炊材料",priority=1,focus=True,
                                  target=fuel,search_budget_distance=32,search_budget_seconds=12)
                        patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                                   cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                        _validate_patch(patch,row)
                        return patch
                if valid_hunt(hunt):
                    title={"give_buddy":"分享猎获","return_home":"带肉返营","attack":"单鸟狩猎",
                           "explore":"外出找猎场","move_to":"核实猎场","inventory":"拾取猎获"}[hunt["type"]]
                    if hunt["type"]=="attack":
                        kind=next((e.get("prefab") for e in o.get("enemies") or () if e.get("guid")==hunt["target_guid"]),None)
                        title={"rabbit":"近猎野兔","perd":"近猎野兔","frog":"猎取蛙腿","spider":"猎取蛛丝"}.get(kind,title)
                        if danger(o) and kind not in ("frog","spider","tallbird"):return
                    task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=hunt,
                              search_budget_distance=120,search_budget_seconds=45)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            # Shared evidence selects only a single local step. Never replace a live task.
            equip_first = (guard and row.get("_independent_cook")
                           and (guard_needs_protein(row) or guard.get("recipe_id") in ("spear_wathgrithr","wathgrithrhat"))
                           and guard["type"] in ("inventory","move_to"))
            if (not equip_first and row.get("_offer") and row["_offer"][0]!="回收遗物" and not row.get("active_task_id") and not row.get("paused")
                    and not danger(o) and not control.get("instruction") and not control.get("messages")
                    and not board.get("residence_constraint") and spectator(row) and survival_goal(row)
                    and (o.get("action") or {}).get("status")!="running"
                    and now>=max(self.cooldown,self.dodge_until,getattr(self,"trip_after",0))):
                title,tgt=row["_offer"]
                action=tgt["type"]
                denied=set(restricted)
                from team_capabilities.expedition.buddy_gold19 import science_safe
                at_cap=(title in ("首金协作","矿区连采") and alarms=={"health"} and science_safe(row))
                if tgt.get("source_prefabs") and not loose_mineral(row["_offer"]):denied.update({"inventory"} if {"work","equip"} & denied else ())
                if tgt.get("recipe_id") and "craft" in denied:denied.add("inventory")
                if (action not in denied and not (action=="inventory" and "collect" in denied)
                        and (not alarms or at_cap)
                        and not (ratio<=START and choose(o,[],False,allow_forage=False))
                        and not any(t.get("target")==tgt and t.get("status") in ("failed","expired") for t in all_tasks)):
                    task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=tgt,
                              search_budget_distance=90,search_budget_seconds=32)
                    patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                               cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                    _validate_patch(patch,row)
                    return patch
            if guard:
                if now<getattr(self,"guard_after",0):return
                if guard["type"]=="sleep_in_tent" and (now<getattr(self,"rest_after",0)
                        or getattr(self,"rest_day",None)==world.get("day")):return
                title={"sleep_in_tent":"帐篷休息","structure":"搭建帐篷"}.get(guard["type"],"护卫备战")
                task=dict(id=PREFIX+uuid4().hex[:12],title=title,
                          priority=1,focus=True,target=guard,search_budget_distance=100,search_budget_seconds=36)
                if phase=="dusk" and guard.get("allow_search") and opening_spear(row):
                    task.update(search_budget_distance=48,search_budget_seconds=15)
                patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                           cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch,row)
                return patch
        if b.get("prefab")=="wathgrithr" and any(e.get("hostile") and (e.get("distance") or 0)<=16
                for e in o.get("enemies") or ()):return
        if danger(o):
            self.dodge_until = now + 2
            self.wake = self.hungry or bool(self.alerts)
            return
        if manager is None:
            manager=self.slot=="buddy2"
        if (not live and not alarms and (not self.hungry or ratio>=.40) and now>=max(self.voice_until,self.cooldown,self.dodge_until,
                getattr(self,"trip_after",0)) and row.get("review_reason") not in DUE):
            clutter = clear_pack_clutter(row, self.slot, restricted)
            if (clutter and not any(t.get("target") == clutter[1] and t.get("status") in {"failed", "expired", "blocked"}
                                    for t in all_tasks)):
                task = dict(id=PREFIX + uuid4().hex[:12], title=clutter[0], priority=1, focus=True, target=clutter[1])
                patch = dict(goal=control.get("goal") or "自主生存", tasks=[task],
                             cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch, row)
                return patch
            from team_capabilities.camp.buddy_supply import opening_trip,opening_safe,nursery_trip,trail_stop,survey_radius,camp_cooking_fire
            from executor.companion_search import SURVEY_TITLES
            survey=0
            if getattr(self,"trip_day",None)!=(world.get("day"),phase):
                self.trip_day=(world.get("day"),phase)
                self.scouts=0
            trip=None
            if not self.hungry and opening_safe(row,self.slot):
                exchange=(row.get("household") or {}).get("camp_exchange",{}).get(self.slot)
                if exchange:
                    p=exchange.get("prefab")
                    held=(row.get("_reserve_rod_silk") or {}).get(p,0)
                    if held and (b.get("inventory") or {}).get(p,0)-exchange.get("count",1)<held:
                        exchange=None
                if exchange and (phase in ("day","dusk") or lit_here(o)) and "give_buddy" in o.get("capabilities",()):
                    trip=exchange
            if not trip and manager and now>=self.build_after:
                trip=camp_cooking_fire(row,self.slot,restricted)
            if not trip:trip=trail_stop(row,self.slot,restricted)
            reserve=False
            if not trip and not self.hungry and light(o):
                from team_capabilities.camp.buddy_reserve19 import reserve_trip
                trip=reserve_trip(row,self.slot,restricted)
                reserve=bool(trip)
            stop=False
            if not trip and not self.hungry and light(o):
                from team_capabilities.expedition.buddy_detour20 import detour
                trip=detour(row,self.slot,restricted)
                stop=bool(trip)
            if not trip and not self.hungry and light(o):
                trip=nursery_trip(row,self.slot,restricted,getattr(self,"returned",False),self.scouts)
                if not trip:
                    survey=survey_radius(row,self.slot,restricted,self.scout_extent)
                    trip=opening_trip(row,self.slot,restricted,self.scouts,survey=survey)
            if trip and trip["type"]=="give_buddy" and (b.get("inventory") or {}).get("log"):
                from team_capabilities.survival.buddy_fire import tend_unlit_home
                if tend_unlit_home(row,self.slot):trip=None
            if trip and trip["type"] not in restricted and not any(t.get("target")==trip and t.get("status") in
                    {"failed","expired"} for t in all_tasks):
                title={"give_buddy":"营地换料","move_to":"沿途返营","return_home":"沿途返营"}.get(trip["type"],"分区顺收")
                if reserve:title="额外储粮"
                if stop:title="沿途补料"
                if survey and trip["type"]=="explore":title=SURVEY_TITLES[survey]
                if trip["type"]=="structure":title="营地烤肉生火"
                task=dict(id=PREFIX+uuid4().hex[:12],title=title,priority=1,focus=True,target=trip,
                          search_budget_distance=90 if title=="沿途返营" else 32,search_budget_seconds=32 if title=="沿途返营" else 16)
                patch=dict(goal=control.get("goal") or "自主生存",tasks=[task],
                           cancel_task_ids=[t["id"] for t in all_tasks if t["id"] in self.owned])
                _validate_patch(patch,row)
                return patch
        settled=manager and not self.hungry and not alarms and ratio>START
        # A solo host's farm observations are offers for its planner, not a local dispatch.
        farming=(settled and bool((o.get("farm") or {}).get("near_home"))
                 and not (o.get("farm") or {}).get("solo_storage") and "farm_plot" not in restricted)
        building=settled and now>=self.build_after and bool(row.get("household"))
        dusk=phase=="dusk" and survival_goal(row) and spectator(row)
        prepare=spare_torch(row) if dusk and now>=self.light_after and "inventory" not in restricted else None
        from team_capabilities.survival.buddy_fire import idle_fire
        fire=idle_fire(row,self.slot) if building and ratio>=.60 else None
        if not fire and not live and phase in ("dusk","night") and now>=self.build_after:
            from team_capabilities.survival.buddy_fire import tend_unlit_home
            fire=tend_unlit_home(row,self.slot)
        if fire and fire["type"] in restricted:
            fire=None
        if fire and fire["type"]=="refuel":
            prepare=None
        spare=None
        if (not manager and phase=="day" and not (alarms or self.hungry) and now>=self.stock_after
                and "inventory" not in restricted and (row.get("household") or {}).get("stockpile")):
            from team_capabilities.camp.buddy_supply import spare_pickup
            spare=spare_pickup(row,self.slot)
            if spare and spare.get('prefab') in row.get('unsafe_products',()):spare=None
        cargo=None
        if (phase=="day" and not self.hungry and not alarms and now>=self.cargo_after
                and survival_goal(row) and not live and row.get("household")):
            if not manager and "give_buddy" in (o.get("capabilities") or []):
                hh = row["household"]
                by_slot = hh.get("unload_by_slot")
                if isinstance(by_slot, dict) and by_slot.get(self.slot):
                    cargo = by_slot.get(self.slot)
                elif self.slot == "buddy1":
                    cargo = hh.get("unload")
                if not (isinstance(cargo, dict) and cargo.get("type")):
                    cargo = None
            elif manager and building and not idle_farm(row,live):
                from team_capabilities.camp.buddy_warehouse import warehouse_hint
                cargo=warehouse_hint(row,self.slot).get("候选动作")
            if cargo and (cargo["type"] in restricted or any(t.get("status") in ("failed","expired")
                    and t.get("target")==cargo for t in all_tasks)):
                cargo=None
        if (b.get("prefab") in {"wendy","wathgrithr"} and phase=="day" and not live and not alarms
                and not (self.hungry or cargo or fire or prepare or o.get("enemies")) and ratio>=.60
                and survival_goal(row) and spectator(row) and "inventory" not in restricted
                and now>=self.stock_after and world.get("seconds_until_next_phase",0)>=45):
            spare=loose_supply(row,{"silk":6},radius=10) or spare
        # An idle survivor can grab one ration on the way before the next long search.
        if (phase=="day" and not (self.hungry or cargo or spare or fire or farming)
                and START<ratio<=.80 and now>=self.stock_after and "inventory" not in restricted
                and not (alarms-{"health"})):
            spare=nearby_ration(row,live)
        # After repeated portal deaths the absolute health alarm may never clear.
        # Only permit safe loose materials when fully recovered to the reduced cap.
        if (phase=="day" and not (live or self.hungry or cargo or spare or fire or farming)
                and ratio>.50 and now>=self.stock_after and "inventory" not in restricted
                and survival_goal(row) and spectator(row) and light(o)
                and (world.get("seconds_until_next_phase") or 0)>=60
                and (not alarms or (alarms=={"health"} and num(b.get("health_cap"))
                     and num(b.get("health")) and b["health"]>=b["health_cap"]>=30))):
            spare=loose_supply(row,{"flint":2,"log":4,"rocks":4,"goldnugget":1})
        if (phase=="day" and not (live or self.hungry or cargo or spare or fire or farming)
                and ratio>.50 and light(o) and not need_light_supplies(o)
                and now>=self.stock_after and "inventory" not in restricted
                and survival_goal(row) and spectator(row) and not alarms and "collect" in (o.get("capabilities") or [])
                and not manager and (world.get("seconds_until_next_phase") or 0)>=80):
            for product in ("cutgrass","twigs"):
                have=(b.get("inventory") or {}).get(product,0)
                if have>=2 or product in row.get("unsafe_products",()):continue
                amount=lighting_batch(o,product,have)
                if amount>=have+2:
                    spare=dict(type="inventory",prefab=product,count=amount,allow_search=False)
                    break
        # A portal revival leaves most roles below the health alarm. A low
        # reading by itself must not lock out every way to prepare a light.
        urgent_remedy = remedy(o,live,row.get("household")) if alarms else None
        # Run 14: a 20% torch lasted just a fraction of the second night.
        # One bounded materials trip before dusk, only if no immediate bite.
        guard_food_first=(b.get("prefab")=="wathgrithr" and phase=="day"
                          and world.get("season")=="autumn" and 1<=world.get("day",0)<=10
                          and ratio<=.50 and (world.get("seconds_until_next_phase") or 0)>=60
                          and torch_reserve(o)>=.35)
        short_torch=(not guard_food_first and phase=="day" and ratio>.30 and self.hungry and not carried_snack
                     and 0<torch_reserve(o)<.85 and need_light_supplies(o)
                     and not choose(o,live,False,skip_pick=row.get("unsafe_products",())))

        if (not (prepare or fire or cargo or urgent_remedy or carried_snack)
                and (not self.hungry or ratio>.5 or dusk or short_torch or
                     (ratio>.3 and not light(o) and not choose(o,live,False,skip_pick=row.get("unsafe_products",()))))
                and "inventory" not in restricted
                and now>=self.light_after and now>=getattr(self,"kit_after",0)):
            kit_key=(world.get("day"),phase)
            if getattr(self,"kit_key",None)!=kit_key:
                self.kit_key=kit_key
                self.kit_attempts=0
            prepare=opening_light(row,live,(not self.hungry or dusk or short_torch)
                                  and self.kit_attempts<(1 if short_torch else 4 if phase=="day" else 2))
        # A carried bite can fit in the last seconds of daylight, or under
        # a confirmed active light. Do not start a journey at night.
        bite=(carried_snack or choose(o,live,False,allow_forage=False)) if (
            ratio<=.20 and spectator(row) and survival_goal(row) and "eat" not in restricted
            and (phase=="day" or dusk or (phase=="night" and lit_here(o)))) else None
        if not (self.hungry or alarms or farming or building or prepare or spare or cargo or bite or fire) or now < max(
            self.dodge_until, self.cooldown, self.voice_until
        ):
            return
        if (
            (phase != "day" and not dusk and not (phase=="night" and ((fire and fire["type"]=="refuel") or bite)))
            or (world.get("seconds_until_next_phase") or 0) < (4 if dusk or fire or bite else 30)
            or row.get("review_reason") in DUE
            or row.get("active_task_id")
            or (o.get("action") or {}).get("status") == "running"
        ):
            return
        # In daylight, eating one safe carried food requires no travel. A resident
        # can do so without leaving home. An autonomous actor with an untimed
        # return may briefly forage once its follow command has completed.
        build=fire or (idle_foundation(row,self.slot,self.placed_pot) if building else None)
        if build and build["type"] in restricted:
            build=None
        if (manager and not build and not prepare and not self.hungry and alarms=={"health"}
                and now>=self.build_after and can_work_at_cap(row,self.slot)):
            candidate=idle_fire(row,self.slot) or idle_foundation(row,self.slot,self.placed_pot)
            if candidate and candidate["type"] in {"structure","set_home"} and candidate["type"] not in restricted:
                build=candidate
        start=None
        if (manager and phase=="day" and not live and not self.hungry and not (
                build or prepare or cargo or spare or urgent_remedy or bite or farming)
                and now>=getattr(self,"start_after",0)):
            from team_capabilities.camp.buddy_foundation import starter_material
            if getattr(self,"start_day",None)!=world.get("day"):
                self.start_day=world.get("day")
                self.start_searches=0
            start=starter_material(row,self.slot,search=self.start_searches<3)
        if bite and not (fire and fire["type"]=="refuel"):
            target=bite
            prepare=build=cargo=spare=None
        elif prepare:
            if any(t.get("target",{}).get("prefab")=="torch" for t in live):
                return
            target=prepare
        elif build:
            target=build
        elif cargo:
            target=cargo
        elif spare:
            target=spare
        elif start:
            target=start
        elif farming:
            if dusk and (not at_camp(row) or not light(o) or world["seconds_until_next_phase"]<35):
                return
            target=idle_farm(row,live)
            if not target or self.farm_backoff.get(target["plot_id"],0)>now:return
            if any(t.get("target")==target and t.get("status") in {"failed","expired","blocked"} for t in all_tasks):return
        else:
            target=urgent_remedy or remedy(o,live,row.get('household'))
        if not target and self.hungry:
            productive={'farm_plot','cook_meal','structure','deploy','fertilize','dry_meat','set_home','give_buddy'}
            if ratio>.25 and any(t.get('status') in BUSY and t['target']['type'] in productive for t in live):
                return
            allow_forage = ratio < FORAGE_STOP and not dusk
            target=choose(o,live,allow_forage and self.search_count<2 and now>=self.search_at and world["seconds_until_next_phase"]>=60,self.search_count,allow_forage=allow_forage,
                          skip_pick=row.get('unsafe_products',()),
                          skip_search=(row.get('household') or {}).get('blocked',{}).get(self.slot,()))
        if (not target and self.hungry and phase=="day" and spectator(row)
                and all(t["id"] in self.owned and t.get("status")=="blocked" for t in live)
                and survival_goal(row) and world.get("seconds_until_next_phase",0)>=60
                and now>=self.search_at and "search" in (o.get("capabilities") or [])
                and (o.get("perception") or {}).get("points") and "explore" not in restricted):
            if (b.get("prefab")=="wathgrithr" and self.search_count<3
                    and not (num(b.get("health")) and b["health"]<=.35*(b.get("health_max") or 200))):
                # Keep moving to find safe meat drops and hunting grounds.
                # Never treat plants or raw monster meat as edible.
                target=dict(type="explore",cells=4,stop_on_products=["smallmeat","meat","froglegs","drumstick","cookedmeat","cookedsmallmeat"],
                            direction=("south","east","west")[self.search_count])
            elif b.get("prefab")!="wathgrithr" and ratio<=.30 and 2<=self.search_count<4:
                # The first two near-field searches failed. Use team memory for
                # one concrete food instead of retracing the same short loop.
                first=getattr(self,"local_berry",None) or ("berries_juicy" if self.slot=="buddy2" else "berries")
                other="berries" if first=="berries_juicy" else "berries_juicy"
                skip=set((row.get("household") or {}).get("blocked",{}).get(self.slot,()))
                skip.update(row.get("unsafe_products",()))
                skip.update(reserved_items(live))
                skip.update(i.get("product") for i in o.get("nearby") or ())
                skip.update(k for k,v in (b.get("inventory") or {}).items() if v)
                if self.search_count==3:
                    skip.add(getattr(self,"last_food_search",None) or first)
                order=(first,other,"carrot")
                product=next((p for p in order if p not in skip),None)
                if product and "inventory" not in restricted and "collect" in o["capabilities"]:
                    if row.get("_lab_short_food"):
                        # A remembered bush can draw the actor far beyond the frontier budget.
                        target=dict(type="explore",cells=4,stop_on_products=[p for p in order if p not in skip])
                    else:
                        target=dict(type="inventory",prefab=product,count=1,allow_search=True)
        if (not target and dusk and self.hungry and ratio<=.25 and light(o)
                and not live and world.get("seconds_until_next_phase",0)>=30
                and "inventory" not in restricted):
            snack=choose(o,live,False,skip_pick=row.get("unsafe_products",()))
            if (snack and snack["type"]=="inventory"
                    and any(i.get("product")==snack["prefab"] and i.get("distance",100)<=8
                            for i in o.get("nearby") or [])):
                target=snack
        # One extra short food route at early dusk, even after exhausting the day's searches.
        # Leave the night, alarms, direct orders and existing work alone.
        if (self.hungry and not live and not alarms and (not target or target["type"]=="explore")
                and phase in ("day","dusk") and "explore" not in restricted
                and world.get("season")=="autumn" and 1<=world.get("day",0)<=5):
            from team_capabilities.camp.buddy_supply import opening_safe,LANES,needs_lab
            if opening_safe(row,self.slot,until=5):
                skip=set((row.get("household") or {}).get("blocked",{}).get(self.slot,()))
                skip.update(row.get("unsafe_products",()))
                if (not target and dusk and torch_reserve(o)>=.85 and not world.get("israining")
                        and not world.get("issnowing") and world.get("seconds_until_next_phase",0)>=75
                        and now>=self.search_at and getattr(self,"dusk_food_day",None)!=world.get("day")):
                    target=choose(o,live,True,skip_pick=skip,skip_search=skip)
                    if target and target["type"]=="explore":
                        target.update(cells=4,direction=LANES[self.slot][0])
                # A miner with enough time and reserves can check the same food route for first gold.
                # Don't shorten emergency food searches, chase a visible vein or override an order.
                if (target and target["type"]=="explore" and ratio>=.40 and self.slot!="buddy4"
                        and not ({"work","equip","inventory"} & set(restricted)) and "work" in o["capabilities"]
                        and torch_reserve(o)>=.85 and needs_lab(o) and "goldnugget" not in skip
                        and not row["household"].get("stock",{}).get("goldnugget")
                        and not (b.get("inventory") or {}).get("goldnugget")
                        and not any("goldnugget" in (v.get("products") or []) for v in o.get("work_targets") or [])
                        and not any(v.get("product")=="goldnugget" for v in o.get("nearby") or [])
                        and any(t.get("usable") and t.get("guid") and "MINE" in (t.get("tools") or [])
                                for t in o.get("equipment") or [])):
                    target["stop_on_products"].append("goldnugget")
                    target.setdefault("direction",LANES[self.slot][0])
        if (target and target.get("type")=="explore" and row.get("_independent_cook")
                and guard_needs_protein(row) and phase=="day"):
            # Food searches must also end on hunting grounds. Do not stop
            # immediately on an already visible or depleted pond.
            visible=(o.get("perception") or {}).get("pois") or ()
            if not any(p.get("prefab")=="pond" for p in visible):
                target["stop_on_pois"]=["pond"]
        if not target or target["type"] in restricted:
            return
        # The trio planner can be gathering the final ingredient while this
        # local snack would consume the last berry or the rabbit meat.
        if (row.get("_lab_short_food") and self.slot == "buddy1" and b.get("prefab") == "wendy"
                and phase == "day" and not alarms and not danger(o) and b["hunger"] >= 40
                and control.get("mode") == "autonomous" and not control.get("instruction")
                and not control.get("messages") and "cook_meal" not in restricted
                and target.get("type") == "eat" and target.get("prefab") in ("berries", "smallmeat")):
            bag = b.get("inventory") or {}
            if bag.get(target["prefab"]) == 1 and bag.get("green_cap", 0) >= 2 and bag.get("berries"):
                from team_capabilities.camp.buddy_camp import menu
                offer = menu(o, live)
                dish = offer.get("可做") or {}
                if ((dish.get("product") == "meatballs" and target["prefab"] in dish["ingredients"])
                        or (offer.get("候选菜") == "meatballs"
                            and offer.get("还缺") in ({"smallmeat": 1}, {"monstermeat": 1})
                            and any(m.get("product") == "meatballs" and
                                    m.get("ingredients") == ["berries", "green_cap", "green_cap", "smallmeat"]
                                    for m in o["camp_work"].get("meals") or []))):
                    return
        carried = target["type"] in {"eat","heal"}
        # receive_item waits for a human. In autonomous survival the hungry
        # recipient can eat or pick visible food without cancelling that wait.
        self_help=(spectator(row) and survival_goal(row) and
                   (bool(prepare) or (self.hungry and ratio<=START and
                    (carried or (target["type"]=="inventory" and target.get("allow_search") is False)))))
        for t in live:
            kind = t["target"]["type"]
            if kind == "receive_item" and self_help and not t.get("at"):
                continue
            if kind == "stay_home" and carried:
                continue
            if (kind == "return_owner" and not t.get("at") and
                    (carried or (o.get("mode") == "follow" and ratio <= START))):
                continue
            goal = t["target"]
            if t.get("status") in BUSY and (
                t["id"] in self.owned
                or goal["type"] in PROTECTED
                or goal.get("prefab") in LIGHT
                or goal["type"] == "eat"
                or (
                    goal["type"] == "inventory"
                    and goal.get("prefab") in SAFE_FOOD_PREFABS
                )
            ):
                return
        if board.get("residence_constraint") and not carried:
            return
        # On failed or unreachable food, give the planner time to pick a different route.
        if not (self.deferred or bite) and any(
            t["id"] in self.owned and t["status"] in {"blocked", "failed", "expired"}
            for t in all_tasks
        ):
            self.deferred = True
            self.cooldown = now + 12
            return
        own = [t["id"] for t in all_tasks if t["id"] in self.owned]
        if any(set(t.get("depends_on") or []) & set(own) for t in live):
            return
        title="自主补给"
        if self.hungry and target.get("allow_search") and target.get("prefab") in SEARCH_FOR and not prepare:
            title="远处找口粮"
        elif prepare and target is prepare and target.get("prefab") in {"twigs","cutgrass"}:
            title="备火把材料"
        elif prepare and target is prepare and target.get("prefab")=="torch":
            title="备好火把"
        elif start and target is start:
            title="建家备料"
        elif cargo and target is cargo:
            title="家园物资交接"
        elif spare and target is spare:
            title="顺路补库存"
        elif build and not prepare:
            title={"refuel":"营地添柴","cook_meal":"营地备餐"}.get(target["type"],"营地建设")
        elif target["type"]=="farm_plot":
            title="农田照料"
        task = {
            "id": PREFIX + uuid4().hex[:12],
            "title": title,
            "priority": 1,
            "focus": True,
            "target": target,
            "search_budget_distance": 80 if title in ("备火把材料","远处找口粮") else (60 if target["type"]=="explore" else 24),
            "search_budget_seconds": 30 if title in ("备火把材料","远处找口粮") else 14,
        }
        if (b.get("prefab")=="wathgrithr" and ratio<=.25 and target["type"]=="explore"
                and "froglegs" in (target.get("stop_on_products") or ())):
            task.update(search_budget_distance=32,search_budget_seconds=10)
        if row.get("_trio_hunter") and target.get("type") == "explore":
            from team_capabilities.survival.trio_meals import limit_search
            limit_search({"tasks": [task]}, row)
        if (title=="备火把材料" and target.get("allow_search") and b.get("prefab")=="wathgrithr"
                and phase=="day" and light(o) and (world.get("seconds_until_next_phase") or 0)>=65):
            task.update(search_budget_distance=24,search_budget_seconds=10)
        # Never evict active work. Failed/expired unreferenced local tasks
        # can otherwise retain a focus slot after a death or a rebind.
        deps={d for t in all_tasks for d in t.get("depends_on") or []}
        for t in all_tasks:
            if (t["id"] not in deps and t["id"] not in own and t["id"].startswith(PREFIX)
                    and t.get("status") in {"failed","expired"}):
                own.append(t["id"])
        patch = {
            "goal": control.get("goal") or board.get("goal") or "自主生存",
            "tasks": [task],
            "cancel_task_ids": own,
        }
        # Validate against exactly the same capability, dependency, and slot checks as MCP.
        _validate_patch(patch, row)
        return patch

    async def bulk_step(self,client,row,now,restricted,patch=None):
        """True means this slot has local work, including an interrupted goal to review."""
        from team_capabilities.expedition.buddy_gather import STACK,safe_window,visible_first_gold
        o,c=row["observation"],row["interaction"]
        queue=self.gather
        from team_capabilities.expedition.buddy_gather import GatherQueue
        if type(queue) is not GatherQueue:queue.__class__=GatherQueue
        job=queue.observe(row,now)
        if c.get("instruction") or c.get("messages") or not spectator(row) or not survival_goal(row):
            return False
        if job:
            # The game owns flight. Never issue stop while a native escape is in progress.
            if danger(o):return True
            stalled=queue.stalled is not None and now-queue.stalled>=3
            safe = safe_window(row) and light(o) and not ({"collect","inventory"} & set(restricted))
            gold = safe and visible_first_gold(row,self.slot,restricted)
            depleted = safe and queue.depleted(row,job["target"]["prefab"],restricted,now)
            if not stalled and safe and not gold and not depleted:
                # A pending background review must not supersede a healthy
                # stack. Preserve version checks for all the other actors.
                if client.pending and getattr(client,"local_routines",False):
                    client.versions.pop(self.slot,None)
                return True
            if now<self.gather_retry:return True
            self.gather_retry=now+2
            await client.rpc("delete_task",task_id=job["id"],buddy_id=self.slot,version=row["version"])
            if stalled or depleted:queue.defer(job["target"]["prefab"],now)
            queue.active=None
            queue.empty_since=queue.stalled=None
            self.owned.discard(job["id"])
            self.cooldown=0
            reason="blocked" if stalled else "gold" if gold else "depleted" if depleted else "urgent"
            print("gather_pause",self.slot,job["target"]["prefab"],reason,flush=True)
            return True
        if (now<max(self.voice_until,self.dodge_until,self.gather_retry)
                or self.hungry or self.alerts or row.get("review_reason") in DUE
                or self.slot in getattr(client,"offers",{})):
            return False
        if row.get("_independent_cook") and _camp_before_bulk(row,self.slot,getattr(client,"camp",None)):
            return False
        if patch:
            t=patch["tasks"][0]
            goal=t["target"]
            if "goldnugget" in (goal.get("stop_on_products") or ()):
                return False
            if t["title"] not in {"分区顺收","常驻拾取","常驻伐木","常驻采矿","常驻巡采",
                        "顺路补库存","沿途补料","额外储粮"}:
                return False
            if goal["type"]!="explore" and (goal.get("recipe_id") or goal["type"]!="inventory"
                                             or goal.get("prefab") not in STACK):
                return False
        else:goal={}
        occupied={a.gather.queue[0] for a in getattr(client,"local_actors",{}).values()
                  if a is not self and a.gather.active and a.gather.queue}
        task=queue.offer(row,self.slot,restricted,now,row.get("_resume_product") or goal.get("prefab"),occupied)
        if not task:return False
        prior=(row.get("current_task_board") or {}).get("tasks") or []
        board=dict(goal=c.get("goal") or "自主生存",tasks=[task],
                   cancel_task_ids=[t["id"] for t in prior if t["id"] in self.owned])
        _validate_patch(board,row)
        result=await client.rpc("submit_task_board",board={"assignments":{self.slot:board}},
                                versions={self.slot:row["version"]})
        if not result.get("accepted"):return False
        queue.active=task["id"]
        self.owned={queue.active}
        self.wake=False
        if client.pending and self.slot in client.versions:
            # Only this snapshot is superseded. Preserve remaining teammates' version checks.
            client.versions.pop(self.slot)
        print("gather_start",self.slot,queue.queue[0],task["target"]["count"],flush=True)
        return True

    def stalled_batch(self, row, now):
        """Only abandon our own local supply stop, never a stack or a player order."""
        previous,self.blocked_batch=self.blocked_batch,None
        o=row["observation"]
        if (row.get("review_reason")!="search_or_prerequisite_blocked" or row.get("paused")
                or row.get("active_task_id") or (o.get("action") or {}).get("status")=="running"
                or row["interaction"].get("instruction") or not survival_goal(row)
                or not spectator(row) or danger(o)):
            return
        tasks=[t for t in (row.get("current_task_board") or {}).get("tasks",[])
               if t.get("status") not in {"done","cancelled","failed","expired","interrupted"}]
        if len(tasks)!=1:return
        task=tasks[0]
        target=task.get("target") or {}
        product=target.get("prefab")
        if (o["buddy"].get("prefab")=="wathgrithr" and task.get("title") in HUNT_TITLES
                and task.get("status")=="blocked" and task.get("id") in self.owned and task["id"].startswith(PREFIX)
                and not row["interaction"].get("messages") and not task.get("depends_on") and not task.get("at")
                and not any(task["id"] in (t.get("depends_on") or ()) for t in (row.get("current_task_board") or {}).get("tasks",[]))
                and ((target.get("type")=="attack" and task.get("blocked_reason")=="enemy_not_in_view")
                     or (target.get("type")=="inventory" and target.get("pickup_guid")
                         and task.get("blocked_reason") in {"action_failed:action_timeout","pickup_unavailable"}))):
            return task
        from team_capabilities.combat.hunt_goal import PATH_FAILURES
        hunt_leg=(task.get("title")=="核实猎场" and (row.get("_goal_queue") or {}).get("大肉")
                  and not any(task["id"] in (t.get("depends_on") or ()) for t in (row.get("current_task_board") or {}).get("tasks",[])))
        if ((task.get("title")=="回收遗物" or hunt_leg) and target.get("type")=="move_to"
                and task.get("status")=="blocked" and task.get("id") in self.owned
                and task["id"].startswith(PREFIX) and not task.get("depends_on") and not task.get("at")
                and not row["interaction"].get("messages")
                and task.get("blocked_reason") in PATH_FAILURES):
            key=(task["id"],target.get("x"),target.get("z"))
            since=previous[1] if previous and previous[0]==key else now
            self.blocked_batch=(key,since)
            return task if now-since>=3 else None
        material=(task.get("title") in {"备火把材料","顺路补库存"} and product in {"twigs","cutgrass"})
        snack=(task.get("title") in {"自主补给","顺路补库存"} and product in SEARCH_FOR)
        # A routine pickup is exactly one local item. A timed-out collect
        # otherwise leaves the whole board blocked, including after planning.
        reason=task.get("blocked_reason") or ""
        berry_failure=product=="berries_juicy" and reason.startswith("action_failed:berry_")
        routine=(task.get("title")=="常驻拾取" and (reason=="action_failed:action_timeout" or berry_failure)
                 and isinstance(product,str) and bool(product) and not row["interaction"].get("messages"))
        if (task.get("status")!="blocked" or task.get("id") not in self.owned
                or not task["id"].startswith(PREFIX) or task.get("depends_on") or task.get("at")
                or not (material or snack or routine) or target.get("type")!="inventory"
                or target.get("allow_search") is not False or target.get("recipe_id")
                or target.get("source_prefabs") or target.get("pickup_guid")):
            return
        have=(o["buddy"].get("inventory") or {}).get(product,0)
        if not have < target.get("count",0) <= (have+1 if snack or routine else 4):return
        key=(task["id"],product,target["count"],have)
        since=previous[1] if previous and previous[0]==key else now
        self.blocked_batch=(key,since)
        if now-since>=3:return task

    async def step(self, client, snapshot, *, manager=None, restricted=()):
        r = autonomous(snapshot,self.slot)
        if r is None:
            self.blocked_batch=None
            # Ghosts drop inventory. Do not carry the previous life's hunger
            # hysteresis or failed search budgets through a portal revival.
            member=(snapshot.get("members") or {}).get(self.slot) or {}
            if ((member.get("observation") or {}).get("buddy") or {}).get("dead"):
                self.key=None
            return False
        now = time.monotonic()
        messages = r["interaction"].get("messages") or []
        if any(isinstance(m, dict) and m.get("source") == "voice" for m in messages):
            self.blocked_batch=None
            self.voice_until = now + 30
            return False
        from team_capabilities.survival.buddy_ration20 import keep_meat
        from team_capabilities.combat.buddy_hunts import RATIONS
        if keep_meat(r):
            o=r["observation"]
            r=dict(r,observation=dict(o,foods=[i for i in o.get("foods") or () if i.get("prefab") not in RATIONS]))
        from team_capabilities.planning.food_handoff import spare_for_peer
        reserve = spare_for_peer(self.slot, snapshot["members"])
        if reserve:
            o = r["observation"]
            r = dict(r, observation=dict(o, foods=[f for f in o.get("foods") or () if f.get("prefab") != reserve]))
        urgent=getattr(client,"urgent_offers",{}).get(self.slot,{})
        r=dict(r,_urgent_offers=urgent)
        waiting = client.pending and self.slot in getattr(client, "versions", {self.slot})
        protected = bool(r.get("_ai_turn") or waiting and r.get("_independent_cook"))
        from team_capabilities.execution.buddy_autonomy import urgent_intervention, urgent_window
        bulk=getattr(client,"local_routines",False)
        dispatch=getattr(client,"camp",None)
        steward=r.get("_camp_team") and on_duty(r,self.slot) and not needs_rescue(r)
        pond_offer=getattr(client,"pond_offers",{}).get(self.slot)
        if (self.slot in getattr(client,"pond_receivers",()) or
                dispatch and dispatch.enabled and self.slot in dispatch.receivers):
            if protected and not any(t.get("target_buddy_id")==self.slot
                    and urgent_intervention(snapshot["members"][src],label,t,snapshot["members"])
                    for src,(label,t) in getattr(dispatch,"orders",{}).items()):
                return False
            if waiting and hasattr(client,"versions"):client.versions.pop(self.slot,None)
            return True
        if dispatch and dispatch.enabled and self.slot in dispatch.orders:
            if protected and not urgent_intervention(r,*dispatch.orders[self.slot],snapshot["members"]):
                return False
            try:
                board=dispatch.board(self.slot,r)
                if board:
                    result=await client.rpc("submit_task_board",board={"assignments":{self.slot:board}},
                                            versions={self.slot:r["version"]})
                    if result.get("accepted"):
                        task=board["tasks"][0]
                        o=r["observation"]
                        key=(o["world"].get("world_id"),o["buddy"].get("guid"),r["intent_version"])
                        if self.key!=key:
                            self.__init__(self.slot)
                            self.key=key
                        if task["target"]["type"]=="sleep_in_tent":
                            self.accepted_rest(r,now)
                        if task["target"]["type"]=="cook_meal":
                            self.placed_pot=None
                            self.build_after=now+12
                        dispatch.accepted(self.slot,r,task,now)
                        self.gather.active=None
                        self.owned={task["id"]}
                        self.cooldown=now+.6
                        self.wake=False
                        if waiting:client.versions.pop(self.slot,None)
                        print("camp",self.slot,task["title"],task["target"]["type"],
                              task["target"].get("prefab","-"),flush=True)
                        return True
                    dispatch.memory.receipt(self.slot,board["tasks"][0],False,now)
            except BoardCapacityError:
                return False
            except (ValueError,TypeError,RuntimeError,KeyError,TimeoutError) as exc:
                print("camp deferred",self.slot,_sanitize_exc_msg(exc),flush=True)
            self.cooldown=now+3
            return True
        offer=getattr(client,"offers",{}).get(self.slot)
        original=r
        if protected:
            offer = pond_offer = None
            if not urgent_window(r):
                return False
        if offer:
            r=expedition_view(r,self.slot)
        replacing=r.get("_replace_id")
        if bulk and not protected:
            o=r["observation"]
            key=(o["world"].get("world_id"),o["buddy"].get("guid"),r["intent_version"])
            if self.key!=key:
                self.__init__(self.slot)
                self.key=key
            if not offer and not urgent and now>=max(self.voice_until,self.dodge_until,self.cooldown):
                board=r.get("current_task_board") or {}
                live=[t for t in board.get("tasks") or () if t.get("status") not in ("done","expired","cancelled","failed")]
                if (self.slot=="buddy4" and guard_short(r) and len(live)==1 and optional_watch(live[0])
                        and not r.get("active_task_id") and not r.get("paused") and not danger(o)
                        and (o.get("action") or {}).get("status")!="running" and r.get("review_reason") not in DUE
                        and not board.get("residence_constraint")
                        and not any(live[0]["id"] in (t.get("depends_on") or ()) for t in board["tasks"])):
                    try:
                        await client.rpc("delete_task",task_id=live[0]["id"],buddy_id=self.slot,version=r["version"])
                    except (RuntimeError,ValueError,KeyError,TypeError,TimeoutError):
                        self.cooldown=now+2
                        return False
                    if waiting:client.versions.pop(self.slot,None)
                    return True
                if (self.slot=="buddy4" and not live and r.get("review_reason") not in DUE
                        and not pond_offer and wait_for_frog(r,restricted,now,self.frog_wait)):
                    if waiting:client.versions.pop(self.slot,None)
                    return True
                window=sister_window(r) if self.slot=="buddy1" else None
                if window:
                    kind,seconds=window
                    start=self.sister_wait.get(kind)
                    if start is None or now-start>=30:
                        self.sister_wait[kind]=start=now
                    if now-start<seconds:
                        if waiting:client.versions.pop(self.slot,None)
                        return True
                if not live and r.get("review_reason") not in DUE:
                    take=field_food(r,self.slot,restricted)
                    if take and (not self.last_food_leg or self.last_food_leg[0]!=take or now>=self.last_food_leg[1]):
                        urgent={"肉食支援":take}
                        r=dict(r,_urgent_offers=urgent)
            stale=self.stalled_batch(original,now)
            if stale and not (offer or urgent or waiting) and now>=self.voice_until:
                self.blocked_batch=None
                try:
                    await client.rpc("delete_task",task_id=stale["id"],buddy_id=self.slot,version=original["version"])
                except (RuntimeError, ValueError, KeyError, TypeError, TimeoutError):
                    # Keep ownership until the next fresh version confirms a release.
                    return False
                self.owned.discard(stale["id"])
                if stale["title"] in HUNT_TITLES:
                    self.hunt_after=self.cooldown=0
                    if hasattr(client,"versions"):client.versions.pop(self.slot,None)
                    return True
                if stale["target"]["type"]=="move_to":
                    # Release only the failed leg. Salvage retains the site and
                    # throttles reoffers separately from ordinary food searches.
                    self.cooldown=0
                    return True
                if stale["title"]=="常驻拾取":
                    self.missed_pickup=(stale["target"]["prefab"],now+20)
                if stale["target"]["prefab"] in SEARCH_FOR:
                    self.missed_food=(stale["target"]["prefab"],now+10)
                    self.search_at=0
                self.stock_after=max(self.stock_after,now+20)
                self.kit_after=max(getattr(self,"kit_after",0),now+1.5)
                self.cooldown=0
                import logging
                logging.getLogger("buddy.game_voice").info("local_batch_release %s %s",self.slot,stale["target"]["prefab"])
                return True
            # Don't start a generic gathering batch while the guard can mine or hunt.
            if not offer and not urgent and not steward and not pond_offer and not r.get("_hunt_reserved") and (self.gather.active or (waiting and
                    o["buddy"].get("prefab")!="wathgrithr" and not client.pending.done() and
                    not any((m.get("interaction") or {}).get("messages") or
                            (m.get("interaction") or {}).get("instruction") for m in snapshot["members"].values()))):
                try:
                    if await self.bulk_step(client,r,now,restricted):return True
                except (ValueError,RuntimeError,KeyError,TypeError,TimeoutError) as exc:
                    self.gather_retry=now+3
                    print("gather_retry",self.slot,type(exc).__name__,flush=True)
                    return bool(self.gather.active)
        missed=getattr(self,"missed_food",None)
        if missed and now<missed[1]:
            r=dict(r,unsafe_products=set(r.get("unsafe_products") or ())|{missed[0]})
        # Independent actors use the stricter immediate-intervention check
        # below. Do not let legacy travel heuristics suppress a light rescue.
        legacy_wait = waiting and not protected
        if legacy_wait:
            can_guard=(first_guard(r,self.slot,restricted) or {}).get("type") in ("inventory","move_to")
            from team_capabilities.camp.buddy_supply import opening_safe
            on_trip=opening_safe(r,self.slot,until=10) and light(r["observation"])
            if not on_trip and (survival_step(r,self.slot,restricted) or
                    (getattr(client,"offers",{}).get(self.slot) or ("",))[0]=="回收遗物"):on_trip=True
            if offer and (offer[0] in ("首金协作","矿区连采") or offer[0] in FIELD_TITLES):
                on_trip=True
            # opening_safe rejects every entity in enemies, including rabbits.
            # Only a fully checked hunting task may use this exception.
            on_hunt=(r["observation"]["buddy"].get("prefab") in ("wendy","wathgrithr")
                     and "hunt_marks" in (r.get("household") or {}) and light(r["observation"]))
            # In a critical food shortage, an idle actor may eat or gather
            # without waiting for a slow model. A changed board invalidates
            # the stale batch through the normal planning version checks.
            b=r["observation"]["buddy"]
            bootstrap=((manager or need_light_supplies(r["observation"]))
                       and (r["observation"].get("world") or {}).get("phase")=="day"
                       and b["hunger"]>.5*b["hunger_max"]
                       and not (r["observation"].get("places") or {}).get("home")
                       and now>=getattr(self,"local_after",0)
                       and not any(t.get("status") not in {"done","expired","failed"}
                                   for t in (r.get("current_task_board") or {}).get("tasks") or ()))
            cold=num(b.get("temperature")) and b["temperature"]<=10
            tend=((r["observation"].get("world") or {}).get("phase") in ("night","dusk")
                  and (b.get("inventory") or {}).get("log") and (r["observation"].get("places") or {}).get("home"))
            if ((b["hunger"]>.20*b["hunger_max"] and not bootstrap and not cold and not tend and not can_guard and not on_trip and not on_hunt and not pond_offer) or r.get("active_task_id")
                    or not spectator(r) or not survival_goal(r)
                    or any((m.get("interaction") or {}).get("mode")!="autonomous"
                           or (m.get("interaction") or {}).get("messages")
                           or (m.get("interaction") or {}).get("instruction")
                           for m in snapshot["members"].values())):
                return False
        try:
            shared={item.get("product") for peer in snapshot["members"].values()
                    for item in (peer.get("observation") or {}).get("nearby") or ()
                    if item.get("product") in ("berries","berries_juicy")}
            from team_capabilities.camp.buddy_foundation import _distance
            home=(r["observation"].get("places") or {}).get("home")
            def raw_meat_here(o):
                b=o.get("buddy") or {}
                return (home and o.get("bound") and not b.get("dead")
                        and (o.get("world") or {}).get("world_id")==r["observation"]["world"].get("world_id")
                        and _distance(b.get("position"),home)<=7
                        and any((b.get("inventory") or {}).get(p) for p in ROAST_ONLY_MEATS))
            raw=manager and any(raw_meat_here(peer.get("observation") or {}) for peer in snapshot["members"].values())
            patch = self.patch(dict(r,_team_berries=shared,_raw_meat_at_home=raw,
                                    _pond_offer=pond_offer,
                                    _offer=offer), now, manager=manager, restricted=restricted)
            if patch and r.get("_trio_hunter"):
                # A generic food search used to renew itself until starvation.
                # Allow a bounded scouting trip with actual POI stops. Do not
                # overwrite a pending decision with another speculative trip.
                target = patch["tasks"][0]["target"]
                if (target.get("type") == "explore" and not (offer and offer[1] == target)
                        and (waiting or self.hunt_trips or not target.get("stop_on_pois"))):
                    return False
            if protected:
                if not patch or len(patch["tasks"])!=1:
                    return False
                proposed=patch["tasks"][0]
                if not urgent_intervention(r,proposed["title"],proposed["target"]):
                    return False
            if (not patch and not steward and not waiting and getattr(client,"local_routines",False)
                    and now>=max(self.cooldown,self.dodge_until,self.voice_until,self.routine_after)):
                from team_capabilities.planning.buddy_routine import next_job
                missed_pickup=getattr(self,"missed_pickup",None)
                view=r
                if missed_pickup and now<missed_pickup[1]:
                    view=dict(r,unsafe_products=set(r.get("unsafe_products") or ())|{missed_pickup[0]})
                job=next_job(view,self.slot,restricted,self.routine_turn)
                if job:
                    label,target=job
                    prior=(r.get("current_task_board") or {}).get("tasks") or []
                    if not any(t.get("status") in ("expired","failed") and t.get("target")==target for t in prior):
                        task=dict(id=PREFIX+uuid4().hex[:12],title=label,target=target,priority=1,focus=True,
                                  search_budget_seconds=12,search_budget_distance=36)
                        patch=dict(goal=r["interaction"].get("goal") or "自主生存",tasks=[task],
                                   cancel_task_ids=[t["id"] for t in prior if t["id"] in self.owned])
                        _validate_patch(patch,r)
            # Never cancel an ordinary board just because it was previewed as
            # idle. Only the exact assignment selected in this snapshot may win.
            assigned=bool(offer and patch and (patch["tasks"][0]["title"],patch["tasks"][0]["target"])==offer)
            if replacing:
                if not assigned:return True
                if replacing not in patch["cancel_task_ids"]:patch["cancel_task_ids"].append(replacing)
                _validate_patch(patch,original)
            recovering=assigned and offer[0]=="回收遗物"
            pond_step=bool(patch and pond_offer and (patch["tasks"][0]["title"],patch["tasks"][0]["target"])==pond_offer)
            # The normal camp radius disallows arbitrary gifts. Only a fresh,
            # checked fishing-kit exchange may use the manager's native GIVE.
            tackle=pond_step and pond_offer[1]["type"]=="give_buddy"
            if tackle and not pond_gift(snapshot["members"],self.slot,pond_offer[1]):return False
            if patch and not recovering and not tackle and patch["tasks"][0]["title"]!="农田取水" and not camp_constraint(r,self.slot,patch["tasks"][0]["target"]):
                return True
            if bulk and not protected and not assigned and not steward and not waiting and await self.bulk_step(client,r,now,restricted,patch):
                return True
            if patch:
                tgt=patch["tasks"][0]["target"]
                if (tgt.get("type") in ("eat","give_buddy") and tgt.get("prefab") in RATIONS
                        and tgt.get("target_buddy_id")!="buddy4" and keep_meat(r)):return False
                title=patch["tasks"][0]["title"]
                bootstrap_step=(title in {"备火把材料","备好火把"}
                                or manager and title in {"建家备料","营地建设","顺路补库存"})
                warming=legacy_wait and title=="就近取暖" and cold
                if legacy_wait and cold and not warming and b["hunger"]>.20*b["hunger_max"]:return False
                from executor.companion_search import SURVEY_TITLES
                trip_step=pond_step or title in SURVEY_TITLES.values() or title in ("营地换料","沿途返营","分区顺收","首金协作","矿区连采","回收遗物","额外储粮","肉食支援","沿途补料","个人照明","营地照明") or title in HUNT_TITLES or (assigned and title in FIELD_TITLES)
                if (legacy_wait and on_hunt and not (on_trip or bootstrap or cold or tend or can_guard or pond_step)
                        and b["hunger"]>.20*b["hunger_max"] and title not in HUNT_TITLES
                        and title!="肉食支援" and tgt["type"]!="eat"):return False
                if legacy_wait and bootstrap and not trip_step and not can_guard and not bootstrap_step and tgt["type"]!="thermal_comfort":return False
                if legacy_wait and tend and title!="就地摘果" and not trip_step and not can_guard and not cold and b["hunger"]>.20*b["hunger_max"] and tgt["type"]!="refuel":
                    return False
                if legacy_wait and not (pond_step or title=="肉食支援" or (on_hunt and title in HUNT_TITLES) or (on_trip and trip_step) or (can_guard and title=="护卫备战") or warming or (bootstrap and bootstrap_step) or (tend and tgt["type"]=="refuel") or tgt["type"] in {"eat","thermal_comfort"} or
                        tgt["type"]=="inventory" and tgt.get("prefab") in SAFE_FOOD_PREFABS
                        or tgt["type"]=="explore" and (self.search_count==0 or title=="黄昏找肉")):
                    return False
                if patch["tasks"][0]["title"]=="家园物资交接":
                    self.cargo_after=now+12
                if patch["tasks"][0]["title"]=="顺路补库存":
                    self.stock_after=now+20
                if tgt.get("recipe_id")=="torch":
                    self.light_after=now+12
                if tgt["type"]=="refuel" and getattr(client,"pit_guard",{}).get(tgt["building_id"],0)>now:return False
                if tgt["type"] in ("structure","set_home","cook_meal","refuel"):
                    # A stale or rejected board needs another observation, not a flood of retries.
                    self.build_after=now+12
                claim=None
                if tgt["type"]=="inventory" and hasattr(client,"picks"):
                    near=[i for i in r["observation"].get("nearby",[]) if i.get("product")==tgt["prefab"]]
                    if near:
                        claim=tgt.get("pickup_guid") or min(near,key=lambda i:i["distance"]).get("guid")
                        client.picks={k:v for k,v in client.picks.items() if v[1]>now}
                        if claim and claim in client.picks and client.picks[claim][0]!=self.slot:return True
                result = await client.rpc(
                    "submit_task_board",
                    board={"assignments": {self.slot: patch}},
                    versions={self.slot: r["version"]},
                )
                if result.get("accepted"):
                    if protected and waiting:
                        client.versions.pop(self.slot,None)
                    if tgt.get("type")=="structure" and tgt.get("prefab")=="campfire":
                        self.cook_fire_until=now+180
                        self.fire_check_until=now+15
                    elif tgt.get("type")=="eat":
                        self.fire_check_until=0
                    if title=="肉食支援" and tgt["type"] in ("inventory","move_to"):
                        self.last_food_leg=(tgt,now+20)
                        if waiting and hasattr(client,"versions"):client.versions.pop(self.slot,None)
                    if assigned:
                        if waiting:client.versions.pop(self.slot,None)
                        if replacing==self.gather.active:self.gather.active=None
                    if pond_step:
                        client.ponds.accepted(self.slot, patch["tasks"][0])
                        if waiting and hasattr(client,"versions"):client.versions.pop(self.slot,None)
                    if tgt["type"]=="refuel":client.pit_guard={tgt["building_id"]:now+6}
                    if title in ("肉食支援","沿途补料","个人照明","营地照明"):
                        print("local20",self.slot,title,tgt["type"],tgt.get("prefab","-"),flush=True)
                    if title=="回收遗物" and hasattr(client,"salvage"):
                        client.salvage.accepted(self.slot,tgt)
                        import logging
                        logging.getLogger("buddy.game_voice").info("recover %s %s %s", self.slot,tgt["type"],tgt.get("prefab","-"))
                    if title=="矿区连采":
                        getattr(client,"quarries",{}).get(self.slot,client.quarry).accepted(r,tgt)
                    if title in ("首金协作","矿区连采","回收遗物","额外储粮"):
                        print("local19",self.slot,title,tgt["type"],tgt.get("prefab","-"),flush=True)
                    if trip_step:
                        self.trip_after=now+(6 if title=="营地换料" else 1)
                        if tgt["type"]=="explore":self.scouts=getattr(self,"scouts",0)+1
                    if title in HUNT_TITLES:
                        if title=="补野炊材料":
                            self.resupply_after=now+4
                        if title=="核实猎场" and r.get("review_reason")=="search_or_prerequisite_blocked":
                            self.hunt_detours=[t for t in getattr(self,"hunt_detours",()) if 0<=now-t<=90]+[now]
                            self.hunt_retry_at=now+(90 if len(self.hunt_detours)>=3 else 5)
                            self.hunt_steps=[(until,p) for until,p in getattr(self,"hunt_steps",[]) if until>now]
                            origin = dict(r["observation"]["buddy"].get("position") or {})
                            self.hunt_steps.extend([(now+90,tgt),(now+90,origin)])
                        print("hunt",self.slot,title,tgt["type"],tgt.get("prefab","-"),flush=True)
                        self.hunt_after=now+(4 if title=="外出找猎场" else 2)
                        if title=="外出找猎场":self.hunt_trips+=1
                        if title=="近猎野兔":self.hunted_rabbits.add(tgt["target_guid"])
                    if title=="帐篷休息":
                        self.accepted_rest(r,now)
                    if title=="搭建帐篷":self.guard_after=now+15
                    if title.startswith("常驻"):
                        if tgt["type"]=="explore":self.routine_turn+=1
                        self.routine_after=now+1
                        print("routine",self.slot,title,tgt.get("prefab","-"),flush=True)
                    if title=="护卫备战":self.guard_after=now+1
                    if waiting and (title in {"护卫备战","黄昏找肉"} or title in HUNT_TITLES) and hasattr(client,"versions"):
                        client.versions.pop(self.slot,None)
                    if title=="就近取暖":self.warm_after=now+(2 if tgt["type"]=="inventory" else 8)
                    if legacy_wait and bootstrap:self.local_after=now+5
                    if patch["tasks"][0]["title"]=="建家备料":
                        self.start_after=now+3
                        if tgt["type"]=="explore" or tgt.get("allow_search"):
                            self.start_searches=getattr(self,"start_searches",0)+1
                    if patch["tasks"][0]["title"]=="备火把材料":
                        self.kit_after=now+1.5
                        if tgt.get("allow_search"):
                            self.kit_attempts=getattr(self,"kit_attempts",0)+1
                    if claim:client.picks[claim]=(self.slot,now+8)
                    task = patch["tasks"][0]
                    self.owned = {task["id"]}
                    if tgt["type"]=="structure" and tgt.get("prefab")=="cookpot":
                        self.placed_pot=task["id"]
                    if tgt["type"]=="cook_meal":
                        self.placed_pot=None
                    self.deferred = False
                    self.cooldown = now + (0.4 if title.startswith("常驻") else 1.5)
                    if task["target"]["type"] == "farm_plot":
                        self.farm_backoff={k:v for k,v in self.farm_backoff.items() if v>now}
                        self.farm_backoff[tgt["plot_id"]]=now+15
                    if (not trip_step and task["target"]["type"]=="explore") or task["title"]=="远处找口粮":
                        if task["title"]=="远处找口粮":
                            self.last_food_search=tgt["prefab"]
                        if tgt["type"]=="explore" and r["observation"]["world"].get("phase")=="dusk":
                            self.dusk_food_day=r["observation"]["world"].get("day")
                        self.search_at = now + 24
                        self.search_count+=1
                    self.wake = False
                    print(
                        "forage",self.slot,
                        task["target"]["type"],
                        task["target"].get("prefab",tgt.get("plot_id","")),
                        flush=True,
                    )
                    return True
        except BoardCapacityError:
            # Leave a full live board to the planner. No 15-second meal blackout.
            return False
        except (RuntimeError, ValueError, KeyError, TypeError, TimeoutError) as exc:
            self.cooldown = now + 15
            msg = _sanitize_exc_msg(exc)
            import logging
            logging.getLogger('buddy.game_voice').info('deferred %s %s %.90s', self.slot, type(exc).__name__,msg)
            if msg:
                print("forage deferred", type(exc).__name__, msg, flush=True)
            else:
                print("forage deferred", type(exc).__name__, flush=True)
        if (bulk and not r.get("active_task_id") and now>=getattr(self,"idle_log_after",0)):
            self.idle_log_after=now+15
            prior=(r.get("current_task_board") or {}).get("tasks") or []
            import logging
            obs=r["observation"]
            logging.getLogger('buddy.game_voice').info(
                "idle %s review=%s waiting=%s live=%s danger=%s action=%s hung=%s inbag=%s cooldown=%s",
                self.slot,r.get("review_reason"),bool(waiting),bool(r.get("active_task_id")),
                bool(danger(obs)),(obs.get("action") or {}).get("op"),self.hungry,
                [i.get("prefab") for i in obs.get("foods") or []][:6],round(max(0,self.cooldown-now)))
            print("idle_check",self.slot,r.get("review_reason"),"pending" if waiting else "local",
                  [(t.get("status"),t.get("blocked_reason"),(t.get("target") or {}).get("type")) for t in prior[:4]],
                  "queue",self.gather.queue,"offer",self.slot in getattr(client,"offers",{}),flush=True)
        owned = [
            t
            for t in (r.get("current_task_board") or {}).get("tasks", [])
            if t["id"] in self.owned
        ]
        if (
            owned
            and (self.hungry or any(t.get("title")=="备火把材料" or t.get("target",{}).get("recipe_id")=="torch" for t in owned))
            and not danger(r["observation"])
            and now >= self.voice_until
            and r.get("review_reason") not in DUE
            and ((r["observation"].get("world") or {}).get("phase") == "day"
                 or ((r["observation"].get("world") or {}).get("phase") == "dusk"
                     and any(t.get("title")=="备火把材料" for t in owned)))
            and (
                any(t["status"] in BUSY for t in owned)
                or (now < self.cooldown and any(t["status"] == "done" for t in owned))
            )
        ):
            # Let the executor finish this one short operation before planning fresh work.
            return True
        # An unchanged idle board normally sleeps indefinitely. Wake the planner once
        # on crossing 50%, daylight, or recovery from threat, not every 0.2 s poll.
        if (
            self.wake
            and now >= max(self.dodge_until, self.voice_until)
            and not r.get("active_task_id")
            and not danger(r["observation"])
            and not self.owned.intersection(
                t["id"]
                for t in (r.get("current_task_board") or {}).get("tasks", [])
                if t.get("status") in BUSY
            )
        ):
            self.wake = False
            client.handled.pop(self.slot, None)
            client.finished.pop(self.slot, None)
            r["review_reason"] = ("vitals_low_"+ "_".join(sorted(self.alerts))) if self.alerts else "hunger_low_find_safe_food_when_lit"
        return False


def loose_mineral(offer):
    if not offer or offer[0] not in ("首金协作","矿区连采"):
        return False
    t=offer[1]
    return (t.get("type")=="inventory" and t.get("prefab") in {"goldnugget","rocks","flint"}
            and t.get("source_prefabs")==[t["prefab"]] and not t.get("allow_search",True))


def survival_step(row,slot,restricted):
    """Materialize a single time-sensitive offer after a fresh snapshot."""
    from team_capabilities.survival.buddy_light20 import light_step
    o=row.get("observation") or {}
    b=o.get("buddy") or {}; w=o.get("world") or {}
    c=row.get("interaction") or {};board=row.get("current_task_board") or {}
    if (row.get("active_task_id") or row.get("paused") or not row.get("ready")
            or not c.get("enabled") or c.get("messages") or c.get("instruction")
            or not spectator(row) or not survival_goal(row) or board.get("residence_constraint")
            or danger(o) or not o.get("bound") or b.get("dead")
            or (o.get("action") or {}).get("status")=="running"
            or any(t.get("status") not in ("done","failed","expired") for t in board.get("tasks") or [])):
        return
    options=row.get("_urgent_offers") or {}
    fire=options.get("营地照明")
    food=options.get("肉食支援")
    lamp=light_step(row,slot,restricted)
    night=w.get("phase")=="night" or w.get("phase")=="dusk" and (w.get("seconds_until_next_phase") or 0)<50
    urgent=b.get('hunger',0)<=.25*b.get('hunger_max',1)
    choices=[]
    if night:
        if fire and fire["type"] in ("refuel","structure"):choices.append(("营地照明",fire))
        if lamp and (lamp.get("prefab")=="torch" or lamp["type"] in ("return_home","move_to")):
            choices.append(("个人照明",lamp))
    if not night and .15*b.get("hunger_max",1)<b.get("hunger",0)<=.55*b.get("hunger_max",1):
        from team_capabilities.camp.buddy_camp import menu
        dish=menu(o,[]).get("可做")
        own=((row.get("household") or {}).get("members") or {}).get(slot) or {}
        if (dish and own.get("verified") and "cook_meal" not in restricted
                and not any((own.get("reserved") or {}).get(p) for p in dish["ingredients"])
                and not any(j.get("kind")=="cook_meal" for m in row["household"]["members"].values()
                            for j in m.get("jobs") or ())
                and any(v.get("id")==dish["building_id"] and v.get("arrived")
                        for v in (o.get("places") or {}).get("buildings") or ())):
            choices.append(("营地备餐",dish))
    if urgent and choose(o,[],False,allow_forage=False):
        if not choices:return
    if food and food.get("type")=="eat":choices.append(("肉食支援",food))
    from team_capabilities.runtime.buddy_config import is_wendy_host
    solo_host = is_wendy_host(row,slot) and set((row.get("household") or {}).get("members") or {})=={slot}
    if not night and b.get("hunger",0)<=(START if solo_host else .45)*b.get("hunger_max",1):
        from team_capabilities.survival.buddy_ration20 import cooking_step
        choices.append(("肉食支援",cooking_step(row,slot,restricted)))
    if not night and food and food.get("type") in ("move_to","inventory"):
        choices.append(("肉食支援",food))
    if not urgent or night:
        choices.append(("营地照明",fire))
    # light_step already limits hungry searches to the last missing ingredient.
    choices.append(("个人照明",lamp))
    if not urgent or night:choices.append(("肉食支援",food))
    for label,t in choices:
        if not t or t.get("type") in restricted:continue
        if t.get("type")=="structure" and "place" in restricted:continue
        if t.get("type")=="inventory" and ("craft" if t.get("recipe_id") else "collect") in restricted:continue
        if t.get("prefab") in (row.get("unsafe_products") or ()) and t.get("type")=="inventory" and not t.get("recipe_id"):continue
        if any(j.get("target")==t and j.get("status") in ("failed","expired") for j in board.get("tasks") or []):continue
        return label,t


def review_cooldown(row,record,now):
    from team_capabilities.expedition.buddy_gather import safe_window
    if not record or record[0]!=row.get("intent_version") or now>=record[1]:return False
    c=row.get("interaction") or {}
    o=row.get("observation") or {}
    return bool(o.get("buddy") and survival_goal(row) and not c.get("instruction") and not danger(o)
                and safe_window(row) and light(o) and row.get("review_reason") in
                (None,"","all_tasks_completed","no_actionable_tasks","only_scheduled_tasks"))


def local_work_in_progress(row,actor,now):
    """Keep the shared model idle while a companion can finish its current job."""
    control=row.get("interaction") or {}
    if (not control.get("enabled") or control.get("mode")!="autonomous"
            or control.get("instruction") or control.get("messages")
            or row.get("review_reason") not in (None,"","all_tasks_completed","no_actionable_tasks","only_scheduled_tasks")):
        return False
    o=row.get("observation") or {}
    if not o.get("buddy") or danger(o) or (o.get("buddy") or {}).get("dead"):return False
    tasks=(row.get("current_task_board") or {}).get("tasks") or []
    if any(t.get("status")=="blocked" for t in tasks):return False
    if row.get("active_task_id") or (o.get("action") or {}).get("status")=="running":return True
    for task in tasks:
        kind=(task.get("target") or {}).get("type")
        if kind not in {"inventory","explore","eat","move_to","return_home","give_buddy","structure","refuel","attack"}:continue
        if task.get("status") in BUSY:return True
        if task.get("id") in actor.owned and task.get("status")=="done" and now<actor.cooldown:return True
    return False


def expedition_orders(client,rows,external,restricted,busy):
    """Reserve safe recovery before mining. Keep everyone's observations for route planning."""
    from team_capabilities.perception.buddy_household import team_world
    from team_capabilities.camp.buddy_camp_dispatch import SLOTS
    from team_capabilities.runtime.buddy_config import is_wendy_host
    squad=set(rows)==SLOTS and client.local_routines
    solo=(set(rows)=={"buddy1"} and is_wendy_host(rows["buddy1"],"buddy1")
          and getattr(client,"local_routines",False))
    views={k:expedition_view(r,k) if squad and k not in external else r for k,r in rows.items()}
    excluded=set(external)|set(busy)|set(client.urgent_offers)
    for k,r in rows.items():
        if r.get("review_reason") in DUE or (r.get("interaction") or {}).get("messages"):
            excluded.add(k)
    orders={}
    for source,label in ((client.salvage,"回收遗物"),(client.first_gold,"首金协作")):
        try:
            if source is client.salvage:
                # Track deaths even if no actor can leave camp this tick.
                targets=source.update(views,excluded)
                for slot,r in rows.items():
                    has_pick_drop=source.has_recoverable(slot,("pickaxe","goldenpickaxe")) is True
                    r["_salvage_pickaxe"]=has_pick_drop
                    if slot in views and views[slot] is not r:
                        views[slot]["_salvage_pickaxe"]=has_pick_drop
            else:
                if not team_world(r.get("observation") or {} for r in rows.values()):
                    continue
                if solo:
                    from team_capabilities.expedition.buddy_quarry import LABEL
                    from team_capabilities.camp.solo_kitchen import reserves_turn
                    nursery=getattr(getattr(client,"camp",None),"nursery",None)
                    if nursery:nursery.observe(rows["buddy1"]["observation"])
                    if getattr(client,"camp",None) and reserves_turn(
                            rows["buddy1"],restricted.get("buddy1",()),client.camp.projects.shift,nursery):
                        # Remember ore even when the builder is busy. Its next trip
                        # must not displace a ready meal at the camp.
                        client.quarries["buddy1"].offer(views,{"buddy1"},restricted,"buddy1")
                        continue
                    # Same native mining contract, without team handoffs or cancelling ongoing work.
                    trip=client.quarries["buddy1"].offer(views,excluded,restricted,"buddy1")
                    if trip:
                        orders["buddy1"]=(LABEL,trip)
                    continue
                if squad and hasattr(client,"quarry"):
                    from team_capabilities.expedition.buddy_quarry import LABEL, MINER
                    projects=getattr(getattr(client,"camp",None),"projects",None)
                    if projects and projects.shift.charcoal_stage(views.get(MINER) or {},time.monotonic()):
                        excluded.add(MINER)
                    try:
                        from team_capabilities.execution.team_orders import select_miner
                        miner=select_miner(views,excluded)
                        if miner is None:
                            trip=None
                        elif miner==MINER:
                            trip=client.quarry.offer(views,excluded,restricted)
                        else:
                            trip=client.quarries[miner].offer(views,excluded,restricted,miner)
                    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
                        print("dispatch skipped",LABEL,type(exc).__name__,flush=True)
                        trip=None
                    if trip:
                        orders[miner]=(LABEL,trip)
                        excluded.add(miner)
                # Declining a delivery must not disable independent mining.
                if squad:
                    from team_capabilities.combat.buddy_hunts import science_deferral
                    declined={k for k,r in rows.items() if r.get("_independent_cook") and science_deferral(r)}
                    for actor in declined:
                        if (orders.get(actor) or (None,{}))[1].get("type")=="return_home":
                            del orders[actor]
                    targets=source.update(views,excluded|declined,restricted)
                else:
                    targets=source.update(views,excluded,None)
                if squad and any(label=="矿区连采" and order["type"]!="return_home" for label,order in orders.values()):
                    # FirstGold still learns sightings, but cannot launch a second
                    # expedition while the miner's new order awaits acceptance.
                    targets={k:v for k,v in targets.items() if v["type"] in ("return_home","give_buddy")
                             or v.get("pickup_guid")}
            for who,target in targets.items():
                if who in excluded or who not in rows:continue
                orders[who]=(label,target)
                excluded.add(who)
        except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
            print("dispatch skipped",label,type(exc).__name__,flush=True)
    return orders


def pond_gift(rows,src,target):
    """A local tackle handoff must be possible right now, including for the camp manager."""
    from team_capabilities.combat.buddy_hunts import dist
    dst=target.get("target_buddy_id")
    if (src==dst or dst not in rows or src not in rows or target.get("type")!="give_buddy"
            or target.get("prefab") not in ("silk","twigs","fishingrod")):return False
    a,b=(rows[k].get("observation") or {} for k in (src,dst))
    world=(a.get("world") or {}).get("world_id")
    if not world or world!=(b.get("world") or {}).get("world_id"):return False
    for k,o in ((src,a),(dst,b)):
        r=rows[k]
        actor=o.get("buddy") or {}
        ctrl=r.get("interaction") or {}
        if (not r.get("ready") or r.get("paused") or r.get("active_task_id") or not o.get("bound")
                or actor.get("dead") or danger(o) or ctrl.get("messages") or ctrl.get("instruction")
                or not spectator(r) or not survival_goal(r)
                or (o.get("action") or {}).get("status")=="running"):return False
        if on_duty(r,k):
            home=(o.get("places") or {}).get("home") or r.get("camp_portal")
            if dist(home,actor.get("position"))>12:return False
    return dist(a["buddy"].get("position"),b["buddy"].get("position"))<=3


def plan_camp_and_pond(client,rows,now,restricted,busy,*,cfg=None,handoff_only=frozenset()):
    """One snapshot, one task per actor. Reserve both ends of a native give."""
    from team_capabilities.perception.buddy_household import ACTIVE
    from team_capabilities.expedition.buddy_ponds import rod_reserve_by_slot
    client.pond_offers={}
    client.pond_receivers=set()
    blocked=set(busy)|set(client.offers)|set(client.urgent_offers)
    for k,r in rows.items():
        r.pop("_guard_needs_meat",None)
        r.pop("_hunt_reserved",None)
        if (r.get("interaction") or {}).get("messages"):
            blocked.add(k)
        for task in (r.get("current_task_board") or {}).get("tasks") or ():
            t=task.get("target") or {}
            dst=t.get("target_buddy_id")
            if (task.get("id","").startswith(PREFIX) and task.get("title") in POND_TITLES and t.get("type")=="give_buddy" and dst in rows
                    and task.get("status") in ACTIVE and dst not in blocked
                    and pond_gift_in_progress(r,rows[dst])):
                client.pond_receivers.add(dst)
    blocked.update(client.pond_receivers)
    try:
        reserve=rod_reserve_by_slot(rows,restricted)
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
        print("dispatch skipped","rod reserve",type(exc).__name__,flush=True)
        reserve={}
    for k,r in rows.items():
        r["_reserve_rod_silk"]=reserve.get(k,{})
    planned=False
    def fishing(occupied):
        nonlocal planned
        # CampDispatch has now validated the world and assigned squad flags.
        from team_capabilities.combat.buddy_hunts import quarry_pair
        quarry_pair(rows)
        planned=True
        limits=dict(restricted)
        if client.camp.enabled and "buddy2" in rows and on_duty(rows["buddy2"],"buddy2"):
            limits["buddy2"]=set(limits.get("buddy2",()))|{"pond_fish"}
        held=set(occupied)|blocked|handoff_only
        if client.ponds.water.active and "buddy2" not in blocked|handoff_only:
            # A continuing water trip is reserved for this scheduler alone.
            held.discard("buddy2")
        try:
            orders=client.ponds.orders(rows,now,limits,held)
            for src,order in orders.items():
                if src not in rows or src in held:continue
                target=order[1]
                if target["type"]=="give_buddy":
                    dst=target.get("target_buddy_id")
                    if dst in held or not pond_gift(rows,src,target):continue
                    client.pond_receivers.add(dst)
                    held.add(dst)
                client.pond_offers[src]=order
                held.add(src)
        except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
            print("dispatch skipped","pond",type(exc).__name__,flush=True)
        reserved=set(client.pond_offers)|client.pond_receivers
        # While a rod is unavailable, preserve Wendy's next verified hunting
        # step before generic building errands. Never reserve the camp miner.
        w=rows.get("buddy1")
        actor=getattr(client,"local_actors",{}).get("buddy1")
        if (w and (w.get("_guard_needs_meat") or w.get("_quarry_hunt")) and actor and "buddy1" not in held
                and w["observation"]["buddy"].get("prefab")=="wendy"
                and now>=max(actor.hunt_after,actor.voice_until,actor.cooldown,actor.dodge_until)
                and w.get("review_reason") not in DUE
                and not danger(w["observation"])
                and not any(t.get("status") not in ("done","expired","failed","cancelled")
                            for t in (w.get("current_task_board") or {}).get("tasks") or ())):
            from team_capabilities.combat.buddy_hunts import route
            denied=limits.get("buddy1",())
            if (sister_window(w) or field_food(w,"buddy1",denied)
                    or route(w,"buddy1",denied,returned=actor.returned_food,attempt=actor.hunt_trips)):
                w["_hunt_reserved"]=True
                reserved.add("buddy1")
        return reserved
    try:
        camp_busy=blocked|({"buddy2"} if client.ponds.water.active else set())
        for slot,row in rows.items():
            offer=client.offers.get(slot)
            row["_quarry_pending"]=bool(offer and offer[0]=="矿区连采" and offer[1]["type"]!="return_home")
        host_camp = ((cfg or {}).get("solo_wendy") or (cfg or {}).get("duo_wendy"))
        if isinstance(client.camp,CampDispatch):
            client.camp.solo_quarry=(client.quarries["buddy1"] if host_camp and getattr(client,"local_routines",False) else None)
        # A connected planner owns ignition even between calls. Keep local
        # emergency/recovery work, but never race its decision to start a fire.
        if getattr(client, "external_backend", None) is not None or getattr(client, "companion_model", None) is not None:
            cfg = dict(cfg or {}, _ai_ignition=True)
        client.camp.plan(rows,now,restricted,camp_busy,after_science=fishing,cfg=cfg,handoff_only=handoff_only)
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
        client.camp=CampDispatch(getattr(client,"goal_journal",None))
        print("dispatch skipped","camp",type(exc).__name__,flush=True)
    if not planned:
        fishing(blocked|set(client.camp.orders)|client.camp.receivers)


def pond_gift_in_progress(sender,receiver):
    from team_capabilities.combat.buddy_hunts import dist
    src,dst=(row.get("observation") or {} for row in (sender,receiver))
    world=(src.get("world") or {}).get("world_id")
    if not world or world!=(dst.get("world") or {}).get("world_id"):return False
    if dist((src.get("buddy") or {}).get("position"),(dst.get("buddy") or {}).get("position"))>3:return False
    for r in (sender,receiver):
        o=r.get("observation") or {}
        b=o.get("buddy") or {}
        ctrl=r.get("interaction") or {}
        if (r.get("paused") or not spectator(r) or not survival_goal(r)
                or not o.get("bound") or b.get("dead") or not ctrl.get("enabled") or ctrl.get("instruction")
                or ctrl.get("messages") or danger(o) or not b.get("hunger_max")
                or b.get("hunger",0)<=START*b["hunger_max"]):return False
    return True


def install(*, persist_goals=False):
    """Legacy embedders only. Normal startup passes a per-session client."""
    from mcp_agent import planning_client as pc
    from team_capabilities.execution.fern_client import with_foraging
    pc.PlanningClient = with_foraging(pc.PlanningClient, persist_goals=persist_goals)
