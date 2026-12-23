"""Validate autonomous recipe targets against the current Fern task board."""
from team_capabilities.perception.buddy_household import ACTIVE, _as_map, _qty, _urgent
from team_capabilities.survival.buddy_sanitation import GUARDED_ITEMS, should_craft_item


def _craft(task):
    task = _as_map(task)
    target = _as_map(task.get("target") or task)
    p = target.get("prefab")
    if (target.get("type") == "inventory" and target.get("recipe_id")
            and isinstance(p, str) and p in GUARDED_ITEMS and _qty(target.get("count"))):
        return p, target["count"], target["recipe_id"]
    return None


def _at_lit_pit(obs):
    # The refuel scan covers the whole local area. Only an arrived, observed
    # building with live fuel evidence qualifies as nearby.
    here = {b.get("id") for b in _as_map(obs.get("places")).get("buildings") or []
            if b.get("status") == "observed" and b.get("arrived") and b.get("id")}
    return any(f.get("building_id") in here and f.get("lit") is True
               and f.get("prefab") in ("firepit", "coldfirepit")
               for f in _as_map(obs.get("refueling")).get("targets") or [])


def check_craft(plan, row):
    """Raise ValueError on redundant new crafting. Never change a plan or act."""
    control = _as_map(row.get("interaction"))
    obs = _as_map(row.get("observation"))
    buddy = _as_map(obs.get("buddy"))
    if (control.get("mode") != "autonomous" or control.get("enabled") is False
            or row.get("is_self") or obs.get("is_self") or obs.get("bound") is False
            or not buddy or _urgent(obs, buddy)):
        return
    tasks = _as_map(plan).get("tasks") or []
    requested = [(t.get("id"), spec) for t in tasks if (spec := _craft(t))]
    if not requested:
        return

    # Board reviews patch existing IDs. An explicit cancellation or replacement
    # frees that slot; retaining a goal verbatim does not issue a new craft.
    replaced = {t["id"] for t in tasks if _as_map(t).get("id")}
    cancelled = plan.get("cancel_task_ids") or []
    board = _as_map(row.get("current_task_board"))
    retained, pending = {}, set()
    if board.get("status") != "completed":
        for old in board.get("tasks") or []:
            spec = _craft(old)
            if not spec or old.get("id") in cancelled:
                continue
            key = old.get("id")
            if key and old.get("status") in ACTIVE | {"done"}:
                retained[key] = spec
            if old.get("status") in ACTIVE and (key not in replaced or (key, spec) in requested):
                pending.add(spec[0])

    # Fern measures completion from buddy.inventory, not from the equipment
    # list. An equipped instance still informs the policy when crafting would
    # actually be required. Never add the two views of the same item together.
    inv = buddy.get("inventory")
    for key, spec in requested:
        prefab, total, _ = spec
        carried = _qty(_as_map(inv).get(prefab))
        if total <= carried:
            continue
        if key and retained.get(key) == spec:
            continue
        if prefab=="axe" and not control.get("instruction"):
            # Keep one pair of flints for the first pick. Lighting and emergency
            # jobs are handled separately and the first axe is still allowed.
            hh=_as_map(row.get("household"))
            w=_as_map(obs.get("world"))
            stock=_as_map(hh.get("stock"))
            if (hh.get("complete") and len(hh.get("members") or {})==4
                    and w.get("world_id") and hh.get("world_id")==w["world_id"]
                    and w.get("phase")=="day" and w.get("season")=="autumn" and 1<=_qty(w.get("day"))<=5
                    and stock.get("axe") and not (stock.get("pickaxe") or stock.get("goldenpickaxe") or stock.get("goldnugget"))
                    and 0<_qty(stock.get("flint"))<=2 and not (stock.get("log",0)==0 and not _as_map(inv).get("torch"))):
                from team_capabilities.camp.buddy_supply import needs_lab
                if needs_lab(obs):
                    raise ValueError("队伍已有斧头，先留两块燧石做首把鹤嘴锄，或补齐额外燧石。")
        if prefab in pending:
            raise ValueError(f"{prefab} 已有制作任务，请沿用原任务，勿重复安排。")
        pending.add(prefab)
        decision = should_craft_item(obs, prefab, nearby_firepit=prefab == "torch" and _at_lit_pit(obs))
        if not decision["allow"]:
            raise ValueError(f"{prefab} 无需重复制作，请使用现有装备或光源（{decision['alternative']}）。")
        if (isinstance(inv, dict) or inv == []) and total > carried + 1:
            raise ValueError(f"{prefab} 的 count 是目标总数，本次只补一件，目标为 {carried + 1}。")
