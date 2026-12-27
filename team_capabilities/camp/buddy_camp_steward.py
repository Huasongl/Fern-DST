"""Day-three camp handover. Return one native target per available actor."""
from team_capabilities.camp.buddy_camp import PORTALS, ratios
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.survival.buddy_fire import idle_fire
from team_capabilities.camp.buddy_foundation import (_distance, _point, camp_anchor, can_work_at_cap,
                              idle_foundation, survival_goal)
from team_capabilities.expedition.buddy_gather import safe_work_health
from team_capabilities.perception.buddy_household import ACTIVE, KEEP, _counts, _qty, _urgent
from team_capabilities.camp.buddy_supply import camp_work_risk, expedition_risk, hunger_ready, supply_hint
from team_capabilities.camp.buddy_warehouse import BATCH, warehouse_hint


MANAGER = "buddy2"
WOODCUTTER = "buddy3"
RADIUS = 12


def _home(row):
    o = row.get("observation") or {}
    portal = row.get("camp_portal") or {}
    valid_portal = portal if (_point(portal) and portal.get("prefab") in PORTALS) else None
    return camp_anchor(o, row.get("household"), valid_portal)


def on_duty(row, slot):
    """Only the autonomous camp manager, from first return on day three."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    w = o.get("world") or {}
    day = _qty(w.get("day"))
    return bool(slot == MANAGER and o.get("buddy_id", slot) == slot
                and b.get("prefab") in ("wilson", "wickerbottom")
                and (day >= 4 or day == 3 and w.get("phase") in ("dusk", "night"))
                and w.get("world_id") and o.get("bound") and not b.get("dead")
                and not row.get("paused") and spectator(row) and survival_goal(row)
                and not (row.get("interaction") or {}).get("instruction") and _home(row))


def needs_rescue(row):
    """Keep escape, personal food, darkness and temperature responses available."""
    o = row.get("observation") or {}
    return bool(_urgent(o, o.get("buddy") or {}) and not can_work_at_cap(row, MANAGER))


def local_target(row, target):
    """Spatial guard only. Permissions, storage and task validity still apply."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    home = _home(row)
    kind = target.get("type")
    if not home:
        return False
    if kind in ("return_home", "stay_home"):
        return bool(home.get("id") and target.get("home_id") == home["id"])
    if kind == "move_to":
        return _distance(target, home) <= 8
    if kind in ("eat", "stay", "equip", "unequip", "use_inventory_item"):
        return True
    if _distance(b.get("position"), home) > RADIUS:
        return False
    if kind == "inventory":
        if target.get("recipe_id"):
            return True
        if target.get("allow_search") is not False:
            return False
        from executor.companion_tasks import _nearby_matches, _work_matches
        if not target.get("prefab"):
            return False
        for field, matches in (("nearby", _nearby_matches), ("work_targets", _work_matches)):
            sources = [p for p in o.get(field) or () if matches(p, target)]
            if sources:
                # For a non-GUID target, a disappearing first source must not
                # redirect the next pickup to the other side of the camp.
                return all(_distance(p, home) <= RADIUS for p in sources)
        return False
    if kind == "deploy" and "x" not in target and "z" not in target:
        return _point((o.get("places") or {}).get("home"))
    if kind == "fertilize":
        plants = (o.get("camp_work") or {}).get("barren_plants") or []
        return bool(plants and all(_distance(p,home) <= RADIUS for p in plants))
    if kind in ("structure", "deploy", "deploy_structure_item"):
        return _distance(target, home) <= RADIUS
    if kind in ("deposit", "withdraw", "inspect_storage"):
        return any(c.get("guid") == target.get("container_guid") and _distance(c,home) <= RADIUS
                   for c in o.get("containers") or ())
    if kind == "farm_plot":
        farm = o.get("farm") or {}
        return bool(farm.get("near_home") and any(
            p.get("id") == target.get("plot_id") and (not _point(p) or _distance(p,home) <= RADIUS)
            for p in farm.get("options") or ()))
    if kind == "sleep_in_tent":
        tents = list(o.get("structures") or ()) + list((o.get("places") or {}).get("buildings") or ())
        return any(p.get("prefab") == "tent" and p.get("status","observed") == "observed"
                   and _qty(target.get("target_guid")) and p.get("guid") == target["target_guid"]
                   and _distance(p,home) <= 16 and _distance(p,b.get("position")) <= 8
                   for p in tents)
    if kind in ("visit_building", "refuel", "cook_meal", "set_home", "dry_meat"):
        bid = target.get("building_id") or target.get("anchor_id")
        return bool(bid and any(p.get("id") == bid and p.get("status") == "observed"
                    and _distance(p, home) <= 14 for p in (o.get("places") or {}).get("buildings") or ()))
    return kind in ("drop_item", "drop_item_stack")


