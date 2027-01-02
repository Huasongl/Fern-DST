"""Autonomous food sharing is opportunistic. Never use dialogue as task intent."""
import re

from team_capabilities.combat.buddy_hunts import RATIONS, dist
from team_capabilities.perception.buddy_household import _qty, _valid

# Matches the native GIVE distance used by the camp pantry.
HANDOFF_DISTANCE = 3
_RESCUE = re.compile(r"送肉|接肉|取肉交接|接应送餐|送蛙腿|送口粮|送餐|送饭|送食|会合取肉|送肉食补给|救饥|(?:meat|food|leg|ration)[_ -]?(?:rescue|meet|delivery|handoff)|rescue[_ -]?(?:meat|food|leg|frog|ration)", re.I)


def hunter_restock(row):
    """Count the hunter's own portions even when nobody else has food."""
    obs = row.get("observation") or {}
    b = obs.get("buddy") or {}
    inv = b.get("inventory")
    return bool(obs.get("bound") and b.get("prefab") == "wathgrithr" and not b.get("dead")
                and isinstance(inv, dict) and sum(_qty(inv.get(k)) for k in RATIONS) <= 1)


def trio_provisions(members, slot):
    """A carried portion is evidence of stock, never evidence of a handoff."""
    hunter = members.get("buddy4") or {}
    if not hunter_restock(hunter):
        return
    obs = hunter["observation"]
    buddy = obs["buddy"]
    world = (obs.get("world") or {}).get("world_id")
    if not world:
        return
    def stock(actor):
        bag = actor.get("inventory") or {}
        return {p:_qty(bag[p]) for p in (*RATIONS, "monstermeat") if _qty(bag.get(p))}
    portions = stock(buddy)
    help_from = {}
    for key, row in members.items():
        peer = row.get("observation") or {}
        b = peer.get("buddy") or {}
        if (key == "buddy4" or not peer.get("bound") or b.get("dead") or peer.get("is_self")
                or (peer.get("world") or {}).get("world_id") != world or not stock(b)):
            continue
        help_from[key] = {"随身":stock(b), "在交接距离":dist(buddy.get("position"), b.get("position")) <= HANDOFF_DISTANCE}
    task = {
        "buddy1":"按自己的照明和口粮决定是否和姐姐找肉、收蛛丝，返程可顺路带肉。"
                 "在交接距离且双方安全时再给，核对入包，不等人。不绕路接人，普通交接排在自己的任务后。",
        "buddy2":"缺粮先看成熟菜和近处能摘的食物，短搜无果换来源。近营补石，复查地面和公箱的炭，先解决首锅和固定火点，再扩田。不要重复烧已够的炭。",
        "buddy4":"清晨先找第一餐，先捡现肉、查陷阱、看当前猎物和队友新鲜目击。短搜无果换来源，不追未经确认能吃的节庆食品。趁有余粮继续近猎，先保下一顿再做其他事。火灭立刻复查附近活火，不反复跑旧火点。"
                 "采花、陷阱和叶肉适合顺路补充。优先在近处安全单挑，留路粮再找大肉。"
                 "空锅不是一顿饭，没新食物线索不要反复回锅。短搜无果就换来源。"
    }.get(slot)
    hint = {"小妮随身肉食":portions,"队友持有未交接":help_from,"优先事项":task}
    if (obs.get("world") or {}).get("phase") == "dusk" and any(
            p["随身"].get("monstermeat") for p in help_from.values()):
        hint["黄昏食材"] = ("怪物肉是锅料，不能当即食储备。小妮缺餐时先核实锅和配菜。"
                         "各自回同一火坑，近身交齐缺料再核对入包，交接中断别追着队友跑。")
    return hint


def optional_transfer(members, slot, target):
    """Let a planner weigh normal deliveries. Preserve a nearby emergency bite."""
    kind = target.get("type")
    if kind == "return_home":
        return slot != "buddy4"  # carrier trip, not the hunter returning to cook
    if kind != "give_buddy":
        return False
    peer = members.get(target.get("target_buddy_id")) or {}
    donor = (members.get(slot) or {}).get("observation") or {}
    receiver = peer.get("observation") or {}
    b = receiver.get("buddy") or {}
    h, cap = b.get("hunger"), b.get("hunger_max")
    return not (_valid(h) and _valid(cap) and cap > 0 and 0 <= h <= .20*cap
                and target.get("prefab") != "rabbit"
                and dist((donor.get("buddy") or {}).get("position"), b.get("position")) <= HANDOFF_DISTANCE)


