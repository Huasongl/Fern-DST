"""Local work on observed camp plots, saplings and winter supplies. No travel orders."""
from team_capabilities.camp.buddy_camp_steward import MANAGER, WOODCUTTER, _allowed, _home, _idle, _site_gather, local_target
from team_capabilities.food.buddy_fields import CROPS, SEASONS, SEEDS, field_plan
from team_capabilities.camp.buddy_foundation import _distance, _point
from team_capabilities.perception.buddy_household import ACTIVE, _counts, _edible, _qty, _valid, team_world
from team_capabilities.survival.buddy_sanity_health import _is_food_stale_or_spoiled
from team_capabilities.camp.buddy_stockpile import supplies_chest
from team_capabilities.food.buddy_transplant_planner import DUG_ITEM_PREFABS, evaluate_transplant_plan
from executor.companion_tasks import FERTILIZER_ORDER
from team_capabilities.camp.production_rules import WINTER_FUEL_PER_BUDDY, is_winter_prep


def _early_farmer(row):
    return row.get("_independent_cook") and row["observation"]["buddy"].get("prefab") == "wickerbottom"


def _can_work(row, slot, world):
    early = _early_farmer(row)
    if not _idle(row, slot, world, local_farm=early) or row.get("is_self"):
        return False
    o = row["observation"]
    b, w = o["buddy"], o["world"]
    if (o.get("is_self") or (_qty(w.get("day")) < 4 and not _early_farmer(row)) or w.get("phase") != "day"
            or w.get("season") not in SEASONS or (w.get("seconds_until_next_phase") or 0) < 45
            or _distance(b["position"], _home(row)) > 12
            or not _valid(b.get("hunger_max")) or b["hunger_max"] <= 0
            or b.get("hunger", 0) < (.35 if early else .60) * b["hunger_max"]
            or (o.get("farm") or {}).get("hazardous_weed")
            or ((o.get("action") or {}).get("op") in ("withdraw", "deposit") and
                (o.get("action") or {}).get("status") not in ("completed", "failed"))):
        return False
    hh = row["household"]
    alert = (hh.get("alerts") or {}).get(slot)
    if alert and not (early and alert == "先解决口粮"):
        return False
    return not any(
        slot in (t.get("sender"), t.get("recipient")) for t in hh.get("transfers") or ())


def _start_plot(row, opt, fixtures):
    """Only an observed native drill site and a carried drill can start the first plot."""
    o, hh = row["observation"], row["household"]
    b, w, f = o["buddy"], o["world"], o["farm"]
    left = w.get("remaining_days_in_season")
    if ((w["day"] < 7 and not _early_farmer(row)) or w["season"] not in ("spring","autumn") or not _valid(left)
            or left <= 3 or is_winter_prep(w) or (hh.get("alerts") and not _early_farmer(row))
            or not 4 <= _distance(_home(row),opt) <= 10
            or f.get("fields") != 0 or f.get("has_field") or f.get("plants")
            or f.get("site_blocked") or f.get("plowing") is not False):
        return False
    buildings = {p.get("prefab") for p in fixtures if _distance(p,_home(row)) <= 14}
    if not _early_farmer(row) and not {"firepit","cookpot"} <= buildings:
        return False
    member = hh["members"][MANAGER]
    bag = _counts(b.get("inventory")) - _counts(member.get("reserved"))
    if not bag["farm_plow_item"] or (not _early_farmer(row) and not member.get("available",{}).get("farm_plow_item")):
        return False
    if sum(bag[seed] for seed, crop in SEEDS.items()
           if seed=="seeds" or SEASONS[w["season"]] in CROPS[crop][0]) < (1 if _early_farmer(row) else 4):
        return False
    if not _early_farmer(row):
        for food in o.get("foods") or ():
            if _is_food_stale_or_spoiled(food):
                bag.pop(food.get("prefab"), None)
        food_points = sum(bag[k]*v for k,v in _edible(o,bag).items())
        if food_points < 25 or b.get("hunger",0) < .75*b["hunger_max"]:
            return False
    return not any((t.get("target") or {}).get("plot_id","").startswith("plow_")
                   for t in (row.get("current_task_board") or {}).get("tasks") or ())


