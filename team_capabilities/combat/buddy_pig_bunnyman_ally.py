"""Pure DST Pigman lumberjack/bodyguard & Bunnyman hiring, Full Moon Werepig guard, and Meat-Ban planner.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation survival helper for DST-Buddy:
1. Authentic Don't Starve Together Pigman (``pigman``) Hiring Rules:
   - Hire cost: ``1`` meat (strongly prefers ``monstermeat`` over prime ``meat`` — 1 monstermeat
     hires a pig for up to half a day to chop 20+ trees or fight hounds/spiders without wasting
     crockpot prime meat).
   - **Full Moon Block**: NEVER hire or linger near ``pigman`` on ``moon_phase == "full"``
     (or ``dusk`` right before a Full Moon, or DST full-moon cycle days 11, 31, 51, ...),
     because outdoor pigs transform into hostile ``werepig`` packs.
   - **4-Monstermeat Werepig Guard**: NEVER feed ``>= 4`` ``monstermeat`` (or monster foods)
     to a single ``pigman`` (``MAX_MONSTERMEAT_PER_PIG = 3``) UNLESS ``goal == "farm_werepig"``
     AND the buddy has usable armor + real combat weapon + safe HP ``>= 75%`` (and ``>= 4``
     monstermeat) for a controlled 1v1 ``2 meat + 1 pigskin`` harvest.
   - **Wendy Abigail Soothe Guard**: when Wendy hires pigs, requires Abigail on ``soothe``
     so Abigail does not accidentally strike hired pigs.
2. Authentic Don't Starve Together Bunnyman (``bunnyman``) Hiring Rules:
   - Hire cost: ``1 carrot`` (raw ``carrot`` only; ideal for caves and Bee Queen armies).
   - **Strict Meat Ban**: blocks hiring if the buddy carries ANY meat, egg, meat-based dish,
     or ``hambat`` (in pockets, backpack, foods, or equipped slots) — Bunnymen attack on sight.
   - **Activity Window**: on the surface, Bunnymen sleep inside their ``rabbithouse`` during
     ``day`` and only emerge at ``dusk``/``night``; inside caves (``is_cave=True``) they are
     active anytime.
3. Core API:
   - ``evaluate_ally_hiring(obs, *, goal="chop_wood", season=None, moon_phase=None,
     is_cave=False, nearby_allies=None) -> dict``
   - ``format_ally_brief(plan) -> str``
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Ally Hiring Constants & Knowledge Tables
# ---------------------------------------------------------------------------

VALID_GOALS: tuple[str, ...] = (
    "chop_wood",
    "combat_escort",
    "farm_werepig",
    "beequeen_army",
)

GOAL_ALIASES: dict[str, str] = {
    "chop_wood": "chop_wood",
    "chop": "chop_wood",
    "wood": "chop_wood",
    "logging": "chop_wood",
    "lumber": "chop_wood",
    "trees": "chop_wood",
    "combat_escort": "combat_escort",
    "combat": "combat_escort",
    "escort": "combat_escort",
    "bodyguard": "combat_escort",
    "fight": "combat_escort",
    "hounds": "combat_escort",
    "spiders": "combat_escort",
    "farm_werepig": "farm_werepig",
    "werepig": "farm_werepig",
    "werepig_farm": "farm_werepig",
    "pigskin_farm": "farm_werepig",
    "beequeen_army": "beequeen_army",
    "beequeen": "beequeen_army",
    "bee_queen": "beequeen_army",
    "bunny_army": "beequeen_army",
    "bq_army": "beequeen_army",
}

GOAL_LABELS_ZH: dict[str, str] = {
    "chop_wood": "猪人伐木",
    "combat_escort": "战斗护卫",
    "farm_werepig": "控疯猪刷大肉猪皮",
    "beequeen_army": "蜂王兔人大军",
}

ALLY_LABELS_ZH: dict[str, str] = {
    "pigman": "猪人",
    "bunnyman": "兔人",
}

# Authentic DST Werepig & Hiring Thresholds
MAX_MONSTERMEAT_PER_PIG: int = 3
WEREPIG_TRANSFORM_MONSTERMEAT: int = 4
WEREPIG_FARM_MIN_HEALTH_RATIO: float = 0.75
BUNNYMAN_MAX_BRIBE_PER_ALLY: int = 1
BUNNYMAN_BEARDLORD_SANITY_RATIO: float = 0.40

DEFAULT_GOAL_TARGET_COUNTS: dict[str, int] = {
    "chop_wood": 4,
    "combat_escort": 4,
    "farm_werepig": 1,
    "beequeen_army": 20,
}

# Monster meats that count toward Pigman -> Werepig transformation (4 = Werepig).
# Raw monstermeat is strongly preferred over cooked/dried forms.
PIG_MONSTER_BRIBES: tuple[str, ...] = (
    "monstermeat",
    "cookedmonstermeat",
    "monstermeat_dried",
)

# Minor meats acceptable to Pigman before touching prime meat.
PIG_MINOR_MEAT_BRIBES: tuple[str, ...] = (
    "smallmeat",
    "froglegs",
    "drumstick",
    "pondfish",
    "fish",
    "batwing",
    "cookedsmallmeat",
    "froglegs_cooked",
    "drumstick_cooked",
    "pondfish_cooked",
    "fish_cooked",
    "batwing_cooked",
    "smallmeat_dried",
)

# Prime meats acceptable to Pigman only as fallback when no monstermeat / minor meat exists.
PIG_PRIME_MEAT_BRIBES: tuple[str, ...] = (
    "meat",
    "cookedmeat",
    "plantmeat",
    "plantmeat_cooked",
    "meat_dried",
    "jerky",
)

PIG_ALL_BRIBES_ORDERED: tuple[str, ...] = (
    PIG_MONSTER_BRIBES + PIG_MINOR_MEAT_BRIBES + PIG_PRIME_MEAT_BRIBES
)

# Monster foods that trigger Werepig transformation when fed 4x to a Pigman.
WEREPIG_TRIGGER_FOODS: tuple[str, ...] = (
    "monstermeat",
    "cookedmonstermeat",
    "monstermeat_dried",
    "monsterlasagna",
)

# Bunnymen ONLY accept raw carrot to become followers.
BUNNYMAN_BRIBE_ITEM: str = "carrot"

# Strict Bunnyman Meat Ban: ANY meat, egg, meat-based dish, or Ham Bat causes
# immediate Bunnyman aggression in Don't Starve Together (pockets, backpack, or equipped).
BUNNYMAN_HOSTILE_ITEMS: frozenset[str] = frozenset(
    {
        # Raw, cooked, and dried meats
        "meat",
        "smallmeat",
        "monstermeat",
        "cookedmeat",
        "cookedsmallmeat",
        "cookedmonstermeat",
        "drumstick",
        "drumstick_cooked",
        "froglegs",
        "froglegs_cooked",
        "batwing",
        "batwing_cooked",
        "plantmeat",
        "plantmeat_cooked",
        "leafymeat",
        "leafymeat_cooked",
        "trunk_summer",
        "trunk_winter",
        "trunk_cooked",
        "jerky",
        "meat_dried",
        "smallmeat_dried",
        "monstermeat_dried",
        "barnacle",
        "barnacle_cooked",
        "humanmeat",
        "humanmeat_cooked",
        "humanmeat_dried",
        # Fish and seafood
        "fish",
        "fish_cooked",
        "pondfish",
        "pondfish_cooked",
        "eel",
        "eel_cooked",
        "pondeel",
        "fishmeat",
        "fishmeat_cooked",
        "fishmeat_small",
        "fishmeat_small_cooked",
        "spoiled_fish",
        "spoiled_fish_small",
        "wobster_sheller_land",
        "wobster_moonglass_land",
        # Eggs (note: rottenegg is excluded; bunnymen ignore rottenegg)
        "bird_egg",
        "bird_egg_cooked",
        "tallbirdegg",
        "tallbirdegg_cooked",
        # Meat/egg crockpot dishes
        "meatballs",
        "perogies",
        "pierogi",
        "honeyham",
        "honeynuggets",
        "bonestew",
        "baconeggs",
        "kabobs",
        "turkeydinner",
        "frogglebunwich",
        "monsterlasagna",
        "fishsticks",
        "fishtacos",
        "surfnturf",
        "unagi",
        "guacamole",
        "seafoodgumbo",
        "lobsterdinner",
        "lobsterbisque",
        "hotchili",
        "pepperpopper",
        "ceviche",
        "leafymeatsouffle",
        "leafymeatburger",
        "meatysalad",
        "barnaclepita",
        "barnaclesushi",
        "barnaclinguine",
        "barnaclestuffedfishhead",
        "californiaroll",
        "bunnystew",
        "justeggs",
        "talleggs",
        "moqueca",
        "monstertartare",
        # Meat weapon
        "hambat",
    }
)

# Authentic DST armor prefabs qualifying for controlled 1v1 Werepig farming.
ARMOR_PREFABS: frozenset[str] = frozenset(
    {
        "footballhat",
        "armorwood",
        "armormarble",
        "wathgrithrhat",
        "ruinshat",
        "armorruins",
        "armordragonfly",
        "armor_sanity",
        "beehat",
        "armorgrass",
        "woodcarvedhat",
        "eyemaskhat",
        "shieldofterror",
        "armordreadstone",
        "dreadstonehat",
        "armor_lunarplant",
        "lunarplanthat",
        "armor_voidcloth",
        "voidclothhat",
        "armorskeleton",
        "skeletonhat",
        "armorsnurtleshell",
        "slurtlehat",
    }
)

# Authentic DST combat weapon prefabs (excludes utility tools like axe/pickaxe/torch).
WEAPON_PREFABS: frozenset[str] = frozenset(
    {
        "hambat",
        "darksword",
        "nightsword",
        "tentaclespike",
        "batbat",
        "glasscutter",
        "ruins_bat",
        "spear_wathgrithr",
        "spear",
        "morningstar",
        "trident",
        "whip",
        "sword_lunarplant",
        "staff_lunarplant",
        "shieldofterror",
        "boomerang",
        "blowdart_pipe",
        "blowdart_fire",
        "blowdart_yellow",
        "houndstooth_blowpipe",
        "cutless",
    }
)

CHARACTER_MAX_HEALTH: dict[str, float] = {
    "wendy": 150.0,
    "wickerbottom": 150.0,
    "wilson": 150.0,
    "willow": 150.0,
    "woodie": 150.0,
    "webber": 175.0,
    "wolfgang": 200.0,
    "wigfrid": 200.0,
    "wathgrithr": 200.0,
    "wx78": 125.0,
    "wes": 75.0,
    "waxwell": 75.0,
    "maxwell": 75.0,
    "default": 150.0,
}

CHARACTER_MAX_SANITY: dict[str, float] = {
    "wendy": 200.0,
    "wickerbottom": 250.0,
    "wilson": 200.0,
    "willow": 120.0,
    "woodie": 200.0,
    "webber": 100.0,
    "wolfgang": 200.0,
    "wigfrid": 120.0,
    "wathgrithr": 120.0,
    "wx78": 150.0,
    "default": 200.0,
}

_VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})
_VALID_PHASES: frozenset[str] = frozenset({"day", "dusk", "night"})

_FULL_MOON_ALIASES: frozenset[str] = frozenset({"full", "full_moon", "fullmoon"})
_PRE_FULL_MOON_ALIASES: frozenset[str] = frozenset(
    {"waxinggibbous", "waxing_gibbous", "almost_full", "pre_full", "threequarter"}
)

_PIG_ALLY_PREFABS: frozenset[str] = frozenset({"pigman", "pighouse"})
_BUNNY_ALLY_PREFABS: frozenset[str] = frozenset({"bunnyman", "rabbithouse"})
_HOSTILE_WEREPIG_PREFABS: frozenset[str] = frozenset({"werepig", "moonpig"})


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers (Zero Mutation, Zero I/O)
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clean_lower(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().lower()
    return ""


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _normalize_goal(goal: Any) -> tuple[str, bool]:
    raw = _clean_lower(goal)
    if not raw:
        return "", False
    canonical = GOAL_ALIASES.get(raw)
    if canonical in VALID_GOALS:
        return canonical, True
    return raw, False


def _normalize_ratio(raw: Any) -> float | None:
    if not _valid_num(raw):
        return None
    val = float(raw)
    if val <= 0.0:
        return 0.0
    if val <= 1.0:
        return round(val, 4)
    if val <= 100.0:
        return round(val / 100.0, 4)
    return 1.0


def _extract_vital_ratio(
    buddy: dict[str, Any],
    obs_map: dict[str, Any],
    key: str,
    default_max: float,
) -> float | None:
    """Extract normalized [0.0, 1.0] vital ratio from common DST-Buddy obs shapes."""
    max_keys = (f"{key}_max", f"max_{key}")
    pct_keys = (f"{key}_percent", f"{key}_ratio", f"{key}_pct")

    for src in (buddy, obs_map):
        if not src:
            continue
        for pk in pct_keys:
            if pk in src and _valid_num(src.get(pk)):
                return _normalize_ratio(src.get(pk))

        raw = src.get(key)
        if isinstance(raw, dict):
            cur = raw.get("current", raw.get("value"))
            mx = raw.get("max")
            if _valid_num(cur) and _valid_num(mx) and float(mx) > 0.0:
                return round(max(0.0, min(1.0, float(cur) / float(mx))), 4)
            for sub_pk in ("percent", "ratio", "pct"):
                if sub_pk in raw and _valid_num(raw.get(sub_pk)):
                    return _normalize_ratio(raw.get(sub_pk))
            if _valid_num(cur):
                val = float(cur)
                if val <= 0.0:
                    return 0.0
                if val <= 1.0:
                    return round(val, 4)
                return round(max(0.0, min(1.0, val / default_max)), 4)
        elif _valid_num(raw):
            val = float(raw)
            if val <= 0.0:
                return 0.0
            explicit_max: float | None = None
            for mk in max_keys:
                if mk in src and _valid_num(src.get(mk)) and float(src[mk]) > 0.0:
                    explicit_max = float(src[mk])
                    break
            if explicit_max is not None:
                return round(max(0.0, min(1.0, val / explicit_max)), 4)
            if val <= 1.0:
                return round(val, 4)
            return round(max(0.0, min(1.0, val / default_max)), 4)
    return None


def _extract_entry_usable(entry: dict[str, Any]) -> bool:
    if entry.get("usable") is False:
        return False
    for key in ("durability", "fuel_percent", "percent", "durability_percent", "condition", "finiteuses"):
        if key in entry and _valid_num(entry.get(key)):
            if float(entry[key]) <= 0.0:
                return False
            return True
    if "uses" in entry and _valid_num(entry.get("uses")):
        if float(entry["uses"]) <= 0.0:
            return False
    return True


def _collect_inventory_and_equipment(
    obs_map: dict[str, Any],
) -> tuple[dict[str, int], set[str], set[str]]:
    """Return ``(counts_by_prefab, all_present_prefabs, usable_gear_prefabs)``.

    Inspects pockets, backpack, foods view, equipment list, and equipped slots
    without mutating ``obs_map``.
    """
    buddy = _as_dict(obs_map.get("buddy"))
    inv_counts: dict[str, int] = {}
    all_present: set[str] = set()
    usable_gear: set[str] = set()

    def _ingest_container(raw: Any, *, additive: bool = True) -> None:
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _clean_lower(k)
                if not prefab:
                    continue
                if isinstance(v, dict):
                    qty = _pos_int(v.get("count", v.get("qty", v.get("amount", 1))))
                    if qty > 0:
                        all_present.add(prefab)
                        inv_counts[prefab] = (
                            (inv_counts.get(prefab, 0) + qty)
                            if additive
                            else max(inv_counts.get(prefab, 0), qty)
                        )
                        if _extract_entry_usable(v):
                            usable_gear.add(prefab)
                else:
                    qty = _pos_int(v)
                    if qty > 0:
                        all_present.add(prefab)
                        inv_counts[prefab] = (
                            (inv_counts.get(prefab, 0) + qty)
                            if additive
                            else max(inv_counts.get(prefab, 0), qty)
                        )
                        usable_gear.add(prefab)
        elif isinstance(raw, list):
            local_counts: dict[str, int] = {}
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    if prefab:
                        local_counts[prefab] = local_counts.get(prefab, 0) + 1
                        usable_gear.add(prefab)
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    qty = _pos_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
                    if qty > 0:
                        local_counts[prefab] = local_counts.get(prefab, 0) + qty
                        if _extract_entry_usable(entry):
                            usable_gear.add(prefab)
            for prefab, qty in local_counts.items():
                all_present.add(prefab)
                inv_counts[prefab] = (
                    (inv_counts.get(prefab, 0) + qty)
                    if additive
                    else max(inv_counts.get(prefab, 0), qty)
                )

    # Primary pockets (prefer buddy.inventory; fall back to top-level inventory)
    if buddy.get("inventory") is not None:
        _ingest_container(buddy.get("inventory"), additive=True)
    elif obs_map.get("inventory") is not None:
        _ingest_container(obs_map.get("inventory"), additive=True)

    # Backpack storage (separate from pockets -> additive)
    seen_bp_ids: set[int] = set()
    for bp_raw in (
        buddy.get("backpack_inventory"),
        buddy.get("backpack"),
        obs_map.get("backpack_inventory"),
        obs_map.get("backpack"),
    ):
        if isinstance(bp_raw, (dict, list)) and id(bp_raw) not in seen_bp_ids:
            seen_bp_ids.add(id(bp_raw))
            _ingest_container(bp_raw, additive=True)

    # Foods view (subset of inventory -> non-additive max)
    for foods_raw in (obs_map.get("foods"), buddy.get("foods")):
        if isinstance(foods_raw, (dict, list)):
            _ingest_container(foods_raw, additive=False)

    # Equipment & equipped slots
    def _ingest_equipment(raw_eq: Any) -> None:
        if isinstance(raw_eq, list):
            for entry in raw_eq:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    if prefab:
                        all_present.add(prefab)
                        usable_gear.add(prefab)
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    all_present.add(prefab)
                    if _extract_entry_usable(entry):
                        usable_gear.add(prefab)
        elif isinstance(raw_eq, dict):
            for key, val in raw_eq.items():
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab:
                        all_present.add(prefab)
                        usable_gear.add(prefab)
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name") or key)
                    if not prefab:
                        continue
                    all_present.add(prefab)
                    if _extract_entry_usable(val):
                        usable_gear.add(prefab)

    for eq_src in (
        obs_map.get("equipment"),
        buddy.get("equipment"),
        obs_map.get("equipped"),
        buddy.get("equipped"),
    ):
        if eq_src is not None:
            _ingest_equipment(eq_src)

    return inv_counts, all_present, usable_gear


def _extract_character(obs_map: dict[str, Any]) -> str:
    buddy = _as_dict(obs_map.get("buddy"))
    for candidate in (
        buddy.get("character"),
        buddy.get("prefab"),
        buddy.get("name"),
        obs_map.get("character"),
        obs_map.get("prefab"),
    ):
        cleaned = _clean_lower(candidate)
        if cleaned:
            return cleaned
    return "unknown"


def _is_buddy_dead(obs_map: dict[str, Any], health_ratio: float | None) -> bool:
    buddy = _as_dict(obs_map.get("buddy"))
    for src in (buddy, obs_map):
        if src.get("alive") is False or src.get("is_alive") is False:
            return True
        if src.get("dead") is True or src.get("is_dead") is True or src.get("is_ghost") is True:
            return True
    if health_ratio is not None and health_ratio <= 0.0:
        return True
    return False


def _resolve_environment(
    obs_map: dict[str, Any],
    *,
    season: Any,
    moon_phase: Any,
    is_cave: Any,
) -> dict[str, Any]:
    world = _as_dict(obs_map.get("world"))

    # Season: explicit arg > obs.world.season > obs.season
    resolved_season: str | None = None
    for cand in (season, world.get("season"), obs_map.get("season")):
        cleaned = _clean_lower(cand)
        if cleaned in _VALID_SEASONS:
            resolved_season = cleaned
            break

    # Phase: obs.world.phase > obs.phase
    resolved_phase = "unknown"
    for cand in (world.get("phase"), obs_map.get("phase"), world.get("time_phase")):
        cleaned = _clean_lower(cand)
        if cleaned in _VALID_PHASES:
            resolved_phase = cleaned
            break

    # Cave flag: explicit arg > world.is_cave / world.cave / obs.is_cave / world.shard
    cave_mode = bool(is_cave)
    if not cave_mode:
        if (
            world.get("is_cave") is True
            or world.get("cave") is True
            or obs_map.get("is_cave") is True
            or obs_map.get("cave") is True
        ):
            cave_mode = True
        else:
            shard = _clean_lower(world.get("shard") or obs_map.get("shard"))
            if shard in ("cave", "caves"):
                cave_mode = True

    # Day number (DST full moon occurs on day 11, 31, 51, ... -> (day - 11) % 20 == 0)
    day_int: int | None = None
    for raw_day in (world.get("day"), world.get("cycles"), obs_map.get("day")):
        if _valid_num(raw_day) and float(raw_day) >= 1.0:
            day_int = int(raw_day)
            break
    is_full_moon_day = bool(day_int is not None and day_int >= 11 and (day_int - 11) % 20 == 0)

    # Moon phase: explicit arg > obs.world.moon_phase > obs.moon_phase > DST day cycle
    raw_moon = ""
    for cand in (
        moon_phase,
        world.get("moon_phase"),
        world.get("moonphase"),
        obs_map.get("moon_phase"),
        obs_map.get("moonphase"),
    ):
        cleaned = _clean_lower(cand)
        if cleaned:
            raw_moon = cleaned
            break

    raw_next_moon = _clean_lower(
        world.get("next_moon_phase")
        or obs_map.get("next_moon_phase")
        or world.get("upcoming_moon_phase")
    )

    resolved_moon: str | None = None
    is_full_moon = False
    is_pre_full_moon = False

    if raw_moon:
        if raw_moon in _FULL_MOON_ALIASES:
            resolved_moon = "full"
            is_full_moon = True
        elif raw_moon in _PRE_FULL_MOON_ALIASES:
            resolved_moon = "waxing_gibbous"
            is_pre_full_moon = True
        else:
            resolved_moon = raw_moon
    elif is_full_moon_day:
        resolved_moon = "full"
        is_full_moon = True

    if raw_next_moon in _FULL_MOON_ALIASES:
        is_pre_full_moon = True
    if world.get("full_moon_tonight") is True or obs_map.get("full_moon_tonight") is True:
        is_pre_full_moon = True

    dusk_before_full_moon = bool(
        resolved_phase == "dusk" and (is_full_moon or is_pre_full_moon or is_full_moon_day)
    )

    return {
        "season": resolved_season,
        "phase": resolved_phase,
        "is_cave": cave_mode,
        "day": day_int,
        "moon_phase": resolved_moon,
        "is_full_moon": is_full_moon,
        "is_pre_full_moon": is_pre_full_moon,
        "dusk_before_full_moon": dusk_before_full_moon,
    }


def _inspect_nearby_entities(
    obs_map: dict[str, Any],
    nearby_allies: Any,
) -> dict[str, Any]:
    """Count nearby pigmen, bunnymen, houses, werepigs, and Abigail without mutating inputs."""
    counts: dict[str, int] = {
        "pigman": 0,
        "pighouse": 0,
        "bunnyman": 0,
        "rabbithouse": 0,
        "werepig": 0,
        "abigail": 0,
    }

    def _ingest_source(raw: Any, *, allow_int_as_unknown: bool = False) -> int:
        extra_count = 0
        if allow_int_as_unknown and _pos_int(raw) > 0:
            return _pos_int(raw)
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _clean_lower(k)
                qty = _pos_int(v)
                if qty <= 0:
                    continue
                if prefab in ("pigman", "pighouse", "bunnyman", "rabbithouse", "abigail"):
                    counts[prefab] += qty
                elif prefab in _HOSTILE_WEREPIG_PREFABS:
                    counts["werepig"] += qty
        elif isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _clean_lower(entry)
                    qty = 1
                elif isinstance(entry, dict):
                    prefab = _clean_lower(entry.get("prefab") or entry.get("name") or entry.get("type"))
                    if "count" in entry:
                        qty = _pos_int(entry.get("count"))
                    else:
                        qty = 1
                    if qty <= 0:
                        continue
                else:
                    continue
                if prefab in ("pigman", "pighouse", "bunnyman", "rabbithouse", "abigail"):
                    counts[prefab] += qty
                elif prefab in _HOSTILE_WEREPIG_PREFABS:
                    counts["werepig"] += qty
        return extra_count

    generic_nearby_ally_count = 0
    if nearby_allies is not None:
        generic_nearby_ally_count = _ingest_source(nearby_allies, allow_int_as_unknown=True)
    else:
        for fallback_src in (obs_map.get("nearby_allies"), obs_map.get("nearby"), obs_map.get("entities")):
            if fallback_src is not None:
                _ingest_source(fallback_src)
                break

    # Even when nearby_allies is explicitly given, still scan obs.nearby for Abigail / hostile werepig
    if nearby_allies is not None:
        for ctx_src in (obs_map.get("nearby"), obs_map.get("entities")):
            if isinstance(ctx_src, list):
                for entry in ctx_src:
                    prefab = (
                        _clean_lower(entry)
                        if isinstance(entry, str)
                        else _clean_lower(entry.get("prefab") or entry.get("name"))
                        if isinstance(entry, dict)
                        else ""
                    )
                    if prefab == "abigail":
                        counts["abigail"] = max(counts["abigail"], 1)
                    elif prefab in _HOSTILE_WEREPIG_PREFABS:
                        counts["werepig"] = max(counts["werepig"], 1)

    return {
        "counts": counts,
        "generic_count": generic_nearby_ally_count,
        "pig_total": counts["pigman"] + counts["pighouse"],
        "bunny_total": counts["bunnyman"] + counts["rabbithouse"],
        "werepig_nearby": counts["werepig"] > 0,
        "abigail_nearby": counts["abigail"] > 0,
    }


def _detect_wendy_and_abigail(
    obs_map: dict[str, Any],
    character: str,
    all_present: set[str],
    abigail_nearby: bool,
) -> tuple[bool, str | None]:
    """Return ``(is_wendy, abigail_stance_or_None)``."""
    buddy = _as_dict(obs_map.get("buddy"))
    is_wendy = (
        character == "wendy"
        or "abigail_flower" in all_present
        or buddy.get("abigail_summoned") is True
        or buddy.get("abigail_active") is True
        or obs_map.get("abigail_summoned") is True
        or obs_map.get("abigail_active") is True
        or abigail_nearby
    )
    stance: str | None = None
    for cand in (
        buddy.get("abigail_stance"),
        buddy.get("abigail_mode"),
        obs_map.get("abigail_stance"),
        obs_map.get("abigail_mode"),
    ):
        cleaned = _clean_lower(cand)
        if cleaned:
            stance = cleaned
            break
    return is_wendy, stance


# ---------------------------------------------------------------------------
# Summary & Formatting Helpers
# ---------------------------------------------------------------------------


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    allowed = bool(plan.get("allowed"))
    goal_label = str(plan.get("goal_label") or plan.get("goal") or "友军雇佣")
    ally_type = plan.get("ally_type")
    ally_label = ALLY_LABELS_ZH.get(str(ally_type), "友军")
    bribe_item = plan.get("bribe_item")
    max_bribe = plan.get("max_bribe_per_ally", 0)
    rec_count = plan.get("recommended_count", 0)
    blocks = plan.get("blocking_reasons") if isinstance(plan.get("blocking_reasons"), list) else []
    meat_bans = plan.get("meat_ban_violations") if isinstance(plan.get("meat_ban_violations"), list) else []
    soothe_req = bool(plan.get("wendy_abigail_soothe_required"))
    warnings = plan.get("warnings") if isinstance(plan.get("warnings"), list) else []

    lines: list[str] = []
    if allowed:
        bribe_desc = f"{bribe_item}(单只上限{max_bribe})" if bribe_item else "无"
        lines.append(
            f"【{goal_label}·可雇佣】目标{ally_label}×{rec_count}，诱饵优先 {bribe_desc}。"
        )
    else:
        reason_text = "、".join(str(b) for b in blocks[:3]) if blocks else "条件未满足"
        lines.append(f"【{goal_label}·禁止雇佣】阻断原因：{reason_text}。")

    if meat_bans:
        viol_str = ", ".join(str(v) for v in meat_bans[:5])
        lines.append(f"兔人禁肉警报：严禁携带肉/蛋/肉菜/火腿棒，请先存放 {viol_str}。")
    elif soothe_req:
        lines.append("温蒂护卫守则：雇佣猪人前务必将阿比盖尔切为安抚(soothe)模式，避免误伤猪人。")
    elif warnings:
        lines.append(str(warnings[0]))

    if len(lines) < 3:
        actions = plan.get("recommended_actions")
        if isinstance(actions, list) and actions:
            first_action = str(actions[0]).strip()
            if first_action and first_action not in lines:
                lines.append(f"建议：{first_action}")

    return lines[:3]


# ---------------------------------------------------------------------------
# Public Core API
# ---------------------------------------------------------------------------


def evaluate_ally_hiring(
    obs: Any,
    *,
    goal: str = "chop_wood",
    season: str | None = None,
    moon_phase: str | None = None,
    is_cave: bool = False,
    nearby_allies: Any = None,
) -> dict[str, Any]:
    """Evaluate DST Pigman or Bunnyman ally hiring safety, bribe selection, and guards.

    Pure, deterministic, zero-I/O, zero-mutation planner.

    Args:
        obs: DST-Buddy observation dict (malformed inputs are handled safely).
        goal: Hiring goal — ``"chop_wood"``, ``"combat_escort"``, ``"farm_werepig"``,
            or ``"beequeen_army"``.
        season: Optional explicit season override (``autumn``/``winter``/``spring``/``summer``).
        moon_phase: Optional explicit moon phase override (e.g. ``"full"``).
        is_cave: Whether the buddy is currently inside the caves shard.
        nearby_allies: Optional list/dict/count of nearby ally entities or houses.

    Returns:
        Structured plan dict containing ``allowed``, ``ally_type``, ``bribe_item``,
        ``max_bribe_per_ally``, ``recommended_count``, ``blocking_reasons``,
        ``meat_ban_violations``, ``wendy_abigail_soothe_required``, ``warnings``,
        ``recommended_actions``, and ``summary_lines``.
    """
    canonical_goal, valid_goal = _normalize_goal(goal)

    if not isinstance(obs, dict):
        plan = {
            "allowed": False,
            "goal": canonical_goal or str(goal),
            "goal_label": GOAL_LABELS_ZH.get(canonical_goal, "友军雇佣"),
            "ally_type": None,
            "bribe_item": None,
            "max_bribe_per_ally": 0,
            "max_monstermeat_per_pig": MAX_MONSTERMEAT_PER_PIG,
            "recommended_count": 0,
            "blocking_reasons": ["invalid_observation"],
            "meat_ban_violations": [],
            "wendy_abigail_soothe_required": False,
            "warnings": ["观测数据无效，无法评估友军雇佣安全。"],
            "recommended_actions": ["等待有效观测数据后再尝试雇佣友军。"],
            "phase": "unknown",
            "moon_phase": _clean_lower(moon_phase) or None,
            "season": _clean_lower(season) if _clean_lower(season) in _VALID_SEASONS else None,
            "is_cave": bool(is_cave),
            "character": "unknown",
            "bribe_available_count": 0,
            "nearby_ally_count": 0,
            "werepig_farm_ready": False,
            "health_ratio": None,
            "has_armor": False,
            "has_weapon": False,
        }
        plan["summary_lines"] = _build_summary_lines(plan)
        return plan

    env = _resolve_environment(obs, season=season, moon_phase=moon_phase, is_cave=is_cave)
    character = _extract_character(obs)
    default_max_hp = CHARACTER_MAX_HEALTH.get(character, CHARACTER_MAX_HEALTH["default"])
    default_max_san = CHARACTER_MAX_SANITY.get(character, CHARACTER_MAX_SANITY["default"])
    buddy = _as_dict(obs.get("buddy"))

    health_ratio = _extract_vital_ratio(buddy, obs, "health", default_max_hp)
    sanity_ratio = _extract_vital_ratio(buddy, obs, "sanity", default_max_san)
    hunger_ratio = _extract_vital_ratio(buddy, obs, "hunger", 150.0)
    inv_counts, all_present, usable_gear = _collect_inventory_and_equipment(obs)
    nearby_info = _inspect_nearby_entities(obs, nearby_allies)

    has_armor = bool(usable_gear & ARMOR_PREFABS)
    has_weapon = bool(usable_gear & WEAPON_PREFABS)
    safe_werepig_hp = bool(health_ratio is not None and health_ratio >= WEREPIG_FARM_MIN_HEALTH_RATIO)
    werepig_farm_ready = has_armor and has_weapon and safe_werepig_hp

    if not valid_goal:
        plan = {
            "allowed": False,
            "goal": canonical_goal or str(goal),
            "goal_label": "未知目标",
            "ally_type": None,
            "bribe_item": None,
            "max_bribe_per_ally": 0,
            "max_monstermeat_per_pig": MAX_MONSTERMEAT_PER_PIG,
            "recommended_count": 0,
            "blocking_reasons": ["invalid_goal"],
            "meat_ban_violations": [],
            "wendy_abigail_soothe_required": False,
            "warnings": [f"未知的友军雇佣目标({goal!r})，仅支持 chop_wood / combat_escort / farm_werepig / beequeen_army。"],
            "recommended_actions": ["请指定合法目标：chop_wood、combat_escort、farm_werepig 或 beequeen_army。"],
            "phase": env["phase"],
            "moon_phase": env["moon_phase"],
            "season": env["season"],
            "is_cave": env["is_cave"],
            "character": character,
            "bribe_available_count": 0,
            "nearby_ally_count": 0,
            "werepig_farm_ready": werepig_farm_ready,
            "health_ratio": health_ratio,
            "has_armor": has_armor,
            "has_weapon": has_weapon,
        }
        plan["summary_lines"] = _build_summary_lines(plan)
        return plan

    # Determine authentic DST ally type for the requested goal & environment
    if canonical_goal in ("chop_wood", "farm_werepig"):
        ally_type = "pigman"
    elif canonical_goal == "beequeen_army":
        ally_type = "bunnyman"
    else:  # "combat_escort"
        if env["is_cave"] or env["phase"] in ("dusk", "night"):
            ally_type = "bunnyman"
        else:
            ally_type = "pigman"

    is_wendy, abigail_stance = _detect_wendy_and_abigail(
        obs, character, all_present, nearby_info["abigail_nearby"]
    )
    wendy_abigail_soothe_required = bool(is_wendy and ally_type == "pigman")

    blocking_reasons: list[str] = []
    warnings: list[str] = []
    recommended_actions: list[str] = []
    meat_ban_violations: list[str] = []

    if _is_buddy_dead(obs, health_ratio):
        blocking_reasons.append("buddy_dead")
        warnings.append("伙伴处于死亡/灵魂状态，禁止执行友军雇佣。")
        recommended_actions.append("先完成复活并恢复状态后再雇佣友军。")

    bribe_item: str | None = None
    bribe_available_count: int = 0
    max_bribe_per_ally: int = MAX_MONSTERMEAT_PER_PIG
    max_monstermeat_per_pig: int = MAX_MONSTERMEAT_PER_PIG
    nearby_ally_count: int = (
        nearby_info["pig_total"] if ally_type == "pigman" else nearby_info["bunny_total"]
    )
    if nearby_ally_count == 0 and nearby_info["generic_count"] > 0:
        nearby_ally_count = nearby_info["generic_count"]

    # -----------------------------------------------------------------------
    # Branch A: Pigman Hiring & Controlled Werepig Farming
    # -----------------------------------------------------------------------
    if ally_type == "pigman":
        # 1. Full Moon & Pre-Full-Moon Dusk Werepig Guard
        if env["is_full_moon"]:
            blocking_reasons.append("full_moon_werepig_risk")
            warnings.append(
                "满月警戒(moon_phase=full)：户外猪人会变身敌对疯猪(Werepig)，严禁雇佣或靠近猪人！"
            )
            recommended_actions.append("立即远离猪村与户外猪人，等满月结束天亮后再雇佣。")
        elif env["dusk_before_full_moon"]:
            blocking_reasons.append("dusk_before_full_moon_werepig_risk")
            warnings.append(
                "满月前黄昏警戒：入夜后户外猪人将集体变身疯猪(Werepig)，严禁此时雇佣猪人！"
            )
            recommended_actions.append("立即撤离猪人区域，备好照明度过满月之夜。")
        elif env["is_pre_full_moon"]:
            warnings.append("即将迎来满月：天黑前请提前远离猪村，防止猪人变身疯猪。")

        if nearby_info["werepig_nearby"]:
            blocking_reasons.append("hostile_werepig_nearby")
            warnings.append("附近已有敌对疯猪(Werepig)，禁止继续喂食雇佣其他猪人。")
            recommended_actions.append("先处理或拉脱附近疯猪，再进行友军雇佣。")

        # 2. Wendy Abigail Soothe Guard
        if wendy_abigail_soothe_required:
            if abigail_stance in ("soothe", "calm"):
                warnings.append("温蒂提示：请继续保持阿比盖尔处于安抚(soothe)模式，避免误伤雇佣猪人。")
                recommended_actions.append("保持阿比盖尔在 soothe 模式，伐木/护卫期间勿切换激怒(rile)。")
            else:
                warnings.append(
                    "温蒂警戒：雇佣猪人前必须将阿比盖尔切换为安抚(soothe)模式，否则阿比盖尔会误伤猪人引发反叛！"
                )
                recommended_actions.append("先将阿比盖尔切换为安抚(soothe)模式，再喂肉雇佣猪人。")

        # 3. Goal-Specific Bribe & 4-Monstermeat Guard
        if canonical_goal == "farm_werepig":
            monster_total = sum(inv_counts.get(item, 0) for item in WEREPIG_TRIGGER_FOODS)
            chosen_monster = next(
                (item for item in WEREPIG_TRIGGER_FOODS if inv_counts.get(item, 0) > 0),
                "monstermeat",
            )
            bribe_item = chosen_monster
            bribe_available_count = monster_total

            if not has_armor:
                blocking_reasons.append("missing_armor_for_werepig")
                warnings.append("无可用护甲(如猪皮帽/木甲)，严禁喂食4块怪物肉触发疯猪！")
                recommended_actions.append("先装备猪皮帽(footballhat)或木甲(armorwood)再刷疯猪。")
            if not has_weapon:
                blocking_reasons.append("missing_weapon_for_werepig")
                warnings.append("无有效近战武器(如长矛/火腿棒/触手尖刺)，严禁触发疯猪！")
                recommended_actions.append("先备好长矛或更强武器再执行疯猪单挑。")
            if not safe_werepig_hp:
                blocking_reasons.append("unsafe_health_for_werepig")
                hp_desc = f"{int(round(health_ratio * 100))}%" if health_ratio is not None else "未知"
                warnings.append(f"当前血量({hp_desc})未达安全线(>=75%)，严禁喂食4怪物肉刷疯猪！")
                recommended_actions.append("先回血至 75% 以上再尝试 4 怪物肉刷疯猪。")
            if monster_total < WEREPIG_TRANSFORM_MONSTERMEAT:
                blocking_reasons.append("insufficient_monstermeat_for_werepig")
                warnings.append(
                    f"怪物肉不足({monster_total}/{WEREPIG_TRANSFORM_MONSTERMEAT})，无法稳定转化疯猪。"
                )
                recommended_actions.append(
                    f"凑齐至少 {WEREPIG_TRANSFORM_MONSTERMEAT} 块 monstermeat 后再单挑刷疯猪。"
                )

            if not blocking_reasons and werepig_farm_ready:
                max_bribe_per_ally = WEREPIG_TRANSFORM_MONSTERMEAT
                max_monstermeat_per_pig = WEREPIG_TRANSFORM_MONSTERMEAT
                recommended_actions.append(
                    f"先将单只猪人引离猪群，连续喂食 4 块 {bribe_item} 变为疯猪后单挑击杀，稳定收获 2 大肉 + 1 猪皮。"
                )
            else:
                # Strict safety invariant: NEVER allow >= 4 monstermeat when gate is not satisfied
                max_bribe_per_ally = MAX_MONSTERMEAT_PER_PIG
                max_monstermeat_per_pig = MAX_MONSTERMEAT_PER_PIG
        else:
            # Normal Pigman hiring ("chop_wood" or daytime "combat_escort")
            max_bribe_per_ally = MAX_MONSTERMEAT_PER_PIG
            max_monstermeat_per_pig = MAX_MONSTERMEAT_PER_PIG

            selected_bribe: str | None = None
            for candidate in PIG_ALL_BRIBES_ORDERED:
                if inv_counts.get(candidate, 0) > 0:
                    selected_bribe = candidate
                    break

            if selected_bribe is None:
                bribe_item = "monstermeat"
                bribe_available_count = 0
                blocking_reasons.append("missing_bribe_meat")
                warnings.append("背包缺少雇佣猪人用的肉类(推荐携带 monstermeat)。")
                recommended_actions.append("打蜘蛛或猎犬获取 monstermeat 后再雇佣猪人。")
            else:
                bribe_item = selected_bribe
                bribe_available_count = inv_counts.get(selected_bribe, 0)
                if selected_bribe in PIG_PRIME_MEAT_BRIBES:
                    warnings.append(
                        f"当前未携带怪物肉，暂用高价值肉类({selected_bribe})替代；优先留大肉做料理、用 monstermeat 雇猪更划算。"
                    )
                    if hunger_ratio is not None and hunger_ratio < 0.45:
                        warnings.append("饱食度偏低(<45%)，请谨慎消耗大肉，避免口粮短缺。")
                elif selected_bribe in PIG_MONSTER_BRIBES:
                    recommended_actions.append(
                        f"每只猪人喂 1 块 {selected_bribe}（单只严格不超过 {MAX_MONSTERMEAT_PER_PIG} 块，严防变疯猪）。"
                    )

            if env["phase"] == "night" and not env["is_full_moon"]:
                warnings.append("当前为地表夜晚，多数猪人已回猪房睡觉，建议天亮后再大规模雇佣。")
            elif env["phase"] == "dusk" and not env["dusk_before_full_moon"]:
                warnings.append("黄昏时段猪人会陆续回猪房，建议靠近火堆或次日清晨再雇佣。")

            if canonical_goal == "chop_wood" and not blocking_reasons:
                recommended_actions.append(
                    "雇佣后挥斧轻砍一棵树即可带动猪人自动连锁砍伐 20+ 棵树，顺带防猎犬与蜘蛛。"
                )
            elif canonical_goal == "combat_escort" and not blocking_reasons:
                recommended_actions.append("利用猪人白天前排抗伤与走位输出，协同清理猎犬或蜘蛛群。")

    # -----------------------------------------------------------------------
    # Branch B: Bunnyman Hiring ("beequeen_army" & night/dusk/cave "combat_escort")
    # -----------------------------------------------------------------------
    else:
        bribe_item = BUNNYMAN_BRIBE_ITEM
        max_bribe_per_ally = BUNNYMAN_MAX_BRIBE_PER_ALLY
        max_monstermeat_per_pig = MAX_MONSTERMEAT_PER_PIG
        bribe_available_count = inv_counts.get(BUNNYMAN_BRIBE_ITEM, 0)

        # 1. Strict Bunnyman Meat Ban (inventory, backpack, foods, equipment, equipped)
        meat_ban_violations = sorted(all_present & BUNNYMAN_HOSTILE_ITEMS)
        if meat_ban_violations:
            blocking_reasons.append("bunnyman_meat_ban_violation")
            viol_text = ", ".join(meat_ban_violations)
            warnings.append(
                f"兔人严格禁肉警报：携带/装备了 {viol_text}，靠近兔人会立刻遭到围攻！"
            )
            recommended_actions.append(
                f"雇佣兔人前必须将 {viol_text} 全部存入箱子/冰箱并卸下火腿棒(hambat)。"
            )

        # 2. Surface Daytime Asleep vs Dusk/Night/Cave Active Window
        if not env["is_cave"]:
            if env["phase"] == "day":
                blocking_reasons.append("bunnymen_asleep_during_surface_day")
                warnings.append(
                    "地表白天兔人躲在兔人房(rabbithouse)内睡觉不会出来，仅在黄昏/夜晚或洞穴内活动！"
                )
                recommended_actions.append("等到地表黄昏(dusk)/夜晚(night)，或前往洞穴(is_cave=True)再雇佣兔人。")
            elif env["phase"] == "unknown":
                warnings.append("未提供地表时段信息：地表兔人仅在黄昏/夜晚出没，白天会躲在兔人房睡觉。")

        # 3. Raw Carrot Availability Check
        if bribe_available_count < 1:
            blocking_reasons.append("missing_bribe_carrot")
            if inv_counts.get("carrot_cooked", 0) > 0:
                warnings.append("烤胡萝卜(carrot_cooked)无法雇佣兔人，兔人只接受生胡萝卜(carrot)！")
            else:
                warnings.append("背包缺少生胡萝卜(carrot)，无法雇佣兔人。")
            recommended_actions.append("采集或携带至少 1 根生胡萝卜(carrot)后再雇佣兔人。")

        # 4. Authentic DST Cave / Sanity / Bee Queen Warnings
        if sanity_ratio is not None and sanity_ratio < BUNNYMAN_BEARDLORD_SANITY_RATIO:
            warnings.append("理智低于 40%，兔人会化身为胡须领主(Beardlord)，注意提前补充理智。")
        if env["is_full_moon"] and not env["is_cave"]:
            warnings.append("地表满月期间兔人本身不受影响，但行进路线需避开户外变身疯猪的猪人。")

        if not blocking_reasons:
            if canonical_goal == "beequeen_army":
                recommended_actions.append(
                    "在蜂王巢旁兔人房阵中喂食 1 根生 carrot 开战拉仇恨，兔人军团将自动协同围杀蜂王。"
                )
                if nearby_ally_count > 0 and nearby_ally_count < 12:
                    warnings.append(
                        f"当前附近仅检测到 {nearby_ally_count} 只/座兔人房，蜂王战建议准备 16~24 座兔人房更稳妥。"
                    )
            else:
                env_desc = "洞穴" if env["is_cave"] else "黄昏/夜晚"
                recommended_actions.append(
                    f"在{env_desc}每只兔人喂食 1 根生 carrot 即可获得强力近战护卫，全程保持无肉无蛋无火腿棒。"
                )

    # -----------------------------------------------------------------------
    # Seasonal Tactical Guidance & Final Recommendation Count
    # -----------------------------------------------------------------------
    if env["season"] == "winter":
        if ally_type == "pigman":
            warnings.append("冬季白昼极短，建议清晨尽早雇佣猪人伐木/战斗，避免很快入昏回家。")
        else:
            warnings.append("冬季黄昏与夜晚较长，地表兔人房活跃窗口更充裕，适合夜间护卫或打蜂王。")
    elif env["season"] == "summer" and ally_type == "pigman" and not env["is_cave"]:
        warnings.append("夏季高温易发自燃，带猪人伐木时注意防暑并远离易燃木屋群。")
    elif env["season"] == "spring" and not env["is_cave"]:
        warnings.append("春季多雨且可能有青蛙雨，注意防雨并防止雇佣友军被青蛙群分散。")

    blocking_reasons = _dedup_preserve(blocking_reasons)
    warnings = _dedup_preserve(warnings)
    recommended_actions = _dedup_preserve(recommended_actions)

    allowed = len(blocking_reasons) == 0

    if not allowed:
        recommended_count = 0
    elif canonical_goal == "farm_werepig":
        recommended_count = 1
    else:
        target_cap = DEFAULT_GOAL_TARGET_COUNTS[canonical_goal]
        count = min(target_cap, bribe_available_count)
        if nearby_ally_count > 0:
            count = min(count, nearby_ally_count)
        recommended_count = max(1, count)

    plan = {
        "allowed": allowed,
        "goal": canonical_goal,
        "goal_label": GOAL_LABELS_ZH[canonical_goal],
        "ally_type": ally_type,
        "bribe_item": bribe_item,
        "max_bribe_per_ally": max_bribe_per_ally,
        "max_monstermeat_per_pig": max_monstermeat_per_pig,
        "recommended_count": recommended_count,
        "blocking_reasons": blocking_reasons,
        "meat_ban_violations": meat_ban_violations,
        "wendy_abigail_soothe_required": wendy_abigail_soothe_required,
        "warnings": warnings,
        "recommended_actions": recommended_actions,
        "phase": env["phase"],
        "moon_phase": env["moon_phase"],
        "season": env["season"],
        "is_cave": env["is_cave"],
        "character": character,
        "bribe_available_count": bribe_available_count,
        "nearby_ally_count": nearby_ally_count,
        "werepig_farm_ready": werepig_farm_ready,
        "health_ratio": health_ratio,
        "has_armor": has_armor,
        "has_weapon": has_weapon,
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def format_ally_brief(plan: Any) -> str:
    """Format a concise 1–3 line Chinese summary of an ally hiring plan."""
    if not isinstance(plan, dict) or not plan:
        return "【友军雇佣·暂缓】缺少有效的友军雇佣评估结果。"
    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [line.strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])
    return "\n".join(_build_summary_lines(plan)[:3])