def trio_food_review(members):
    """Reserve the next free planning turn before the last meal runs out."""
    # The foreground trio has the same bounded snack searches as the lab.
    # A freshly minted patrol after every short probe evades that budget.
    for slot in ("buddy1", "buddy2"):
        member = members.get(slot) or {}
        obs = member.get("observation") or {}
        actor = obs.get("buddy") or {}
        h, cap = actor.get("hunger"), actor.get("hunger_max")
        if (obs.get("bound") and not member.get("paused") and not actor.get("dead")
                and _valid(h) and _valid(cap) and cap > 0 and 0 <= h <= .30 * cap):
            member["_avoid_blind_search"] = True
    row = members.get("buddy4") or {}
    control = row.get("interaction") or {}
    if (not hunter_restock(row) or row.get("paused") or row.get("is_self")
            or row["observation"].get("is_self") or not control.get("enabled")
            or control.get("mode") != "autonomous" or control.get("instruction") or control.get("messages")):
        return set()
    row["_avoid_blind_search"] = True
    row["_trio_hunter"] = True
    # An actual deficit can also prompt a carrier. It cannot suppress hunting.
    buddy = row["observation"]["buddy"]
    nearby = {s for s in guard_meat_gap(members)
              if dist(buddy.get("position"), members[s]["observation"]["buddy"].get("position")) <= HANDOFF_DISTANCE}
    return {"buddy4"} | nearby


def guard_meat_gap(members):
    """Report carried meat, not an offer or permission to send a courier."""
    obs = (members.get("buddy4") or {}).get("observation") or {}
    guard = obs.get("buddy") or {}
    world = (obs.get("world") or {}).get("world_id")
    if (not world or not obs.get("bound") or guard.get("prefab") != "wathgrithr"
            or guard.get("dead") or not _valid(guard.get("hunger")) or not _valid(guard.get("hunger_max"))
            or guard["hunger_max"] <= 0 or not 0 <= guard["hunger"] <= .35 * guard["hunger_max"]
            or not isinstance(guard.get("inventory"), dict) or any(guard["inventory"].get(p) for p in RATIONS)):
        return {}
    carriers = {}
    for slot, row in members.items():
        peer = (row or {}).get("observation") or {}
        actor = peer.get("buddy") or {}
        if (slot == "buddy4" or not peer.get("bound") or row.get("is_self") or peer.get("is_self")
                or actor.get("dead") or (peer.get("world") or {}).get("world_id") != world):
            continue
        stock = actor.get("inventory") or {}
        portions = {p: _qty(stock.get(p)) for p in RATIONS if _qty(stock.get(p))}
        if portions:
            carriers[slot] = portions
    return carriers


def busy_for_sharing(row):
    return (row.get("active_task_id") or row.get("paused") or row.get("ready") is False or
            (row.get("interaction") or {}).get("instruction") or
            ((row.get("observation") or {}).get("action") or {}).get("status") == "running" or
            any(t.get("status") not in {"done", "cancelled", "expired", "failed"}
                for t in (row.get("current_task_board") or {}).get("tasks") or ()))


def _urgent_kept_ration(actor, dest, account, target):
    """Release one travel ration for a starving guard, never a task reservation."""
    item = target["prefab"]
    return (dest.get("prefab") == "wathgrithr"
            and actor.get("prefab") != "wathgrithr"
            and _qty((account.get("keep") or {}).get(item)) > 0
            and _qty((actor.get("inventory") or {}).get(item)) > _qty((account.get("reserved") or {}).get(item))
            and all(_valid(b.get(key)) and _valid(b.get(key + "_max")) and b[key + "_max"] > 0
                    for b, key in ((dest, "hunger"), (actor, "hunger"), (actor, "health")))
            and 0 <= dest["hunger"] <= .20 * dest["hunger_max"]
            and actor["hunger"] > .50 * actor["hunger_max"]
            and actor["health"] > .45 * actor["health_max"])


