"""Companion facts/actions adapted to the same priority board used by the player."""
from collections import Counter
import copy
import math
import re
import time
import uuid

from common.camp_work import (harvest_error, fixture as camp_fixture, loaded as camp_loaded,
                              target_error as camp_error, validate_target as validate_camp_target)
from common.coordinates import validate_point
from common.game_rules import MUSHROOM_PRODUCTS, OPTIONAL_ROAST_MEATS, RAW_CAPS, ROAST_ONLY_MEATS
from common.gather_chain import ground_pack
from common.task_timing import number, seconds_to, trip_budget
from common.places import PLACE_TARGETS, target_progress as building_progress
from common.placement import validate as validate_placement, resolve as placement_area, inside as inside_placement
from common.refueling import (validate_target as validate_refuel, maintenance_state as fire_maintenance_state,
                              target_error as refuel_error, has_fuel)
from common.thermal import seasonal_gear_equip, thermal_comfort_status, refuel_pause
from executor import camp_execution, farm_queue
from executor.priority_board import PriorityBoardExecutor, validate_goals, merge_goals
from executor.companion_search import ResourceSearch, survey_band
from common.companion_transfer import (COUNTED_TARGETS, STORAGE_TARGETS, TRANSFER_TARGETS,
                                       container_guid_for, validate_target as validate_transfer)

CAPABILITIES = {"collect", "move", "follow", "stay", "recipes", "equip", "unequip", "work", "craft", "place", "search",
                "storage", "give_owner", "give_buddy", "drop_item", "receive_item", "visit_building", "timed_return", "eat",
                "heal", "thermal", "refuel", "home", "hunger", "cook_meal", "ignite_tree", "combat",
                "farm_plot", "pond_fish", "deploy", "fertilize", "dry_meat",
                "use_inventory_item", "ignite_ground_item", "drop_item_stack",
                "deploy_structure_item", "give_entity", "kite_to_landmark", "sleep_in_tent", "abigail_command", "beefalo_bell", "check_rabbit_trap", "prepare_rabbit"}
NEXTGEN_PRIMITIVES = frozenset({
    "check_rabbit_trap", "prepare_rabbit",
    "abigail_command", "beefalo_bell",
    "use_inventory_item",
    "ignite_ground_item",
    "drop_item_stack",
    "deploy_structure_item",
    "give_entity",
    "kite_to_landmark",
    "sleep_in_tent",
})
WATHGRITHR_INSTANT_SONGS = frozenset({
    "battlesong_instant_taunt",
    "battlesong_instant_panic",
    "battlesong_instant_revive",
})
WATHGRITHR_BATTLESONGS = frozenset({
    "battlesong_durability",
    "battlesong_healthgain",
    "battlesong_sanitygain",
    "battlesong_sanityaura",
    "battlesong_fireresistance",
    "battlesong_lunaraligned",
    "battlesong_shadowaligned",
    *WATHGRITHR_INSTANT_SONGS,
})
WATHGRITHR_SONG_SKILL_REQ = {
    "battlesong_lunaraligned": "wathgrithr_allegiance_lunar",
    "battlesong_shadowaligned": "wathgrithr_allegiance_shadow",
    "battlesong_instant_revive": "wathgrithr_songs_revivewarrior",
}
SAFE_USE_ITEMS = frozenset({
    *WATHGRITHR_BATTLESONGS,
    "panflute",
    "book_sleep",
    "book_horticulture",
    "book_horticulture_upgraded",
    "book_silviculture",
    "book_tentacles",
    "book_birds",
    "sewing_kit",
    "lifeinjector",
    "healingsalve",
    "bandage",
})
BOOK_TENTACLES_MIN_CAMP_DISTANCE = 40.0
SAFE_IGNITE_PREFABS = frozenset({"gunpowder", "slurtleslime"})
IGNITE_MIN_CAMP_DISTANCE = 36.0
DROP_STACK_MIN_COUNT = 1
DROP_STACK_MAX_COUNT = 40
PROTECTED_DROP_ITEMS = frozenset({"abigail_flower"})
PORTABLE_LIGHT_ITEMS = frozenset({
    "torch",
    "lighter",
    "lantern",
    "minerhat",
    "molehat",
    "yellowstaff",
})
SAFE_DEPLOY_ITEMS = frozenset({
    "wall_stone_item",
    "wall_wood_item",
    "wall_hay_item",
    "trap",
    "trap_teeth",
    "dug_grass",
    "dug_sapling",
    "dug_berrybush",
    "dug_berrybush2",
    "dug_berrybush_juicy",
    "pinecone",
    "acorn",
    "twiggy_nut",
})
TRAP_TEETH_MIN_CAMP_DISTANCE = 18.0
SAFE_GIVE_TARGETS = frozenset({"birdcage", "antlion", "pigman", "bunnyman"})
BUNNYMAN_HOSTILE_ITEMS = frozenset({
    "meat", "smallmeat", "monstermeat",
    "cookedmeat", "cookedmonstermeat", "cookedsmallmeat",
    "drumstick", "drumstick_cooked",
    "froglegs", "froglegs_cooked",
    "fish", "fish_cooked", "pondfish", "pondfish_cooked",
    "fishmeat", "fishmeat_cooked", "fishmeat_small", "fishmeat_small_cooked",
    "bird_egg", "bird_egg_cooked", "tallbirdegg", "tallbirdegg_cooked",
    "meatballs", "perogies", "pierogi", "honeyham", "honeynuggets",
    "bonestew", "baconeggs", "jerky",
    "meat_dried", "smallmeat_dried", "monstermeat_dried",
    "hambat", "batwing", "batwing_cooked", "eel", "eel_cooked",
    "fishsticks", "fishtacos", "surfnturf", "kabobs", "turkeydinner",
    "unagi", "monsterlasagna", "frogglebunwich", "talleggs",
    "plantmeat", "plantmeat_cooked", "leafymeat", "leafymeat_cooked",
    "barnacle", "barnacle_cooked",
    "trunk_summer", "trunk_winter", "trunk_cooked",
    "spoiled_fish", "spoiled_fish_small",
    "wobster_sheller_land", "wobster_moonglass_land",
})
VALID_KITE_LANDMARKS = frozenset({"forest", "hound_arena", "pond", "lava_arena"})
KITE_MIN_CAMP_DISTANCE = 36.0
SAFE_SLEEP_STRUCTURES = frozenset({"tent", "siestahut"})
SLEEP_MIN_HUNGER_FLOOR = 0.45
SLEEP_MIN_HUNGER_RATIO_MIN = 0.15
SLEEP_MIN_HUNGER_RATIO_MAX = 0.80
SLEEP_MAX_DURATION_MIN = 2.0
SLEEP_MAX_DURATION_MAX = 300.0
SLEEP_THREAT_RADIUS = 10.0
NEXTGEN_CAMP_ENRICH_OPS = frozenset({
    "use_inventory_item",
    "ignite_ground_item",
    "deploy_structure_item",
    "kite_to_landmark",
})
NEXTGEN_ALLOWED_FIELDS = {
    "check_rabbit_trap": {"target_guid"},
    "prepare_rabbit": {"target_guid"},
    "abigail_command": {"sister_action", "target_guid"},
    "beefalo_bell": {"target_guid", "bell_action"},
    "use_inventory_item": {"prefab", "camp_x", "camp_z", "target_guid"},
    "ignite_ground_item": {"prefab", "target_guid", "camp_x", "camp_z", "x", "z"},
    "drop_item_stack": {"prefab", "count", "whole_stack"},
    "deploy_structure_item": {"prefab", "x", "z", "camp_x", "camp_z"},
    "give_entity": {"target_prefab", "prefab", "target_guid"},
    "kite_to_landmark": {"target_landmark", "x", "z", "camp_x", "camp_z"},
    "sleep_in_tent": {"prefab", "target_guid", "min_hunger_ratio", "max_duration_s"},
}
DEPLOYABLE_PREFABS = {"dug_grass", "dug_sapling", "dug_berrybush", "dug_berrybush2", "dug_berrybush_juicy",
                      "pinecone", "acorn", "twiggy_nut"}
FERTILIZER_ORDER = ("spoiled_food", "poop", "guano", "compost", "glommerfuel")
DRYABLE_MEATS = ("meat", "smallmeat", "monstermeat", "drumstick", "froglegs", "fishmeat", "fishmeat_small")
DRIED_MEATS = {"meat_dried", "smallmeat_dried", "monstermeat_dried"}
RESOURCE_NAMES = {"grass": "cutgrass", "sapling": "twigs", "berrybush": "berries", "berrybush2": "berries",
                  "carrot_planted": "carrot", "reeds": "cutreeds", "logs": "log", **MUSHROOM_PRODUCTS}
STORAGE_WAIT_SECONDS = 60
HAND_GATHERED_TOOL_MATERIALS = {"twigs", "flint"}
RETURN_RADIUS = 4
RETURN_DEPARTURE_BUFFER = 2
RETURN_ALERTS = {"at_risk": "return_at_risk", "missed": "return_deadline_missed"}
EXPLORE_DIRECTIONS = {"north", "south", "east", "west", "ne", "nw", "se", "sw"}
HOME_TREE_PROTECTION_RADIUS = 10.0


def _is_finite_num(value):
    return type(value) in (int, float) and math.isfinite(value)


def _is_pos_int(value):
    return type(value) is int and 0 < value <= 2**53 - 1


def _resolve_camp_anchor(args, snapshot=None):
    if isinstance(args, dict) and _is_finite_num(args.get("camp_x")) and _is_finite_num(args.get("camp_z")):
        return (float(args["camp_x"]), float(args["camp_z"]))
    home = ((snapshot or {}).get("places") or {}).get("home") or {}
    if _is_finite_num(home.get("x")) and _is_finite_num(home.get("z")):
        return (float(home["x"]), float(home["z"]))
    return None


def _lookup_snapshot_entity(snapshot, target_guid):
    if not isinstance(snapshot, dict) or not _is_pos_int(target_guid):
        return None
    sources = [
        snapshot.get("nearby"),
        snapshot.get("ground_items"),
        snapshot.get("entities"),
        snapshot.get("work_targets"),
        (snapshot.get("camp_work") or {}).get("trees"),
        (snapshot.get("camp_work") or {}).get("fixtures"),
        (snapshot.get("places") or {}).get("buildings"),
    ]
    for rows in sources:
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get("guid") == target_guid:
                return row
    return None


def _is_usable_equipment_row(row):
    if not isinstance(row, dict):
        return False
    if row.get("usable") is False or row.get("depleted") is True or row.get("broken") is True:
        return False
    for key in ("durability", "fuel", "uses", "percent", "finiteuses"):
        val = row.get(key)
        if _is_finite_num(val) and float(val) <= 0.0:
            return False
    return True


def _usable_portable_lights(snapshot):
    buddy = (snapshot or {}).get("buddy") or {}
    inv = buddy.get("inventory") if isinstance(buddy.get("inventory"), dict) else {}
    equipment = (snapshot or {}).get("equipment") if isinstance((snapshot or {}).get("equipment"), list) else []
    counts = {}
    for prefab in PORTABLE_LIGHT_ITEMS:
        eq_rows = [r for r in equipment if isinstance(r, dict) and r.get("prefab") == prefab]
        inv_raw = inv.get(prefab, 0)
        inv_cnt = int(inv_raw) if _is_finite_num(inv_raw) and inv_raw > 0 else 0
        if eq_rows:
            usable_eq = sum(1 for r in eq_rows if _is_usable_equipment_row(r))
            extra_inv = max(0, inv_cnt - len(eq_rows))
            total = usable_eq + extra_inv
        else:
            total = inv_cnt
        if total > 0:
            counts[prefab] = total
    return counts


def _parse_optional_camp_coords(raw, clean):
    has_cx = "camp_x" in raw
    has_cz = "camp_z" in raw
    if has_cx or has_cz:
        if not (has_cx and has_cz and _is_finite_num(raw.get("camp_x")) and _is_finite_num(raw.get("camp_z"))):
            raise ValueError("invalid_camp_coordinates: camp_x and camp_z must both be finite numbers")
        clean["camp_x"] = float(raw["camp_x"])
        clean["camp_z"] = float(raw["camp_z"])