def _field(row, bank_busy, fixtures):
    o = row["observation"]
    farm = o.get("farm") or {}
    if (o["buddy"].get("prefab") not in ("wilson", "wickerbottom")
            or not farm.get("near_home") or "farm_plot" not in (o.get("capabilities") or ())
            or farm.get("plowing")):
        return
    # Never expand into a second field in a local dispatch. Reserve expansion
    # for the strategic planner, which sees the rest of the team.
    plan = field_plan(o, {})
    target = plan.get("下一步") or {}
    world = o["world"]
    left = world.get("remaining_days_in_season")
    last_days = world["season"] == "autumn" and _valid(left) and left <= 2
    if target.get("type") == "equip" and _early_farmer(row) and world.get("phase")=="day":
        return target
    if target.get("type") == "farm_plot":
        opt = next((v for v in farm.get("options") or () if v.get("id") == target["plot_id"]), {})
        action = opt.get("action")
        if action == "farm_plow" and _start_plot(row,opt,fixtures):
            return target
        if action in ("farm_pick", "farm_split", "farm_gather", "farm_feed",
                      "farm_weed", "farm_level", "farm_tend", "farm_water", "farm_fill"):
            return target
        if not last_days and action in ("farm_sow", "farm_till") and farm.get("fields", 0):
            return target
    if _early_farmer(row) and not last_days and plan.get("种子交接",{}).get("type")!="withdraw":
        from team_capabilities.food.seed_breeding import prepare
        target = prepare(row, fixtures, _home(row))
        if target:
            return target
    # A verified actor-owned seed bin is the only permitted source/sink.
    # The plan checks that contents are complete and contain seeds exclusively.
    transfer = plan.get("种子交接")
    if (not bank_busy and transfer and (not last_days or transfer["type"] == "deposit")
            and farm.get("has_seed_bin") is True and _qty(farm.get("seed_bin"))):
        chest = next((c for c in o.get("containers") or () if c.get("guid") == farm["seed_bin"]), {})
        if _distance(chest, o["buddy"]["position"]) <= 8:
            return transfer


def _nursery(row, fixtures):
    o = row["observation"]
    world = o["world"]
    left = world.get("remaining_days_in_season")
    if world["season"] == "winter" or world["season"] == "autumn" and _valid(left) and left <= 2:
        return
    home = _home(row)
    member = row["household"]["members"][WOODCUTTER]
    inv = _counts(o["buddy"].get("inventory"))
    free = inv & _counts(member.get("available"))
    # The executor picks the nearest barren plant and its first usable fertilizer.
    # Match the same selection instead of silently substituting a remote plant.
    barren = (o.get("camp_work") or {}).get("barren_plants") or []
    fert = next((p for p in FERTILIZER_ORDER if inv[p]), None)
    needs = {}
    if barren and (not fert or free[fert]):
        plant = min(barren, key=lambda v: v.get("distance", 99))
        name = plant.get("prefab")
        if (_qty(plant.get("guid")) and _distance(plant, home) <= 12
                and _distance(plant, o["buddy"]["position"]) <= 18
                and name in ("grass", "berrybush", "berrybush2", "berrybush_juicy")):
            needs["grass" if name == "grass" else "berrybush"] = 1
    # Shared gardens are placed by the native square-batch scheduler.
    carrying = {} if row.get("_independent_cook") else {k:free[k] for k in DUG_ITEM_PREFABS if free[k]}
    if not carrying and not needs:
        return
    # Do not spend ingredients reserved by a hand-off, and avoid evaluating
    # hundreds of tree-planting candidates in the camp dispatch hot path.
    if needs and fert:
        carrying[fert] = 1
    view = dict(o, buddy=dict(o["buddy"], inventory=carrying))
    obstacles = [(v["x"], v["z"], 2.1) for v in (*barren, *(o.get("work_targets") or ()))
                 if _point(v) and v.get("prefab") in ("grass","sapling","berrybush","berrybush2","berrybush_juicy")]
    tasks = (row.get("current_task_board") or {}).get("tasks") or ()
    for task in tasks:
        target = task.get("target") or {}
        if target.get("type") == "deploy" and _point(target):
            obstacles.append((target["x"], target["z"], 2.1))
    plan = evaluate_transplant_plan(view, camp_anchor=home, camp_fixtures=fixtures, team_size=4,
                                    unfertilized_counts=needs, hazard_zones=obstacles, local_only=True)
    if plan["stage"] == "fertilize_planted":
        return dict(type="fertilize", count=1)
    if (needs and not fert and plan["stage"] in ("complete","need_shovel","dig_wild")
            and len(o["buddy"].get("items") or ()) < 12):
        # No trip to a herd. An unclaimed, reachable local pickup is enough.
        return _site_gather(row, dict.fromkeys(FERTILIZER_ORDER, 1))
    if plan["stage"] != "plant_carried":
        return
    for proposal in plan["recommended_actions"]:
        spot = proposal.get("position")
        if (proposal.get("kind") == "plant" and _point(spot)
                and (world["season"] != "summer" or proposal.get("covered_by_firesuppressor"))):
            # Native deploy tries the exact center, then first offset at 2.5.
            # Radius 2 keeps placement inside the validated safe spot.
            return dict(type="deploy", prefab=proposal["prefab"], count=1, radius=2, **spot)