def spare_for_peer(slot, members):
    """Protect the last uncommitted snack from automatic grazing while a teammate is hungry."""
    from team_capabilities.perception.buddy_household import _threat, safe_ration, _valid
    from common.camp_work import pending_food

    def live(row):
        obs = row.get("observation") or {}
        b = obs.get("buddy") or {}
        c = row.get("interaction") or {}
        return (obs.get("bound") and not (obs.get("is_self") or row.get("is_self") or row.get("paused"))
                and row.get("ready") and c.get("enabled") and c.get("mode") == "autonomous"
                and not (c.get("instruction") or c.get("messages") or b.get("dead") or b.get("is_ghost"))
                and _valid(b.get("hunger")) and _valid(b.get("hunger_max")) and b["hunger_max"] > 0)

    row = members.get(slot) or {}
    obs = row.get("observation") or {}
    world = (obs.get("world") or {}).get("world_id")
    b = obs.get("buddy") or {}
    if (not world or not live(row) or b.get("prefab") not in ("wendy","wickerbottom")
            or b["hunger"] <= .30*b["hunger_max"] or _threat(obs) or b.get("freezing")
            or b.get("overheating") or not _valid(b.get("health")) or not _valid(b.get("health_max"))
            or b["health"] <= .45*b["health_max"]):
        return
    tasks = (row.get("current_task_board") or {}).get("tasks") or ()
    held = pending_food(obs, tasks)
    bag = b.get("inventory") or {}
    choices = [f for f in obs.get("foods") or () if safe_ration(f)
               and f["prefab"] != "ice" and bag.get(f["prefab"]) == 1 and not held[f["prefab"]]
               and not any(t.get("status") not in ("done","cancelled","expired","failed")
                           and (t.get("target") or {}).get("prefab") == f["prefab"] for t in tasks)]
    if not choices:
        return
    # At 52/150 Wendy used to auto-eat the only cooked meal while Wigfrid
    # had no meat. Only reserve a safe portion, never count it as delivered.
    hunter = members.get("buddy4") or {}
    if (hunter.get("_trio_hunter") and live(hunter) and slot in guard_meat_gap(members)):
        from team_capabilities.combat.buddy_hunts import COOKED
        meals = [f for f in choices if f["prefab"] in COOKED]
        if meals:
            return max(meals, key=lambda f: f["hunger_delta"])["prefab"]
    if b["hunger"] <= .40*b["hunger_max"]:
        return
    for other, peer in members.items():
        source = peer.get("observation") or {}
        dest = source.get("buddy") or {}
        if (other == slot or not live(peer) or (source.get("world") or {}).get("world_id") != world
                or dest.get("prefab") not in ("wendy","wickerbottom")
                or dest["hunger"] > .20*dest["hunger_max"]
                or any(safe_ration(f) and (dest.get("inventory") or {}).get(f["prefab"])
                       for f in source.get("foods") or ())):
            continue
        return max(choices, key=lambda f: f["hunger_delta"])["prefab"]


def review_meal_waits(members):
    """Wake the planner on a stalled meal without editing or completing anyone's tasks."""
    from team_capabilities.perception.buddy_household import _threat

    for slot, row in members.items():
        obs = row.get("observation") or {}
        actor = obs.get("buddy") or {}
        hunger, cap = actor.get("hunger"), actor.get("hunger_max")
        control = row.get("interaction") or {}
        if (not row.get("ready") or row.get("paused") or row.get("active_task_id")
                or row.get("review_reason") not in (None, "", "idle", "autonomous_waiting")
                or (obs.get("action") or {}).get("status") == "running"
                or control.get("mode") != "autonomous" or control.get("instruction") or control.get("messages")
                or not obs.get("bound") or actor.get("dead") or _threat(obs)
                or not _valid(hunger) or not _valid(cap) or cap <= 0 or hunger > .35 * cap):
            continue
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        for task in tasks:
            target = task.get("target") or {}
            if target.get("type") != "eat" or task.get("status") != "blocked":
                continue
            reason = task.get("blocked_reason") or ""
            if not reason.startswith("dependencies: "):
                continue
            for dep in reason[len("dependencies: "):].split(","):
                who, sep, key = dep.strip().partition(":")
                if not sep or who == slot:
                    continue
                peer = members.get(who) or {}
                other = peer.get("observation") or {}
                giver = other.get("buddy") or {}
                pending = (peer.get("current_task_board") or {}).get("tasks") or ()
                job = next((t for t in pending if t.get("id") == key), {})
                gift = job.get("target") or {}
                # A nearby, actionable transfer gets to finish. No chasing a
                # promised item when the donor hasn't even obtained it yet.
                if (other.get("bound") and not giver.get("dead") and not _threat(other)
                        and (obs.get("world") or {}).get("world_id")
                        and obs["world"]["world_id"] == (other.get("world") or {}).get("world_id")
                        and dist(actor.get("position"), giver.get("position")) <= HANDOFF_DISTANCE
                        and (giver.get("inventory") or {}).get(target.get("prefab"))
                        and job.get("status") in ("ready", "in_progress")
                        and gift.get("type") == "give_buddy" and gift.get("target_buddy_id") == slot
                        and gift.get("prefab") == target.get("prefab")):
                    continue
                row["review_reason"] = "search_or_prerequisite_blocked"
                break
            if row.get("review_reason"):
                break


