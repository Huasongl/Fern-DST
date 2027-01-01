"""A bounded series of ordinary, freshly observed farm strokes on one tile."""
from common.task_timing import number

CARE = {"water", "feed"}
RECEIPTS = {"water": "watered", "feed": "fertilized_soil", "till": "tilled", "sow": "sown", "tend": "tended",
            "level": "mound_levelled", "weed": "weed_removed"}
# Loose debris from digging the farm. Never clear living entities, equipment,
# personal items, containers or other players' supplies to make room.
LOOSE = {"nitre", "rocks", "flint", "seeds", "cutgrass", "twigs", "spoiled_food"}


def options(observed):
    return [o for o in (observed.get("farm") or {}).get("options") or ()
            if isinstance(o, dict) and isinstance(o.get("id"), str)]


def tile(option):
    return option.get("tile_x"), option.get("tile_z")


def loose_items(observed, centre):
    cx, cz = centre
    if not number(cx) or not number(cz):
        return []
    taken = set(observed.get("_team_claimed_guids") or ())
    unsafe = set(observed.get("_unsafe_products") or ()) | set(observed.get("_team_claimed_products") or ())
    return [v for v in observed.get("nearby") or () if isinstance(v, dict)
            and v.get("kind") == "pickup" and v.get("can_take") is True
            and v.get("prefab") in LOOSE and v.get("product") == v["prefab"]
            and v["prefab"] not in unsafe and type(v.get("guid")) is int and v["guid"] > 0
            and v["guid"] not in taken and number(v.get("distance")) and 0 <= v["distance"] <= 9
            and not any(v.get(k) for k in ("container_guid", "owner", "owner_guid", "private", "reserved"))
            and number(v.get("x")) and number(v.get("z"))
            and abs(v["x"] - cx) < 2 and abs(v["z"] - cz) < 2]


def care_tiles(first, observed):
    """One dose on each originally advertised tile. Never spill into a new field."""
    coords = []
    for opt in [first] + options(observed):
        pos = tile(opt)
        if (opt.get("action") == first.get("action") and all(number(v) for v in pos)
                and pos not in coords):
            coords.append(pos)
    return coords


def bind(record, target, observed):
    """Pin only an option seen on this actor's board. Never infer a tile from an ID."""
    if target.get("type") != "farm_plot" or target.get("count", 1) <= 1:
        return
    for option in options(observed):
        if option["id"] == target["plot_id"] and all(number(n) for n in tile(option)):
            record.setdefault("farm_tile", tile(option))
            if option.get("action") in ("farm_water", "farm_feed"):
                record.setdefault("care_tiles", care_tiles(option, observed)[:target["count"]])
            return


def next_step(target, record, observed, can_collect, now):
    key = target["plot_id"]
    offered = options(observed)
    refresh = ("needs_replan", {"reason": "plot_changed_refresh"})
    cells = target.get("cells")
    if target.get("count", 1) == 1:
        valid = any(o["id"] == key and (not cells or o.get("cell") in cells) for o in offered)
        return ("farm_plot", {"plot_id": key}) if valid else refresh
    if (observed.get("escape") or observed.get("guarding") or (observed.get("farm") or {}).get("hazardous_weed")
            or (observed.get("world") or {}).get("phase") == "night"
            or any(e.get("targeting_buddy") for e in observed.get("enemies") or ())):
        return "needs_replan", {"reason": "farm_queue_unsafe"}
    kind = key.split("_", 1)[0]
    seed = key.split("_", 2)[2] if kind == "sow" else None
    if seed and ((observed.get("buddy") or {}).get("inventory") or {}).get(seed, 0) < 1:
        return "needs_replan", {"reason": "farm_queue_out_of_seed"}
    done = record.get("farm_strokes", ())
    centre = record.get("farm_tile")
    plots = (observed.get("farm") or {}).get("grid") or ()
    plot = next((p for p in plots if centre and (p.get("x"), p.get("z")) == tuple(centre)), {})
    transient = kind in ("till", "sow") and plot.get("occupied_now")
    if cells or kind in CARE:
        if not centre:
            return refresh
        if cells:
            offered = sorted(offered, key=lambda opt: cells.index(opt["cell"]) if opt.get("cell") in cells else 10)
    for option in offered:
        if cells and (option.get("cell") not in cells or option["cell"] in record.get("done_cells", ())):
            continue
        if kind in CARE:
            if (tile(option) not in [tuple(t) for t in record.get("care_tiles", ())]
                    or tile(option) in [tuple(t) for t in record.get("done_tiles", ())]):
                continue
        elif centre is not None and tile(option) != tuple(centre):
            continue
        if (option.get("action") != "farm_" + kind or option.get("seed") != seed
                or option["id"] in done or (not done and not transient and option["id"] != key)
                or not all(number(n) for n in tile(option))):
            continue
        if kind == "till" and can_collect:
            items = loose_items(observed, tile(option))
            if items:
                guid = min(items, key=lambda v: v["distance"])["guid"]
                cleared = record.get("farm_cleared", ())
                if guid in cleared or len(cleared) >= 9:
                    return refresh
                return "collect", {"target_guid": guid}
        return "farm_plot", {"plot_id": option["id"]}
    if transient and now < record.setdefault("farm_wait_until", now + 3):
        return "waiting_resource", {"reason": "farm_cell_occupied"}
    return refresh


def issued(record, observed, op, args):
    if op == "collect":
        record["farm_pickup"] = args["target_guid"]
    elif op == "farm_plot":
        option = next((o for o in options(observed) if o["id"] == args["plot_id"]), None)
        if option:
            record.setdefault("farm_tile", tile(option))
            record["farm_pending"] = option["id"]
            record["pending_cell"] = option.get("cell")
            record["pending_tile"] = tile(option)


def confirm(record, target, action):
    """Credit each issued ID once. Picking up debris never counts as a stroke."""
    if action.get("status") != "completed":
        # The player may have walked in between the snapshot and the Lua
        # rescan. One retry per confirmed stroke; never retry a safety stop.
        if (record.get("farm_pending") and action.get("op") == "farm_plot"
                and action.get("reason") in ("plot_changed_refresh", "bad_plot")
                and not record.get("farm_rescan")):
            record.pop("farm_pending")
            record["farm_rescan"] = True
            return True
        return False
    if action.get("op") == "collect":
        guid = record.pop("farm_pickup", None)
        if guid and action.get("reason") == "inventory_increased":
            record.setdefault("farm_cleared", []).append(guid)
            return True
        return False
    key = record.get("farm_pending")
    if (not key or action.get("op") != "farm_plot"
            or action.get("reason") != RECEIPTS[target["plot_id"].split("_", 1)[0]]):
        return False
    ticket = action.get("action_id") or action.get("id")
    if ticket and ticket in record.get("farm_tickets", ()):
        return False
    if ticket:
        record.setdefault("farm_tickets", []).append(ticket)
    record.pop("farm_wait_until", None)
    record.pop("farm_pending")
    record.pop("farm_rescan", None)
    record.setdefault("farm_strokes", []).append(key)
    if target.get("cells"):
        record.setdefault("done_cells", []).append(record["pending_cell"])
    if key.split("_", 1)[0] in CARE:
        record.setdefault("done_tiles", []).append(record["pending_tile"])
    return True