def _idle(row, slot, world, *, onsite=False, allow_safe_work=False, local_farm=False, camp_work=False):
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    hh = row.get("household") or {}
    member = (hh.get("members") or {}).get(slot) or {}
    board = row.get("current_task_board") or {}
    def ready():
        urgent = _urgent(o,b)
        if not urgent or can_work_at_cap(row, slot):
            return True
        stats = ratios(o)
        if local_farm and urgent == "先解决口粮":
            return stats.get("hunger", 0) >= .35 and stats.get("sanity", 0) > .35
        if allow_safe_work and urgent in ("先保命回血", "先解决口粮"):
            return (safe_work_health(b) and stats.get("sanity", 0) > .35
                    and hunger_ready(o, 0.50, min_raw=0.35, row=row))
        # Only a local construction step. Never relax the rules for trips or gifts.
        return (onsite and slot == MANAGER and urgent == "先解决口粮"
                and stats.get("hunger",0) >= .40 and stats.get("health",0) > .45
                and stats.get("sanity",0) > .35 and not member.get("hunger_points")
                and _distance(b.get("position"), _home(row)) <= 8)
    return (row.get("ready") and o.get("bound") and not row.get("paused")
            and not row.get("active_task_id") and not b.get("dead") and _point(b.get("position"))
            and o.get("buddy_id", slot) == slot and not (row.get("interaction") or {}).get("instruction")
            and (o.get("world") or {}).get("world_id") == world == hh.get("world_id")
            and member.get("verified") and not member.get("jobs")
            and spectator(row) and survival_goal(row)
            and not (camp_work_risk(row) if onsite or camp_work else expedition_risk(o))
            and ready()
            and (o.get("action") or {}).get("status") != "running"
            and not any(t.get("status") in ACTIVE for t in board.get("tasks") or ()))


def _return(row, home, denied):
    o = row["observation"]
    caps = set(o.get("capabilities") or ()) - set(denied)
    w = o["world"]
    pos = o["buddy"]["position"]
    if w.get("phase") != "day" and not light(o):
        return
    if w.get("phase") == "night" and o["buddy"].get("in_light") is False:
        return
    own = (o.get("places") or {}).get("home") or {}
    if ("home" in caps and "return_home" not in denied and own.get("id") and not own.get("arrived")
            and _distance(own, home) <= 2):
        return dict(type="return_home", home_id=own["id"])
    if ("move" in caps and "move_to" not in denied
            and (_distance(pos,home) <= 20 or "search" in caps)):
        return dict(type="move_to", x=home["x"], z=home["z"], arrival_radius=3)


def _allowed(row, target, denied):
    if not target or target["type"] in denied:
        return False
    from executor.companion_tasks import validate_target
    try:
        validate_target(target, supported=set(row["observation"].get("capabilities") or ()) - set(denied))
    except ValueError:
        return False
    return not any(t.get("target") == target and t.get("status") in ("blocked","failed","expired")
                   for t in (row.get("current_task_board") or {}).get("tasks") or ())