def _reserves(row):
    o = row["observation"]
    if not is_winter_prep(o["world"]) or len(o["buddy"].get("items") or ()) >= 12:
        return
    hh = row["household"]
    stock = _counts(hh.get("stock"))
    chest = supplies_chest(o)
    if chest:
        for v in chest["items"]:
            stock[v["prefab"]] += v["count"]
    people = sum(1 for m in hh["members"].values() if m.get("verified"))
    # Crop stock is for the non-meat eaters. Never consume seeds here.
    needs = {}
    if sum(stock[p] for p in ("carrot","berries","berries_juicy")) < 4 * max(1, people-1):
        needs.update(carrot=6, berries=6, berries_juicy=6)
    for p in ("log","cutgrass","twigs"):
        if stock[p] < people * WINTER_FUEL_PER_BUDDY[p]:
            needs[p] = WINTER_FUEL_PER_BUDDY[p]
    return _site_gather(row, needs)


def agriculture_orders(rows, restricted, busy=()):
    """Propose at most one locally executable task per idle camp worker."""
    if set(rows) != {"buddy1","buddy2","buddy3","buddy4"}:
        return {}
    world = team_world(r.get("observation") or {} for r in rows.values())
    if not world:
        return {}
    fixtures = [p for r in rows.values() for o in (r.get("observation") or {},)
                if (o.get("world") or {}).get("world_id")==world and not (o.get("buddy") or {}).get("dead")
                for p in (o.get("places") or {}).get("buildings") or ()
                if p.get("status")=="observed" and _point(p)]
    orders = {}
    blocked = set(busy)
    bank_busy = False
    for r in rows.values():
        for t in (r.get("current_task_board") or {}).get("tasks") or ():
            if t.get("status") not in ACTIVE:
                continue
            target = t.get("target") or {}
            if target.get("type") in ("deposit","withdraw"):
                bank_busy = True
            if target.get("type") == "give_buddy":
                blocked.add(target.get("target_buddy_id"))
    for slot in (MANAGER, WOODCUTTER):
        row = rows[slot]
        if slot in blocked or not _can_work(row, slot, world):
            continue
        if not _early_farmer(row) and not any(p.get("prefab") in ("researchlab","researchlab2")
                   and _distance(p,_home(row)) <= 14 for p in fixtures):
            continue
        if slot == MANAGER:
            target = _field(row, bank_busy, fixtures)
            if not target and _early_farmer(row):
                from team_capabilities.food.buddy_fields import SOURCES
                tile = ((row["observation"].get("farm") or {}).get("tile") or {})
                needs = {}
                for sources,have,need in zip(SOURCES,tile.get("nutrients") or (),tile.get("demand") or ()):
                    if have<need:
                        needs.update({item:1 for item in sources})
                needs.update(potato_seeds=8,tomato_seeds=8,seeds=12,cutreeds=16,glommerfuel=3)
                target = _site_gather(row, needs)
        elif row["observation"]["buddy"].get("prefab") == "winona":
            target = _reserves(row) or _nursery(row, fixtures)
        else:
            continue
        if target and local_target(row,target) and _allowed(row,target,restricted.get(slot,())):
            orders[slot] = target
    return orders