def meal_offers(slot, members, facts, household):
    """Advisory single-item alternatives only. Never credit them to the diner."""
    from team_capabilities.perception.buddy_household import _threat

    def safe(row):
        obs = row.get("observation") or {}
        b = obs.get("buddy") or {}
        return (obs.get("bound") and row.get("ready") is not False and not row.get("paused") and not _threat(obs)
                and not (b.get("dead") or b.get("is_ghost") or b.get("freezing") or b.get("overheating"))
                and not (obs.get("perception") or {}).get("hazards")
                and ((obs.get("world") or {}).get("phase") != "night" or b.get("in_light")))

    dest = members[slot]["observation"]
    b = dest["buddy"]
    world = (dest.get("world") or {}).get("world_id")
    accounts = (household or {}).get("members") or {}
    pending = {t.get(side) for t in (household or {}).get("transfers") or ()
               for side in ("sender", "recipient")}
    if (not world or not safe(members[slot]) or not (accounts.get(slot) or {}).get("verified")
            or not (facts[slot].get("备餐估算") or {}).get("缺口") or slot in pending):
        return {}
    offers = {}
    for key, supply in facts.items():
        if key == slot or key in pending or not safe(members[key]):
            continue
        obs = members[key]["observation"]
        actor = obs["buddy"]
        if ((obs.get("world") or {}).get("world_id") != world
                or "give_buddy" not in (obs.get("capabilities") or ())
                or dist(actor.get("position"), b.get("position")) > HANDOFF_DISTANCE
                or busy_for_sharing(members[key])):
            continue
        for item, n in supply["未分配即食"].items():
            rescue = item in RATIONS and _local_rescue(members[key], members[slot], accounts.get(key) or {}, item)
            if not n or not (rescue or (supply.get("可交余料") or {}).get(item)):
                continue
            # One option per food, never promise away the donor's return ration.
            cost = max((f["hunger_delta"] for f in obs.get("foods") or ()
                        if f.get("prefab") == item and _valid(f.get("hunger_delta"))), default=0)
            budget = supply.get("备餐估算") or {}
            can_spare = (budget and supply["可补饱食"] - cost >= budget["补到半饱"] + budget["另留路粮"])
            if not rescue and not can_spare and not (_valid(actor.get("hunger_max")) and _valid(actor.get("hunger"))
                                      and actor["hunger"] > .5 * actor["hunger_max"] > 0
                                      and b["hunger"] <= .2 * b["hunger_max"]):
                continue
            if b.get("prefab") == "wathgrithr" and item not in RATIONS:
                continue
            if item in RATIONS and busy_for_sharing(members[slot]):
                continue
            if (b.get("free_slots") == 0 and not b.get("pack_free_slots")
                    and not (b.get("inventory") or {}).get(item)):
                continue
            offers.setdefault(key, {})[item] = 1
    return offers


def _local_rescue(row, peer, account, item):
    """One verified unreserved portion, even when the pantry keeps a travel ration."""
    from team_capabilities.perception.buddy_household import _threat
    source = row.get("observation") or {}
    dest = peer.get("observation") or {}
    a, b = source.get("buddy") or {}, dest.get("buddy") or {}
    if not (a.get("prefab") and b.get("prefab")) or "wathgrithr" in (a["prefab"], b["prefab"]):
        return False  # Keep the guard's separate meat-only rules.
    for obs, actor in ((source, a), (dest, b)):
        if (not obs.get("bound") or _threat(obs) or actor.get("dead") or actor.get("is_ghost")
                or actor.get("freezing") or actor.get("overheating")
                or (obs.get("world") or {}).get("phase") == "night" and not actor.get("in_light")
                or not all(_valid(actor.get(k)) for k in ("hunger", "hunger_max", "health", "health_max"))
                or min(actor["hunger_max"], actor["health_max"], actor["health"]) <= 0):
            return False
    if not (account.get("verified") and 0 <= b["hunger"] <= .20*b["hunger_max"]
            and a["hunger"] > .35*a["hunger_max"] and a["health"] > .45*a["health_max"]
            and (b.get("free_slots") or b.get("pack_free_slots") or (b.get("inventory") or {}).get(item))):
        return False
    pending = (row.get("household") or {}).get("transfers") or ()
    if pending:
        return False
    held = _qty((account.get("reserved") or {}).get(item))
    stock = min(_qty((a.get("inventory") or {}).get(item)), _qty((account.get("stock") or {}).get(item)))
    if stock <= held or (stock == held+1 and a["hunger"] <= .40*a["hunger_max"]):
        return False
    return any(f.get("prefab") == item and not f.get("container_guid")
               and not f.get("stale") and not f.get("spoiled") and f.get("freshness") not in ("stale", "spoiled")
               and _valid(f.get("hunger_delta")) and f["hunger_delta"] > 0
               and _valid(f.get("health_delta")) and f["health_delta"] >= 0
               for f in source.get("foods") or ())


