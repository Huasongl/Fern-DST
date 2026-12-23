"""Two local Fern targets. The home tracker owns the trap count and limit."""
from team_capabilities.perception.buddy_household import _counts, _qty, _valid

TOOTH = "houndstooth"
TRAP = "trap_teeth"
VALID_SLOTS = ("buddy1", "buddy2", "buddy3", "buddy4")
SENDER_SLOTS = ("buddy1", "buddy3", "buddy4")


def _room(row):
    """Unfilled slots at the builder, before counting loose teeth held by senders."""
    hh = row.get("household") or {}
    field = hh.get("hound_field")
    if not isinstance(field, dict):
        return 0
    count, limit = field.get("count"), _qty(field.get("limit"))
    world = ((row.get("observation") or {}).get("world") or {}).get("world_id")
    if (not world or world != hh.get("world_id") or not hh.get("complete")
            or hh.get("alerts") or hh.get("transfers")
            or type(count) is not int or not 0 <= count < limit <= 3):
        return 0
    members = hh.get("members") or {}
    slots = [s for s in VALID_SLOTS if s in members]
    if "buddy2" not in members or len(slots) < 2:
        return 0
    remaining = limit - count
    for slot in slots:
        member = members.get(slot) or {}
        stock = member.get("stock")
        if not member.get("verified") or not isinstance(stock, dict):
            return 0
        if any(job.get("prefab") in (TOOTH, TRAP) for job in member.get("jobs") or []):
            return 0
        for p in (TRAP, TOOTH):
            if type(stock.get(p, 0)) is not int or stock.get(p, 0) < 0:
                return 0
        remaining -= stock.get(TRAP, 0)
        if slot == "buddy2":
            remaining -= stock.get(TOOTH, 0)
    return max(0, remaining)


def _matches(row, stock):
    inventory = ((row.get("observation") or {}).get("buddy") or {}).get("inventory")
    if inventory == []:
        inventory = {}
    return isinstance(inventory, dict) and all(
        type(inventory.get(p, 0)) is int and inventory.get(p, 0) == stock.get(p, 0)
        for p in (TOOTH, TRAP))


def _failed(row, kind):
    # Match the existing spare-pickup cooldown: do not reissue against a
    # failed receipt while that receipt is still on the live task board.
    for t in (row.get("current_task_board") or {}).get("tasks") or []:
        g = t.get("target") or {}
        if (g.get("type") == kind and g.get("prefab") == TOOTH
                and t.get("status") in ("blocked", "failed", "expired", "interrupted")):
            return True
    return False


def pickup(row, slot):
    """Called after spare_pickup's survival, daylight and idle checks."""
    from team_capabilities.perception.safety import safe_pick
    from team_capabilities.camp.buddy_supply import LOCAL_RANGE, PACK_WARNING
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    inv = _counts(b.get("inventory"))
    members = (row.get("household") or {}).get("members") or {}
    if (slot not in SENDER_SLOTS or slot not in members or _room(row) <= inv[TOOTH]
            or "collect" not in (o.get("capabilities") or [])
            or not o.get("bound") or o.get("is_self") or row.get("is_self") or b.get("dead")
            or row.get("paused") or row.get("active_task_id") or row.get("ready") is False
            or (o.get("action") or {}).get("status") == "running" or o.get("escape") or o.get("enemies")
            or TOOTH in (row.get("unsafe_products") or ()) or TOOTH in (o.get("_team_claimed_products") or ())
            or max(len(inv), len(b.get("items") or [])) >= PACK_WARNING or _failed(row, "inventory")):
        return None
    if not _matches(row, members[slot]["stock"]):
        return None
    # The executor picks the nearest matching product, not an arbitrary GUID.
    drops = [r for r in o.get("nearby") or [] if r.get("product") == TOOTH]
    if not drops or any(not _valid(r.get("distance")) for r in drops):
        return None
    item = min(drops, key=lambda r: r["distance"])
    if (item.get("kind") == "pickup" and _qty(item.get("guid")) and 0 <= item["distance"] <= LOCAL_RANGE
            and safe_pick(o, item)):
        return dict(type="inventory", prefab=TOOTH, count=inv[TOOTH]+1, allow_search=False)


def delivery(rows, slot="buddy1"):
    """Called after warehouse.handoff verifies safety, proximity and capacity."""
    if slot not in SENDER_SLOTS:
        return None
    src, dst = rows.get(slot) or {}, rows.get("buddy2") or {}
    room = _room(src)
    if not room or _room(dst) != room or _failed(src, "give_buddy"):
        return None
    hh, other = src["household"], dst["household"]
    if (hh["world_id"] != other["world_id"] or hh.get("checked_at") != other.get("checked_at")
            or "give_buddy" not in (src["observation"].get("capabilities") or ())):
        return None
    members = hh.get("members") or {}
    if slot not in members or "buddy2" not in members:
        return None
    sender = members[slot]
    if (not _matches(src, sender["stock"]) or not _matches(dst, members["buddy2"]["stock"])
            or not isinstance(sender.get("reserved"), dict)):
        return None
    reserved = sender["reserved"].get(TOOTH, 0)
    if type(reserved) is not int or reserved < 0:
        return None
    n = min(room, _counts(sender.get("available"))[TOOTH], sender["stock"].get(TOOTH, 0) - reserved)
    if n > 0:
        return dict(type="give_buddy", target_buddy_id="buddy2", prefab=TOOTH, count=n)