def validate_nextgen_args(op, raw):
    """Validate schema, whitelists, and static safety invariants for next-gen primitives."""
    if op not in NEXTGEN_PRIMITIVES:
        raise ValueError("Unsupported next-gen primitive: " + str(op))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid arguments for {op}")
    allowed = NEXTGEN_ALLOWED_FIELDS[op]
    extra = set(raw) - allowed
    if extra:
        raise ValueError(f"Unsupported arguments for {op}: {', '.join(sorted(str(k) for k in extra)[:6])}")

    if op in {"check_rabbit_trap", "prepare_rabbit"}:
        if not _is_pos_int(raw.get("target_guid")):
            raise ValueError(f"{op} requires a positive target GUID")
        return {"target_guid": raw["target_guid"]}

    if op == "abigail_command":
        if not ((raw.get("sister_action") == "escape" and "target_guid" not in raw)
                or (raw.get("sister_action") == "dash" and _is_pos_int(raw.get("target_guid")))):
            raise ValueError("abigail_command requires escape or dash with a target_guid")
        return dict(raw)

    if op == "beefalo_bell":
        if not _is_pos_int(raw.get("target_guid")) or raw.get("bell_action") not in ("bind", "release"):
            raise ValueError("beefalo_bell requires a positive target_guid and bind or release")
        return dict(raw)

    if op == "use_inventory_item":
        prefab = raw.get("prefab")
        if not isinstance(prefab, str) or prefab not in SAFE_USE_ITEMS:
            raise ValueError(f"not_in_use_whitelist: '{prefab}' is not in SAFE_USE_ITEMS")
        clean = {"prefab": prefab}
        _parse_optional_camp_coords(raw, clean)
        if "target_guid" in raw:
            if not _is_pos_int(raw["target_guid"]):
                raise ValueError("invalid_target_guid: target_guid must be a positive integer")
            clean["target_guid"] = raw["target_guid"]
        return clean

    if op == "ignite_ground_item":
        prefab = raw.get("prefab")
        if not isinstance(prefab, str) or prefab not in SAFE_IGNITE_PREFABS:
            raise ValueError(f"not_in_ignite_whitelist: '{prefab}' is not allowed (only gunpowder/slurtleslime)")
        clean = {"prefab": prefab}
        if "target_guid" in raw:
            if not _is_pos_int(raw["target_guid"]):
                raise ValueError("invalid_target_guid: target_guid must be a positive integer")
            clean["target_guid"] = raw["target_guid"]
        has_x = "x" in raw
        has_z = "z" in raw
        if has_x or has_z:
            if not (has_x and has_z and _is_finite_num(raw.get("x")) and _is_finite_num(raw.get("z"))):
                raise ValueError("invalid_coordinates: x and z must both be finite numbers")
            clean["x"] = float(raw["x"])
            clean["z"] = float(raw["z"])
        _parse_optional_camp_coords(raw, clean)
        if "x" in clean and "camp_x" in clean:
            if math.hypot(clean["x"] - clean["camp_x"], clean["z"] - clean["camp_z"]) < IGNITE_MIN_CAMP_DISTANCE:
                raise ValueError("too_close_to_camp: ignite_ground_item must be >= 36.0 units from camp")
        return clean

    if op == "drop_item_stack":
        prefab = raw.get("prefab")
        if not isinstance(prefab, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", prefab):
            raise ValueError("missing_prefab: drop_item_stack requires a canonical item prefab")
        if prefab in PROTECTED_DROP_ITEMS:
            raise ValueError(f"protected_item_drop_blocked: cannot drop protected item '{prefab}'")
        clean = {"prefab": prefab}
        whole_stack = False
        if "whole_stack" in raw:
            if type(raw["whole_stack"]) is not bool:
                raise ValueError("invalid_whole_stack: whole_stack must be a boolean")
            whole_stack = raw["whole_stack"]
            clean["whole_stack"] = whole_stack
        if "count" in raw:
            cnt = raw["count"]
            if type(cnt) is not int or not (DROP_STACK_MIN_COUNT <= cnt <= DROP_STACK_MAX_COUNT):
                raise ValueError("invalid_drop_count: count must be an integer in 1..40")
            clean["count"] = cnt
        elif not whole_stack:
            raise ValueError("missing_drop_quantity: drop_item_stack requires count (1..40) or whole_stack=True")
        return clean

    if op == "deploy_structure_item":
        prefab = raw.get("prefab")
        if not isinstance(prefab, str) or prefab not in SAFE_DEPLOY_ITEMS:
            raise ValueError(f"not_in_deploy_whitelist: '{prefab}' is not in SAFE_DEPLOY_ITEMS")
        if not (_is_finite_num(raw.get("x")) and _is_finite_num(raw.get("z"))):
            raise ValueError("invalid_coordinates: deploy_structure_item requires finite numeric x and z")
        clean = {"prefab": prefab, "x": float(raw["x"]), "z": float(raw["z"])}
        _parse_optional_camp_coords(raw, clean)
        if prefab == "trap_teeth" and "camp_x" in clean:
            if math.hypot(clean["x"] - clean["camp_x"], clean["z"] - clean["camp_z"]) < TRAP_TEETH_MIN_CAMP_DISTANCE:
                raise ValueError("trap_too_close_to_camp: trap_teeth must be >= 18.0 units from camp")
        return clean

    if op == "give_entity":
        target_prefab = raw.get("target_prefab")
        if not isinstance(target_prefab, str) or target_prefab not in SAFE_GIVE_TARGETS:
            raise ValueError(f"not_in_give_target_whitelist: '{target_prefab}' is not in SAFE_GIVE_TARGETS")
        prefab = raw.get("prefab")
        if not isinstance(prefab, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", prefab):
            raise ValueError("missing_item: give_entity requires a canonical item prefab")
        clean = {"target_prefab": target_prefab, "prefab": prefab}
        if "target_guid" in raw:
            if not _is_pos_int(raw["target_guid"]):
                raise ValueError("invalid_target_guid: target_guid must be a positive integer")
            clean["target_guid"] = raw["target_guid"]
        if target_prefab == "birdcage" and prefab == "monstermeat":
            raise ValueError("birdcage_refuses_raw_monstermeat: cook monstermeat before feeding birdcage")
        if target_prefab == "bunnyman" and prefab in BUNNYMAN_HOSTILE_ITEMS:
            raise ValueError("bunnyman_meat_ban: cannot give meat/egg/hambat to bunnyman")
        return clean

    if op == "kite_to_landmark":
        landmark = raw.get("target_landmark")
        if not isinstance(landmark, str) or landmark not in VALID_KITE_LANDMARKS:
            raise ValueError(f"invalid_target_landmark: '{landmark}' is not in {sorted(VALID_KITE_LANDMARKS)}")
        if not (_is_finite_num(raw.get("x")) and _is_finite_num(raw.get("z"))):
            raise ValueError("invalid_coordinates: kite_to_landmark requires finite numeric x and z")
        clean = {"target_landmark": landmark, "x": float(raw["x"]), "z": float(raw["z"])}
        _parse_optional_camp_coords(raw, clean)
        if "camp_x" in clean:
            if math.hypot(clean["x"] - clean["camp_x"], clean["z"] - clean["camp_z"]) < KITE_MIN_CAMP_DISTANCE:
                raise ValueError("never_kite_toward_camp: kite destination must be >= 36.0 units from camp")
        return clean

    if op == "sleep_in_tent":
        if "prefab" in raw:
            prefab = raw["prefab"]
            if not isinstance(prefab, str) or prefab not in SAFE_SLEEP_STRUCTURES:
                raise ValueError(f"not_in_sleep_whitelist: '{prefab}' is not in SAFE_SLEEP_STRUCTURES")
        else:
            prefab = "tent"
        clean = {"prefab": prefab}
        if "target_guid" in raw:
            if not _is_pos_int(raw["target_guid"]):
                raise ValueError("invalid_target_guid: target_guid must be a positive integer")
            clean["target_guid"] = raw["target_guid"]
        if "min_hunger_ratio" in raw:
            ratio = raw["min_hunger_ratio"]
            if not _is_finite_num(ratio) or not (SLEEP_MIN_HUNGER_RATIO_MIN <= float(ratio) <= SLEEP_MIN_HUNGER_RATIO_MAX):
                raise ValueError("invalid_min_hunger_ratio: min_hunger_ratio must be between 0.15 and 0.80")
            clean["min_hunger_ratio"] = float(ratio)
        if "max_duration_s" in raw:
            dur = raw["max_duration_s"]
            if not _is_finite_num(dur) or not (SLEEP_MAX_DURATION_MIN <= float(dur) <= SLEEP_MAX_DURATION_MAX):
                raise ValueError("invalid_max_duration_s: max_duration_s must be between 2.0 and 300.0")
            clean["max_duration_s"] = float(dur)
        return clean

    raise ValueError("Unsupported next-gen primitive: " + str(op))


def validate_nextgen_runtime_safety(op, args, snapshot):
    """Raise for direct validators while the planner and bridge consume reason tuples."""
    error = check_nextgen_safety(op, args, snapshot)
    if error is not None:
        raise ValueError(f"{error[0]}: {error[1]}")


def _trap_at(site, target):
    return (isinstance(site, dict) and _is_pos_int(site.get("guid"))
            and all(_is_finite_num(p.get(k)) for p in (site, target) for k in ("x", "z"))
            and math.hypot(site["x"]-target["x"], site["z"]-target["z"]) < .4)


def _own_trap_at(snapshot, target):
    # Lua reports only this actor's set/sprung traps, not remembered holes.
    return any(_trap_at(t, target) for t in (snapshot.get("camp_work") or {}).get("rabbit_traps") or ())


def _optional_route(task):
    return task["target"]["type"] in ("inventory", "explore", "move_to") and not any(
        task.get(k) for k in ("at", "start_at", "deadline", "depends_on_team", "team_depends_on"))


def _flexible(task):
    return not (any(task.get(k) for k in ("at", "start_at", "end_at", "duration", "deadline",
                                         "team_depends_on", "depends_on_team"))
                or any(":" in key for key in task.get("depends_on", ())))


def _incidental(task):
    """Optional detours only. Never classify food, fuel for light, or a craft as a trinket."""
    target = task["target"]
    if (target["type"] == "inventory" and not target.get("recipe_id") and _flexible(task)
            and target.get("prefab") in {"petals", "petals_evil", "pinecone", "feather_crow", "feather_robin"}):
        return target["prefab"]


def _camp_trip(target, observed):
    if target["type"] == "return_home":
        return True
    if target["type"] != "visit_building":
        return False
    home = _resolve_camp_anchor({}, observed)
    for b in (observed.get("places") or {}).get("buildings") or ():
        if b.get("id") == target.get("building_id") and b.get("status") not in ("missing", "unavailable"):
            return bool(home and number(b.get("x")) and number(b.get("z"))
                        and math.dist(home, (b["x"], b["z"])) <= 24)
    return False


def _nearby_webs(observed):
    """Use current web sightings, not a permanent exclusion around old map markers."""
    sites = (observed.get("places") or {}).get("buildings") or ()
    pois = (observed.get("perception") or {}).get("pois") or ()
    return {(p["x"], p["z"]) for p in (*pois, *sites)
            if p.get("prefab") == "spiderden" and p.get("status", "observed") == "observed"
            and number(p.get("x")) and number(p.get("z"))}


def _enters_web(pos, point, webs):
    if not webs or not all(number(p.get(k)) for p in (pos, point) for k in ("x", "z")):
        return False
    dx, dz = point["x"] - pos["x"], point["z"] - pos["z"]
    length_sq = dx*dx + dz*dz
    if not length_sq:
        return False
    for x, z in webs:
        rx, rz = x - pos["x"], z - pos["z"]
        t = min(1, (rx*dx + rz*dz) / length_sq)
        # Allow lateral or outward movement when already on a web.
        if t > 0 and (rx - t*dx)**2 + (rz - t*dz)**2 < 13**2:
            return True
    return False


def _outbound_review(task, args, observed, *, encounters=0):
    """Price an optional outward leg again, including the trip back without loot."""
    target = task["target"]
    kind = target["type"]
    if not _optional_route(task):
        return
    buddy, world = observed.get("buddy") or {}, observed.get("world") or {}
    phase = world.get("phase")
    home = _resolve_camp_anchor({}, observed)
    pos = buddy.get("position") or {}
    # For a mapped destination count the whole journey, not only the next waypoint.
    goal = target if kind == "move_to" else args
    hunger = buddy.get("hunger")
    if (not home or observed.get("escape") or phase not in ("day", "dusk", "night")
            or not number(hunger) or not all(number(p.get(k)) for p in (pos, goal) for k in ("x", "z"))):
        return
    here, there = (pos["x"], pos["z"]), (goal["x"], goal["z"])
    direct, back = math.dist(here, home), math.dist(there, home)
    # Keep camp chores, inward travel and short sidesteps available.
    if back <= max(20, direct + 2) or math.dist(here, there) < 4:
        return
    left = world.get("seconds_until_next_phase")
    if phase == "day":
        dusk = (world.get("phase_duration_seconds") or {}).get("dusk")
        left = left + dusk if number(left) and number(dusk) else None
    elif phase == "night":
        left = 0
    # Count a real, safe bite, never a hoped-for drop or another actor's food.
    bag = buddy.get("inventory") or {}
    snack = max((f["hunger_delta"] for f in observed.get("foods") or ()
                 if bag.get(f.get("prefab"), 0) and not f.get("container_guid")
                 and number(f.get("count",1)) and f.get("count",1)>0
                 and "seeds" not in f["prefab"] and f["prefab"] != "acorn"
                 and not (f.get("spoiled") or f.get("stale")) and f.get("freshness") not in ("stale", "spoiled")
                 and number(f.get("hunger_delta")) and f["hunger_delta"] > 0
                 and all(number(f.get(k)) and f[k] >= 0 for k in ("health_delta", "sanity_delta"))), default=0)
    budget = trip_budget(math.dist(here, there), back, direct, hunger, snack, left, dusk=phase=="dusk")
    cap = buddy.get("hunger_max")
    urgent = number(cap) and cap > 0 and hunger <= .2*cap
    contested = encounters >= (2 if phase=="dusk" or urgent else 3)
    if not (budget["short_food"] or budget["late"] or budget["tight"] or contested):
        return
    return dict(budget, day=world.get("day"), phase=phase, contested=contested, encounters=encounters)


def _repeated_forage_leg(task, record, point, pos):
    """A local snack detour must not shuttle between the same grid points."""
    if not task["id"].startswith("0_snack_") or task["target"]["type"] != "move_to":
        return False
    trail = record.get("waypoint_origins", ())
    if len(trail) < 3:
        return False
    destination = (task["target"]["x"], task["target"]["z"])
    here = (pos["x"], pos["z"])
    candidate = (point["x"], point["z"])
    return (any(math.dist(candidate, start) <= 1.5 for start in trail)
            and math.dist(here, destination) >= min(math.dist(p, destination) for p in trail) - 1)


def check_nextgen_safety(op, args, snapshot):
    """Evaluate snapshot-dependent safety invariants. Returns (reason, detail) or None if safe."""
    snap = snapshot if isinstance(snapshot, dict) else {}
    buddy = snap.get("buddy") or {}
    world = snap.get("world") or {}

    if op == "prepare_rabbit":
        held = (snap.get("camp_work") or {}).get("rabbit_meal") or {}
        if (snap.get("is_self") or buddy.get("dead") or snap.get("escape") or snap.get("guarding")
                or (world.get("phase") == "night" and not buddy.get("in_light"))
                or not (buddy.get("inventory") or {}).get("rabbit")
                or held.get("guid") != args["target_guid"] or held.get("ready") is not True):
            return ("rabbit_unavailable", "Recheck live carried rabbit, safety and normal loot")
        return None

    if op == "check_rabbit_trap":
        traps = (snap.get("camp_work") or {}).get("rabbit_traps") or ()
        if (world.get("phase") not in ("day", "dusk") or snap.get("escape") or snap.get("guarding")
                or not any(t.get("guid") == args["target_guid"] and t.get("ready") is True for t in traps)):
            return ("trap_unavailable", "Recheck your own visible trap with loot in daylight")
        return None

    if op == "abigail_command":
        offered = snap.get("sister_commands") or {}
        if (buddy.get("prefab") != "wendy" or buddy.get("dead") or snap.get("is_self")
                or not snap.get("sister_summoned") or not _is_pos_int(offered.get("flower_guid"))
                or not ((args.get("sister_action") == "escape" and offered.get("escape") is True)
                        or (args.get("sister_action") == "dash"
                            and args.get("target_guid") in (offered.get("dash_targets") or ())))):
            return ("sister_command_unavailable", "Recheck the flower, cooldown and visible targets")
        return None

    if op == "beefalo_bell":
        info = snap.get("beefalo_hunt") or {}
        flag = "can_" + args["bell_action"]
        if (snap.get("host_manager") is not True or not _is_pos_int(buddy.get("guid"))
                or (snap.get("owner") or {}).get("guid") != buddy["guid"]
                or not _is_pos_int(info.get("bell_guid")) or info.get("other_bond")
                or not any(e.get("guid") == args["target_guid"] and e.get(flag) is True
                           for e in info.get("animals") or ())):
            return ("bell_or_beefalo_unavailable", "Recheck the visible animal and carried hunting bell")
        return None

    if op == "use_inventory_item":
        prefab = args["prefab"]
        buddy_prefab = buddy.get("prefab")
        if prefab not in SAFE_USE_ITEMS:
            return ("not_in_use_whitelist", f"'{prefab}' is not in SAFE_USE_ITEMS")
        if prefab in WATHGRITHR_BATTLESONGS:
            if buddy_prefab != "wathgrithr":
                return ("wathgrithr_only", f"Only wathgrithr can sing '{prefab}'")
            inventory = buddy.get("inventory")
            count = inventory.get(prefab) if isinstance(inventory, dict) else None
            if isinstance(count, dict):
                count = count.get("count", 1)
            if isinstance(inventory, (list, tuple)):
                for row in inventory:
                    if row == prefab:
                        count = 1
                        break
                    if isinstance(row, dict) and (row.get("prefab") or row.get("item") or row.get("name")) == prefab:
                        count = row.get("count", 1)
                        if _is_finite_num(count) and count >= 1:
                            break
            if not _is_finite_num(count) or count < 1:
                return ("item_not_in_inventory", f"'{prefab}' must be carried by wathgrithr")

            skills = snap.get("character_skills")
            active = skills.get("active") if isinstance(skills, dict) else None
            req = WATHGRITHR_SONG_SKILL_REQ.get(prefab)
            if req and isinstance(active, (list, tuple)) and req not in active:
                return ("skill_required", f"'{prefab}' requires '{req}'")
            if not isinstance(active, (list, tuple)):
                active = ()

            stage = snap.get("wathgrithr_stage")
            if isinstance(stage, dict):
                if prefab not in WATHGRITHR_INSTANT_SONGS:
                    songs = stage.get("active_songs")
                    slots = stage.get("available_slots")
                    if isinstance(songs, (list, tuple)):
                        if prefab in songs:
                            return ("song_already_active", f"'{prefab}' is already active")
                        if _is_finite_num(slots) and len(songs) >= slots:
                            reason = "inspiration_too_low" if slots <= 0 else "song_slots_full"
                            return (reason, f"No free battle song slot for '{prefab}'")
                else:
                    for row in stage.get("carried_songs") or ():
                        if not isinstance(row, dict) or row.get("prefab") != prefab:
                            continue
                        if row.get("cooldown_ready") is False:
                            return ("song_on_cooldown", f"'{prefab}' is recharging")
                        if row.get("can_sing") is False and row.get("reason"):
                            return (row["reason"], f"Cannot sing '{prefab}'")
                        break
                    inspiration = stage.get("inspiration")
                    if (_is_finite_num(inspiration) and inspiration < 16.66
                            and "wathgrithr_songs_instantsong_cd" not in active):
                        return ("inspiration_too_low", f"Insufficient inspiration for '{prefab}'")
            return None
        if prefab.startswith("book_") and isinstance(buddy_prefab, str) and buddy_prefab and buddy_prefab != "wickerbottom":
            return ("book_requires_wickerbottom", f"Only wickerbottom can read '{prefab}', got '{buddy_prefab}'")
        if prefab == "book_tentacles":
            camp = _resolve_camp_anchor(args, snap)
            pos = buddy.get("position") or {}
            if camp is not None and _is_finite_num(pos.get("x")) and _is_finite_num(pos.get("z")):
                dist = math.hypot(float(pos["x"]) - camp[0], float(pos["z"]) - camp[1])
                if dist < BOOK_TENTACLES_MIN_CAMP_DISTANCE:
                    return (
                        "book_tentacles_too_close_to_camp",
                        f"book_tentacles blocked at {dist:.1f} units from camp (min {BOOK_TENTACLES_MIN_CAMP_DISTANCE:.1f})",
                    )
        return None

    if op == "ignite_ground_item":
        target_pt = None
        if _is_finite_num(args.get("x")) and _is_finite_num(args.get("z")):
            target_pt = (float(args["x"]), float(args["z"]))
        if "target_guid" in args:
            ent = _lookup_snapshot_entity(snap, args["target_guid"])
            if ent is not None:
                ent_prefab = ent.get("prefab")
                if isinstance(ent_prefab, str) and ent_prefab and ent_prefab not in SAFE_IGNITE_PREFABS:
                    return (
                        "not_in_ignite_whitelist",
                        f"Observed entity guid={args['target_guid']} has disallowed prefab '{ent_prefab}'",
                    )
                if target_pt is None and _is_finite_num(ent.get("x")) and _is_finite_num(ent.get("z")):
                    target_pt = (float(ent["x"]), float(ent["z"]))
        if target_pt is None:
            pos = buddy.get("position") or {}
            if _is_finite_num(pos.get("x")) and _is_finite_num(pos.get("z")):
                target_pt = (float(pos["x"]), float(pos["z"]))
        camp = _resolve_camp_anchor(args, snap)
        if camp is not None and target_pt is not None:
            dist = math.hypot(target_pt[0] - camp[0], target_pt[1] - camp[1])
            if dist < IGNITE_MIN_CAMP_DISTANCE:
                return (
                    "too_close_to_camp",
                    f"ignite_ground_item blocked at {dist:.1f} units from camp (min {IGNITE_MIN_CAMP_DISTANCE:.1f})",
                )
        return None

    if op == "drop_item_stack":
        prefab = args["prefab"]
        phase = str(world.get("phase") or "").strip().lower()
        if phase == "night" and prefab in PORTABLE_LIGHT_ITEMS:
            usable_by_prefab = _usable_portable_lights(snap)
            total_usable = sum(usable_by_prefab.values())
            if total_usable <= 1:
                return (
                    "night_last_light_protected",
                    f"Cannot drop portable light '{prefab}' at night with {total_usable} usable light(s)",
                )
            usable_of_prefab = usable_by_prefab.get(prefab, 0)
            drop_qty = usable_of_prefab if args.get("whole_stack") else min(usable_of_prefab, args.get("count", 1))
            if total_usable - drop_qty <= 0:
                return (
                    "night_last_light_protected",
                    f"Dropping '{prefab}' at night would leave 0 usable portable lights",
                )
        return None

    if op == "deploy_structure_item":
        if args["prefab"] == "trap":
            # A local reflex can use the item while the model is still planning.
            camp = snap.get("camp_work") or {}
            if _own_trap_at(snap, args):
                return ("trap_already_set", "A personal trap is already at this hole")
            if (not (buddy.get("inventory") or {}).get("trap")
                    or not any(_trap_at(h, args) and not h.get("occupied") and not h.get("collapsed")
                               and h["guid"] not in (snap.get("_team_claimed_guids") or ())
                               for h in camp.get("rabbit_holes") or ())):
                return ("rabbit_hole_unavailable", "Recheck carried trap and visible open hole")
        if args["prefab"] == "trap_teeth":
            camp = _resolve_camp_anchor(args, snap)
            if camp is not None:
                dist = math.hypot(float(args["x"]) - camp[0], float(args["z"]) - camp[1])
                if dist < TRAP_TEETH_MIN_CAMP_DISTANCE:
                    return (
                        "trap_too_close_to_camp",
                        f"trap_teeth blocked at {dist:.1f} units from camp (min {TRAP_TEETH_MIN_CAMP_DISTANCE:.1f})",
                    )
        return None

    if op == "give_entity":
        target_prefab = args["target_prefab"]
        prefab = args["prefab"]
        if target_prefab == "birdcage" and prefab == "monstermeat":
            return ("birdcage_refuses_raw_monstermeat", "Birdcage refuses raw monstermeat")
        if target_prefab == "pigman":
            moon = str(world.get("moon_phase") or "").strip().lower()
            if moon in {"full", "full_moon", "fullmoon"} or bool(world.get("isfullmoon")):
                return ("pigman_full_moon_werepig", "Cannot give items to pigman during a full moon")
        if target_prefab == "bunnyman":
            if prefab in BUNNYMAN_HOSTILE_ITEMS:
                return ("bunnyman_meat_ban", f"Cannot give '{prefab}' to bunnyman")
            inv = buddy.get("inventory") if isinstance(buddy.get("inventory"), dict) else {}
            for item_prefab, qty in inv.items():
                if item_prefab in BUNNYMAN_HOSTILE_ITEMS and _is_finite_num(qty) and qty > 0:
                    return ("bunnyman_meat_ban", f"Cannot approach bunnyman while carrying '{item_prefab}'")
            for row in snap.get("equipment") or []:
                if isinstance(row, dict) and row.get("prefab") in BUNNYMAN_HOSTILE_ITEMS:
                    return ("bunnyman_meat_ban", f"Cannot approach bunnyman with equipment '{row['prefab']}'")
            for row in snap.get("foods") or []:
                if isinstance(row, dict) and row.get("prefab") in BUNNYMAN_HOSTILE_ITEMS:
                    qty = row.get("count", 1)
                    if _is_finite_num(qty) and qty > 0:
                        return ("bunnyman_meat_ban", f"Cannot approach bunnyman while carrying food '{row['prefab']}'")
        return None

    if op == "kite_to_landmark":
        camp = _resolve_camp_anchor(args, snap)
        if camp is not None:
            dist = math.hypot(float(args["x"]) - camp[0], float(args["z"]) - camp[1])
            if dist < KITE_MIN_CAMP_DISTANCE:
                return (
                    "never_kite_toward_camp",
                    f"kite_to_landmark destination is {dist:.1f} units from camp (min {KITE_MIN_CAMP_DISTANCE:.1f})",
                )
        return None

    if op == "sleep_in_tent":
        prefab = args.get("prefab", "tent")
        if not isinstance(prefab, str) or prefab not in SAFE_SLEEP_STRUCTURES:
            return ("not_in_sleep_whitelist", f"'{prefab}' is not in SAFE_SLEEP_STRUCTURES")
        if "target_guid" in args:
            ent = _lookup_snapshot_entity(snap, args["target_guid"])
            if ent is not None:
                ent_prefab = ent.get("prefab")
                if isinstance(ent_prefab, str) and ent_prefab and ent_prefab not in SAFE_SLEEP_STRUCTURES:
                    return (
                        "not_in_sleep_whitelist",
                        f"Observed entity guid={args['target_guid']} has disallowed sleep prefab '{ent_prefab}'",
                    )
        buddy_prefab = str(buddy.get("prefab") or buddy.get("character") or "").strip().lower()
        if buddy_prefab == "wickerbottom":
            return ("insomniac_cannot_sleep", "Wickerbottom is an insomniac and cannot sleep")
        phase = str(world.get("phase") or "").strip().lower()
        if phase:
            if prefab == "tent" and phase not in {"dusk", "night"}:
                return ("tent_requires_dusk_or_night", f"tent requires dusk or night, got '{phase}'")
            if prefab == "siestahut" and phase != "day":
                return ("siestahut_requires_day", f"siestahut requires day, got '{phase}'")
        hunger, hunger_max = buddy.get("hunger"), buddy.get("hunger_max")
        if _is_finite_num(hunger) and _is_finite_num(hunger_max) and float(hunger_max) > 0.0:
            ratio = float(hunger) / float(hunger_max)
            if ratio <= SLEEP_MIN_HUNGER_FLOOR:
                return (
                    "hunger_too_low_to_sleep",
                    f"Hunger ratio {ratio:.2f} must be > {SLEEP_MIN_HUNGER_FLOOR:.2f} to sleep",
                )
        pos = buddy.get("position") or {}
        for enemy in snap.get("enemies") or []:
            if not isinstance(enemy, dict):
                continue
            if enemy.get("targeting_buddy") is True:
                return ("threat_nearby_cannot_sleep", "Cannot sleep while an enemy is targeting buddy")
            if enemy.get("hostile") is True:
                dist = float(enemy["distance"]) if _is_finite_num(enemy.get("distance")) else None
                if (
                    dist is None
                    and _is_finite_num(enemy.get("x")) and _is_finite_num(enemy.get("z"))
                    and _is_finite_num(pos.get("x")) and _is_finite_num(pos.get("z"))
                ):
                    dist = math.hypot(float(enemy["x"]) - float(pos["x"]), float(enemy["z"]) - float(pos["z"]))
                if dist is not None and dist <= SLEEP_THREAT_RADIUS:
                    return (
                        "threat_nearby_cannot_sleep",
                        f"Cannot sleep with hostile enemy within {dist:.1f} units (min > {SLEEP_THREAT_RADIUS:.1f})",
                    )
        return None

    return None


def _enrich_camp_anchor(args, target, observed):
    if "camp_x" in target and "camp_z" in target:
        args["camp_x"] = target["camp_x"]
        args["camp_z"] = target["camp_z"]
        return
    home = (observed.get("places") or {}).get("home") or {}
    if _is_finite_num(home.get("x")) and _is_finite_num(home.get("z")):
        args["camp_x"] = float(home["x"])
        args["camp_z"] = float(home["z"])


def _drop_retry_key(target):
    """General pickup orders only. A GUID-bound order must never change target."""
    if (target.get("type") != "inventory" or "pickup_guid" in target
            or target.get("recipe_id") or target.get("hammer_guid") or target.get("dig_guid")):
        return None
    product = target.get("prefab")
    if product == "log":
        return "missing_logs"  # Keep compatibility with existing task records.
    if product in ("ice", "silk", "gears", "pigskin", "houndstooth", "horn", "beefalowool"):
        return "missing_" + product


def _nearby_matches(row, target):
    if row.get("product") != target["prefab"]:
        return False
    if row.get("nest_lure") and ("pickup_guid" not in target or target.get("allow_search") is not False):
        return False
    if "pickup_guid" in target:
        if row.get("can_take") is not True or row.get("guid")!=target["pickup_guid"]:
            return False
        if row.get("kind")=="pick":
            return row.get("prefab")=="tallbirdnest" and target["prefab"]=="tallbirdegg"
        return row.get("kind")=="pickup" and row.get("prefab")==target["prefab"]
    source_prefabs = target.get("source_prefabs")
    if source_prefabs and row.get("kind") != "pickup" and row.get("prefab") != target["prefab"]:
        if row.get("prefab") not in source_prefabs:
            return False
    return True


def _work_matches(row, target):
    if row.get("work") == "HAMMER" or "hammer_guid" in target:
        return (row.get("work") == "HAMMER" and row.get("prefab") in ("pighouse", "pighead")
                and target.get("prefab") == "pigskin" and target.get("hammer_guid") is not None
                and row.get("guid") == target["hammer_guid"] and target.get("allow_search") is False)
    if target["prefab"] not in row.get("products", []):
        return False
    if "dig_guid" in target:
        if row.get("work") != "DIG" or row.get("guid") != target["dig_guid"] or not row.get("wild_ready"):
            return False
    source_prefabs = target.get("source_prefabs")
    if source_prefabs and row.get("prefab") not in source_prefabs:
        return False
    return True


def _work_score(row, observed):
    """Default work heuristic: softly protect trees near home and prefer larger trees."""
    in_home = 0
    if row.get("work") == "CHOP" and number(row.get("x")) and number(row.get("z")):
        home = (observed.get("places") or {}).get("home") or {}
        if number(home.get("x")) and number(home.get("z")):
            if math.hypot(row["x"] - home["x"], row["z"] - home["z"]) <= HOME_TREE_PROTECTION_RADIUS:
                in_home = 1
    dist = row.get("distance", 99)
    stage_bonus = min(4.0, max(0, (row.get("stage") or 1) - 1) * 1.5) if row.get("work") == "CHOP" else 0.0
    return (in_home, dist - stage_bonus, dist)


def collection_prefab(prefab, state):
    rows = state.get("nearby") or []
    products = {row.get("product") for row in rows}
    inventory = (state.get("buddy") or {}).get("inventory") or {}
    if prefab in products or prefab in inventory:
        return prefab
    matching = {row["product"] for row in rows if row.get("prefab") == prefab and row.get("product")}
    return matching.pop() if len(matching) == 1 else RESOURCE_NAMES.get(prefab, prefab)


def capabilities(observed):
    return sorted(CAPABILITIES.intersection(observed.get("capabilities") or []))


SEASONAL_GEAR_RECIPES = {
    "winter": ("beefalohat", "winterhat", "earmuffshat"),
    "summer": ("eyebrellahat", "icehat", "umbrella", "strawhat", "grass_umbrella"),
    "rain": ("eyebrellahat", "raincoat", "rainhat", "umbrella", "grass_umbrella"),
}
THERMAL_FIRE_RECIPES = {
    "heat": ("firepit", "campfire"),
    "cool": ("coldfirepit", "coldfire"),
}

_seasonal_gear_equip = seasonal_gear_equip


def _ready_recipe(observed, names, *, placement=False):
    recipes = observed.get("recipes") or {}
    for rid in names:
        row = recipes.get(rid) or {}
        if row.get("supported") and row.get("ready") and bool(row.get("placement")) == placement:
            return rid
    return None


def _seasonal_gear_craft(observed, need):
    if "craft" not in capabilities(observed):
        return None
    recipes_for_need = SEASONAL_GEAR_RECIPES.get(need)
    if not recipes_for_need:
        return None
    gear = [r for r in observed.get("equipment", []) if r.get("usable")]
    if need in {"winter", "summer"}:
        has_gear = any(
            ((r.get("insulation") or 0) > 0 and r.get("insulation_type") == need)
            or r.get("prefab") in recipes_for_need
            for r in gear
        )
    else:
        has_gear = any((r.get("waterproof") or 0) > 0 or r.get("prefab") in recipes_for_need for r in gear)
    if has_gear:
        return None
    return _ready_recipe(observed, recipes_for_need, placement=False)


def _place_thermal_fire(observed, kind):
    if "place" not in capabilities(observed):
        return None
    point = (observed.get("buddy") or {}).get("position") or {}
    if not (number(point.get("x")) and number(point.get("z"))):
        return None
    rid = _ready_recipe(observed, THERMAL_FIRE_RECIPES.get(kind, ()), placement=True)
    if rid is None:
        return None
    return "place", {"recipe_id": rid, "x": point["x"], "z": point["z"], "radius": 6}


def pond_offered(snapshot, guid):
    """Only a present, actionable freshwater pond in this actor's snapshot."""
    fishing = snapshot.get("fishing") or {}
    if (type(guid) is not int or not 0 < guid < 2**53 or snapshot.get("is_self")
            or "pond_fish" not in capabilities(snapshot) or not isinstance(fishing, dict)
            or fishing.get("rod") is not True or not isinstance(fishing.get("ponds"), list)
            or (snapshot.get("world") or {}).get("phase") == "night" or snapshot.get("escape")):
        return False
    return any(isinstance(p, dict) and type(p.get("guid")) is int and p["guid"] == guid
               and number(p.get("distance")) and 0 <= p["distance"] <= 12 for p in fishing["ponds"])


def validate_target(target, *, supported=CAPABILITIES):
    kind = target.get("type")
    if kind in TRANSFER_TARGETS:
        required = "storage" if kind in STORAGE_TARGETS else kind
        if required not in supported:
            raise ValueError("Unsupported companion capability: " + required)
        clean = validate_transfer(target)
        # Only the live food list can authorize a single emergency blue cap.
        if (kind == "eat" and clean["prefab"] in RAW_CAPS
                and (clean["prefab"] != "blue_cap" or clean["count"] != 1)):
            raise ValueError("Raw mushrooms require a single eligible blue cap")
        return clean
    if kind == "refuel":
        if "refuel" not in supported:
            raise ValueError("Unsupported companion capability: refuel")
        return validate_refuel(target)
    if kind in {"cook_meal", "harvest_meal", "ignite_tree"}:
        capability = "cook_meal" if kind == "harvest_meal" else kind
        if capability not in supported:
            raise ValueError("Unsupported companion capability: " + kind)
        return {"type": kind, **validate_camp_target(target)}
    required = {"inventory": "craft" if "recipe_id" in target else "collect", "structure": "place", "equip": "equip",
                "unequip": "unequip", "visit_building": "visit_building", "set_home": "home", "return_home": "home",
                "stay_home": "home", "hunger_ratio": "hunger", "health_ratio": "heal", "thermal_comfort": "thermal",
                "attack": "combat", "defend_owner": "combat", "explore": "search",
                "farm_plot": "farm_plot", "pond_fish": "pond_fish", "deploy": "deploy", "fertilize": "fertilize", "dry_meat": "dry_meat",
                "use_inventory_item": "use_inventory_item", "ignite_ground_item": "ignite_ground_item",
                "drop_item_stack": "drop_item_stack", "deploy_structure_item": "deploy_structure_item",
                "give_entity": "give_entity", "kite_to_landmark": "kite_to_landmark",
                "sleep_in_tent": "sleep_in_tent", "abigail_command": "abigail_command", "beefalo_bell": "beefalo_bell",
                "check_rabbit_trap": "check_rabbit_trap", "prepare_rabbit": "prepare_rabbit", "query_recipe": "recipes",
                "move_to": "move", "return_owner": "follow", "follow": "follow", "stay": "stay"}
    if kind not in required or required[kind] not in supported:
        raise ValueError("Unsupported companion task target/capability: " + str(kind))
    fields = {"inventory": {"type", "prefab", "count", "recipe_id", "allow_search", "source_prefabs", "pickup_guid", "dig_guid", "hammer_guid"},
              "move_to": {"type", "x", "z", "arrival_radius"},
              "explore": {"type", "cells", "direction", "stop_on_products", "stop_on_pois"},
              "farm_plot": {"type","plot_id","count","cells"},
              "pond_fish": {"type", "pond_guid"},
              "abigail_command": {"type"} | NEXTGEN_ALLOWED_FIELDS["abigail_command"],
              "beefalo_bell": {"type"} | NEXTGEN_ALLOWED_FIELDS["beefalo_bell"],
              "check_rabbit_trap": {"type", "target_guid"},
              "prepare_rabbit": {"type", "target_guid"},
              "query_recipe": {"type", "recipe_id"},
              "deploy": {"type", "prefab", "count", "x", "z", "radius", "nursery"},
              "fertilize": {"type", "count", "plant_guid"},
              "dry_meat": {"type", "building_id", "prefab"},
              "use_inventory_item": {"type"} | NEXTGEN_ALLOWED_FIELDS["use_inventory_item"],
              "ignite_ground_item": {"type"} | NEXTGEN_ALLOWED_FIELDS["ignite_ground_item"],
              "drop_item_stack": {"type"} | NEXTGEN_ALLOWED_FIELDS["drop_item_stack"],
              "deploy_structure_item": {"type"} | NEXTGEN_ALLOWED_FIELDS["deploy_structure_item"],
              "give_entity": {"type"} | NEXTGEN_ALLOWED_FIELDS["give_entity"],
              "kite_to_landmark": {"type"} | NEXTGEN_ALLOWED_FIELDS["kite_to_landmark"],
              "sleep_in_tent": {"type"} | NEXTGEN_ALLOWED_FIELDS["sleep_in_tent"],
              "structure": {"type", "prefab", "recipe_id", "x", "z", "radius", "placement"},
              "equip": {"type", "prefab"}, "unequip": {"type", "prefab"}, "visit_building": {"type", "building_id"},
              "set_home": {"type", "anchor_id"}, "return_home": {"type", "home_id"}, "stay_home": {"type", "home_id", "radius"},
              "hunger_ratio": {"type", "at_least"},
              "health_ratio": {"type", "at_least"},
              "thermal_comfort": {"type", "min_temp", "max_temp", "charge_heatrock", "max_moisture"},
              "attack": {"type", "target_guid", "prefab", "count", "min_health_ratio"},
              "defend_owner": {"type", "min_health_ratio"}}
    allowed = fields.get(kind, {"type"})
    extra = set(target) - allowed
    if extra:
        names = [name if isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", name)
                 else "<invalid field name>" for name in extra]
        detail = f"Unsupported companion target fields for {kind}: {', '.join(sorted(names)[:6])}; allowed: {', '.join(sorted(allowed))}"
        if kind == "return_owner" and "at" in extra:
            detail += ". Move target.at to tasks[].at alongside target"
        raise ValueError(detail)
    if kind == "query_recipe":
        rid = target.get("recipe_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", rid):
            raise ValueError("Expected one exact recipe id")
        return {"type": kind, "recipe_id": rid}
    if kind == "farm_plot":
        key = target.get("plot_id")
        if not isinstance(key, str) or not re.fullmatch(r"(?:(?:pick|water|tend|fill|weed|level|split|gather|bird(?:loot|tomato|potato|asparagus|garlic|onion|seeds|check|bait|store|set))_[0-9]{1,16}|feed_[0-9]{1,16}_[a-z_]{1,22}|sow_[0-9]{1,16}_(?:[a-z]{1,20}_)?seeds|(?:plow|till)_-?[0-9]{1,6}_-?[0-9]{1,6})", key):
            raise ValueError("Expected one observed farm plot option")
        result = {"type":kind,"plot_id":key}
        if "count" in target:
            count = target["count"]
            if type(count) is not int or not 1 <= count <= 9 or key.split("_", 1)[0] not in farm_queue.RECEIPTS:
                raise ValueError("Expected 1..9 strokes of till, sow, tend, level, weed, water or feed")
            result["count"] = count
        if "cells" in target:
            cells = target["cells"]
            if (not key.startswith("sow_") or not isinstance(cells, list)
                    or not 1 <= len(cells) <= 9 or len(cells) != result.get("count", len(cells))
                    or not all(type(c) is int and 1 <= c <= 9 for c in cells) or len(set(cells)) != len(cells)):
                raise ValueError("Expected distinct sowing cells 1..9 matching the count")
            result.update(cells=list(cells), count=len(cells))
        return result
    if kind == "pond_fish":
        guid = target.get("pond_guid")
        if type(guid) is not int or not 0 < guid < 2**53:
            raise ValueError("Expected one observed pond_guid")
        return {"type":kind, "pond_guid":guid}
    if kind == "visit_building":
        identity = target.get("building_id")
        if not isinstance(identity, str) or not re.fullmatch(r"building:[0-9]{1,16}", identity):
            raise ValueError("Visit requires a remembered building_id")
        return {"type": kind, "building_id": identity}
    if kind in {"set_home", "return_home", "stay_home"}:
        field = "anchor_id" if kind == "set_home" else "home_id"
        value = target.get(field)
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_:.-]{1,100}", value):
            raise ValueError("Place target requires an observed " + field)
        if kind == "set_home" and not re.fullmatch(r"building:[0-9]+", value):
            raise ValueError("Set home requires a building:<GUID> anchor")
        clean = {"type": kind, field: value}
        if kind == "stay_home":
            radius = target.get("radius", 12)
            if type(radius) not in {int, float} or not math.isfinite(radius) or not 6 <= radius <= 30:
                raise ValueError("stay_home radius must be 6-30 world units")
            clean["radius"] = radius
        return clean
    if kind == "hunger_ratio":
        ratio = target.get("at_least")
        if not number(ratio) or not 0 < ratio <= 1:
            raise ValueError("Invalid hunger target")
        return {"type": kind, "at_least": float(ratio)}
    if kind == "health_ratio":
        ratio = target.get("at_least")
        if not number(ratio) or not 0 < ratio <= 1:
            raise ValueError("Invalid health target")
        return {"type": kind, "at_least": float(ratio)}
    if kind == "thermal_comfort":
        min_t = target.get("min_temp", 15)
        max_t = target.get("max_temp", 55)
        if not number(min_t) or not number(max_t) or not 5 <= float(min_t) < float(max_t) <= 65:
            raise ValueError("thermal_comfort requires 5 <= min_temp < max_temp <= 65")
        clean = {"type": kind, "min_temp": float(min_t), "max_temp": float(max_t)}
        if "charge_heatrock" in target:
            mode = target["charge_heatrock"]
            if mode not in {"warm", "cool"}:
                raise ValueError("charge_heatrock must be 'warm' or 'cool'")
            clean["charge_heatrock"] = mode
        if "max_moisture" in target:
            max_m = target["max_moisture"]
            if not number(max_m) or not 5 <= float(max_m) <= 80:
                raise ValueError("max_moisture must be between 5 and 80")
            clean["max_moisture"] = float(max_m)
        return clean
    if kind in {"attack", "defend_owner"}:
        clean = {"type": kind}
        if "min_health_ratio" in target:
            ratio = target["min_health_ratio"]
            if not number(ratio) or not 0.15 <= float(ratio) <= 0.85:
                raise ValueError("min_health_ratio must be between 0.15 and 0.85")
            clean["min_health_ratio"] = float(ratio)
        if kind == "attack":
            has_guid = "target_guid" in target
            has_prefab = "prefab" in target
            if has_guid == has_prefab:
                raise ValueError("attack target requires either target_guid or prefab")
            if has_guid:
                tguid = target["target_guid"]
                if type(tguid) is not int or not 0 < tguid <= 2**53 - 1:
                    raise ValueError("attack target_guid must be a positive integer")
                clean["target_guid"] = tguid
                clean["count"] = 1
            else:
                prefab = target["prefab"]
                if not isinstance(prefab, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", prefab):
                    raise ValueError("attack prefab must be a canonical entity prefab")
                count = target.get("count", 1)
                if type(count) is not int or not 1 <= count <= 20:
                    raise ValueError("attack count must be 1..20")
                clean.update(prefab=prefab, count=count)
        return clean
    if kind == "inventory":
        prefab, count = target.get("prefab"), target.get("count")
        if (not isinstance(prefab, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", prefab)
                or type(count) is not int or not 1 <= count <= 100):
            raise ValueError("Inventory target requires prefab and total count 1..100")
        clean = {"type": kind, "prefab": prefab, "count": count}
        if "hammer_guid" in target:
            if (type(target["hammer_guid"]) is not int or target["hammer_guid"] <= 0
                    or prefab != "pigskin" or target.get("allow_search") is not False
                    or {"recipe_id","pickup_guid","dig_guid","source_prefabs"} & target.keys()):
                raise ValueError("Salvage requires a specific pig house or pig head for pigskin with no alternate work")
            clean["hammer_guid"] = target["hammer_guid"]
        if "pickup_guid" in target:
            if (type(target["pickup_guid"]) is not int or target["pickup_guid"]<=0
                    or target.get("allow_search") is not False or "source_prefabs" in target or "recipe_id" in target or "dig_guid" in target):
                raise ValueError("Ground recovery needs one positive GUID and no alternate source")
            clean["pickup_guid"]=target["pickup_guid"]
        if "dig_guid" in target:
            if (type(target["dig_guid"]) is not int or target["dig_guid"]<=0
                    or target.get("allow_search") is not False or "recipe_id" in target):
                raise ValueError("Nursery dig needs one positive GUID and allow_search=False")
            clean["dig_guid"]=target["dig_guid"]
        if "allow_search" in target:
            if type(target["allow_search"]) is not bool:
                raise ValueError("allow_search must be a boolean")
            clean["allow_search"] = target["allow_search"]
        if "source_prefabs" in target:
            sp = target["source_prefabs"]
            if (not isinstance(sp, list) or not 1 <= len(sp) <= 6
                    or any(not isinstance(s, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", s) for s in sp)):
                raise ValueError("source_prefabs must be a list of 1..6 canonical prefab names")
            clean["source_prefabs"] = list(dict.fromkeys(sp))
        if "recipe_id" in target:
            if not isinstance(target["recipe_id"], str) or not re.fullmatch(r"[a-z0-9_]{1,100}", target["recipe_id"]):
                raise ValueError("Invalid companion recipe_id")
            clean["recipe_id"] = target["recipe_id"]
        return clean
    if kind == "explore":
        cells = target.get("cells", 24)
        if type(cells) is not int or not 4 <= cells <= 256:
            raise ValueError("explore cells must be an integer 4..256")
        clean = {"type": kind, "cells": cells}
        if "direction" in target:
            direction = target["direction"]
            if not isinstance(direction, str) or direction not in EXPLORE_DIRECTIONS:
                raise ValueError("explore direction must be one of north, south, east, west, ne, nw, se, sw")
            clean["direction"] = direction
        if "stop_on_products" in target:
            prods = target["stop_on_products"]
            if (not isinstance(prods, list) or not 1 <= len(prods) <= 6
                    or any(not isinstance(p, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", p) for p in prods)):
                raise ValueError("explore stop_on_products must be 1..6 canonical product prefabs")
            clean["stop_on_products"] = list(dict.fromkeys(prods))
        if "stop_on_pois" in target:
            pois = target["stop_on_pois"]
            if (not isinstance(pois, list) or not 1 <= len(pois) <= 6
                    or any(not isinstance(p, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", p) for p in pois)):
                raise ValueError("explore stop_on_pois must be 1..6 canonical landmark prefabs")
            clean["stop_on_pois"] = list(dict.fromkeys(pois))
        return clean
    if kind in {"equip", "unequip"}:
        prefab = target.get("prefab")
        if not isinstance(prefab, str) or not re.fullmatch(r"[a-z0-9_]{1,60}", prefab):
            raise ValueError("Equipment target requires an item prefab")
        return {"type": kind, "prefab": prefab}
    if kind == "structure":
        clean = validate_target({"type": "inventory", "prefab": target.get("prefab"), "count": 1,
                                 "recipe_id": target.get("recipe_id")}, supported=CAPABILITIES)
        if "placement" in target:
            if any(k in target for k in ("x", "z", "radius")):
                raise ValueError("Structure target accepts either placement or x/z/radius, not both")
            return {"type": kind, "prefab": clean["prefab"], "recipe_id": clean["recipe_id"],
                    "placement": validate_placement(target["placement"])}
        point = validate_point(target)
        radius = target.get("radius", 6)
        if not number(radius) or not 2 <= radius <= 8:
            raise ValueError("Structure placement radius must be 2..8")
        return {"type": kind, "prefab": clean["prefab"], "recipe_id": clean["recipe_id"],
                "x": point["x"], "z": point["z"], "radius": radius}
    if kind == "move_to":
        point = validate_point({"arrival_radius": 2.5, **target})
        return {"type": kind, **point}
    if kind == "deploy":
        prefab = target.get("prefab")
        if not isinstance(prefab, str) or prefab not in DEPLOYABLE_PREFABS:
            raise ValueError("deploy requires a supported plantable prefab: " + ", ".join(sorted(DEPLOYABLE_PREFABS)))
        count = target.get("count", 1)
        if type(count) is not int or not 1 <= count <= 40:
            raise ValueError("deploy count must be 1..40")
        clean = {"type": kind, "prefab": prefab, "count": count}
        if "x" in target or "z" in target:
            pt = validate_point(target)
            clean.update(x=pt["x"], z=pt["z"])
        if "radius" in target:
            r = target["radius"]
            if not number(r) or not 2 <= float(r) <= 12:
                raise ValueError("deploy radius must be 2..12")
            clean["radius"] = float(r)
        if "nursery" in target:
            if type(target["nursery"]) is not bool:
                raise ValueError("deploy nursery must be a boolean")
            clean["nursery"] = target["nursery"]
        return clean
    if kind == "fertilize":
        count = target.get("count", 1)
        if type(count) is not int or not 1 <= count <= 40:
            raise ValueError("fertilize count must be 1..40")
        clean = {"type": kind, "count": count}
        if "plant_guid" in target:
            guid = target["plant_guid"]
            if type(guid) is not int or not 0 < guid < 2**53:
                raise ValueError("fertilize plant_guid must be a positive integer")
            clean["plant_guid"] = guid
        return clean
    if kind == "dry_meat":
        clean = {"type": kind}
        if "building_id" in target:
            bid = target["building_id"]
            if not isinstance(bid, str) or not re.fullmatch(r"building:[0-9]{1,30}", bid):
                raise ValueError("dry_meat building_id must be building:<GUID>")
            clean["building_id"] = bid
        if "prefab" in target:
            prefab = target["prefab"]
            if not isinstance(prefab, str) or prefab not in DRYABLE_MEATS:
                raise ValueError("dry_meat prefab must be a dryable meat")
            clean["prefab"] = prefab
        return clean
    if kind in NEXTGEN_PRIMITIVES:
        return {"type": kind, **validate_nextgen_args(kind, {k: v for k, v in target.items() if k != "type"})}
    return {"type": kind}


def validate_board(raw, day, *, observed=None):
    supported = capabilities(observed) if observed is not None else CAPABILITIES
    return validate_goals(raw, day, target_validator=lambda target: validate_target(target, supported=supported))


def actor_state(observed):
    """Only normalize observed facts; never invent a map, hunger maximum or recipes."""
    buddy = observed.get("buddy") or {}
    vitals = {"dead": buddy.get("dead")}
    for key in ("health", "health_max", "hunger", "hunger_max", "sanity", "sanity_max",
                "moisture", "moisture_max", "freezing", "overheating", "temperature"):
        if key in buddy:
            vitals[key] = buddy.get(key)
    inventory = buddy.get("inventory") or {}
    result = {"player": {"guid": buddy.get("guid"), "position": copy.deepcopy(buddy.get("position")),
                         "vitals": vitals, "inventory": {"items": [
                             {"prefab": name, "count": count} for name, count in inventory.items()]}},
              "recipe_inventory": dict(inventory),
              "world": copy.deepcopy(observed.get("world") or {}), "_companion": observed,
              "observed_at": observed.get("version")}
    for key in ("places", "refueling", "thermal", "camp_work"):
        if key in observed:
            result[key] = copy.deepcopy(observed[key])
    return result


def evaluate_target(target, state):
    observed = state["_companion"]
    buddy = observed.get("buddy") or {}
    kind = target["type"]
    if kind in COUNTED_TARGETS:
        return 0, target["count"], True, ""  # Only per-task confirmed receipts count.
    if kind in {"cook_meal", "harvest_meal", "ignite_tree"}:
        err = camp_error(target, state)
        return 0, 1, not bool(err), err
    if kind == "attack":
        return 0, target.get("count", 1), True, ""
    if kind == "defend_owner":
        return 0, 1, True, ""
    if kind == "explore":
        return 0, target["cells"], True, ""
    if kind in {"deploy", "fertilize"}:
        return 0, target["count"], True, ""
    if kind == "farm_plot":
        return 0, target.get("count", 1), True, ""
    if kind in {"dry_meat","pond_fish","query_recipe"} or kind in NEXTGEN_PRIMITIVES:
        return 0, 1, True, ""
    if kind in {"inventory", "receive_item"}:
        return (buddy.get("inventory") or {}).get(target["prefab"], 0), target["count"], True, ""
    if kind in PLACE_TARGETS:
        done, reason = building_progress(target, observed.get("places"))
        return (0 if kind == "stay_home" else int(done)), 1, not bool(reason), reason
    if kind == "hunger_ratio":
        hunger, maximum = buddy.get("hunger"), buddy.get("hunger_max")
        if number(hunger) and number(maximum) and maximum > 0:
            ratio = hunger / maximum
            return round(ratio, 3), target["at_least"], True, ""
        return 0, target["at_least"], False, "hunger telemetry missing"
    if kind == "health_ratio":
        health, maximum = buddy.get("health"), buddy.get("health_max")
        if number(health) and number(maximum) and maximum > 0:
            return round(health / maximum, 3), target["at_least"], True, ""
        return 0, target["at_least"], False, "health telemetry missing"
    if kind == "thermal_comfort":
        st = thermal_comfort_status(target, observed)
        return int(st["satisfied"]), 1, st["known"], "" if st["known"] else "temperature telemetry missing"
    if kind == "refuel":
        if "at_least" in target:
            status = fire_maintenance_state(target, state)
            return int(status["satisfied"]), 1, status["available"], status["reason"]
        error = refuel_error(target, observed.get("places"))
        return 0, target["count"], not bool(error), error
    if kind == "inspect_storage":
        cguid = container_guid_for(target, observed.get("places"))
        known = "containers" in observed
        done = cguid is not None and any(r["guid"] == cguid and r.get("contents_known") for r in observed.get("containers", []))
    elif kind == "equip":
        known = "equipment" in observed
        done = any(row["prefab"] == target["prefab"] and row.get("equipped") and row.get("usable") for row in observed.get("equipment", []))
    elif kind == "unequip":
        known = "equipment" in observed
        done = known and not any(row["prefab"] == target["prefab"] and row.get("equipped") for row in observed.get("equipment", []))
    elif kind == "structure":
        known = "structures" in observed
        if "placement" in target:
            try:
                area = placement_area(target["placement"], state)
            except ValueError as exc:
                return 0, 1, False, str(exc)
            done = any(row["prefab"] == target["prefab"] and inside_placement(row, area)
                       for row in observed.get("structures", []))
        else:
            done = any(row["prefab"] == target["prefab"] and math.hypot(row["x"]-target["x"], row["z"]-target["z"]) <= target["radius"]
                       for row in observed.get("structures", []))
    elif kind == "move_to":
        point = buddy.get("position") or {}
        known = all(number(point.get(k)) for k in ("x", "z"))
        done = known and math.hypot(point["x"]-target["x"], point["z"]-target["z"]) <= target["arrival_radius"]
    elif kind == "return_owner":
        known = number(buddy.get("owner_distance"))
        done = known and buddy["owner_distance"] <= RETURN_RADIUS
    else:
        known = observed.get("mode") is not None
        done = observed.get("mode") == kind
    return int(bool(done)), 1, known, "" if known else "companion telemetry missing"


class CompanionTasks:
    """Only native dispatch differs. Timing, dependencies, focus and progress are shared."""
    def __init__(self, clock=time.monotonic, *, graph=None, team_completed_provider=None, team_positions_provider=None):
        self.clock = clock
        self.goals = PriorityBoardExecutor(clock=clock, target_evaluator=evaluate_target, progress_evaluator=self.progress)
        self.search = ResourceSearch(clock, graph=graph)
        self.survival_autonomy = False
        self.detour_cooldown = {}
        self.last_battle = None
        self.team_completed_provider = team_completed_provider
        self.team_positions_provider = team_positions_provider
        self.plan = None
        self.observed = None

    def __deepcopy__(self, memo):
        clone = CompanionTasks(
            clock=self.clock,
            graph=self.search.graph,
            team_completed_provider=self.team_completed_provider,
            team_positions_provider=self.team_positions_provider,
        )
        memo[id(self)] = clone
        clone.goals = copy.deepcopy(self.goals, memo)
        clone.survival_autonomy = self.survival_autonomy
        clone.detour_cooldown = self.detour_cooldown.copy()
        clone.last_battle = copy.deepcopy(self.last_battle, memo)
        clone.search.paused = copy.deepcopy(self.search.paused, memo)
        clone.search.actor = self.search.actor
        clone.search.world_id = self.search.world_id
        clone.search.autonomous_travel = self.search.autonomous_travel
        clone.search.pursuits = self.search.pursuits.copy()
        clone.search.contested_goals = self.search.contested_goals.copy()
        clone.search.stalls = copy.deepcopy(self.search.stalls, memo)
        clone.search.recent_legs = copy.deepcopy(self.search.recent_legs, memo)
        clone.search.recent_points = copy.deepcopy(self.search.recent_points, memo)
        clone.search.last_version = self.search.last_version
        clone.search.position = copy.deepcopy(self.search.position, memo)
        clone.search.strategy = self.search.strategy
        clone.search.sightings = self.search.sightings
        clone.search.inflight = copy.deepcopy(self.search.inflight, memo)
        clone.plan = copy.deepcopy(self.plan, memo)
        clone.observed = copy.deepcopy(self.observed, memo)
        return clone

    @staticmethod
    def return_progress(task, record, state):
        if record.get("return_receipt"):
            task["return_timing"] = record["return_receipt"]
            return
        remaining = seconds_to(task["at"], state["world"])
        observed = state["_companion"]
        buddy = observed.get("buddy") or {}
        distance, speed = buddy.get("owner_distance"), buddy.get("run_speed")
        near = number(distance) and distance <= RETURN_RADIUS
        if near and (record.get("return_departed") or (remaining is not None and remaining <= 0)):
            timing = {"remaining_seconds": round(remaining, 1) if remaining is not None else None,
                      "estimated_travel_seconds": 0, "owner_distance": round(distance, 1),
                      "state": "late" if remaining is not None and remaining < 0 else "arrived"}
            record["return_receipt"] = dict(timing)
            task.update(status="done", blocked_reason="", progress={"current":1,"required":1}, return_timing=timing)
            return
        if remaining is None or not number(distance) or not number(speed) or speed <= 0:
            task.update(status="scheduled", blocked_reason="return clock or speed unavailable", progress={"current":0,"required":1})
            return
        eta = max(0, distance-RETURN_RADIUS) / speed * 1.25
        timing = {"remaining_seconds": round(remaining, 1), "estimated_travel_seconds": round(eta, 1),
                  "owner_distance": round(distance, 1)}
        task["return_timing"] = timing
        if remaining < 0:
            timing["state"] = "missed"
        elif eta > remaining:
            timing["state"] = "at_risk"
        else:
            timing["state"] = "on_track"
        if near:
            task.update(status="scheduled", blocked_reason="waiting for return window")
        elif record.get("return_departed") or remaining <= eta + RETURN_DEPARTURE_BUFFER:
            task.update(status="in_progress" if record.get("return_departed") else "ready", blocked_reason="")
        else:
            task.update(status="scheduled", blocked_reason="waiting to depart")
        task["progress"] = {"current":0,"required":1}

    @staticmethod
    def progress(task, record, state):
        if task.get("timing_error"):
            return
        kind = task["target"]["type"]
        if kind == "inventory" and task["id"] in state.get("_eaten_for", {}):
            used = state["_eaten_for"][task["id"]]
            required = task["target"]["count"]
            held = state["recipe_inventory"].get(task["target"]["prefab"], 0)
            task["progress"] = {"current": min(required, held + used), "required": required}
            if held + used >= required:
                task.update(status="done", blocked_reason="")
            return
        if kind=="structure" and record.get("field_fire_built"):
            task.update(progress={"current":1,"required":1}, status="done", blocked_reason="")
            return
        if kind == "stay" and "rest_night" in record:
            # Bound only an open-ended autonomous overnight pause. The
            # scheduler owns explicit timers, deadlines and stay_home orders.
            w = state.get("world") or {}
            if (w.get("phase") == "day" and number(w.get("day")) and w["day"] > record["rest_night"]
                    and task.get("status") not in ("failed","expired","blocked","scheduled")
                    and all(task.get(k) is None for k in ("duration","end_at","deadline"))):
                task.update(progress={"current":1,"required":1}, status="done", blocked_reason="")
            return
        if kind == "return_owner" and task.get("at"):
            CompanionTasks.return_progress(task, record, state)
            return
        if kind == "visit_building" and record.get("arrival_receipt"):
            task.update(progress={"current": 1, "required": 1}, status="done", blocked_reason="")
            return
        if kind in {"cook_meal", "harvest_meal", "ignite_tree"}:
            camp_execution.progress(task, record, state)
            return
        if kind == "attack":
            kills = record.get("combat_kills", 0)
            req = task["target"].get("count", 1)
            task.update(progress={"current": min(kills, req), "required": req},
                        status="done" if kills >= req else "in_progress" if kills else task["status"])
            if kills >= req:
                task["blocked_reason"] = ""
            return
        if kind == "defend_owner":
            if task.get("duration") is None and task.get("end_at") is None:
                if record.get("defend_cleared"):
                    task.update(progress={"current": 1, "required": 1}, status="done", blocked_reason="")
                else:
                    task.update(progress={"current": 0, "required": 1})
            return
        if kind in {"deploy", "fertilize"}:
            done_cnt = record.get("camp_action_count", 0)
            req = task["target"]["count"]
            task.update(progress={"current": min(done_cnt, req), "required": req},
                        status="done" if done_cnt >= req else ("in_progress" if done_cnt else task["status"]))
            if done_cnt >= req:
                task["blocked_reason"] = ""
            return
        if kind == "farm_plot" and task["target"].get("count", 1) > 1:
            n = len(record.get("farm_strokes", ()))
            required = task["target"]["count"]
            task["progress"] = {"current": n, "required": required}
            if n >= required:
                task.update(status="done", blocked_reason="")
            elif n and task.get("status") == "ready":
                task["status"] = "in_progress"
            return
        if kind in {"dry_meat","farm_plot","pond_fish"}:
            done = bool(record.get({"pond_fish":"fish_done", "farm_plot":"farm_done", "dry_meat":"dry_done"}[kind]))
            task.update(progress={"current": int(done), "required": 1},
                        status="done" if done else task["status"])
            if done:
                task["blocked_reason"] = ""
            return
        if kind in NEXTGEN_PRIMITIVES or kind == "query_recipe":
            if (kind == "deploy_structure_item" and task["target"].get("prefab") == "trap"
                    and _own_trap_at(state.get("_companion") or {}, task["target"])):
                # Satisfy just this goal, allowing dependent tasks to proceed.
                record["nextgen_done"] = True
            done = bool(record.get("nextgen_done"))
            task.update(progress={"current": int(done), "required": 1},
                        status="done" if done else task["status"])
            if done:
                task["blocked_reason"] = ""
            return
        if kind == "explore":
            observed = state["_companion"]
            total_cells = state.get("_search_cells", 0)
            if "explore_start_cells" not in record:
                record["explore_start_cells"] = total_cells
            additional = max(0, total_cells - record["explore_start_cells"])
            required = task["target"]["cells"]
            stop_products = set(task["target"].get("stop_on_products") or ())
            # An opportunistic food probe gets one budget. A timer must not
            # re-focus it over a return trip. Observed products still count below.
            record["single_probe"] = bool(stop_products and task["id"].startswith("0_snack_"))
            found_product = None
            if stop_products:
                for row in observed.get("nearby", []):
                    if row.get("product") in stop_products:
                        found_product = row["product"]
                        break
                if not found_product:
                    for row in observed.get("work_targets", []):
                        match = next((p for p in row.get("products", []) if p in stop_products), None)
                        if match:
                            found_product = match
                            break
            if found_product:
                record["explore_found_product"] = found_product
            stop_pois = set(task["target"].get("stop_on_pois") or ())
            found_poi = None
            if stop_pois:
                for row in (observed.get("perception") or {}).get("pois") or []:
                    if row.get("prefab") in stop_pois:
                        found_poi = {"prefab": row["prefab"], "x": row.get("x"), "z": row.get("z")}
                        break
            if found_poi:
                record["explore_found_poi"] = found_poi
            done = bool(record.get("explore_found_product") or record.get("explore_found_poi")) or additional >= required
            task.update(
                progress={"current": required if done else min(additional, required), "required": required},
                status="done" if done else ("in_progress" if additional > 0 else "ready"),
                blocked_reason="" if done else task.get("blocked_reason", ""),
            )
            if record.get("explore_found_product"):
                task["found_product"] = record["explore_found_product"]
            if record.get("explore_found_poi"):
                task["found_poi"] = record["explore_found_poi"]
            return
        if kind in {"hunger_ratio", "health_ratio", "thermal_comfort"}:
            record.setdefault("transfer_key", uuid.uuid4().hex)
            base_key = record["transfer_key"]
            for receipt in state["_companion"].get("transfer_receipts", []):
                tkey = receipt.get("task_key")
                if not isinstance(tkey, str) or type(receipt.get("count")) is not int:
                    continue
                CompanionTasks._ack_roast(record, receipt)
                if kind == "hunger_ratio" and tkey == base_key:
                    record["hunger_eaten"] = max(record.get("hunger_eaten", 0), receipt["count"])
                elif kind == "health_ratio" and tkey.startswith(f"{base_key}_h_"):
                    prefab = tkey[len(f"{base_key}_h_"):]
                    counts = record.setdefault("heal_counts", {})
                    counts[prefab] = max(counts.get(prefab, 0), receipt["count"])
                elif kind == "health_ratio" and tkey.startswith(f"{base_key}_e_"):
                    prefab = tkey[len(f"{base_key}_e_"):]
                    counts = record.setdefault("eat_counts", {})
                    counts[prefab] = max(counts.get(prefab, 0), receipt["count"])
                elif kind == "thermal_comfort" and tkey.startswith(f"{base_key}_f_"):
                    prefab = tkey[len(f"{base_key}_f_"):]
                    counts = record.setdefault("thermal_fuel_counts", {})
                    counts[prefab] = max(counts.get(prefab, 0), receipt["count"])
            return
        if kind == "refuel":
            record.setdefault("transfer_key", uuid.uuid4().hex)
            key = record["transfer_key"]
            for receipt in state["_companion"].get("transfer_receipts", []):
                if receipt.get("task_key") == key and type(receipt.get("count")) is int:
                    record["fuel_added"] = max(record.get("fuel_added", 0), receipt["count"])
            added = record.get("fuel_added", 0)
            task["fuel_added"] = added
            if "count" in task["target"]:
                required = task["target"]["count"]
                task["progress"] = {"current": added, "required": required}
                if added >= required:
                    task.update(status="done", blocked_reason="")
                elif task["status"] != "blocked" and added:
                    task["status"] = "in_progress"
            return
        if kind not in COUNTED_TARGETS:
            return
        if "transfer_key" not in record:
            record["transfer_key"] = uuid.uuid4().hex
        for receipt in state["_companion"].get("transfer_receipts", []):
            CompanionTasks._count_receipt(record, receipt)
        current, required = record.get("camp_count", 0), task["target"]["count"]
        if kind == "eat":
            current += len(record.get("side_meals", ()))
        task.update(progress={"current": current, "required": required},
                    status="done" if current >= required else "in_progress" if current else "ready", blocked_reason="")

    @staticmethod
    def due_returns(view):
        return [task["id"] for task in (view or {}).get("tasks", [])
                if task.get("at") and task["status"] in {"ready", "in_progress"}]

    def next_return_alert(self, view):
        for task in (view or {}).get("tasks", []):
            timing = task.get("return_timing") or {}
            reason = RETURN_ALERTS.get(timing.get("state"))
            if not reason or task["status"] not in {"ready", "in_progress"}:
                continue
            reported = self.goals.records[task["id"]].setdefault("return_alerts", set())
            if reason not in reported:
                reported.add(reason)
                return task["id"], reason, timing
        return None

    def meal_source(self, meal):
        """Only a dedicated personal ration may count servings already eaten."""
        deps = meal.get("depends_on", ())
        if len(deps) != 1:
            return None
        tasks = self.plan["tasks"]
        source = next((t for t in tasks if t["id"] == deps[0]), None)
        if not source or sum(deps[0] in t.get("depends_on", ()) for t in tasks) != 1:
            return None
        src, dst = source["target"], meal["target"]
        if (src["type"] == "inventory" and not src.get("recipe_id")
                and not src.get("pickup_guid") and not source.get("maintain")
                and src["prefab"] == dst["prefab"] and src["count"] == dst["count"]):
            return source["id"]

    def credit_side_meal(self, prefab, key, action):
        """Claim one completed automatic bite once, never a cook or an inventory loss."""
        data = action.get("data") or {}
        if (not self.plan or not key or action.get("status") != "completed"
                or action.get("reason") != "food_eaten" or data.get("task_key") != key
                or type(data.get("count")) is not int or data["count"] != 1):
            return
        records = self.goals.records
        if any(key in row.get("side_meals", ()) for row in records.values()):
            return
        for task in self.plan["tasks"]:
            dst = task["target"]
            if dst["type"] != "eat" or dst["prefab"] != prefab:
                continue
            rec = records[task["id"]]
            if rec.get("done") or rec.get("camp_count", 0) + len(rec.get("side_meals", ())) >= dst["count"]:
                continue
            source = self.meal_source(task)
            if any(not records.get(d, {}).get("done") and d != source for d in task.get("depends_on", ())):
                continue
            if source and any(not records.get(d, {}).get("done")
                              for t in self.plan["tasks"] if t["id"] == source for d in t.get("depends_on", ())):
                continue
            rec.setdefault("side_meals", []).append(key)
            if rec.get("blocked", "").startswith(("food_not_carried_or_inedible", "action_failed:need_lit_fire")):
                self.clear_task_deferrals(task["id"])
            return

    def _craftable_plan(self):
        """Relax only an unavailable local surplus for a single planned craft.

        Keep the original board and stock counters intact. The next observation
        can revoke this allowance, and downstream work still needs the tool.
        """
        observed = self.observed
        if (observed.get("escape") or "craft" not in capabilities(observed)
                or (observed.get("world") or {}).get("phase") not in ("day", "dusk")):
            return self.plan
        bag = (observed.get("buddy") or {}).get("inventory") or {}
        tasks = self.plan["tasks"]
        sources = {}
        for task in tasks:
            target = task["target"]
            item = target.get("prefab")
            if (target["type"] != "inventory" or target.get("allow_search", True)
                    or set(target) - {"type", "prefab", "count", "allow_search"}
                    or task.get("depends_on") or task.get("start_at") or task.get("focus")
                    or not 0 < bag.get(item, 0) < target["count"]):
                continue
            record = self.goals.records[task["id"]]
            if (record["done"] or record["blocked"] not in ("", "no_nearby_source_for_" + item)
                    or any(_nearby_matches(r, target) for r in observed.get("nearby", ()))
                    or any(_work_matches(r, target) for r in observed.get("work_targets", ()))):
                continue
            sources[task["id"]] = item
        if not sources:
            return self.plan

        uses = Counter(d for task in tasks for d in task["depends_on"])
        projected = list(tasks)
        for index, task in enumerate(tasks):
            target = task["target"]
            deps = task["depends_on"]
            if (target["type"] != "inventory" or target.get("count") != 1
                    or not target.get("recipe_id") or sources.keys().isdisjoint(deps)):
                continue
            row = (observed.get("recipes") or {}).get(target["recipe_id"]) or {}
            if (row.get("ready") is not True or row.get("supported") is not True
                    or row.get("placement") or row.get("product") != target["prefab"]):
                continue
            costs = Counter()
            for ing in row.get("ingredients") or ():
                if not ing.get("prefab") or not number(ing.get("count")) or ing["count"] <= 0 or ing.get("missing"):
                    break
                costs[ing["prefab"]] += ing["count"]
            else:
                if not costs or any(bag.get(k, 0) < n for k, n in costs.items()):
                    continue
                if (target["prefab"] not in PORTABLE_LIGHT_ITEMS and not _usable_portable_lights(observed)
                        and any(bag.get(k, 0) - costs[k] < 2 for k in ("twigs", "cutgrass") if k in costs)):
                    continue
                keep = [d for d in deps if uses[d] != 1 or sources.get(d) not in costs]
                if keep != deps:
                    projected[index] = dict(task, depends_on=keep)
        return dict(self.plan, tasks=projected)

    def _meal_dependencies(self, plan, team_done):
        """Remember a confirmed predecessor only for the order that saw it finish.

        Team completion is rebuilt from live boards. The previous cook can
        rotate theirs while this batch is loading or boiling. Never publish
        these receipts globally or consume dependencies added by a later plan.
        """
        projected = None
        for index, task in enumerate(plan["tasks"]):
            if task["target"]["type"] not in {"cook_meal", "harvest_meal"}:
                continue
            record = self.goals.records[task["id"]]
            deps = task.get("depends_on", ())
            confirmed = record.get("meal_predecessors", ())
            released = tuple(d for d in deps if ":" in d and (d in team_done or d in confirmed))
            if released != confirmed:
                record["meal_predecessors"] = released
            if released:
                if projected is None:
                    projected = list(plan["tasks"])
                projected[index] = dict(task, depends_on=[d for d in deps if d not in released])
        return plan if projected is None else dict(plan, tasks=projected)

    def _survival_dependencies(self, plan):
        """Bypass a lost quarry or interrupted errand only for an independent alternative."""
        tasks = {t["id"]: t for t in plan["tasks"]}
        records = self.goals.records
        projected = []
        for t in tasks.values():
            target = t["target"]
            hunt = target["type"] == "attack" and target.get("target_guid")
            if not t.get("depends_on") or not _flexible(t) or not (hunt or _camp_trip(target, self.observed)):
                projected.append(t)
                continue
            deps, seen = [], set()
            pending = list(reversed(t["depends_on"]))
            while pending:
                key = pending.pop()
                if key in seen:
                    continue
                seen.add(key)
                prior = tasks.get(key)
                reason = records.get(key, {}).get("blocked")
                lost = (hunt and prior and _flexible(prior) and prior["target"]["type"] == "attack"
                        and prior["target"].get("target_guid") not in (None, hunt)
                        and reason in ("enemy_not_in_view", "action_failed:enemy_unavailable"))
                abandoned = (not hunt and prior and _incidental(prior) and reason == "optional_search_unsafe")
                # Inherit the prerequisites of the skipped step (e.g. equip a weapon).
                # A separate loot, delivery or crafting task still requires the original receipt.
                if lost or abandoned:
                    pending.extend(reversed(prior.get("depends_on", ())))
                else:
                    deps.append(key)
            projected.append(dict(t, depends_on=deps))
        return dict(plan, tasks=projected)

    def _abandon_detour(self, task):
        self.detour_cooldown[_incidental(task)] = self.clock() + 60
        self.defer_task(task["id"], "optional_search_unsafe")

    def view(self, observed=None):
        if observed is not None:
            self.observed = observed
            self.search.observe(observed)
        if not self.plan or not self.observed:
            return None
        state = actor_state(self.observed)
        # This allowance is scoped to the linked meal, never to bag or recipe stock.
        state["_eaten_for"] = {}
        for task in self.plan["tasks"]:
            if task["target"]["type"] == "eat":
                used = len(self.goals.records[task["id"]].get("side_meals", ()))
                source = used and self.meal_source(task)
                if source:
                    state["_eaten_for"][source] = used
        state["_search_cells"] = len(self.search.cells)
        plan = self._craftable_plan()
        if self.team_completed_provider is not None:
            state["_team_completed_tasks"] = set(self.team_completed_provider())
            plan = self._meal_dependencies(plan, state["_team_completed_tasks"])
        if self.survival_autonomy:
            # Escape may begin between two successful legs, without an interrupted result.
            if self.observed.get("escape") and not self.search._preview:
                for task in plan["tasks"]:
                    record = self.goals.records[task["id"]]
                    if (_incidental(task) and not record["done"] and not record["blocked"]
                            and self.clock() < record.get("detour_until", -1)):
                        self._abandon_detour(task)
            original = {t["id"]: t["depends_on"] for t in plan["tasks"]}
            plan = self._survival_dependencies(plan)
        result = self.goals.view(plan, state)
        for task in result["tasks"]:
            if task.get("blocked_reason") in ("outbound_route_review","repeated_enemy_targeting"):
                task["route_review"] = self.goals.records[task["id"]].get("route_review")
        unavailable = {t["id"] for t in result["tasks"] if t["status"] in {"failed", "expired"}
                       or (t["status"] == "blocked" and self.goals.records[t["id"]]["blocked"])}
        if unavailable:
            # A focused branch with an unavailable prerequisite must not hold unrelated work.
            while True:
                dependents = {t["id"] for t in result["tasks"] if t["status"] == "blocked"
                              and unavailable.intersection(t["depends_on"])}
                if dependents <= unavailable:
                    break
                unavailable.update(dependents)
            scoped = {**result, "tasks": [
                {**t, "focus": False} if t["id"] in unavailable else t for t in result["tasks"]
            ]}
            result["focus_task_ids"] = [key for key in result["focus_task_ids"] if key not in unavailable]
            result["execution_task_ids"] = [t["id"] for t in self.goals.eligible_tasks(scoped)]
        # Once a scheduled return opens, available gathering must yield to it.
        if due := self.due_returns(result):
            result["execution_task_ids"] = due
        if self.survival_autonomy:
            # Don't merge a temporary bypass back into the next planner patch.
            for task in result["tasks"]:
                task["depends_on"] = list(original[task["id"]])
        result["search_memory"] = self.search.summary()
        if self.last_battle and self.last_battle.get("world_id") == (self.observed.get("world") or {}).get("world_id"):
            result["last_battle"] = {k:v for k,v in self.last_battle.items() if k != "world_id"}
        if self.search.graph.nodes or self.search.graph.pois or self.search.graph.sightings:
            pos = (self.observed.get("buddy") or {}).get("position") or {}
            cur_node = (self.search.graph.node_at(pos["x"], pos["z"])
                        if number(pos.get("x")) and number(pos.get("z")) else None)
            result["world_map"] = self.search.graph.summary(cur_node)
        return result

    def _teammate_positions(self, observed) -> list[tuple[float, float]]:
        if self.team_positions_provider is None:
            return []
        my_id = observed.get("buddy_id")
        positions = self.team_positions_provider() or {}
        return [
            (float(pos[0]), float(pos[1]))
            for mid, pos in positions.items()
            if mid != my_id and isinstance(pos, (tuple, list)) and len(pos) >= 2
            and number(pos[0]) and number(pos[1])
        ]

    def defer_task(self, task_id, reason):
        record = self.goals.records[task_id]
        if reason == "repeated_enemy_targeting":
            record.pop("route_accepted", None)
            task = next((t for t in (self.plan or {}).get("tasks", ()) if t["id"]==task_id), None)
            if task and task["target"]["type"]=="move_to" and self.observed:
                record["route_review"] = _outbound_review(task, task["target"], self.observed,
                    encounters=self.search.goal_pressure(task["target"]))
        record.update(blocked=reason, companion_deferred=reason)

    def clear_task_deferrals(self, task_id=None):
        records = self.goals.records.values() if task_id is None else (self.goals.records[task_id],)
        for record in records:
            if record.pop("companion_deferred", None) == record["blocked"]:
                record["blocked"] = ""

    def pause_search(self):
        self.search.release_area()
        self.search.break_supply_run()
        self.goals.pause_accounting()
        self.search.inflight = None
        for record in self.goals.records.values():
            self.clear_storage_wait(record)

    @staticmethod
    def clear_storage_wait(record):
        for key in ("storage_wait_started", "storage_retry_at", "storage_busy_version"):
            record.pop(key, None)

    def storage_wait(self, task, chest=None):
        record = self.goals.records[task["id"]]
        started = record.setdefault("storage_wait_started", self.clock())
        waited = max(0, self.clock()-started)
        return task, "needs_replan" if waited >= STORAGE_WAIT_SECONDS else "waiting_storage", {
            "reason": "chest_busy_timeout" if waited >= STORAGE_WAIT_SECONDS else "chest_busy",
            "container_guid": task["target"]["container_guid"], "waited_seconds": round(waited, 1),
            "busy_openers": (chest or {}).get("busy_openers", [])}

    def note_action(self, task, op, args):
        self.goals.pause_accounting()
        record = self.goals.records.get(task["id"])
        if op == "move" and record is not None and task["target"]["type"] in ("visit_building", "return_home"):
            record["building_retrace_used"] = True
            record["retrace_origin"] = self.search.position
            record["move_landing"] = {k: args.get(k) for k in ("x", "z")}
        if record and task["target"]["type"] == "farm_plot" and task["target"].get("count", 1) > 1:
            farm_queue.issued(record, self.observed, op, args)
        if record and op == "collect":
            if self.search.position:
                record["gather_origin"] = self.search.position
            target = task.get("target") or {}
            retry_key = _drop_retry_key(target)
            if retry_key and args.get("target_guid"):
                record["drop_attempt"] = (retry_key, args["target_guid"])
        if record and op == "craft" and task["target"].get("recipe_id") == args.get("recipe_id"):
            original = next((t for t in self.plan["tasks"] if t["id"] == task["id"]), None)
            if original and original["depends_on"] != task.get("depends_on"):
                record["surplus_craft_pending"] = args["recipe_id"]
        if op == "craft" and args.get("recipe_id") == "backpack":
            self.goals.records[task["id"]]["pack_craft_pending"] = True
        if op == "unequip" and task["target"].get("recipe_id") == "backpack":
            self.goals.records[task["id"]]["pack_stow_attempted"] = True
        if op == "move" and task["target"]["type"] == "move_to":
            record = self.goals.records.get(task["id"])
            pos = ((self.observed or {}).get("buddy") or {}).get("position") or {}
            if record and number(pos.get("x")) and number(pos.get("z")):
                record["move_origin"] = (pos["x"], pos["z"])
                record["move_landing"] = {k: args.get(k) for k in ("x", "z")}
        if op != "search":
            self.search.release_area()
        if op != "search" or (task.get("target") or {}).get("type") != "inventory":
            self.search.sightings = ()
            self.search.break_supply_run()
        if op == "search":
            if record and self.survival_autonomy and _incidental(task):
                record["detour_until"] = self.clock() + 12
                record["empty_detours"] = record.get("empty_detours", 0) + 1
            if record and task["target"]["type"] == "move_to":
                record.pop("contested_move_until", None)
            if record and self.search.strategy == "waypoint" and self.search.position:
                record["waypoint_origins"] = (*record.get("waypoint_origins", ())[-2:], self.search.position)
            self.search.start_leg(task["id"], args, target=task.get("target"))
            # Following a waypoint while looking for products is still a search.
            # Explicit travel and approaches to known sources retain their own rules.
            survey = task["target"]["type"] == "explore" and task["target"].get("stop_on_products")
            if self.search.strategy == "known_source" or (self.search.strategy == "waypoint" and not survey):
                self.goals.selected, self.goals.navigation, self.goals.navigation_mode = task["id"], False, self.search.strategy
            else:
                self.goals.selected, self.goals.navigation, self.goals.navigation_mode = task["id"], True, "search"

    def on_result(self, task_id, action, observed):
        record = self.goals.records.get(task_id)
        retry_key, drop_guid = record.pop("drop_attempt", (None, None)) if record else (None, None)
        if action.get("op") == "attack" or any(t["id"] == task_id and t["target"]["type"] == "attack"
                                                for t in (self.plan or {}).get("tasks", ())):
            world = observed.get("world") or {}
            proof = action.get("data") or {}
            self.last_battle = dict(world_id=world.get("world_id"), day=world.get("day"),
                                    status=action.get("status"), reason=action.get("reason"),
                                    **{k:proof[k] for k in ("target_prefab", "target_guid", "actor_hits",
                                       "sister_hits", "initial_hp", "remaining_hp") if k in proof})
        direct = record.pop("move_landing", None) if record else None
        if record and self.survival_autonomy and record.get("detour_until"):
            if action.get("reason") == "inventory_increased":
                record.pop("detour_until", None)
                record.pop("empty_detours", None)
            elif action.get("reason") in ("enemy_targeting", "fire_damage"):
                errand = next((t for t in self.plan["tasks"] if t["id"] == task_id), None)
                if errand and _incidental(errand):
                    self._abandon_detour(errand)
        if action.get("reason") in ("enemy_targeting", "fire_damage"):
            if action.get("reason") == "enemy_targeting" and action.get("status") in ("interrupted","failed"):
                leg = self.search.inflight
                route = next((t for t in (self.plan or {}).get("tasks",()) if t["id"]==task_id), None)
                if (route and _optional_route(route) and route["target"]["type"]=="move_to"
                        and (direct or leg and leg["task_id"] == task_id)):
                    self.search.note_contested_goal(route["target"])
                if leg and leg["task_id"] == task_id:
                    self.search.remember_pursuit(leg)
                elif direct and action.get("op") in (None, "move"):
                    self.search.remember_pursuit(direct)
            self.search.release_area()
            self.search.break_supply_run()
            if self.search.inflight:
                self.view(observed)
                self.search.inflight = None
                self.goals.pause_accounting()
            return True
        data = action.get("data") or {}
        task = next((t for t in (self.plan or {}).get("tasks", []) if t["id"] == task_id), None)
        if (task and task["target"]["type"] == "refuel" and action.get("status") == "completed"
                and action.get("reason") == "fuel_added"):
            # A replacement plan may keep the blocked meal ID and add a new
            # refuel prerequisite. Let Lua recheck the fire after that receipt.
            for meal in self.plan["tasks"]:
                prior = self.goals.records.get(meal["id"], {})
                if (meal["target"]["type"] == "eat" and task_id in meal.get("depends_on", ())
                        and prior.get("blocked") == prior.get("companion_deferred") == "action_failed:need_lit_fire"):
                    self.clear_task_deferrals(meal["id"])
        origin = record.pop("gather_origin", None) if record else None
        if drop_guid and action.get("status") == "completed":
            record.pop(retry_key, None)
        if drop_guid and action.get("status") == "failed" and action.get("reason") == "target_unavailable":
            # The receipt may precede the new ground stacks. Recheck on the next observation.
            missed = record.setdefault(retry_key, [])
            if len(missed) < 2 and drop_guid not in missed:
                missed.append(drop_guid)
                return True
        if origin and action.get("reason") == "action_timeout":
            self.search.observe(observed)
            if self.search.position and math.dist(origin, self.search.position) < 1:
                old = self.search.stalls.get("@gather")
                count = old[3]+1 if old and math.dist(old[1],origin)<1 else 1
                self.search.stalls["@gather"] = (self.clock()+45,origin,0,count)
        elif origin and action.get("status") == "completed":
            self.search.stalls.pop("@gather",None)
        # Spending the ingredients may make the recipe unavailable immediately.
        # Confirm only the issued product, never the unfinished stock target.
        pending = record.pop("surplus_craft_pending", None) if record else None
        if (pending and task and action.get("status") == "completed"
                and task["target"].get("recipe_id") == pending
                and (observed["buddy"].get("inventory") or {}).get(task["target"]["prefab"], 0)
                >= task["target"]["count"]):
            record["done"] = True
        if (record and record.pop("pack_craft_pending",False) and task
                and task["target"].get("recipe_id") == "backpack"
                and action.get("status") == "failed" and action.get("reason") == "action_timeout"
                and observed.get("host_manager") and not observed.get("is_self")
                and ground_pack(observed)):
            # This is evidence of a dropped pack, not proof of ownership.
            record["recover_pack"] = True
            return True
        if (task and record is not None and task["target"].get("type")=="structure"
                and task["target"].get("prefab")=="campfire" and action.get("status")=="completed"
                and action.get("reason")=="new_structure_observed"):
            record["field_fire_built"]=True
        if record and task and task["target"]["type"] == "move_to":
            start = record.pop("move_origin", None)
            if start and action.get("status") == "completed" and action.get("reason") == "arrived":
                # Lua stops within 2.5. Verify the requested radius on the NEXT
                # observation, not the stale snapshot preceding the receipt.
                record["check_move_origin"] = start
        if record and isinstance(data.get("task_key"), str) and record.get("transfer_key") and type(data.get("count")) is int:
            self._ack_roast(record, data)
            base_key = record["transfer_key"]
            tkey = data["task_key"]
            if tkey == base_key:
                if task and task["target"]["type"] == "refuel":
                    record["fuel_added"] = max(record.get("fuel_added", 0), data["count"])
                elif task and task["target"]["type"] == "hunger_ratio":
                    record["hunger_eaten"] = max(record.get("hunger_eaten", 0), data["count"])
                else:
                    self._count_receipt(record, data)
            elif task and task["target"]["type"] == "health_ratio":
                if tkey.startswith(f"{base_key}_h_"):
                    prefab = tkey[len(f"{base_key}_h_"):]
                    counts = record.setdefault("heal_counts", {})
                    counts[prefab] = max(counts.get(prefab, 0), data["count"])
                elif tkey.startswith(f"{base_key}_e_"):
                    prefab = tkey[len(f"{base_key}_e_"):]
                    counts = record.setdefault("eat_counts", {})
                    counts[prefab] = max(counts.get(prefab, 0), data["count"])
            elif task and task["target"]["type"] == "thermal_comfort" and tkey.startswith(f"{base_key}_f_"):
                prefab = tkey[len(f"{base_key}_f_"):]
                counts = record.setdefault("thermal_fuel_counts", {})
                counts[prefab] = max(counts.get(prefab, 0), data["count"])
        if record and task and task.get("at") and action["status"] == "completed" and action.get("reason") == "follow":
            record["return_departed"] = True
        if (record and task and task["target"]["type"] == "visit_building" and action["status"] == "completed"
                and action.get("reason") == "building_arrived" and data.get("arrived") is True
                and data.get("building_id") == task["target"]["building_id"]):
            record.update(done=True, arrival_receipt=dict(data))
            return True
        if record and task and task["target"]["type"] in {"cook_meal", "harvest_meal", "ignite_tree"} and action["status"] == "completed":
            op = action.get("op") or ""
            synthetic = {"kind": op, **data}
            camp_execution.on_completed(task["target"], record, synthetic, action.get("reason", ""), actor_state(observed))
            return True
        if record and task and task["target"]["type"] in {"attack", "defend_owner"}:
            if action["status"] == "completed" and action.get("reason") == "target_killed":
                record["combat_kills"] = record.get("combat_kills", 0) + 1
                return True
            if action.get("reason") == "low_health_retreat":
                record["blocked"] = "low_health_retreat"
                return True
        if record and task and task["target"]["type"] in {"deploy", "fertilize"} and action["status"] == "completed":
            if action.get("reason") in {"deployed", "fertilized"}:
                record["camp_action_count"] = record.get("camp_action_count", 0) + 1
                return True
        if record and task and task["target"]["type"] == "pond_fish":
            if (action.get("status") == "completed" and action.get("reason") == "fish_caught"
                    and data.get("pond_guid") == task["target"]["pond_guid"]
                    and data.get("product") == "pondfish" and data.get("count") == 1):
                record["fish_done"] = True
                return True
        if record and task and task["target"]["type"] == "farm_plot":
            if task["target"].get("count", 1) > 1:
                return farm_queue.confirm(record, task["target"], action)
            if action["status"]=="completed" and action.get("reason") in {"water_refilled","weed_removed","mound_levelled","giant_split","farm_loot_stored","giant_on_ground","tended","fertilized_soil","watered","plow_deployed","tilled","sown","produce_in_inventory"}:
                record["farm_done"]=True
                return True
        if record and task and task["target"]["type"] == "dry_meat" and action["status"] == "completed":
            if action.get("reason") == "meat_drying":
                record["dry_done"] = True
                return True
        if record and task and task["target"]["type"] == "query_recipe" and action.get("status") == "completed":
            data = action.get("data") or {}
            if action.get("op") == "recipes" and (data.get("total") == 0 or any(
                    r.get("recipe_id") == task["target"]["recipe_id"] for r in data.get("recipes") or ())):
                record["nextgen_done"] = True
                return True
            return False
        if record and task and task["target"]["type"] in NEXTGEN_PRIMITIVES and action.get("status") == "completed":
            if task["target"]["type"] == "prepare_rabbit":
                result = action.get("data") or {}
                if (action.get("reason") != "rabbit_prepared" or result.get("prefab") != "smallmeat"
                        or result.get("target_guid") != task["target"]["target_guid"]):
                    return False
            if task["target"]["type"] == "check_rabbit_trap" and action.get("reason") != "rabbit_trap_checked":
                return False
            if task["target"]["type"] == "abigail_command":
                target = task["target"]
                if (action.get("reason") != "abigail_" + target["sister_action"]
                        or (action.get("data") or {}).get("target_guid") != target.get("target_guid")):
                    return False
            if task["target"]["type"] == "beefalo_bell":
                target = task["target"]
                expected = "beefalo_bound" if target["bell_action"] == "bind" else "beefalo_released"
                if action.get("reason") != expected or (action.get("data") or {}).get("target_guid") != target["target_guid"]:
                    return False
            record["nextgen_done"] = True
            return True
        if record and task and task["target"]["type"] in STORAGE_TARGETS:
            if action["status"] == "failed" and action.get("reason") == "chest_busy":
                record.setdefault("storage_wait_started", self.clock())
                record.update(storage_retry_at=self.clock()+.5, storage_busy_version=observed.get("version"))
                return True  # An occupancy race is a transient wait, not an action failure.
            if action["status"] == "completed" and (
                    action.get("reason") in {"one_item_transferred", "transfer_total_already_met"}
                    or str(action.get("reason", "")).startswith("items_transferred:")):
                self.clear_storage_wait(record)
        if not self.search.inflight or self.search.inflight["task_id"] != task_id:
            return False
        self.view(observed)  # Account real travel before releasing the search leg.
        self.search.result(action["status"], action.get("reason", ""))
        self.goals.pause_accounting()
        return True

    def adopt(self, plan, observed):
        with self.search.preview():
            previous = self.view(observed)
        clean = validate_board(plan, plan["day"], observed=observed)
        result = merge_goals(previous, clean, target_validator=lambda t: validate_target(t, supported=capabilities(observed)))
        if "reply" in plan:
            result["reply"] = plan["reply"]
        self.plan = result
        # A completed milestone can be repeated in a verification patch as history.
        # Same ID/target keeps its receipt; new IDs or changed targets create fresh work.
        self.goals.adopt(result)
        for task in result["tasks"]:
            farm_queue.bind(self.goals.records[task["id"]], task["target"], observed)
        self.refresh_log_orders(clean)
        for task in clean["tasks"]:
            self.confirm_route(task["id"])
        return result

    def confirm_route(self, task_id):
        # Only explicit resubmission acknowledges a detour. A teammate finishing
        # a job or an unrelated board patch must not authorize an old trip.
        record = self.goals.records.get(task_id, {})
        if record.get("companion_deferred") == "outbound_route_review":
            record["route_accepted"] = record.pop("route_review", None)
            self.clear_task_deferrals(task_id)

    def refresh_log_orders(self, submitted):
        # A vanished ground stack restricts the immediate retry to nearby
        # pickups. Once that retry is exhausted, a newly submitted general
        # order may use ordinary work targets again, even with the same ID.
        for task in submitted["tasks"]:
            key = _drop_retry_key(task["target"])
            if not key:
                continue
            record = self.goals.records.get(task["id"], {})
            if (record.get(key) and record.get("companion_deferred") == "recovery_item_unavailable"
                    and record.get("blocked") in ("", "recovery_item_unavailable")):
                record.pop(key)
                self.clear_task_deferrals(task["id"])

    @staticmethod
    def _auto_intermediate_craft(recipe_id, observed, *, depth=0, seen=None):
        """Deterministically resolve craftable intermediate ingredients (e.g. boards/rope/cutstone) up to 3 levels."""
        if depth > 2 or "craft" not in capabilities(observed):
            return None
        recipes = observed.get("recipes") or {}
        row = recipes.get(recipe_id) or {}
        if not row.get("supported") or row.get("ready") or row.get("reason") != "ingredients_missing":
            return None
        visited = set(seen or ()) | {recipe_id}
        for ing in row.get("ingredients") or []:
            if not isinstance(ing, dict) or (ing.get("missing") or 0) <= 0:
                continue
            prefab = ing.get("prefab")
            if not isinstance(prefab, str):
                continue
            for sub_id, sub in recipes.items():
                if sub_id in visited or not sub.get("supported") or sub.get("placement") or sub.get("product") != prefab:
                    continue
                if sub.get("ready"):
                    return sub_id
                if sub.get("reason") == "ingredients_missing":
                    nested = CompanionTasks._auto_intermediate_craft(sub_id, observed, depth=depth + 1, seen=visited)
                    if nested is not None:
                        return nested
        return None

    @staticmethod
    def _count_receipt(record, receipt):
        if receipt.get("task_key") != record["transfer_key"] or type(receipt.get("count")) is not int:
            return
        if record.get("single_roasts"):
            # Results and snapshots can both deliver the same receipt. Rotate
            # its key only after one confirmed serving, never on a retry.
            if receipt["count"] == 1:
                record["camp_count"] = record.get("camp_count", 0) + 1
                record["transfer_key"] = uuid.uuid4().hex
        else:
            record["camp_count"] = max(record.get("camp_count", 0), receipt["count"])

    @staticmethod
    def _roast_for_vitals(task, record, observed, prefab):
        # The game accepts a single cook + eat per receipt. Keep the same
        # id on transport retries, then issue a new one only after eating.
        if observed.get("is_self"):
            return task, "needs_replan", {"reason": "need_lit_fire"}
        keys = record.setdefault("roast_keys", {})
        key = keys.setdefault(prefab, uuid.uuid4().hex)
        return task, "eat", dict(prefab=prefab, total_count=1, roast_nearby=True, task_key=key)

    @staticmethod
    def _ack_roast(record, receipt):
        keys = record.get("roast_keys")
        if keys and receipt.get("count") == 1:
            for prefab, key in list(keys.items()):
                if key == receipt.get("task_key"):
                    del keys[prefab]

    def _prepare_pack_slot(self, task, observed):
        # DST drops a crafted backpack if the body slot is occupied.
        body = next((e for e in observed.get("equipment") or ()
                     if e.get("equipped") and e.get("slot") == "body"), None)
        if not body:
            return None
        if (not observed.get("is_self") and not observed.get("enemies")
                and not observed.get("escape") and not observed.get("guarding")
                and not (observed.get("perception") or {}).get("hazards")
                and not any((observed.get("buddy") or {}).get(k) for k in ("freezing", "overheating"))
                and (observed.get("world") or {}).get("phase") in ("day", "dusk")
                and body.get("prefab") in ("armorwood", "armorgrass") and body.get("can_unequip")
                and body.get("guid") and "unequip" in capabilities(observed)
                and not self.goals.records[task["id"]].get("pack_stow_attempted")):
            return task, "unequip", {"item_guid": body["guid"]}
        return task, "needs_replan", {"reason": "body_slot_occupied"}

    @staticmethod
    def recipe_action(target, observed):
        row = (observed.get("recipes") or {}).get(target["recipe_id"], {})
        placement = target["type"] == "structure"
        if (not row.get("supported") or row.get("product") != target["prefab"] or bool(row.get("placement")) != placement):
            return "needs_replan", {"reason": "query_supported_recipe:" + target["recipe_id"]}
        if not row.get("ready"):
            # A held pickaxe may be absent from the builder's ingredient slots.
            if (target["recipe_id"] == "heatrock" and row.get("reason") == "ingredients_missing"
                    and "unequip" in capabilities(observed) and not observed.get("escape")
                    and any(i.get("prefab") == "pickaxe" and i.get("missing") == 1
                            for i in row.get("ingredients") or ())):
                pick = next((e for e in observed.get("equipment") or ()
                             if e.get("prefab") == "pickaxe" and e.get("equipped")
                             and e.get("guid") and e.get("can_unequip") is True), None)
                if pick:
                    return CompanionTasks.unequip_action(pick, observed)
            intermediate = CompanionTasks._auto_intermediate_craft(target["recipe_id"], observed)
            if intermediate is not None:
                return "craft", {"recipe_id": intermediate}
            if row.get("reason") == "technology_or_unlock_required" and "visit_building" in capabilities(observed):
                tech_priority = {"researchlab2": 4, "researchlab": 3, "researchlab3": 2, "researchlab4": 1}
                stations = [
                    b for b in ((observed.get("places") or {}).get("buildings") or [])
                    if isinstance(b, dict) and b.get("id") and b.get("prefab") in tech_priority
                ]
                if stations:
                    best = max(stations, key=lambda b: (tech_priority[b["prefab"]], -(b.get("distance") or 999)))
                    if not best.get("arrived"):
                        return "visit_building", {"building_id": best["id"]}
            return "needs_replan", {"reason": row.get("reason", "recipe_not_ready"), "recipe_id": target["recipe_id"]}
        if not placement:
            return "craft", {"recipe_id": target["recipe_id"]}
        if "placement" in target:
            try:
                area = placement_area(target["placement"], actor_state(observed))
            except ValueError as exc:
                return "needs_replan", {"reason": str(exc)}
            return "place", {"recipe_id": target["recipe_id"], "x": area["x"], "z": area["z"],
                             "radius": min(8, max(2, area["radius"]))}
        return "place", {k: target[k] for k in ("recipe_id", "x", "z", "radius")}

    @staticmethod
    def unequip_action(item, observed):
        if "unequip" not in capabilities(observed):
            return "needs_replan", {"reason": "unequip_capability_unavailable:update_server_mod"}
        if item.get("can_unequip") is False:
            return "needs_replan", {"reason": item.get("unequip_reason") or "cannot_stow_equipment"}
        return "unequip", {"item_guid": item["guid"]}

    @staticmethod
    def _hand_light_protected(observed, work=None):
        """True during night when hands hold the only active light and no nearby lit fire exists."""
        if (observed.get("world") or {}).get("phase") != "night":
            return False
        gear = [r for r in observed.get("equipment", []) if r.get("usable")]
        if any(r.get("equipped") and r.get("prefab") in ("minerhat", "molehat") for r in gear):
            return False
        for fire in (observed.get("refueling") or {}).get("targets") or ():
            distance = fire.get("distance")
            if (not fire.get("lit") or fire.get("prefab") not in ("firepit", "campfire", "coldfire", "coldfirepit")
                    or not number(distance) or not 0 <= distance <= 3.5):
                continue
            if work is None:
                return False
            # Older snapshots omit the fire coordinates. In that case use an
            # upper bound via the actor, never assume a distant tree is lit.
            located = all(number(fire.get(k)) for k in ("x", "z"))
            origin = fire if located else (observed.get("buddy") or {}).get("position") or {}
            if all(number(point.get(k)) for point in (work, origin) for k in ("x", "z")):
                span = math.hypot(work["x"]-origin["x"], work["z"]-origin["z"])
                if span + (0 if located else distance) <= 3.5:
                    return False
        return any(r.get("equipped") and r.get("prefab") in ("torch", "lantern", "lighter") for r in gear)

    @staticmethod
    def _combat_gear_equip(observed, prey=None):
        if "equip" not in capabilities(observed):
            return None
        gear = [r for r in observed.get("equipment", []) if r.get("usable")]
        # Never burn a survival torch as the preferred weapon or swap out
        # an equipped light during darkness. Explicit equip orders stay separate.
        lights = {"torch", "lantern", "lighter", "minerhat", "molehat"}
        lit = any(f.get("lit") and f.get("prefab") in ("firepit","campfire")
                  and number(f.get("distance")) and 0<=f["distance"]<=2.5
                  for f in (observed.get("refueling") or {}).get("targets") or ())
        protected = {r.get("slot") for r in gear if r.get("equipped") and r.get("prefab") in lights
                     and (observed.get("world") or {}).get("phase") == "night" and not lit}
        if prey=="tallbird" and (observed.get("buddy") or {}).get("prefab")=="wathgrithr":
            required={"head":"wathgrithrhat","hands":"spear_wathgrithr"}
            gear=[r for r in gear if r.get("slot") not in required or r.get("prefab")==required[r["slot"]]]
        # 1. Equip best body & head armor first
        for slot in ("body", "head"):
            if slot in protected:continue
            slot_armors = [r for r in gear if r.get("slot") == slot and (r.get("armor") or 0) > 0]
            if slot_armors:
                best = max(slot_armors, key=lambda r: (r.get("armor") or 0, 1 if r.get("equipped") else 0))
                if not best.get("equipped"):
                    return best["guid"]
        if "hands" in protected:return None
        weapons = [r for r in gear if r.get("slot") == "hands"
                   and r.get("prefab") not in lights and (r.get("damage") or 0) > 10]
        if weapons:
            best_w = max(weapons, key=lambda r: (r.get("damage") or 0, 1 if r.get("equipped") else 0))
            if not best_w.get("equipped"):
                return best_w["guid"]
        return None

    @staticmethod
    def _owner_threats(observed):
        owner_pos = (observed.get("owner") or {}).get("position") or {}
        ox, oz = owner_pos.get("x"), owner_pos.get("z")
        threats = []
        for enemy in observed.get("enemies", []):
            if enemy.get("targeting_owner") or enemy.get("targeting_buddy"):
                threats.append(enemy)
            elif enemy.get("hostile") and number(ox) and number(oz) and number(enemy.get("x")) and number(enemy.get("z")):
                if math.hypot(enemy["x"] - ox, enemy["z"] - oz) <= 12:
                    threats.append(enemy)
        return threats

    def _thermal_fire_step(self, task, observed, navigation, *, fire_prefabs, place_kind, fuels, missing_reason, fuel_reason, fuel_threshold):
        buildings = [r for r in (observed.get("places") or {}).get("buildings", []) if r.get("status") not in {"missing", "unavailable"}]
        refuel_rows = {r.get("building_id"): r for r in (observed.get("refueling") or {}).get("targets", []) if r.get("building_id")}
        inv = (observed.get("buddy") or {}).get("inventory") or {}
        fires = [r for r in buildings if r.get("prefab") in fire_prefabs
                 and r.get("status")=="observed" and r.get("id")
                 and (r.get("arrived") or number(r.get("distance")) and 0<=r["distance"]<=15)]
        if not fires:
            placed = _place_thermal_fire(observed, place_kind)
            if placed is not None:
                return task, *placed
            return task, "needs_replan", {"reason": missing_reason}
        fire = max(fires, key=lambda r: (
            1 if (refuel_rows.get(r["id"]) or {}).get("lit") else 0,
            1 if r.get("arrived") else 0,
            -r["distance"] if number(r.get("distance")) else -999,
            1 if r.get("prefab") == fire_prefabs[0] else 0,
        ))
        if not fire.get("arrived"):
            navigation.append((task, "visit_building", {"building_id": fire["id"]}))
            return None
        row = refuel_rows.get(fire["id"]) or {}
        fuel_pct = row.get("fuel_percent")
        needs_fuel = (not row.get("lit")) or (number(fuel_pct) and fuel_pct < fuel_threshold)
        if needs_fuel:
            fuel_prefab = next((f for f in fuels if inv.get(f, 0) > 0), None)
            if fuel_prefab:
                record = self.goals.records[task["id"]]
                base_key = record.setdefault("transfer_key", uuid.uuid4().hex)
                counts = record.setdefault("thermal_fuel_counts", {})
                return task, "refuel", {"building_id": fire["id"], "fuel_prefab": fuel_prefab,
                                        "total_count": counts.get(fuel_prefab, 0) + 1,
                                        "task_key": f"{base_key}_f_{fuel_prefab}"[:64]}
            if not row.get("lit"):
                return task, "needs_replan", {"reason": fuel_reason}
        navigation.append((task, "waiting", {}))
        return None

    def next_action(self, observed):
        task, op, args = self._select_action(observed)
        if self.survival_autonomy and not observed.get("escape") and not observed.get("guarding"):
            # Only reconsider existing orders, once per task, with all normal combat checks.
            for _ in range(len(self.plan["tasks"])):
                if not task:
                    break
                if (op == "needs_replan" and args.get("reason") == "enemy_not_in_view"
                        and task["target"].get("target_guid") and _flexible(task)
                        and any(t["target"]["type"] == "attack" and _flexible(t)
                                and task["id"] in t.get("depends_on", ()) for t in self.plan["tasks"])):
                    self.defer_task(task["id"], "enemy_not_in_view")
                elif op == "search" and (item := _incidental(task)):
                    record = self.goals.records[task["id"]]
                    if (self.clock() >= self.detour_cooldown.get(item, -1)
                            and record.get("empty_detours", 0) < 4
                            and not (observed.get("perception") or {}).get("hazards")
                            and not _enters_web((observed.get("buddy") or {}).get("position") or {},
                                                args, _nearby_webs(observed))):
                        break
                    self._abandon_detour(task)
                else:
                    break
                task, op, args = self._select_action(observed)
        if self.search.watch_supply and task and op in ("search", "move"):
            encounters = self.search.goal_pressure(task["target"]) if task["target"]["type"]=="move_to" else 0
            risk = _outbound_review(task, args, observed, encounters=encounters)
            if risk:
                record = self.goals.records[task["id"]]
                accepted = record.get("route_accepted") or {}
                if risk["contested"]:
                    record["route_review"] = risk
                    return task, "needs_replan", {"reason":"repeated_enemy_targeting"}
                if any(risk[k] != accepted.get(k) for k in ("day", "phase", "late", "short_food","tight","encounters")):
                    record["route_review"] = risk
                    return task, "needs_replan", {"reason": "outbound_route_review"}
        if op == "collect" and "move" in capabilities(observed) and self.search.retry_deferred("@gather"):
            step = self.search.leave_pond_edge(observed)
            if step:
                return task, "move", step
        if op != "visit_building" or "search" not in capabilities(observed):
            return task, op, args
        # A building visit can run for 300s, but the client drops an RPC after
        # 10s. Approach via native, interruptible land legs. Only the final
        # visit can issue the building arrival / technology receipt.
        sites = (observed.get("places") or {}).get("buildings") or ()
        site = next((v for v in sites if v.get("id") == args["building_id"]), None)
        pos = (observed.get("buddy") or {}).get("position") or {}
        grid = observed.get("perception") or {}
        if (not site or site.get("status") in {"missing", "unavailable"} or site.get("arrived")
                or not grid.get("cell_size")
                or not all(number(q.get(k)) for q in (pos,site) for k in ("x","z"))):
            return task, op, args
        x, z = site["x"], site["z"]
        distance = math.hypot(x-pos["x"],z-pos["z"])
        shore=self.search.shore_check(x,z)
        webs = (_nearby_webs(observed) if self.survival_autonomy and _camp_trip(task["target"], observed)
                else set())
        if distance <= 20 and not shore and not _enters_web(pos, site, webs):
            return task, op, args
        if webs:
            points = [p for p in grid.get("points", ()) if not _enters_web(pos, p, webs)]
            grid = dict(grid, points=points)
            observed = dict(observed, perception=grid)
        self.search.observe(observed)
        stuck = self.search.building_stuck()
        leg = (self.search.building_exit(x,z,observed) if stuck else
               self.search.select_waypoint(x,z,observed,connected_only=bool(shore)))
        recent = self.search.last_leg_result or {}
        if (not shore and not stuck and recent.get("reason") == "search_point_unavailable"
                and recent.get("point_id") in self.search.paused
                and self.search.paused[recent["point_id"]] > self.search.clock()
                and not grid.get("hazards") and not observed.get("escape")):
            # A failed long approach may have gone stale. Prefer a short offered
            # leg on connected land, while keeping the original alternate route.
            short = self.search.select_waypoint(x, z, observed, max_distance=10, connected_only=True)
            if short and math.hypot(short["x"]-x, short["z"]-z) < distance:
                leg = short
        if leg is None and not shore and not stuck:
            # Prefer progress toward an unmapped building before a bounded sidestep.
            leg = self.search.approach_waypoint(x,z,observed)
            if leg is None:
                trail = self.goals.records[task["id"]].get("waypoint_origins", ())
                leg = self.search.building_detour(x,z,observed,trail)
                record = self.goals.records[task["id"]]
                hungry = self.search.hungry_return(x, z, observed)
                origin = record.get("retrace_origin")
                if (not leg and "move" in capabilities(observed)
                        and task["target"]["type"] in ("visit_building", "return_home")
                        and (not record.get("building_retrace_used") or
                             hungry and origin and self.search.position and math.dist(origin,self.search.position)>=2)):
                    step = self.search.building_retrace(x, z, observed, hungry=hungry)
                    if step and not _enters_web(pos, step, webs):
                        return task, "move", step
        if not leg or _enters_web(pos, leg, webs):
            return task, "needs_replan", {"reason":"no_safe_building_waypoint"}
        return task, "search", dict(point_id=leg["id"],x=leg["x"],z=leg["z"],
                                    products=[],timeout_seconds=7)

    def _select_action(self, observed):
        view = self.view(observed)
        bag = (observed.get("buddy") or {}).get("inventory") or {}
        resumed = False
        offered = {row["product"] for row in observed.get("nearby", [])}
        tools = {work for item in observed.get("equipment", []) if item.get("usable") for work in item.get("tools", [])}
        workable = {product for row in observed.get("work_targets", []) if row["work"] in tools
                    for product in row.get("products", [])}
        for task in view["tasks"]:
            target = task["target"]
            record = self.goals.records[task["id"]]
            reason = record.get("companion_deferred", "")
            # A pond can temporarily disappear from the native offer after a
            # catch. A revised board often keeps the next cast's original ID.
            if target["type"] == "pond_fish":
                if (reason == record["blocked"] == "pond_changed_refresh"
                        and pond_offered(observed, target["pond_guid"])):
                    self.clear_task_deferrals(task["id"])
                    resumed = True
                continue
            # Yield between strokes, never interrupt a native action or count a skipped cell.
            if target["type"] == "farm_plot":
                actor = observed.get("buddy") or {}
                cap, hunger = actor.get("hunger_max"), actor.get("hunger")
                postpone = (self.search.watch_supply and not observed.get("is_self")
                            and number(cap) and cap > 0 and number(hunger) and hunger <= .20 * cap
                            and not any(task.get(k) for k in ("at", "deadline", "depends_on_team", "team_depends_on"))
                            and target["plot_id"].split("_", 1)[0] in
                            {"tend", "water", "fill", "feed", "weed", "sow", "till", "level"})
                if postpone and not record.get("blocked") and task["status"] in ("ready", "in_progress"):
                    self.defer_task(task["id"], "hunger_low_find_safe_food_when_lit")
                    resumed = True
                elif not postpone and reason == record["blocked"] == "hunger_low_find_safe_food_when_lit":
                    self.clear_task_deferrals(task["id"])
                    resumed = True
                continue
            if target["type"] == "explore":
                if (reason == record["blocked"] and reason == "no_safe_unsearched_frontier"
                        and self.search.select_explore(
                            observed, survey=survey_band(task), max_distance=task["search_budget_distance"] - record["distance"],
                            direction=target.get("direction"), stop_on_products=target.get("stop_on_products"),
                            stop_on_pois=target.get("stop_on_pois"))):
                    self.clear_task_deferrals(task["id"])
                    resumed = True
                continue
            if target["type"] != "inventory":
                continue
            product = target["prefab"]
            # The actor may have gathered missing materials on another task.
            # Only lift our own stale recipe deferral, never an action failure,
            # exhausted search, timed constraint or a dependency on another job.
            rid = target.get("recipe_id")
            if (rid and reason and reason == record["blocked"] and "craft" in capabilities(observed)
                    and reason in ("ingredients_missing","technology_or_unlock_required",
                                   "recipe_not_ready","query_supported_recipe:"+rid)):
                recipe = (observed.get("recipes") or {}).get(rid) or {}
                if (recipe.get("ready") is True and recipe.get("supported") is True
                        and recipe.get("product")==product and not recipe.get("placement")):
                    self.clear_task_deferrals(task["id"])
                    resumed = True
            sp = target.get("source_prefabs")
            has_local = any(_nearby_matches(row, target) for row in observed.get("nearby", []))
            has_work = any(row["work"] in tools and _work_matches(row, target) for row in observed.get("work_targets", []))
            has_known = bool(
                target.get("allow_search", True) and "search" in capabilities(observed)
                and self.search.select_known(product, observed, source_prefabs=sp,
                                             needed=max(1, target["count"] - bag.get(product, 0)))
            )
            if has_local or has_work or has_known:
                resumed = self.goals.resume_local_work(task["id"]) or resumed
            # A replacement tool can arrive through another board task. Reconsider
            # the original goal only if the matching work (or its drop) is here.
            if (reason == record["blocked"] and reason.startswith("tool_required:")
                    and (has_local or (has_work and reason.split(":", 1)[1] in tools))):
                self.clear_task_deferrals(task["id"])
                resumed = True
            if reason == record["blocked"] and (
                    reason == "no_safe_unsearched_frontier" or reason.startswith("no_nearby_source_for_")):
                if (has_local or has_work or has_known or (
                        reason == "no_safe_unsearched_frontier"
                        and self.search.select(
                            product, observed, max_distance=task["search_budget_distance"] - record["distance"],
                            source_prefabs=sp, mode="frontier_only"))):
                    self.clear_task_deferrals(task["id"])
                    resumed = True
        if resumed:
            view = self.view(observed)
        if view["status"] == "completed":
            self.search.release_area()
            return None, "completed", {}
        eligible = [t for t in view["tasks"] if t["id"] in view["execution_task_ids"]]
        navigation = []
        selected_search = None

        def queue_search(task, args):
            # Keep evaluating lower priorities for immediate local work. Their
            # waypoint probes must not relabel the first leg as free travel.
            nonlocal selected_search
            if not navigation:
                selected_search = (self.search.strategy, self.search.frontier_choice, self.search.food_choice)
                navigation.append((task, "search", args))

        for task in eligible:
            target = task["target"]
            kind = target["type"]
            required = {"inventory": "craft" if target.get("recipe_id") else "collect", "structure": "place",
                        "move_to": "move", "return_owner": "follow", "set_home": "home", "return_home": "home",
                        "stay_home": "home", "hunger_ratio": "hunger", "health_ratio": "heal", "thermal_comfort": "thermal",
                        "refuel": "refuel", "attack": "combat", "defend_owner": "combat", "explore": "search",
                        "query_recipe": "recipes", "harvest_meal": "cook_meal", **{t: "storage" for t in STORAGE_TARGETS}}.get(kind, kind)
            if required not in capabilities(observed):
                return task, "unsupported", {"reason": "capability_unavailable:" + required}
            if kind == "visit_building":
                building = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == target["building_id"]), None)
                if not building or building.get("status") in {"missing", "unavailable"}:
                    return task, "needs_replan", {"reason": "building_missing_or_unavailable"}
                navigation.append((task, "visit_building", {"building_id": target["building_id"]}))
                continue
            if kind == "set_home":
                building = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == target["anchor_id"]), None)
                if not building or building.get("status") in {"missing", "unavailable"}:
                    return task, "needs_replan", {"reason": "home_anchor_missing_or_unavailable"}
                if not building.get("arrived"):
                    navigation.append((task, "visit_building", {"building_id": target["anchor_id"]}))
                    continue
                return task, "set_home", {"anchor_id": target["anchor_id"]}
            if kind in {"return_home", "stay_home"}:
                home = (observed.get("places") or {}).get("home") or {}
                if home.get("id") != target["home_id"]:
                    return task, "needs_replan", {"reason": "home_unset_or_changed"}
                if kind == "stay_home" and (view.get("residence_constraint") or {}).get("holding"):
                    navigation.append((task, "waiting", {}))
                    continue
                anchor_id = home.get("anchor_id")
                if anchor_id and any(r.get("id") == anchor_id and r.get("status") not in {"missing", "unavailable"}
                                     for r in (observed.get("places") or {}).get("buildings", [])):
                    navigation.append((task, "visit_building", {"building_id": anchor_id}))
                elif number(home.get("x")) and number(home.get("z")):
                    navigation.append((task, "move", {"x": home["x"], "z": home["z"]}))
                else:
                    return task, "needs_replan", {"reason": "home_coordinates_unavailable"}
                continue
            if kind == "hunger_ratio":
                foods = [row for row in observed.get("foods", []) if row.get("prefab") not in RAW_CAPS
                         and number(row.get("hunger_delta")) and row["hunger_delta"] > 0]
                safe = [row for row in foods if (row.get("health_delta", 0) or 0) >= 0 and (row.get("sanity_delta", 0) or 0) >= 0]
                reserved = {
                    t["target"].get("product") or t["target"].get("prefab")
                    for t in view["tasks"]
                    if t["id"] != task["id"] and t.get("status") not in {"done", "failed", "expired", "cancelled", "canceled"}
                    and t["target"].get("type") in {"cook_meal", "give_owner", "give_buddy", "deposit", "drop_item"}
                }
                unreserved = [row for row in (safe or foods) if row.get("prefab") not in reserved]
                chosen = max(unreserved or safe or foods, key=lambda r: r["hunger_delta"], default=None)
                if not chosen:
                    return task, "needs_replan", {"reason": "food_not_carried_or_inedible"}
                record = self.goals.records[task["id"]]
                record.setdefault("transfer_key", uuid.uuid4().hex)
                if chosen["prefab"] in ROAST_ONLY_MEATS or (chosen["prefab"] in OPTIONAL_ROAST_MEATS and not observed.get("is_self")):
                    return self._roast_for_vitals(task, record, observed, chosen["prefab"])
                return task, "eat", {"prefab": chosen["prefab"], "total_count": record.get("hunger_eaten", 0) + 1,
                                     "task_key": record["transfer_key"]}
            if kind == "health_ratio":
                reserved = {
                    t["target"].get("product") or t["target"].get("prefab")
                    for t in view["tasks"]
                    if t["id"] != task["id"] and t.get("status") not in {"done", "failed", "expired", "cancelled", "canceled"}
                    and t["target"].get("type") in {"heal", "cook_meal", "give_owner", "give_buddy", "deposit", "drop_item"}
                }
                healers = [row for row in observed.get("healers", []) if number(row.get("health_delta")) and row["health_delta"] > 0]
                unreserved_healers = [row for row in healers if row.get("prefab") not in reserved]
                best_healer = max(unreserved_healers or healers, key=lambda r: r["health_delta"], default=None)
                if best_healer:
                    record = self.goals.records[task["id"]]
                    base_key = record.setdefault("transfer_key", uuid.uuid4().hex)
                    prefab = best_healer["prefab"]
                    counts = record.setdefault("heal_counts", {})
                    return task, "heal", {"prefab": prefab, "total_count": counts.get(prefab, 0) + 1,
                                          "task_key": f"{base_key}_h_{prefab}"[:64]}
                heal_foods = [row for row in observed.get("foods", []) if row.get("prefab") not in RAW_CAPS
                              and number(row.get("health_delta")) and row["health_delta"] > 0]
                safe_heals = [row for row in heal_foods if (row.get("sanity_delta", 0) or 0) >= 0]
                unreserved_foods = [row for row in (safe_heals or heal_foods) if row.get("prefab") not in reserved]
                best_food = max(unreserved_foods or safe_heals or heal_foods, key=lambda r: r["health_delta"], default=None)
                if best_food:
                    record = self.goals.records[task["id"]]
                    base_key = record.setdefault("transfer_key", uuid.uuid4().hex)
                    prefab = best_food["prefab"]
                    if prefab in ROAST_ONLY_MEATS:
                        return self._roast_for_vitals(task, record, observed, prefab)
                    counts = record.setdefault("eat_counts", {})
                    return task, "eat", {"prefab": prefab, "total_count": counts.get(prefab, 0) + 1,
                                         "task_key": f"{base_key}_e_{prefab}"[:64]}
                return task, "needs_replan", {"reason": "healing_item_missing"}
            if kind == "thermal_comfort":
                buddy = observed.get("buddy") or {}
                temp = buddy.get("temperature")
                if not number(temp):
                    return task, "needs_replan", {"reason": "temperature_telemetry_missing"}
                st = thermal_comfort_status(target, observed)
                stones = (observed.get("thermal") or {}).get("stones") or []
                charge = target.get("charge_heatrock")
                season = (observed.get("world") or {}).get("season")
                caps = capabilities(observed)
                need_heat = temp < target["min_temp"] or (charge == "warm" and not st["stone_ok"])
                need_cool = temp > target["max_temp"] or (charge == "cool" and not st["stone_ok"])
                if need_heat or need_cool:
                    need = "winter" if need_heat else "summer"
                    gear = _seasonal_gear_equip(observed, need)
                    if gear is not None:
                        return task, "equip", {"item_guid": gear}
                    craft_gear = _seasonal_gear_craft(observed, need)
                    if craft_gear is not None:
                        return task, "craft", {"recipe_id": craft_gear}
                    want_charge = (need_heat and charge == "warm") or (need_cool and charge == "cool")
                    if not stones and (want_charge or season == need):
                        if "craft" in caps and _ready_recipe(observed, ("heatrock",)):
                            return task, "craft", {"recipe_id": "heatrock"}
                        if want_charge:
                            return task, "needs_replan", {"reason": "heatrock_required"}
                    action = self._thermal_fire_step(
                        task, observed, navigation,
                        fire_prefabs=("firepit", "campfire") if need_heat else ("coldfirepit", "coldfire"),
                        place_kind="heat" if need_heat else "cool",
                        fuels=(("log", "charcoal", "twigs", "cutgrass", "pinecone", "twiggy_nut") if need_heat
                               else ("nitre", "log", "charcoal", "twigs", "cutgrass", "pinecone", "twiggy_nut")),
                        missing_reason="heat_source_required" if need_heat else "cooling_source_required",
                        fuel_reason="fuel_required_for_heat" if need_heat else "fuel_required_for_cooling",
                        fuel_threshold=0.45 if want_charge else 0.25,
                    )
                    if action is not None:
                        return action
                    continue
                if (observed.get("world") or {}).get("israining") or st["wet_issue"]:
                    gear = _seasonal_gear_equip(observed, "rain")
                    if gear is not None:
                        return task, "equip", {"item_guid": gear}
                    craft_gear = _seasonal_gear_craft(observed, "rain")
                    if craft_gear is not None:
                        return task, "craft", {"recipe_id": craft_gear}
                    if st["wet_issue"] and temp < target["max_temp"] - 5:
                        action = self._thermal_fire_step(
                            task, observed, navigation,
                            fire_prefabs=("firepit", "campfire"),
                            place_kind="heat",
                            fuels=("log", "charcoal", "twigs", "cutgrass", "pinecone", "twiggy_nut"),
                            missing_reason="heat_source_required",
                            fuel_reason="fuel_required_for_heat",
                            fuel_threshold=0.25,
                        )
                        if action is not None:
                            return action
                        continue
                navigation.append((task, "waiting", {}))
                continue
            if kind == "refuel":
                state = actor_state(observed)
                err = refuel_error(target, observed.get("places"))
                if err:
                    return task, "needs_replan", {"reason": err}
                pause = refuel_pause(target, state)
                if pause == "fuel_settling":
                    navigation.append((task, "waiting", {}))
                    continue
                if pause:
                    return task, "needs_replan", {"reason": pause}
                if not has_fuel(target, state):
                    return task, "needs_replan", {"reason": "fuel_missing:" + target["fuel_prefab"]}
                building = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == target["building_id"]), None)
                if not building or building.get("status") in {"missing", "unavailable"}:
                    return task, "needs_replan", {"reason": "refuel_building_missing_or_unavailable"}
                if not building.get("arrived"):
                    navigation.append((task, "visit_building", {"building_id": target["building_id"]}))
                    continue
                record = self.goals.records[task["id"]]
                record.setdefault("transfer_key", uuid.uuid4().hex)
                total = target["count"] if "count" in target else record.get("fuel_added", 0) + 1
                return task, "refuel", {"building_id": target["building_id"], "fuel_prefab": target["fuel_prefab"],
                                        "total_count": total, "task_key": record["transfer_key"]}
            if kind in {"cook_meal", "harvest_meal"}:
                state = actor_state(observed)
                err = camp_error(target, state)
                if err:
                    return task, "needs_replan", {"reason": err}
                building = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == target["building_id"]), None)
                if not building or building.get("status") in {"missing", "unavailable"}:
                    return task, "needs_replan", {"reason": "cookpot_missing_or_unavailable"}
                row = camp_fixture(state, target["building_id"]) or {}
                # Eating or handing off one ingredient invalidates the original
                # order. Recheck every slot before committing food to a shared pot.
                missing = None
                if kind == "cook_meal" and not task.get("meal_started") and row.get("contents_known"):
                    missing = Counter(target["ingredients"]) - camp_loaded(row)
                    inventory = observed["buddy"].get("inventory") or {}
                    for name, need in sorted(missing.items()):
                        if inventory.get(name, 0) < need:
                            return task, "needs_replan", {"reason": "meal_ingredient_missing:" + name}
                if not building.get("arrived"):
                    navigation.append((task, "visit_building", {"building_id": target["building_id"]}))
                    continue
                if kind == "harvest_meal":
                    error = harvest_error(row, target["product"])
                    if error:
                        return task, "needs_replan", {"reason": error}
                    return task, "harvest_meal", {"building_id": target["building_id"], "product": target["product"]}
                if task.get("meal_started"):
                    if row.get("phase") == "ready":
                        if row.get("product") and row["product"] != target["product"]:
                            return task, "needs_replan", {"reason": "meal_product_mismatch"}
                        return task, "harvest_meal", {"building_id": target["building_id"], "product": target["product"]}
                    navigation.append((task, "waiting", {}))
                    continue
                if missing is None:
                    return task, "needs_replan", {"reason": "cookpot_unavailable"}
                if missing:
                    prefab = min(missing)
                    return task, "cook_load", {"building_id": target["building_id"], "prefab": prefab}
                return task, "start_meal", {"building_id": target["building_id"], "product": target["product"]}
            if kind == "ignite_tree":
                trees = (observed.get("camp_work") or {}).get("trees", [])
                tree = next((r for r in trees if r.get("guid") == target["tree_guid"]), None)
                if not tree or tree.get("status") != "ignitable":
                    return task, "needs_replan", {"reason": "tree_not_ignitable"}
                torches = [r for r in observed.get("equipment", []) if r.get("prefab") == "torch" and r.get("usable")]
                if not torches:
                    return task, "needs_replan", {"reason": "torch_required_for_ignition"}
                equipped = next((r for r in torches if r.get("equipped")), None)
                if not equipped:
                    return task, "equip", {"item_guid": torches[0]["guid"]}
                return task, "ignite_tree", {"tree_guid": target["tree_guid"]}
            if kind in {"attack", "defend_owner"}:
                buddy = observed.get("buddy") or {}
                hp, hp_max = buddy.get("health"), buddy.get("health_max")
                min_hp = target.get("min_health_ratio", 0.35)
                if number(hp) and number(hp_max) and hp_max > 0 and hp / hp_max < min_hp:
                    return task, "needs_replan", {"reason": "low_health_retreat"}
                enemies = observed.get("enemies", [])
                chosen = None
                if kind == "attack":
                    if "target_guid" in target:
                        chosen = next((e for e in enemies if e.get("guid") == target["target_guid"]), None)
                    else:
                        matching = [e for e in enemies if e.get("prefab") == target["prefab"]]
                        if matching:
                            chosen = min(matching, key=lambda e: e.get("distance", 99))
                    if not chosen:
                        return task, "needs_replan", {"reason": "enemy_not_in_view"}
                else:
                    threats = self._owner_threats(observed)
                    if threats:
                        chosen = threats[0]
                    else:
                        if task.get("duration") is None and task.get("end_at") is None:
                            self.goals.records[task["id"]]["defend_cleared"] = True
                            return task, "waiting", {}
                        if not observed.get("is_self") and number(buddy.get("owner_distance")) and buddy["owner_distance"] > 5:
                            navigation.append((task, "follow", {}))
                        else:
                            navigation.append((task, "waiting", {}))
                        continue
                if chosen.get("prefab") == "beefalo" and observed.get("beefalo_hunt") is not None:
                    if ("target_guid" not in target or not any(
                            e.get("guid") == chosen["guid"] and e.get("can_attack") is True
                            for e in observed["beefalo_hunt"].get("animals") or ())):
                        return task, "needs_replan", {"reason":"beefalo_not_isolated_or_protected"}
                gear_guid = self._combat_gear_equip(observed, chosen.get("prefab"))
                if gear_guid is not None:
                    return task, "equip", {"item_guid": gear_guid}
                args = {"target_guid": chosen["guid"]}
                if "min_health_ratio" in target:
                    args["min_health_ratio"] = target["min_health_ratio"]
                return task, "attack", args
            if kind in STORAGE_TARGETS:
                cguid = container_guid_for(target, observed.get("places"))
                chest = next((r for r in observed.get("containers", []) if r["guid"] == cguid), None)
                record = self.goals.records[task["id"]]
                retry_stale = (self.clock() < record.get("storage_retry_at", 0)
                               and observed.get("version") == record.get("storage_busy_version"))
                if (chest or {}).get("reason") == "chest_busy" or retry_stale:
                    waiting = self.storage_wait(task, chest)
                    if waiting[1] == "needs_replan":
                        return waiting
                    navigation.append(waiting)
                    continue
                if not chest or not chest.get("contents_known"):
                    building_id = target.get("building_id")
                    building = next((r for r in (observed.get("places") or {}).get("buildings", [])
                                     if building_id and r["id"] == building_id), None)
                    if building and building.get("status") not in {"missing", "unavailable"} and not building.get("arrived"):
                        navigation.append((task, "visit_building", {"building_id": building_id}))
                        continue
                    return task, "needs_replan", {"reason": "chest_unavailable"}
            if kind in COUNTED_TARGETS:
                roast_nut = kind == "eat" and target["prefab"] == "acorn"
                # A cooked serving is the goal. Only the native roast action may consume a raw cap.
                roast_cap = (kind == "eat" and target["prefab"] in ("green_cap_cooked", "blue_cap_cooked")
                             and not any(f.get("prefab") == target["prefab"] and f.get("freshness", "fresh") == "fresh"
                                         for f in observed.get("foods") or ()))
                roast_monster = (kind == "eat" and target["prefab"] == "cookedmonstermeat"
                                 and not any(f.get("prefab") == "cookedmonstermeat" for f in observed.get("foods") or ())
                                 and any(f.get("prefab") == "monstermeat" for f in observed.get("foods") or ()))
                raw_crop = None
                if (kind == "eat" and target["prefab"] in ("tomato_cooked", "potato_cooked")
                        and observed.get("can_roast_produce") is True and not observed.get("is_self")):
                    carried = {f.get("prefab") for f in observed.get("foods") or () if not f.get("container_guid")}
                    raw = target["prefab"].removesuffix("_cooked")
                    if (target["prefab"] not in carried and raw in carried
                            and (observed["buddy"].get("inventory") or {}).get(raw)):
                        raw_crop = raw
                if roast_cap:
                    actor = observed["buddy"]
                    raw_cap = target["prefab"].removesuffix("_cooked")
                    caps = (observed.get("library") or {}).get("fresh_caps") or {}
                    if (actor.get("prefab") != "wickerbottom" or observed.get("is_self")
                            or not caps.get(raw_cap) or not (actor.get("inventory") or {}).get(raw_cap)
                            or (actor.get("health") or 0) <= 30):
                        return task, "needs_replan", {"reason": "fresh_cap_or_health_required"}
                elif roast_nut:
                    if (observed.get("can_roast_acorn") is not True or observed.get("is_self")
                            or not (observed["buddy"].get("inventory") or {}).get("acorn")):
                        return task, "needs_replan", {"reason": "food_not_carried_or_inedible:acorn"}
                elif kind == "eat" and not roast_monster and not raw_crop and not any(row.get("prefab") == target["prefab"] for row in observed.get("foods", [])):
                    return task, "needs_replan", {"reason": "food_not_carried_or_inedible:" + target["prefab"]}
                if kind == "heal" and not any(row.get("prefab") == target["prefab"] for row in observed.get("healers", [])):
                    return task, "needs_replan", {"reason": "healer_not_carried:" + target["prefab"]}
                if kind in {"give_owner", "give_buddy", "deposit", "drop_item"} and not (observed["buddy"].get("inventory") or {}).get(target["prefab"], 0):
                    return task, "needs_replan", {"reason": "transfer_source_missing:" + target["prefab"]}
                if kind in {"give_owner", "give_buddy", "deposit", "drop_item"}:
                    gear = [r for r in observed.get("equipment", []) if r["prefab"] == target["prefab"]]
                    worn = next((r for r in gear if r.get("equipped")), None)
                    if worn and not any(not r.get("equipped") for r in gear):
                        return task, *self.unequip_action(worn, observed)
                if kind in STORAGE_TARGETS:
                    if kind == "withdraw" and not any(i["prefab"] == target["prefab"] and i["count"] > 0 for i in chest.get("items", [])):
                        return task, "needs_replan", {"reason": "chest_source_missing:" + target["prefab"]}
                if kind == "give_owner" and observed["buddy"].get("owner_distance", math.inf) > 15:
                    navigation.append((task, "waiting" if observed.get("mode") == "follow" else "follow", {}))
                    continue
                if kind == "give_buddy" and self.team_positions_provider is not None:
                    positions = self.team_positions_provider() or {}
                    tpos = positions.get(target["target_buddy_id"])
                    my_pos = (observed.get("buddy") or {}).get("position") or {}
                    if (tpos and number(my_pos.get("x")) and number(my_pos.get("z"))
                            and math.hypot(my_pos["x"] - tpos[0], my_pos["z"] - tpos[1]) > 18):
                        if "search" in capabilities(observed):
                            leg = self.search.select_waypoint(tpos[0], tpos[1], observed)
                            if leg:
                                queue_search(task, {"point_id": leg["id"], "x": leg["x"], "z": leg["z"],
                                                    "products": [], "timeout_seconds": 8})
                                continue
                        return task, "needs_replan", {"reason": "target_buddy_out_of_range"}
                roast = roast_nut or roast_cap or roast_monster or bool(raw_crop) or (kind=="eat" and target["prefab"] in ROAST_ONLY_MEATS)
                # Lua validates the cooker again at execution and fails closed if it is gone.
                if roast and observed.get("is_self"):
                    return task,"needs_replan",{"reason":"need_lit_fire"}
                record = self.goals.records[task["id"]]
                # Without a nearby cooker keep the native cumulative receipt for
                # a batch. Never change counting modes midway through that meal.
                if kind=="eat" and target["prefab"] in OPTIONAL_ROAST_MEATS and not observed.get("is_self"):
                    roast = target["count"]==1 or record.get("single_roasts") or (
                        not record.get("camp_count") and any(
                            f.get("lit") and f.get("prefab") in ("campfire","firepit")
                            and not f.get("is_cold") and number(f.get("distance")) and 0<=f["distance"]<=3
                            for f in (observed.get("refueling") or {}).get("targets") or ()))
                # The board may release a dependency after its progress pass
                # in the same observation. There is no receipt key yet then.
                record.setdefault("transfer_key", uuid.uuid4().hex)
                # Managed potatoes already use native COOK on older servers too.
                # Each serving needs a distinct receipt, even after a cooked stack runs out.
                single = roast or record.get("single_roasts") or (
                    kind == "eat" and not observed.get("is_self") and (
                        target["prefab"] == "potato" or
                        (target["prefab"] in ("potato_cooked", "tomato_cooked") and observed.get("can_roast_produce") is True)))
                if single and target["count"]>1:
                    record["single_roasts"] = True
                portion = raw_cap if roast_cap else "monstermeat" if roast_monster else raw_crop or target["prefab"]
                return task, kind, {"prefab": portion,
                                   "total_count": 1 if single else target["count"] - len(record.get("side_meals", ())),
                                   "task_key": record["transfer_key"],
                                   **({"container_guid": target["container_guid"]} if kind in STORAGE_TARGETS else {}),
                                   **({"roast_nearby": True} if roast or (kind=="eat" and task["id"].startswith("0_snack_")
                                       and not observed.get("is_self") and target["prefab"] in ("carrot","berries","berries_juicy") and
                                       (observed.get("buddy") or {}).get("hunger",0)>20) else {}),
                                   **({"target_buddy_id": target["target_buddy_id"]} if kind == "give_buddy" else {})}
            if kind == "receive_item":
                record = self.goals.records[task["id"]]
                started = record.setdefault("wait_started", self.clock())
                if self.clock()-started >= target["timeout_seconds"]:
                    return task, "needs_replan", {"reason": "waiting_for_player_items_timed_out:" + target["prefab"]}
                if observed["buddy"].get("owner_distance", math.inf) > 4:
                    navigation.append((task, "waiting" if observed.get("mode") == "follow" else "follow", {}))
                else:
                    navigation.append((task, "awaiting_items" if observed.get("mode") == "stay" else "stay", {}))
                continue
            if kind == "inspect_storage":
                return task, "needs_replan", {"reason": "chest_unavailable"}
            if kind == "inventory":
                # A resource can be visible from across a narrow inlet. Keep
                # the same job, approach by land, then rescan before acting.
                visible = [r for r in observed.get("nearby", ()) if _nearby_matches(r, target)]
                workable = [r for r in observed.get("work_targets", ()) if _work_matches(r, target)]
                def accessible(r):
                    shore = self.search.shore_check(r.get("x"), r.get("z"))
                    if not shore:
                        return True
                    # A coastal cell centre may be wet while a drop at the
                    # player's feet is on land. Only attempt that native pickup.
                    if (shore != "blocked_destination" or r.get("kind") != "pickup"
                            or r.get("can_take") is not True or not r.get("guid")
                            or r["guid"] in (observed.get("_team_claimed_guids") or ())
                            or any(r.get(k) for k in ("container_guid","owner","owner_guid","private","reserved"))
                            or target["prefab"] in (observed.get("_unsafe_products") or ())
                            or observed.get("escape") or not number(r.get("distance")) or not 0 <= r["distance"] <= 2.5):
                        return False
                    pos = observed["buddy"].get("position") or {}
                    return (all(number(v.get(k)) for v in (pos, r) for k in ("x", "z"))
                            and math.hypot(pos["x"] - r["x"], pos["z"] - r["z"]) <= 2.5)
                candidates = [r for r in visible if accessible(r)]
                works = [r for r in workable if accessible(r)]
                key = _drop_retry_key(target)
                missed = self.goals.records[task["id"]].get(key) if key else None
                if missed:
                    # Only retry an actual ground pickup within reach. Never switch to
                    # another tree or take a teammate's stack as a recovery action.
                    blocked = set(observed.get("_team_claimed_guids") or ())
                    candidates = [r for r in candidates if r.get("kind") == "pickup"
                                  and r.get("guid") and r["guid"] not in missed and r["guid"] not in blocked
                                  and r.get("can_take") is True and number(r.get("distance")) and 0 <= r["distance"] <= 9
                                  and not any(r.get(k) for k in ("container_guid","owner","owner_guid","private","reserved"))]
                    if (not candidates or observed.get("escape") or observed.get("guarding")
                            or target["prefab"] in (observed.get("_unsafe_products") or ())
                            or target["prefab"] in (observed.get("_team_claimed_products") or ())):
                        return task, "needs_replan", {"reason":"recovery_item_unavailable"}
                if target.get("recipe_id") == "backpack" and self.goals.records[task["id"]].get("recover_pack"):
                    pack = ground_pack(observed)
                    if (not pack or not accessible(pack) or "collect" not in capabilities(observed)
                            or observed.get("enemies") or (observed.get("world") or {}).get("phase") == "night"
                            or "backpack" in (observed.get("_unsafe_products") or ())
                            or "backpack" in (observed.get("_team_claimed_products") or ())):
                        return task, "needs_replan", {"reason":"recovery_item_unavailable"}
                    prepare = self._prepare_pack_slot(task, observed)
                    if prepare:
                        return prepare
                    if pack.get("can_take") is not True:
                        return task, "needs_replan", {"reason":"recovery_item_unavailable"}
                    return task, "collect", {"target_guid":pack["guid"]}
                if (not candidates and not works and (visible or workable) and not target.get("recipe_id")
                        and "search" in capabilities(observed)):
                    for r in sorted(visible+workable,key=lambda v:v.get("distance",99))[:4]:
                        if self.search.shore_check(r.get("x"),r.get("z"))!="shore_detour":continue
                        point=self.search.select_waypoint(r["x"],r["z"],observed,connected_only=True)
                        if point:
                            return task,"search",dict(point_id=point["id"],x=point["x"],z=point["z"],
                                                      products=[],timeout_seconds=8)
                if "pickup_guid" in target:
                    if candidates:
                        return task, "collect", {"target_guid":target["pickup_guid"]}
                    return task, "needs_replan", {"reason":"recovery_item_unavailable"}
                if target["prefab"] in DRIED_MEATS and "dry_meat" in capabilities(observed):
                    racks = [f for f in (observed.get("camp_work") or {}).get("fixtures", [])
                             if f.get("prefab") == "meatrack" and f.get("phase") == "ready" and f.get("product") == target["prefab"]]
                    if racks:
                        bid = racks[0]["building_id"]
                        b = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == bid), None)
                        if b and not b.get("arrived"):
                            navigation.append((task, "visit_building", {"building_id": bid}))
                            continue
                        return task, "harvest_rack", {"building_id": bid}
                if candidates:
                    item = min(candidates, key=lambda r: r["distance"])
                    args = {"target_guid": item["guid"]}
                    if item.get("nest_lure"):
                        args["guard_guid"] = item["nest_lure"]["guard_guid"]
                    return task, "collect", args
                if target.get("recipe_id"):
                    op, args = self.recipe_action(target, observed)
                    if op == "craft" and args.get("recipe_id") == "backpack" and not observed.get("is_self"):
                        prepare = self._prepare_pack_slot(task, observed)
                        if prepare:
                            return prepare
                    return task, op, args
                if works and {"work", "equip"}.issubset(capabilities(observed)):
                    work = min(works, key=lambda r: _work_score(r, observed))
                    tools = [r for r in observed.get("equipment", []) if r.get("usable") and work["work"] in r.get("tools", [])]
                    if tools:
                        equipped = next((r for r in tools if r.get("equipped")), None)
                        if not equipped:
                            if self._hand_light_protected(observed, work):
                                navigation.append((task, "waiting", {}))
                                continue
                            return task, "equip", {"item_guid": tools[0]["guid"]}
                        work_args = {"target_guid": work["guid"], "work": work["work"]}
                        if work["work"] == "HAMMER":
                            work_args["salvage_house"] = True
                        if "dig_guid" in target and work["work"] == "DIG":
                            work_args["nursery"] = True
                        return task, "work", work_args
                    # Trees and rocks can yield tool ingredients, but saplings
                    # and loose flint can supply them before the first tool.
                    if target["prefab"] not in HAND_GATHERED_TOOL_MATERIALS:
                        return task, "needs_replan", {"reason": "tool_required:" + work["work"]}
                if not candidates:
                    if target["prefab"] == "charcoal" and camp_execution.burning(actor_state(observed)):
                        burning_trees = [
                            r for r in (observed.get("camp_work") or {}).get("trees", [])
                            if r.get("status") == "burning"
                        ]
                        nearest = min(burning_trees, key=lambda r: r.get("distance", 99), default=None)
                        pos = (observed.get("buddy") or {}).get("position") or {}
                        if (nearest and number(nearest.get("distance")) and nearest["distance"] < 5.0
                                and number(nearest.get("x")) and number(nearest.get("z"))
                                and number(pos.get("x")) and number(pos.get("z"))):
                            dx, dz = pos["x"] - nearest["x"], pos["z"] - nearest["z"]
                            norm = math.hypot(dx, dz) or 1.0
                            rx = round(nearest["x"] + (dx / norm) * 7.0, 2)
                            rz = round(nearest["z"] + (dz / norm) * 7.0, 2)
                            navigation.append((task, "move", {"x": rx, "z": rz}))
                        else:
                            navigation.append((task, "waiting" if observed.get("mode") == "stay" else "stay", {}))
                        continue
                    if (target["prefab"] == "charcoal" and "ignite_tree" in capabilities(observed)
                            and any(r.get("status") == "ignitable" for r in (observed.get("camp_work") or {}).get("trees", []))
                            and any(r.get("prefab") == "torch" and r.get("usable") for r in observed.get("equipment", []))):
                        return task, "needs_replan", {"reason": "ignitable_tree_found"}
                    if target["prefab"] in observed.get("_team_claimed_products",[]):
                        navigation.append((task,"waiting_resource",{}))
                        continue
                    if "search" in capabilities(observed) and target.get("allow_search", True):
                        record = self.goals.records[task["id"]]
                        sp = target.get("source_prefabs")
                        point = self.search.select_known(target["prefab"], observed, source_prefabs=sp,
                            needed=max(1, target["count"] - task["progress"]["current"]))
                        if point is None:
                            point = self.search.select(
                                target["prefab"], observed,
                                max_distance=task["search_budget_distance"] - record["distance"],
                                source_prefabs=sp, mode="frontier_only",
                                avoid_positions=self._teammate_positions(observed),
                            )
                        if point:
                            excluded_products = set()
                            for t in eligible:
                                tg = t["target"]
                                if tg["type"] == "inventory" and not tg.get("recipe_id") and tg.get("source_prefabs"):
                                    p = tg["prefab"]
                                    if any(p in r.get("products", []) and not _work_matches(r, tg) for r in observed.get("work_targets", [])):
                                        excluded_products.add(p)
                            products = list(dict.fromkeys(t["target"]["prefab"] for t in eligible
                                if t["target"]["type"] == "inventory" and not t["target"].get("recipe_id")
                                and t["target"]["prefab"] not in excluded_products))[:6]
                            products = self.search.inventory_stops(products)
                            remaining = 8 if self.search.strategy == "known_source" else task["search_budget_seconds"] - record["seconds"]
                            queue_search(task, {"point_id": point["id"], "x": point["x"], "z": point["z"],
                                                "products": products, "timeout_seconds": max(.2, min(8, remaining))})
                        else:
                            if self.search.select(target["prefab"], observed, source_prefabs=sp, mode="frontier_only"):
                                self.goals.suspend_search(task["id"])
                            else:
                                navigation.append((task, "blocked", {"reason": "no_safe_unsearched_frontier", "prefab": target["prefab"]}))
                    else:
                        navigation.append((task, "blocked", {"reason": "no_nearby_source_for_" + target["prefab"], "prefab": target["prefab"]}))
            if kind == "explore":
                record = self.goals.records[task["id"]]
                point = self.search.select_explore(
                    observed, survey=survey_band(task),
                    max_distance=task["search_budget_distance"] - record["distance"],
                    direction=target.get("direction"),
                    stop_on_products=target.get("stop_on_products"),
                    stop_on_pois=target.get("stop_on_pois"),
                    avoid_positions=self._teammate_positions(observed),
                )
                if point:
                    products = list(target.get("stop_on_products") or [])[:6]
                    remaining = task["search_budget_seconds"] - record["seconds"]
                    queue_search(task, {"point_id": point["id"], "x": point["x"], "z": point["z"],
                                        "products": products, "timeout_seconds": max(.2, min(8, remaining))})
                else:
                    if self.search.select_explore(
                        observed, survey=survey_band(task), direction=target.get("direction"),
                        stop_on_products=target.get("stop_on_products"),
                        stop_on_pois=target.get("stop_on_pois"),
                    ):
                        self.goals.suspend_search(task["id"])
                    else:
                        navigation.append((task, "blocked", {"reason": "no_safe_unsearched_frontier"}))
                continue
            if kind == "pond_fish":
                if not pond_offered(observed, target["pond_guid"]):
                    return task, "needs_replan", {"reason": "pond_changed_refresh"}
                return task, "pond_fish", {"pond_guid": target["pond_guid"]}
            if kind == "farm_plot":
                op, args = farm_queue.next_step(target, self.goals.records[task["id"]], observed,
                                                "collect" in capabilities(observed), self.clock())
                return task, op, args
            if kind == "deploy":
                inv = (observed.get("buddy") or {}).get("inventory") or {}
                if inv.get(target["prefab"], 0) < 1:
                    return task, "needs_replan", {"reason": "deployable_not_carried:" + target["prefab"]}
                args = {"prefab": target["prefab"]}
                if "x" in target and "z" in target:
                    args.update(x=target["x"], z=target["z"])
                else:
                    home = (observed.get("places") or {}).get("home") or {}
                    if number(home.get("x")) and number(home.get("z")):
                        args.update(x=home["x"], z=home["z"])
                if "radius" in target:
                    args["radius"] = target["radius"]
                if target.get("nursery"):
                    args["nursery"] = True
                return task, "deploy", args
            if kind == "fertilize":
                inv = (observed.get("buddy") or {}).get("inventory") or {}
                fert = next((f for f in FERTILIZER_ORDER if inv.get(f, 0) > 0), None)
                if not fert:
                    return task, "needs_replan", {"reason": "fertilizer_not_carried"}
                if "plant_guid" in target:
                    return task, "fertilize", {"target_guid": target["plant_guid"], "fertilizer_prefab": fert, "nursery": True}
                barren = (observed.get("camp_work") or {}).get("barren_plants") or []
                if not barren:
                    return task, "needs_replan", {"reason": "no_barren_plant_in_view"}
                nearest = min(barren, key=lambda r: r.get("distance", 99))
                return task, "fertilize", {"target_guid": nearest["guid"], "fertilizer_prefab": fert}
            if kind == "dry_meat":
                inv = (observed.get("buddy") or {}).get("inventory") or {}
                meat = target.get("prefab") or next((m for m in DRYABLE_MEATS if inv.get(m, 0) > 0), None)
                if not meat or inv.get(meat, 0) < 1:
                    return task, "needs_replan", {"reason": "dryable_meat_not_carried"}
                fixtures = [f for f in (observed.get("camp_work") or {}).get("fixtures", []) if f.get("prefab") == "meatrack"]
                bid = target.get("building_id")
                chosen = next((f for f in fixtures if (not bid or f.get("building_id") == bid) and f.get("phase") == "empty"), None)
                if not chosen:
                    ready_rack = next((f for f in fixtures if (not bid or f.get("building_id") == bid) and f.get("phase") == "ready"), None)
                    if ready_rack:
                        rbid = ready_rack["building_id"]
                        b = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == rbid), None)
                        if b and not b.get("arrived"):
                            navigation.append((task, "visit_building", {"building_id": rbid}))
                            continue
                        return task, "harvest_rack", {"building_id": rbid}
                    return task, "needs_replan", {"reason": "meatrack_unavailable_or_busy"}
                cbid = chosen["building_id"]
                b = next((r for r in (observed.get("places") or {}).get("buildings", []) if r["id"] == cbid), None)
                if b and not b.get("arrived"):
                    navigation.append((task, "visit_building", {"building_id": cbid}))
                    continue
                return task, "dry_meat", {"building_id": cbid, "prefab": meat}
            if kind == "query_recipe":
                return task, "recipes", {"recipe_id": target["recipe_id"], "limit": 1}
            if kind in NEXTGEN_PRIMITIVES:
                args = {k: v for k, v in target.items() if k != "type"}
                if kind in NEXTGEN_CAMP_ENRICH_OPS:
                    _enrich_camp_anchor(args, target, observed)
                safety_err = check_nextgen_safety(kind, args, observed)
                if safety_err is not None:
                    return task, "needs_replan", {"reason": safety_err[0]}
                return task, kind, args
            if kind == "structure":
                return task, *self.recipe_action(target, observed)
            if kind == "equip":
                items = [r for r in observed.get("equipment", []) if r["prefab"] == target["prefab"] and r.get("usable")]
                if not items:
                    return task, "needs_replan", {"reason": "carried_equipment_required:" + target["prefab"]}
                return task, "equip", {"item_guid": items[0]["guid"]}
            if kind == "unequip":
                worn = next((r for r in observed.get("equipment", []) if r["prefab"] == target["prefab"] and r.get("equipped")), None)
                if worn:
                    return task, *self.unequip_action(worn, observed)
                return task, "needs_replan", {"reason": "equipment_telemetry_missing"}
            if kind == "move_to":
                pos = (observed.get("buddy") or {}).get("position") or {}
                record = self.goals.records[task["id"]]
                if (record.get("contested_move_until", -math.inf) > self.clock()
                        or (self.search.position and math.dist(self.search.position, (target["x"], target["z"])) <= 20
                            and self.search._crosses_detour(target, pursuit_only=True))):
                    self.search.observe(observed)
                    step = (self.search.pursuit_detour(target["x"], target["z"], observed)
                            if "search" in capabilities(observed) else None)
                    if not step:
                        return task, "needs_replan", {"reason": "repeated_enemy_targeting"}
                    queue_search(task, dict(point_id=step["id"], x=step["x"], z=step["z"],
                                            products=[], timeout_seconds=8))
                    continue
                previous = record.pop("check_move_origin", None)
                if previous and number(pos.get("x")) and number(pos.get("z")):
                    displacement = math.hypot(pos["x"]-previous[0],pos["z"]-previous[1])
                    record["short_arrivals"] = record.get("short_arrivals",0)+1 if displacement < .25 else 0
                if record.get("short_arrivals",0) >= 2:
                    record["short_arrivals"] = 0
                    return task, "needs_replan", {"reason":"move_arrival_without_progress"}
                shore = self.search.shore_check(target["x"], target["z"])
                if shore == "blocked_destination":
                    return task, "needs_replan", {"reason":"move_to_blocked_destination"}
                if shore and "search" not in capabilities(observed):
                    return task, "needs_replan", {"reason":"move_to_shore_blocked"}
                if (number(pos.get("x")) and number(pos.get("z"))
                        and (shore or math.hypot(pos["x"] - target["x"], pos["z"] - target["z"]) > 20)
                        and "search" in capabilities(observed)):
                    point = self.search.select_waypoint(target["x"], target["z"], observed,
                                                        connected_only=bool(shore))
                    if point and _repeated_forage_leg(task, record, point, pos):
                        return task, "needs_replan", {"reason": "move_arrival_without_progress"}
                    if point:
                        queue_search(task, {"point_id": point["id"], "x": point["x"], "z": point["z"],
                                            "products": [], "timeout_seconds": 8})
                        continue
                    if (not shore and "move" in capabilities(observed)
                            and self.search.hungry_return(target["x"],target["z"],observed)):
                        step = self.search.building_retrace(target["x"],target["z"],observed,hungry=True)
                        if step:
                            return task, "move", step
                    return task, "needs_replan", {"reason": "distant_move_to_unreachable"}
                move_args = {k: target[k] for k in ("x", "z")}
                # Preserve precise approaches. A 2.5-unit acknowledgement can
                # strand a smaller goal outside its completion radius forever.
                if target.get("arrival_radius", 2.5) < 2.5:
                    move_args["arrival_radius"] = target["arrival_radius"]
                navigation.append((task, "move", move_args))
                continue
            if kind == "return_owner":
                following = observed.get("mode") == "follow"
                if following and task.get("at"):
                    self.goals.records[task["id"]]["return_departed"] = True
                navigation.append((task, "waiting" if following else "follow", {}))
                continue
            if kind in {"follow", "stay"}:
                navigation.append((task, kind, {}))
        if selected_search is not None:
            self.search.strategy, self.search.frontier_choice, self.search.food_choice = selected_search
        return navigation[0] if navigation else (None, "idle", {})