def check_sharing(plan, slot, members):
    """Reject a food chase before accepting the board. Ignore reply text completely."""
    row = members[slot]
    control = row.get("interaction") or {}
    if control.get("mode") != "autonomous" or control.get("instruction") or control.get("messages"):
        return
    obs = row.get("observation") or {}
    actor = obs.get("buddy") or {}
    pos = actor.get("position")
    world = (obs.get("world") or {}).get("world_id")
    tasks = plan.get("tasks") or ()
    for task in tasks:
        target = task.get("target") or {}
        kind = target.get("type")
        # Never force an actor off a real job, even if the model labels a gift urgent.
        if kind == "give_buddy" and target.get("prefab") in RATIONS:
            peer = members.get(target.get("target_buddy_id")) or {}
            other = peer.get("observation") or {}
            dest = other.get("buddy") or {}
            account = (((row.get("household") or {}).get("members") or {}).get(slot) or {})
            item = target["prefab"]
            rescue = _local_rescue(row, peer, account, item)
            # Giving first and cooking one's own portion is a single local exchange.
            own_meal = (rescue and len(tasks) == 2 and tasks[0] is task and task.get("id")
                        and tasks[1].get("depends_on") == [task["id"]]
                        and (tasks[1].get("target") or {}).get("type") == "eat"
                        and tasks[1]["target"].get("prefab") == item
                        and tasks[1]["target"].get("count", 1) == 1
                        and _qty((actor.get("inventory") or {}).get(item)) >=
                            2 + _qty((account.get("reserved") or {}).get(item)))
            if (not world or world != (other.get("world") or {}).get("world_id")
                    or not account.get("verified")
                    or not ((account.get("available") or {}).get(item)
                            or rescue or _urgent_kept_ration(actor, dest, account, target))
                    or not (actor.get("inventory") or {}).get(item) or target.get("count", 1) != 1
                    or not other.get("bound") or dest.get("dead") or busy_for_sharing(peer) or busy_for_sharing(row)
                    or dist(pos, dest.get("position")) > HANDOFF_DISTANCE
                    or (len(tasks) != 1 and not own_meal) or plan.get("cancel_task_ids")):
                raise ValueError("No food courier trips. Give one verified spare portion only when both idle and already together. If a starving peer is busy but within reach, consider dropping one unreserved spare portion on safe ground nearby. Confirm pickup.")
        if kind not in {"move_to", "follow", "return_home", "stay_home", "inventory", "receive_item"}:
            continue
        label = str(task.get("id", "")) + " " + str(task.get("title", ""))
        if _RESCUE.search(label) and not target.get("pickup_guid"):
            raise ValueError("Do not schedule a food rendezvous or wait for a delivery. Use local food or hunt independently.")
        if kind != "move_to":
            continue
        # A bare coordinate may be a peer's stale position. Protect real work
        # at a resource, a camp or a hunting site from this proximity check.
        home = (obs.get("places") or {}).get("home") or row.get("camp_portal")
        if dist(target, home) <= 8:
            continue
        hh = row.get("household") or {}
        if any(dist(target, p) <= 4 for key in ("hunt_marks", "gold_sites") for p in hh.get(key) or ()):
            continue
        for key, peer in members.items():
            other = peer.get("observation") or {}
            if key == slot or not world or world != (other.get("world") or {}).get("world_id"):
                continue
            buddy = other.get("buddy") or {}
            if dist(target, buddy.get("position")) > HANDOFF_DISTANCE:
                continue
            guard, donor = (actor, buddy) if actor.get("prefab") == "wathgrithr" else (buddy, actor)
            if (guard.get("prefab") == "wathgrithr" and guard.get("hunger_max")
                    and (guard.get("hunger") or 0) <= .5 * guard["hunger_max"]
                    and not any((guard.get("inventory") or {}).get(p) for p in RATIONS)
                    and any((donor.get("inventory") or {}).get(p) for p in RATIONS)):
                raise ValueError("Do not navigate to another actor for food. Continue independent hunting or gathering.")