def _site_gather(row, needs):
    """One nearby unit, resolved by measured stock and actual visible sources."""
    from team_capabilities.perception.safety import safe_pick
    o = row["observation"]
    bag = _counts(o["buddy"].get("inventory"))
    denied = set(row.get("unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    for p, limit in needs.items():
        if p in denied or bag[p] >= limit:
            continue
        nearby = [i for i in o.get("nearby") or () if i.get("product") == p]
        item = min(nearby, key=lambda i:i.get("distance",99), default=None)
        if (not item or item.get("kind") not in ("pick","pickup") or not _qty(item.get("guid"))
                or item.get("distance",99) > 10 or item.get("can_take") is False
                or item["guid"] in (o.get("_team_claimed_guids") or ())
                or not safe_pick(o,item)):
            continue
        task = dict(type="inventory", prefab=p, count=bag[p]+1, allow_search=False)
        if item.get("kind") == "pickup" and item.get("can_take") and item.get("prefab") == p:
            task["pickup_guid"] = item["guid"]
        if local_target(row, task):
            return task


def _logs(row, slot, shortage):
    action = supply_hint(row, {"log":shortage}, slot=slot).get("候选动作")
    if not action or action.get("prefab") in (row.get("unsafe_products") or ()):
        return
    if slot == MANAGER and (action["type"] != "inventory" or not local_target(row, action)):
        return
    if action["type"] == "explore" and not light(row["observation"]):
        return
    return action


def _settled_view(row):
    """A stalled routine berry search must not suppress every home hint."""
    board = row.get("current_task_board") or {}
    def stale(t):
        return (t.get("status") == "blocked" and
                str(t.get("id", "")).startswith(("bulk_", "0_snack_")) and
                (t.get("target") or {}).get("type") in ("inventory", "explore"))
    tasks = board.get("tasks") or ()
    if any(stale(t) for t in tasks):
        return dict(row, current_task_board=dict(board, tasks=[
            dict(t, status="failed") if stale(t) else t for t in tasks]))
    return row


def _lumber(rows, home, shortage, denied):
    """Gather for the first chest; only hand off usable surplus within camp."""
    row = rows.get(WOODCUTTER) or {}
    dst = rows[MANAGER]
    hh = dst["household"]
    if (not shortage or hh.get("transfers") or not _idle(row, WOODCUTTER, hh["world_id"])
            or not hh.get("complete")):
        return
    o = row["observation"]
    b = o["buddy"]
    pos = b["position"]
    recipient = dst["observation"]["buddy"]
    distance = _distance(pos, home)
    if _home(row) and _distance(_home(row),home) > 8:
        return
    usable = min(_counts(b.get("inventory"))["log"],
                 _counts(hh["members"][WOODCUTTER].get("available"))["log"])
    if usable and (distance <= 8 or usable >= min(shortage, BATCH)
                   or o["world"]["phase"] != "day" or o["world"].get("seconds_until_next_phase",0) < 75):
        if distance > 8:
            return _return(row, home, denied)
        if _distance(pos, recipient["position"]) > 5:
            return dict(type="move_to", **{k:recipient["position"][k] for k in ("x","z")}, arrival_radius=3)
        if max(len(recipient.get("inventory") or {}),len(recipient.get("items") or ())) < 12:
            return dict(type="give_buddy", target_buddy_id=MANAGER, prefab="log",
                        count=min(BATCH, usable, shortage))
        return
    if len(b.get("items") or ()) < 12 and ratios(o).get("hunger",0) >= .6:
        return _logs(row, WOODCUTTER, shortage-usable)


class CampSteward:
    """No long-lived resident order: re-evaluate at each native task boundary."""
    def __init__(self):
        self._last = {}

    def orders(self, rows, now, restrictions, busy=()):
        row = rows.get(MANAGER) or {}
        if MANAGER in busy or not on_duty(row, MANAGER):
            return {}
        o = row["observation"]
        world = o["world"]["world_id"]
        if not _idle(row, MANAGER, world):
            return {}
        row = _settled_view(row)
        result = {}

        def offer(slot, task):
            if not task or slot in busy or slot in result:
                return
            who = rows[slot]
            if not _allowed(who,task,restrictions.get(slot,())):
                return
            if slot == MANAGER and not local_target(row,task):
                return
            key = (world,who["observation"]["buddy"].get("guid"),task)
            last = self._last.get(slot)
            if last and last[0] == key and 0 <= now - last[1] < 3:
                return
            self._last[slot] = (key,now)
            result[slot] = task

        home = _home(row)
        pos = o["buddy"]["position"]
        if _distance(pos, home) > 8:
            offer(MANAGER, _return(row,home,restrictions.get(MANAGER,())))
            return result

        phase = o["world"].get("phase")
        lab = min((p for p in (o.get("places") or {}).get("buildings") or ()
                   if p.get("status") == "observed" and _distance(home,p) <= 14
                   and p.get("prefab") in ("researchlab","researchlab2")),
                  key=lambda p:_distance(pos,p), default=None)
        fire = idle_fire(row, MANAGER)
        if fire and (fire["type"] == "refuel" or lab and phase != "night"):
            offer(MANAGER,fire)
        if result or phase == "night":
            return result
        if phase == "day" and lab and ratios(o).get("hunger",0) >= .6:
            warehouse = warehouse_hint(row,MANAGER)
            task = warehouse.get("候选动作")
            # Recipes may be unlocked by prototype proximity. Only walk up to
            # an observed station at camp and recheck readiness on arrival.
            if (warehouse and not task and not lab.get("arrived") and lab.get("id")
                    and _distance(home,lab) <= 8 and not (o.get("farm") or {}).get("has_supplies_bin")
                    and any(((o.get("recipes") or {}).get(k) or {}).get("reason") ==
                            "technology_or_unlock_required" for k in ("boards","treasurechest"))):
                offer(MANAGER,dict(type="visit_building",building_id=lab["id"]))
            if task and task["type"] in ("structure","withdraw"):
                offer(MANAGER, task)
            shortage = _qty((warehouse.get("建箱缺料") or {}).get("log"))
            if shortage and (o.get("farm") or {}).get("team_storage") and MANAGER not in result:
                # The keep counter only includes wood already present. Add
                # any missing reserve before asking for a final delivery.
                member = row["household"]["members"][MANAGER]
                shortage += max(0, KEEP["log"] - _qty(member.get("keep",{}).get("log")))
                offer(MANAGER, _logs(row,MANAGER,shortage))
                if MANAGER not in result and WOODCUTTER not in busy:
                    offer(WOODCUTTER, _lumber(rows,home,shortage,restrictions.get(WOODCUTTER,())))
                    if (result.get(WOODCUTTER) or {}).get("type") == "give_buddy":
                        return result
            if MANAGER not in result:
                offer(MANAGER, idle_foundation(row,MANAGER))
            if MANAGER not in result:
                from team_capabilities.execution.buddy_forage import idle_farm
                offer(MANAGER, idle_farm(row,[]))
            if MANAGER not in result:
                offer(MANAGER, task)
        if (MANAGER not in result and phase == "day"
                and (o["world"].get("seconds_until_next_phase") or 0) >= 30
                and len(o["buddy"].get("items") or ()) < 12):
            offer(MANAGER, _site_gather(row, dict(log=16, rocks=16, flint=4, berries=6,
                                                  red_cap=4, green_cap=3, blue_cap=3,
                                                  carrot=6, twigs=8, cutgrass=8)))
        return result
