"""Pure, deterministic DST Shadow Magic progression, nightmare fuel & Boss-kit planner.

Zero-I/O, zero-network, zero-side-effect, zero-mutation module for DST-Buddy.

Encodes authentic Don't Starve Together magic progression and safety gates:
1. Authentic DST Magic Tech Ladder:
   - Tier 1 (``researchlab4`` — Prestihatitator / 灵子分解器):
     ``4 rabbit + 4 boards (4 log each) + 1 tophat (6 silk)``
     Unlocks ``meat_effigy``, ``panflute`` (``5 reeds + 1 mandrake + 1 rope``),
     ``book_sleep`` (``2 papyrus + 2 nightmarefuel``), ``purplegem``
     (``1 redgem + 1 bluegem``), and ``nightmarefuel`` (``4 petals_evil``).
   - Tier 2 (``researchlab3`` — Shadow Manipulator / 暗影操控器):
     ``3 livinglog + 1 purplegem + 7 nightmarefuel`` (requires Tier 1 to prototype)
     Unlocks ``darksword`` (``5 nightmarefuel + 1 livinglog``), ``nightarmor``
     (``5 nightmarefuel + 3 papyrus``), ``batbat``, ``book_tentacles``
     (``2 papyrus + 1 tentaclespots``), and ``telestaff``.
2. Safe Nightmare Fuel & Living Log Acquisition Rules:
   - Passive safe fuel: picking ``evil_flower`` -> ``4 petals_evil`` -> ``1 nightmarefuel``
     (costs ``-5 sanity`` per flower; strictly stops when ``sanity < 35%``).
   - Active shadow-creature farming (``crawlinghorror`` / ``terrorbeak``):
     ONLY allowed when ``health >= 75%``, carrying/wearing usable armor AND usable
     weapon (e.g. ``hambat``/``spear``/``darksword``), AND carrying post-fight
     sanity recovery (e.g. ``jerky``/``taffy``/``cooked_green_cap``). Otherwise
     strictly blocked (``shadow_farming_unsafe``).
   - Living logs (``livinglog``): ``totallynormaltree`` (chop with ``axe``),
     ``leif`` (Treeguard from pig-assisted logging or Deerclops/Bearger lure),
     or Full Moon mushroom trees.
3. Boss-cheese & Combat Magic Readiness Flags:
   - ``book_sleep_ready``, ``book_tentacles_ready``, ``panflute_ready``,
     ``darksword_ready`` (pooling crafting materials with ``peer_obs``).
"""
from __future__ import annotations

import math
from typing import Any

# ---------------------------------------------------------------------------
# Authentic DST Magic Constants & Recipe Tables
# ---------------------------------------------------------------------------

EVIL_FLOWER_SANITY_COST: int = 5
EVIL_FLOWER_SANITY_FLOOR_RATIO: float = 0.35
PETALS_PER_NIGHTMAREFUEL: int = 4

SHADOW_FARM_MIN_HEALTH_RATIO: float = 0.75

BOARDS_LOG_COST: int = 4
TOPHAT_SILK_COST: int = 6
ROPE_CUTGRASS_COST: int = 3
PAPYRUS_REEDS_COST: int = 4

DEFAULT_HEALTH_MAX: float = 150.0
DEFAULT_SANITY_MAX: float = 200.0
CHARACTER_SANITY_MAX: dict[str, float] = {
    "wickerbottom": 250.0,
    "wendy": 200.0,
    "wilson": 200.0,
    "willow": 120.0,
    "wolfgang": 200.0,
    "wx78": 150.0,
    "wigfrid": 120.0,
    "wathgrithr": 120.0,
    "webber": 100.0,
    "woodie": 200.0,
}

TIER1_STRUCTURE: str = "researchlab4"
TIER2_STRUCTURE: str = "researchlab3"

TIER1_RECIPE: dict[str, int] = {
    "rabbit": 4,
    "boards": 4,
    "tophat": 1,
}

TIER2_RECIPE: dict[str, int] = {
    "livinglog": 3,
    "purplegem": 1,
    "nightmarefuel": 7,
}

TIER1_UNLOCKS: tuple[str, ...] = (
    "meat_effigy",
    "panflute",
    "book_sleep",
    "purplegem",
    "nightmarefuel",
)

TIER2_UNLOCKS: tuple[str, ...] = (
    "darksword",
    "nightarmor",
    "batbat",
    "book_tentacles",
    "telestaff",
)

MAGIC_ITEM_RECIPES: dict[str, dict[str, Any]] = {
    "panflute": {
        "tier": 1,
        "label": "排箫",
        "ingredients": {"reeds": 5, "mandrake": 1, "rope": 1},
    },
    "book_sleep": {
        "tier": 1,
        "label": "催眠书(睡前故事)",
        "ingredients": {"papyrus": 2, "nightmarefuel": 2},
        "wicker_book": True,
    },
    "meat_effigy": {
        "tier": 1,
        "label": "肉块雕像",
        "ingredients": {"boards": 4, "cookedmeat": 4, "beardhair": 4},
    },
    "darksword": {
        "tier": 2,
        "label": "影刀",
        "ingredients": {"nightmarefuel": 5, "livinglog": 1},
    },
    "nightarmor": {
        "tier": 2,
        "label": "暗夜甲",
        "ingredients": {"nightmarefuel": 5, "papyrus": 3},
    },
    "batbat": {
        "tier": 2,
        "label": "蝙蝠棒",
        "ingredients": {"batwing": 5, "livinglog": 2, "purplegem": 1},
    },
    "book_tentacles": {
        "tier": 2,
        "label": "触手书(触手之上)",
        "ingredients": {"papyrus": 2, "tentaclespots": 1},
        "wicker_book": True,
    },
    "telestaff": {
        "tier": 2,
        "label": "传送魔杖",
        "ingredients": {"nightmarefuel": 2, "livinglog": 4, "purplegem": 2},
    },
}

# Prefab alias canonicalization (maps DST internal & shorthand names)
PREFAB_ALIASES: dict[str, str] = {
    "nightsword": "darksword",
    "dark_sword": "darksword",
    "armor_sanity": "nightarmor",
    "night_armor": "nightarmor",
    "resurrectionstatue": "meat_effigy",
    "batilisk_wing": "batwing",
    "cutreeds": "reeds",
    "flower_evil": "evil_flower",
    "evilflower": "evil_flower",
    "livingtree": "totallynormaltree",
    "livingtree_halloween": "totallynormaltree",
    "leif_sparse": "leif",
    "treeguard": "leif",
    "prestihatitator": "researchlab4",
    "shadowmanipulator": "researchlab3",
    "shadow_manipulator": "researchlab3",
    "green_cap_cooked": "cooked_green_cap",
    "blue_cap_cooked": "cooked_blue_cap",
    "cactus_meat_cooked": "cooked_cactus_meat",
    "cooked_cactus": "cooked_cactus_meat",
    "meat_dried": "jerky",
    "purple_gem": "purplegem",
    "red_gem": "redgem",
    "blue_gem": "bluegem",
    "nightmare_fuel": "nightmarefuel",
    "living_log": "livinglog",
    "pan_flute": "panflute",
}

USABLE_WEAPON_PREFABS: tuple[str, ...] = (
    "darksword",
    "hambat",
    "tentaclespike",
    "batbat",
    "glasscutter",
    "ruins_bat",
    "spear_wathgrithr",
    "spear",
    "morningstar",
    "trident",
    "whip",
)
USABLE_WEAPON_SET: frozenset[str] = frozenset(USABLE_WEAPON_PREFABS)

USABLE_ARMOR_PREFABS: tuple[str, ...] = (
    "footballhat",
    "armorwood",
    "armormarble",
    "wathgrithrhat",
    "ruinshat",
    "armorruins",
    "armordragonfly",
    "nightarmor",
    "beehat",
    "armorgrass",
    "woodcarvedhat",
    "dreadstonehat",
    "armordreadstone",
    "lunarplanthat",
    "armor_lunarplant",
    "voidclothhat",
    "armor_voidcloth",
)
USABLE_ARMOR_SET: frozenset[str] = frozenset(USABLE_ARMOR_PREFABS)

AXE_PREFABS: frozenset[str] = frozenset(
    {
        "goldenaxe",
        "axe",
        "moonglassaxe",
        "lucy",
        "multitool_axe_pickaxe",
    }
)

SANITY_RECOVERY_PREFABS: frozenset[str] = frozenset(
    {
        "jerky",
        "smallmeat_dried",
        "taffy",
        "cooked_green_cap",
        "cooked_blue_cap",
        "cooked_cactus_meat",
        "cactus_flower",
        "icecream",
        "surfnturf",
        "bananapop",
        "frozenbananadaiquiri",
        "watermelonicle",
        "pumpkincookie",
        "jellybean",
        "soothingtea",
        "sweettea",
        "shroomcake",
        "seafoodgumbo",
        "lobsterdinner",
        "vegstinger",
        "leafymeatsouffle",
        "figkabab",
        "butterflymuffin",
        "cookedmandrake",
        "mandrakesoup",
    }
)

SHADOW_CREATURE_PREFABS: frozenset[str] = frozenset(
    {
        "crawlinghorror",
        "terrorbeak",
        "crawlingnightmare",
        "nightmarebeak",
    }
)

MUSHROOM_TREE_PREFABS: frozenset[str] = frozenset(
    {
        "mushtree_tall",
        "mushtree_medium",
        "mushtree_small",
        "mushtree_moon",
        "mushroom_tree",
    }
)

TRACKED_MATERIAL_PREFABS: tuple[str, ...] = (
    "rabbit",
    "boards",
    "log",
    "tophat",
    "silk",
    "livinglog",
    "purplegem",
    "redgem",
    "bluegem",
    "nightmarefuel",
    "petals_evil",
    "reeds",
    "papyrus",
    "mandrake",
    "rope",
    "cutgrass",
    "tentaclespots",
    "cookedmeat",
    "beardhair",
    "batwing",
    "panflute",
    "book_sleep",
    "book_tentacles",
    "darksword",
    "nightarmor",
    "meat_effigy",
    "batbat",
    "telestaff",
)

_VALID_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring", "summer"})
_FULL_MOON_ALIASES: frozenset[str] = frozenset({"full", "full_moon", "fullmoon"})
_MOON_PHASE_ALIASES: dict[str, str] = {
    "new": "new",
    "new_moon": "new",
    "newmoon": "new",
    "quarter": "quarter",
    "waxing_quarter": "quarter",
    "waning_quarter": "quarter",
    "half": "half",
    "threequarter": "threequarter",
    "three_quarter": "threequarter",
    "full": "full",
    "full_moon": "full",
    "fullmoon": "full",
}
_UNVERIFIED_STATUSES: frozenset[str] = frozenset(
    {"unverified", "guessed", "stale", "missing", "invalid"}
)
_INACTIVE_FIXTURE_STATUSES: frozenset[str] = frozenset(
    {"missing", "unverified", "planned", "destroyed", "burned"}
)


# ---------------------------------------------------------------------------
# Pure Defensive Normalization Helpers (Zero Mutation)
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1.0:
        return int(value)
    return 0


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _norm_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned if cleaned else None
    return None


def _canon_prefab(value: Any) -> str | None:
    raw = _norm_str(value)
    if not raw:
        return None
    return PREFAB_ALIASES.get(raw, raw)


def _normalize_ratio(raw: Any) -> float | None:
    """Normalize a 0..1 or 0..100 numeric ratio into [0.0, 1.0], or None."""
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


def _entry_usable(entry: dict[str, Any]) -> bool:
    """Return True unless durability/uses/status marks the item broken or unverified."""
    if entry.get("usable") is False or entry.get("verified") is False:
        return False
    status = _norm_str(entry.get("status"))
    if status in _UNVERIFIED_STATUSES:
        return False
    for key in (
        "durability",
        "durability_percent",
        "percent",
        "percentused",
        "finiteuses",
        "fuel_percent",
        "condition",
        "armor",
        "uses",
    ):
        val = entry.get(key)
        if _valid_num(val) and float(val) <= 0.0:
            return False
    return True


def _extract_vital(
    obs_map: dict[str, Any],
    key: str,
    default_max: float,
) -> tuple[float | None, float | None, float]:
    """Extract ``(ratio, current, max_val)`` from common DST-Buddy obs shapes."""
    buddy = _as_dict(obs_map.get("buddy"))
    player = _as_dict(obs_map.get("player"))
    vitals = _as_dict(obs_map.get("vitals"))
    buddy_vitals = _as_dict(buddy.get("vitals"))

    max_keys = (f"{key}_max", f"max_{key}")
    pct_keys = (f"{key}_percent", f"{key}_ratio", f"{key}_pct")

    for src in (buddy, buddy_vitals, player, vitals, obs_map):
        if not src:
            continue

        explicit_max: float | None = None
        for mk in max_keys:
            if mk in src and _valid_num(src.get(mk)) and float(src[mk]) > 0.0:
                explicit_max = float(src[mk])
                break
        eff_max = explicit_max if explicit_max is not None else default_max

        for pk in pct_keys:
            if pk in src and _valid_num(src.get(pk)):
                ratio = _normalize_ratio(src.get(pk))
                if ratio is not None:
                    return ratio, round(ratio * eff_max, 2), eff_max

        raw = src.get(key)
        if isinstance(raw, dict):
            cur = raw.get("current", raw.get("value"))
            mx = raw.get("max")
            if _valid_num(mx) and float(mx) > 0.0:
                eff_max = float(mx)
            if _valid_num(cur):
                cval = max(0.0, float(cur))
                if _valid_num(mx) and float(mx) > 0.0:
                    ratio = round(min(1.0, cval / eff_max), 4)
                    return ratio, round(cval, 2), eff_max
                if cval <= 1.0:
                    ratio = round(cval, 4)
                    return ratio, round(ratio * eff_max, 2), eff_max
                ratio = round(min(1.0, cval / eff_max), 4)
                return ratio, round(cval, 2), eff_max
            for sub_pk in ("percent", "ratio", "pct"):
                if sub_pk in raw and _valid_num(raw.get(sub_pk)):
                    ratio = _normalize_ratio(raw.get(sub_pk))
                    if ratio is not None:
                        return ratio, round(ratio * eff_max, 2), eff_max
        elif _valid_num(raw):
            cval = float(raw)
            if cval <= 0.0:
                return 0.0, 0.0, eff_max
            if explicit_max is not None:
                ratio = round(min(1.0, cval / eff_max), 4)
                return ratio, round(cval, 2), eff_max
            if cval <= 1.0:
                ratio = round(cval, 4)
                return ratio, round(ratio * eff_max, 2), eff_max
            ratio = round(min(1.0, cval / eff_max), 4)
            return ratio, round(cval, 2), eff_max

    return None, None, default_max


def _parse_actor(obs: Any, *, default_slot: str) -> dict[str, Any]:
    """Parse one buddy observation safely without mutating inputs."""
    if not isinstance(obs, dict):
        return {
            "present": False,
            "malformed": obs is not None,
            "slot": default_slot,
            "character": None,
            "health_ratio": None,
            "health_current": None,
            "health_max": DEFAULT_HEALTH_MAX,
            "sanity_ratio": None,
            "sanity_current": None,
            "sanity_max": DEFAULT_SANITY_MAX,
            "inventory": {},
            "usable_counts": {},
            "equipped": set(),
            "nearby": {},
            "fixtures": set(),
            "inventory_unverified": False,
        }

    buddy = _as_dict(obs.get("buddy"))
    player = _as_dict(obs.get("player"))

    inv_status = _norm_str(obs.get("inventory_status"))
    buddy_inv_status = _norm_str(buddy.get("inventory_status"))
    inventory_unverified = bool(
        obs.get("inventory_verified") is False
        or buddy.get("inventory_verified") is False
        or inv_status in _UNVERIFIED_STATUSES
        or buddy_inv_status in _UNVERIFIED_STATUSES
    )

    slot = (
        _norm_str(buddy.get("slot"))
        or _norm_str(obs.get("slot"))
        or default_slot
    )
    character = (
        _norm_str(buddy.get("character"))
        or _norm_str(buddy.get("prefab"))
        or _norm_str(player.get("character"))
        or _norm_str(player.get("prefab"))
        or _norm_str(obs.get("character"))
        or _norm_str(obs.get("prefab"))
    )

    default_sanity_max = CHARACTER_SANITY_MAX.get(character or "", DEFAULT_SANITY_MAX)
    health_ratio, health_current, health_max = _extract_vital(obs, "health", DEFAULT_HEALTH_MAX)
    sanity_ratio, sanity_current, sanity_max = _extract_vital(obs, "sanity", default_sanity_max)

    inventory: dict[str, int] = {}
    usable_counts: dict[str, int] = {}
    equipped: set[str] = set()

    def _add_item(prefab: str, qty: int, *, usable: bool = True, is_equipped: bool = False) -> None:
        if qty <= 0:
            return
        if is_equipped:
            equipped.add(prefab)
            inventory[prefab] = max(inventory.get(prefab, 0), qty)
            if usable:
                usable_counts[prefab] = max(usable_counts.get(prefab, 0), qty)
            return
        inventory[prefab] = inventory.get(prefab, 0) + qty
        if usable:
            usable_counts[prefab] = usable_counts.get(prefab, 0) + qty

    def _scan_container(raw: Any) -> None:
        if inventory_unverified:
            return
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _canon_prefab(k)
                if not prefab:
                    continue
                if isinstance(v, dict):
                    qty = _pos_int(v.get("count", v.get("qty", v.get("amount", 1))))
                    if qty > 0:
                        usable = _entry_usable(v)
                        _add_item(prefab, qty, usable=usable, is_equipped=v.get("equipped") is True)
                else:
                    qty = _pos_int(v)
                    if qty > 0:
                        _add_item(prefab, qty, usable=True)
        elif isinstance(raw, (list, tuple)):
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _canon_prefab(entry)
                    if prefab:
                        _add_item(prefab, 1, usable=True)
                elif isinstance(entry, dict):
                    prefab = _canon_prefab(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    qty = _pos_int(entry.get("count", entry.get("qty", entry.get("amount", 1))))
                    if qty > 0:
                        usable = _entry_usable(entry)
                        _add_item(prefab, qty, usable=usable, is_equipped=entry.get("equipped") is True)

    if buddy.get("inventory") is not None:
        _scan_container(buddy.get("inventory"))
    elif player.get("inventory") is not None:
        _scan_container(player.get("inventory"))
    elif obs.get("inventory") is not None:
        _scan_container(obs.get("inventory"))

    # Optional separate backpack container
    for bp_src in (
        buddy.get("backpack_inventory"),
        buddy.get("backpack"),
        obs.get("backpack_inventory"),
        obs.get("backpack"),
    ):
        if isinstance(bp_src, (dict, list, tuple)):
            _scan_container(bp_src)

    def _scan_equipment(raw: Any) -> None:
        if inventory_unverified:
            return
        if isinstance(raw, dict):
            for _slot_key, val in raw.items():
                if isinstance(val, str):
                    prefab = _canon_prefab(val)
                    if prefab:
                        _add_item(prefab, 1, usable=True, is_equipped=True)
                elif isinstance(val, dict):
                    prefab = _canon_prefab(val.get("prefab") or val.get("name"))
                    if not prefab:
                        continue
                    usable = _entry_usable(val)
                    _add_item(
                        prefab,
                        1,
                        usable=usable,
                        is_equipped=val.get("equipped") is not False,
                    )
        elif isinstance(raw, (list, tuple)):
            for entry in raw:
                if isinstance(entry, str):
                    prefab = _canon_prefab(entry)
                    if prefab:
                        _add_item(prefab, 1, usable=True, is_equipped=True)
                elif isinstance(entry, dict):
                    prefab = _canon_prefab(entry.get("prefab") or entry.get("name"))
                    if not prefab:
                        continue
                    usable = _entry_usable(entry)
                    _add_item(
                        prefab,
                        1,
                        usable=usable,
                        is_equipped=entry.get("equipped") is not False,
                    )

    for eq_src in (
        buddy.get("equipment"),
        buddy.get("equipped"),
        player.get("equipment"),
        player.get("equipped"),
        obs.get("equipment"),
        obs.get("equipped"),
    ):
        if eq_src is not None:
            _scan_equipment(eq_src)

    nearby: dict[str, int] = {}
    fixtures: set[str] = set()

    def _scan_nearby(raw: Any) -> None:
        if isinstance(raw, dict):
            for k, v in raw.items():
                prefab = _canon_prefab(k)
                if not prefab:
                    continue
                cnt = _pos_int(v) if not isinstance(v, dict) else (_pos_int(v.get("count", 1)) or 1)
                if cnt > 0:
                    nearby[prefab] = nearby.get(prefab, 0) + cnt
                    if prefab in (TIER1_STRUCTURE, TIER2_STRUCTURE, "researchlab", "researchlab2"):
                        fixtures.add(prefab)
        elif isinstance(raw, (list, tuple)):
            for row in raw:
                if isinstance(row, str):
                    prefab = _canon_prefab(row)
                    if prefab:
                        nearby[prefab] = nearby.get(prefab, 0) + 1
                        if prefab in (TIER1_STRUCTURE, TIER2_STRUCTURE, "researchlab", "researchlab2"):
                            fixtures.add(prefab)
                elif isinstance(row, dict):
                    prefab = _canon_prefab(row.get("prefab") or row.get("name"))
                    if not prefab:
                        continue
                    status = _norm_str(row.get("status"))
                    if status in _INACTIVE_FIXTURE_STATUSES or row.get("built") is False:
                        continue
                    cnt = _pos_int(row.get("count", 1)) or 1
                    nearby[prefab] = nearby.get(prefab, 0) + cnt
                    if prefab in (TIER1_STRUCTURE, TIER2_STRUCTURE, "researchlab", "researchlab2"):
                        fixtures.add(prefab)

    _scan_nearby(obs.get("nearby"))
    _scan_nearby(buddy.get("nearby"))

    # Also harvest fixtures embedded in obs.places / obs.camp_work / obs.structures / obs.camp_fixtures
    places = _as_dict(obs.get("places"))
    camp_work = _as_dict(obs.get("camp_work"))
    for fx_src in (
        places.get("buildings"),
        camp_work.get("fixtures"),
        obs.get("structures"),
        obs.get("camp_fixtures"),
    ):
        fixtures.update(_parse_fixtures(fx_src))

    return {
        "present": True,
        "malformed": False,
        "slot": slot,
        "character": character,
        "health_ratio": health_ratio,
        "health_current": health_current,
        "health_max": health_max,
        "sanity_ratio": sanity_ratio,
        "sanity_current": sanity_current,
        "sanity_max": sanity_max,
        "inventory": inventory,
        "usable_counts": usable_counts,
        "equipped": equipped,
        "nearby": nearby,
        "fixtures": fixtures,
        "inventory_unverified": inventory_unverified,
    }


def _parse_fixtures(raw: Any) -> set[str]:
    """Collect active built fixture prefabs from list/set/dict shapes."""
    found: set[str] = set()

    def _add_entry(entry: Any) -> None:
        if isinstance(entry, str):
            prefab = _canon_prefab(entry)
            if prefab:
                found.add(prefab)
            return
        if not isinstance(entry, dict):
            return
        prefab = _canon_prefab(entry.get("prefab") or entry.get("name"))
        if not prefab:
            return
        status = _norm_str(entry.get("status"))
        if status in _INACTIVE_FIXTURE_STATUSES:
            return
        if entry.get("available") is False or entry.get("present") is False or entry.get("built") is False:
            return
        found.add(prefab)

    if isinstance(raw, (list, tuple, set, frozenset)):
        for item in raw:
            _add_entry(item)
    elif isinstance(raw, dict):
        for list_key in ("buildings", "fixtures", "structures"):
            if isinstance(raw.get(list_key), (list, tuple, set, frozenset)):
                for item in raw[list_key]:
                    _add_entry(item)
        for key, val in raw.items():
            if key in ("buildings", "fixtures", "structures"):
                continue
            prefab = _canon_prefab(key)
            if not prefab:
                continue
            if val is True or (_valid_num(val) and float(val) > 0.0):
                found.add(prefab)
            elif isinstance(val, dict):
                merged = dict(val)
                merged.setdefault("prefab", prefab)
                _add_entry(merged)
    return found


def _resolve_season(season: Any, obs: Any, peer_obs: Any) -> str | None:
    if isinstance(season, str):
        cleaned = season.strip().lower()
        if cleaned in _VALID_SEASONS:
            return cleaned
    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        world = _as_dict(src_map.get("world"))
        for candidate in (world.get("season"), src_map.get("season")):
            cleaned = _norm_str(candidate)
            if cleaned in _VALID_SEASONS:
                return cleaned
    return None


def _resolve_moon_phase(moon_phase: Any, obs: Any, peer_obs: Any) -> str | None:
    candidates: list[Any] = [moon_phase]
    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        world = _as_dict(src_map.get("world"))
        candidates.extend(
            (
                world.get("moon_phase"),
                world.get("moonphase"),
                src_map.get("moon_phase"),
                src_map.get("moonphase"),
            )
        )
        if world.get("is_full_moon") is True or src_map.get("is_full_moon") is True:
            candidates.append("full")
    for cand in candidates:
        cleaned = _norm_str(cand)
        if cleaned:
            return _MOON_PHASE_ALIASES.get(cleaned, cleaned)
    return None


def _evaluate_shadow_farming_actor(
    actor: dict[str, Any],
    nearby: dict[str, int],
) -> dict[str, Any]:
    """Evaluate active shadow-creature farming safety gate for one actor."""
    health_ratio = actor["health_ratio"]
    health_ok = health_ratio is not None and health_ratio >= SHADOW_FARM_MIN_HEALTH_RATIO

    usable_counts = actor["usable_counts"]
    usable_armors = [p for p in USABLE_ARMOR_PREFABS if usable_counts.get(p, 0) > 0]
    usable_weapons = [p for p in USABLE_WEAPON_PREFABS if usable_counts.get(p, 0) > 0]
    sanity_recovery_items = sorted(
        p for p in SANITY_RECOVERY_PREFABS if usable_counts.get(p, 0) > 0
    )

    has_usable_armor = len(usable_armors) > 0
    has_usable_weapon = len(usable_weapons) > 0
    has_sanity_recovery = len(sanity_recovery_items) > 0

    blocking_reasons: list[str] = []
    if health_ratio is None:
        blocking_reasons.append("health_unknown")
    elif not health_ok:
        blocking_reasons.append("health_below_75_pct")
    if not has_usable_armor:
        blocking_reasons.append("missing_usable_armor")
    if not has_usable_weapon:
        blocking_reasons.append("missing_usable_weapon")
    if not has_sanity_recovery:
        blocking_reasons.append("missing_sanity_recovery")

    allowed = len(blocking_reasons) == 0
    nearby_shadows = {
        p: nearby[p]
        for p in sorted(SHADOW_CREATURE_PREFABS)
        if nearby.get(p, 0) > 0
    }

    return {
        "allowed": allowed,
        "status": "allowed" if allowed else "shadow_farming_unsafe",
        "targets": ["crawlinghorror", "terrorbeak"],
        "preferred_target": "crawlinghorror",
        "nearby_shadows": nearby_shadows,
        "health_ratio": health_ratio,
        "min_health_ratio": SHADOW_FARM_MIN_HEALTH_RATIO,
        "health_ok": health_ok,
        "has_usable_armor": has_usable_armor,
        "usable_armors": usable_armors,
        "has_usable_weapon": has_usable_weapon,
        "usable_weapons": usable_weapons,
        "has_sanity_recovery": has_sanity_recovery,
        "sanity_recovery_items": sanity_recovery_items,
        "blocking_reasons": blocking_reasons,
    }


def _evaluate_magic_item(
    prefab: str,
    spec: dict[str, Any],
    *,
    pooled_inventory: dict[str, int],
    pooled_usable: dict[str, int],
    tier1_unlocked: bool,
    tier2_unlocked: bool,
) -> dict[str, Any]:
    """Evaluate owned/craftable readiness for one DST magic-tab item."""
    req_tier = int(spec["tier"])
    tech_unlocked = tier2_unlocked if req_tier >= 2 else tier1_unlocked
    owned_usable = pooled_usable.get(prefab, 0)
    recipe: dict[str, int] = dict(spec["ingredients"])

    direct_missing: dict[str, int] = {}
    net_missing: dict[str, int] = {}
    craftable_subitems: dict[str, dict[str, Any]] = {}

    for ing, needed in recipe.items():
        have = pooled_inventory.get(ing, 0)
        deficit = max(0, needed - have)
        if deficit == 0:
            continue
        direct_missing[ing] = deficit

        # Expand authentic single-step craftable sub-items
        if ing == "papyrus":
            reeds = pooled_inventory.get("reeds", 0)
            makeable = reeds // PAPYRUS_REEDS_COST
            covered = min(deficit, makeable)
            if covered > 0:
                craftable_subitems["papyrus"] = {
                    "needed": deficit,
                    "craftable": covered,
                    "raw_prefab": "reeds",
                    "raw_cost": covered * PAPYRUS_REEDS_COST,
                }
            rem = deficit - covered
            if rem > 0:
                net_missing["reeds"] = net_missing.get("reeds", 0) + (
                    rem * PAPYRUS_REEDS_COST - (reeds - covered * PAPYRUS_REEDS_COST)
                )
        elif ing == "rope":
            grass = pooled_inventory.get("cutgrass", 0)
            makeable = grass // ROPE_CUTGRASS_COST
            covered = min(deficit, makeable)
            if covered > 0:
                craftable_subitems["rope"] = {
                    "needed": deficit,
                    "craftable": covered,
                    "raw_prefab": "cutgrass",
                    "raw_cost": covered * ROPE_CUTGRASS_COST,
                }
            rem = deficit - covered
            if rem > 0:
                net_missing["cutgrass"] = net_missing.get("cutgrass", 0) + (
                    rem * ROPE_CUTGRASS_COST - (grass - covered * ROPE_CUTGRASS_COST)
                )
        elif ing == "boards":
            logs = pooled_inventory.get("log", 0)
            makeable = logs // BOARDS_LOG_COST
            covered = min(deficit, makeable)
            if covered > 0:
                craftable_subitems["boards"] = {
                    "needed": deficit,
                    "craftable": covered,
                    "raw_prefab": "log",
                    "raw_cost": covered * BOARDS_LOG_COST,
                }
            rem = deficit - covered
            if rem > 0:
                net_missing["log"] = net_missing.get("log", 0) + (
                    rem * BOARDS_LOG_COST - (logs - covered * BOARDS_LOG_COST)
                )
        elif ing == "nightmarefuel":
            petals = pooled_inventory.get("petals_evil", 0)
            makeable = petals // PETALS_PER_NIGHTMAREFUEL
            covered = min(deficit, makeable)
            if covered > 0:
                craftable_subitems["nightmarefuel"] = {
                    "needed": deficit,
                    "craftable": covered,
                    "raw_prefab": "petals_evil",
                    "raw_cost": covered * PETALS_PER_NIGHTMAREFUEL,
                }
            rem = deficit - covered
            if rem > 0:
                net_missing["nightmarefuel"] = net_missing.get("nightmarefuel", 0) + rem
        elif ing == "purplegem":
            red = pooled_inventory.get("redgem", 0)
            blue = pooled_inventory.get("bluegem", 0)
            makeable = min(red, blue)
            covered = min(deficit, makeable)
            if covered > 0:
                craftable_subitems["purplegem"] = {
                    "needed": deficit,
                    "craftable": covered,
                    "raw_recipe": {"redgem": covered, "bluegem": covered},
                }
            rem = deficit - covered
            if rem > 0:
                net_missing["purplegem"] = net_missing.get("purplegem", 0) + rem
        else:
            net_missing[ing] = net_missing.get(ing, 0) + deficit

    materials_ready = len(net_missing) == 0
    can_craft_now = tech_unlocked and materials_ready
    ready = (owned_usable > 0) or can_craft_now

    return {
        "prefab": prefab,
        "label": spec["label"],
        "required_tier": req_tier,
        "tech_unlocked": tech_unlocked,
        "owned": pooled_inventory.get(prefab, 0),
        "usable_owned": owned_usable,
        "recipe": recipe,
        "direct_missing": direct_missing,
        "net_missing": net_missing,
        "craftable_subitems": craftable_subitems,
        "materials_ready": materials_ready,
        "can_craft_now": can_craft_now,
        "ready": ready,
    }


# ---------------------------------------------------------------------------
# Public API 1: evaluate_magic_progression
# ---------------------------------------------------------------------------


def evaluate_magic_progression(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_fixtures: Any = None,
    season: Any = None,
    moon_phase: Any = None,
) -> dict[str, Any]:
    """Evaluate DST Shadow Magic tech ladder, safe fuel/livinglog routes, and Boss-kit readiness.

    Pure, deterministic, zero-I/O, zero-mutation function.
    """
    input_warnings: list[str] = []
    warnings: list[str] = []

    primary = _parse_actor(obs, default_slot="buddy1")
    if primary["malformed"]:
        input_warnings.append("obs_malformed")
    elif not primary["present"]:
        input_warnings.append("obs_missing")
    if primary["inventory_unverified"]:
        warnings.append("主角色背包状态未校验，已按空背包保守评估。")

    peer = _parse_actor(peer_obs, default_slot="buddy2")
    if peer["malformed"]:
        input_warnings.append("peer_obs_malformed")
    if peer["inventory_unverified"]:
        warnings.append("队友背包状态未校验，暂不合并队友材料。")

    resolved_season = _resolve_season(season, obs, peer_obs)
    resolved_moon = _resolve_moon_phase(moon_phase, obs, peer_obs)
    is_full_moon = resolved_moon in _FULL_MOON_ALIASES

    # Combine built structures from camp_fixtures + primary + peer observations
    fixtures: set[str] = set()
    fixtures.update(_parse_fixtures(camp_fixtures))
    fixtures.update(primary["fixtures"])
    fixtures.update(peer["fixtures"])

    has_tier1 = TIER1_STRUCTURE in fixtures
    has_tier2 = TIER2_STRUCTURE in fixtures
    tier1_unlocked = has_tier1 or has_tier2
    tier2_unlocked = has_tier2
    magic_tier = 2 if has_tier2 else (1 if has_tier1 else 0)

    # Pool inventories & nearby entities across primary and peer
    pooled_inventory: dict[str, int] = dict(primary["inventory"])
    pooled_usable: dict[str, int] = dict(primary["usable_counts"])
    peer_contributed: dict[str, int] = {}

    for prefab, qty in peer["inventory"].items():
        if qty > 0:
            pooled_inventory[prefab] = pooled_inventory.get(prefab, 0) + qty
            peer_contributed[prefab] = qty
    for prefab, qty in peer["usable_counts"].items():
        if qty > 0:
            pooled_usable[prefab] = pooled_usable.get(prefab, 0) + qty

    pooled_nearby: dict[str, int] = dict(primary["nearby"])
    for prefab, qty in peer["nearby"].items():
        if qty > 0:
            pooled_nearby[prefab] = pooled_nearby.get(prefab, 0) + qty

    # ---- Tier 1: researchlab4 (Prestihatitator) ----
    t1_direct_missing: dict[str, int] = {}
    t1_net_missing: dict[str, int] = {}
    t1_subitems: dict[str, dict[str, Any]] = {}

    rabbit_owned = pooled_inventory.get("rabbit", 0)
    if rabbit_owned < TIER1_RECIPE["rabbit"]:
        miss = TIER1_RECIPE["rabbit"] - rabbit_owned
        t1_direct_missing["rabbit"] = miss
        t1_net_missing["rabbit"] = miss

    boards_owned = pooled_inventory.get("boards", 0)
    if boards_owned < TIER1_RECIPE["boards"]:
        miss = TIER1_RECIPE["boards"] - boards_owned
        t1_direct_missing["boards"] = miss
        logs_owned = pooled_inventory.get("log", 0)
        craftable_boards = logs_owned // BOARDS_LOG_COST
        covered = min(miss, craftable_boards)
        if covered > 0:
            t1_subitems["boards"] = {
                "needed": miss,
                "craftable": covered,
                "raw_prefab": "log",
                "raw_cost": covered * BOARDS_LOG_COST,
            }
        rem_boards = miss - covered
        if rem_boards > 0:
            t1_net_missing["boards"] = rem_boards
            rem_logs_needed = rem_boards * BOARDS_LOG_COST - (logs_owned - covered * BOARDS_LOG_COST)
            t1_subitems.setdefault(
                "boards",
                {
                    "needed": miss,
                    "craftable": covered,
                    "raw_prefab": "log",
                    "raw_cost": covered * BOARDS_LOG_COST,
                },
            )["missing_log"] = max(0, rem_logs_needed)

    tophat_owned = pooled_inventory.get("tophat", 0)
    if tophat_owned < TIER1_RECIPE["tophat"]:
        miss = TIER1_RECIPE["tophat"] - tophat_owned
        t1_direct_missing["tophat"] = miss
        silk_owned = pooled_inventory.get("silk", 0)
        craftable_tophat = silk_owned // TOPHAT_SILK_COST
        covered = min(miss, craftable_tophat)
        if covered > 0:
            t1_subitems["tophat"] = {
                "needed": miss,
                "craftable": covered,
                "raw_prefab": "silk",
                "raw_cost": covered * TOPHAT_SILK_COST,
            }
        rem_tophat = miss - covered
        if rem_tophat > 0:
            t1_net_missing["tophat"] = rem_tophat
            t1_subitems.setdefault(
                "tophat",
                {
                    "needed": miss,
                    "craftable": covered,
                    "raw_prefab": "silk",
                    "raw_cost": covered * TOPHAT_SILK_COST,
                },
            )["missing_silk"] = max(0, rem_tophat * TOPHAT_SILK_COST - (silk_owned - covered * TOPHAT_SILK_COST))

    t1_materials_ready = len(t1_net_missing) == 0
    t1_can_build_direct = (not has_tier1) and (len(t1_direct_missing) == 0)
    t1_can_build = (not has_tier1) and t1_materials_ready

    # ---- Tier 2: researchlab3 (Shadow Manipulator) ----
    t2_direct_missing: dict[str, int] = {}
    t2_net_missing: dict[str, int] = {}
    t2_subitems: dict[str, dict[str, Any]] = {}

    livinglog_owned = pooled_inventory.get("livinglog", 0)
    if livinglog_owned < TIER2_RECIPE["livinglog"]:
        miss = TIER2_RECIPE["livinglog"] - livinglog_owned
        t2_direct_missing["livinglog"] = miss
        t2_net_missing["livinglog"] = miss

    purplegem_owned = pooled_inventory.get("purplegem", 0)
    redgem_owned = pooled_inventory.get("redgem", 0)
    bluegem_owned = pooled_inventory.get("bluegem", 0)
    purplegem_craftable_from_gems = min(redgem_owned, bluegem_owned)
    purplegem_effective = purplegem_owned + purplegem_craftable_from_gems

    missing_gems_for_one: dict[str, int] = {}
    if purplegem_owned < TIER2_RECIPE["purplegem"]:
        miss = TIER2_RECIPE["purplegem"] - purplegem_owned
        t2_direct_missing["purplegem"] = miss
        covered = min(miss, purplegem_craftable_from_gems)
        if covered > 0:
            t2_subitems["purplegem"] = {
                "needed": miss,
                "craftable": covered,
                "raw_recipe": {"redgem": covered, "bluegem": covered},
            }
        rem_pg = miss - covered
        if rem_pg > 0:
            t2_net_missing["purplegem"] = rem_pg
            rem_red = max(0, rem_pg - max(0, redgem_owned - covered))
            rem_blue = max(0, rem_pg - max(0, bluegem_owned - covered))
            if rem_red > 0:
                missing_gems_for_one["redgem"] = rem_red
            if rem_blue > 0:
                missing_gems_for_one["bluegem"] = rem_blue

    purplegem_status = {
        "owned": purplegem_owned,
        "redgem_owned": redgem_owned,
        "bluegem_owned": bluegem_owned,
        "craftable_from_gems": purplegem_craftable_from_gems,
        "effective_total": purplegem_effective,
        "can_craft_from_gems": purplegem_craftable_from_gems >= 1,
        "missing_gems": missing_gems_for_one,
    }

    nf_owned = pooled_inventory.get("nightmarefuel", 0)
    petals_evil_owned = pooled_inventory.get("petals_evil", 0)
    nf_craftable_from_petals = petals_evil_owned // PETALS_PER_NIGHTMAREFUEL
    nf_effective = nf_owned + nf_craftable_from_petals

    if nf_owned < TIER2_RECIPE["nightmarefuel"]:
        miss = TIER2_RECIPE["nightmarefuel"] - nf_owned
        t2_direct_missing["nightmarefuel"] = miss
        covered = min(miss, nf_craftable_from_petals)
        if covered > 0:
            t2_subitems["nightmarefuel"] = {
                "needed": miss,
                "craftable": covered,
                "raw_prefab": "petals_evil",
                "raw_cost": covered * PETALS_PER_NIGHTMAREFUEL,
            }
        rem_nf = miss - covered
        if rem_nf > 0:
            t2_net_missing["nightmarefuel"] = rem_nf

    t2_materials_ready = len(t2_net_missing) == 0
    t2_can_build_direct = (not has_tier2) and has_tier1 and (len(t2_direct_missing) == 0)
    t2_can_build = (not has_tier2) and has_tier1 and t2_materials_ready

    # ---- Safe Nightmare Fuel Acquisition ----
    sanity_ratio = primary["sanity_ratio"]
    sanity_current = primary["sanity_current"]
    sanity_max = primary["sanity_max"]
    nearby_evil_flowers = pooled_nearby.get("evil_flower", 0)

    if sanity_ratio is None:
        passive_allowed = False
        passive_status = "sanity_unknown"
        safe_picks = 0
        passive_reason = "理智值未知，按安全策略暂禁止采摘恶魔花。"
    elif sanity_ratio < EVIL_FLOWER_SANITY_FLOOR_RATIO:
        passive_allowed = False
        passive_status = "sanity_too_low"
        safe_picks = 0
        passive_reason = (
            f"理智过低({sanity_ratio * 100:.0f}% < 35%)，立刻停止采摘恶魔花以防刷出影怪。"
        )
        warnings.append(passive_reason)
    else:
        passive_allowed = True
        passive_status = "allowed"
        floor_abs = EVIL_FLOWER_SANITY_FLOOR_RATIO * sanity_max
        cur_abs = sanity_current if sanity_current is not None else sanity_ratio * sanity_max
        safe_picks = max(0, int((cur_abs - floor_abs) // EVIL_FLOWER_SANITY_COST))
        if safe_picks == 0:
            passive_reason = (
                f"理智({sanity_ratio * 100:.0f}%)紧贴35%底线，再采1朵(-5理智)即会跌破35%，建议先回理智。"
            )
            warnings.append(passive_reason)
        else:
            passive_reason = (
                f"理智充足({sanity_ratio * 100:.0f}%)，可安全采摘最多{safe_picks}朵恶魔花"
                f"(每朵-5理智，4恶魔花瓣->1噩梦燃料)。"
            )

    passive_evil_flower = {
        "allowed": passive_allowed,
        "status": passive_status,
        "sanity_ratio": sanity_ratio,
        "sanity_floor_ratio": EVIL_FLOWER_SANITY_FLOOR_RATIO,
        "sanity_cost_per_flower": EVIL_FLOWER_SANITY_COST,
        "safe_picks_before_floor": safe_picks,
        "nearby_evil_flowers": nearby_evil_flowers,
        "reason": passive_reason,
    }

    shadow_farming = _evaluate_shadow_farming_actor(primary, pooled_nearby)
    peer_shadow_allowed: bool | None = None
    if peer["present"]:
        peer_shadow_eval = _evaluate_shadow_farming_actor(peer, pooled_nearby)
        peer_shadow_allowed = peer_shadow_eval["allowed"]
    shadow_farming["peer_allowed"] = peer_shadow_allowed

    if not shadow_farming["allowed"]:
        warnings.append(
            "主动刷影怪已拦截(shadow_farming_unsafe)："
            + ", ".join(shadow_farming["blocking_reasons"])
        )

    fuel_target_needed = (
        max(0, TIER2_RECIPE["nightmarefuel"] - nf_owned) if not has_tier2 else 0
    )
    if nf_craftable_from_petals > 0 and tier1_unlocked:
        recommended_fuel_method = "craft_petals_evil"
    elif fuel_target_needed == 0 and nf_effective >= 5:
        recommended_fuel_method = "sufficient"
    elif passive_allowed and safe_picks > 0:
        recommended_fuel_method = "passive_evil_flower"
    elif shadow_farming["allowed"]:
        recommended_fuel_method = "active_shadow_farming"
    else:
        recommended_fuel_method = "recover_before_farming"

    nightmarefuel_plan = {
        "owned": nf_owned,
        "petals_evil_owned": petals_evil_owned,
        "craftable_from_petals": nf_craftable_from_petals,
        "effective_total": nf_effective,
        "passive_evil_flower": passive_evil_flower,
        "shadow_farming": shadow_farming,
        "recommended_method": recommended_fuel_method,
    }

    # ---- Living Log Acquisition Plan ----
    has_usable_axe = any(pooled_usable.get(ax, 0) > 0 for ax in AXE_PREFABS)
    nearby_normal_trees = pooled_nearby.get("totallynormaltree", 0)
    nearby_leifs = pooled_nearby.get("leif", 0)
    nearby_mush_trees = sum(pooled_nearby.get(m, 0) for m in MUSHROOM_TREE_PREFABS)

    livinglog_sources: list[dict[str, Any]] = []
    if nearby_normal_trees > 0:
        livinglog_sources.append(
            {
                "source": "totallynormaltree",
                "label": "完全正常的树(斧头砍伐+铲树桩)",
                "available_now": has_usable_axe,
                "nearby_count": nearby_normal_trees,
                "requires_axe": True,
                "has_axe": has_usable_axe,
                "note": "直接斧头砍伐掉2活木，铲起树桩再得1活木。"
                if has_usable_axe
                else "附近发现完全正常的树，但缺少可用斧头(axe)。",
            }
        )
    if is_full_moon:
        livinglog_sources.append(
            {
                "source": "full_moon_mushroom_trees",
                "label": "满月蘑菇树活木采集",
                "available_now": has_usable_axe,
                "nearby_count": nearby_mush_trees,
                "requires_axe": True,
                "has_axe": has_usable_axe,
                "note": "满月窗口：优先前往蘑菇林砍伐变异/满月蘑菇树获取活木。",
            }
        )
    if nearby_leifs > 0 or resolved_season in ("winter", "autumn"):
        lure_hint = (
            "附近已有树精守卫(leif)，注意安全风筝击杀或引导互殴获取6活木。"
            if nearby_leifs > 0
            else "利用猪人集体砍树或将巨鹿(Deerclops)/熊獾(Bearger)引入常青树林白嫖树精(leif)活木。"
        )
        livinglog_sources.append(
            {
                "source": "leif",
                "label": "树精守卫(猪人砍树/巨鹿熊獾引怪)",
                "available_now": nearby_leifs > 0,
                "nearby_count": nearby_leifs,
                "requires_axe": False,
                "has_axe": has_usable_axe,
                "note": lure_hint,
            }
        )
    if nearby_normal_trees == 0:
        livinglog_sources.append(
            {
                "source": "totallynormaltree",
                "label": "探索森林寻找完全正常的树",
                "available_now": False,
                "nearby_count": 0,
                "requires_axe": True,
                "has_axe": has_usable_axe,
                "note": "携带斧头(axe)与铲子探索针叶林寻找完全正常的树(totallynormaltree)。",
            }
        )
    if nearby_leifs == 0 and resolved_season not in ("winter", "autumn"):
        livinglog_sources.append(
            {
                "source": "leif",
                "label": "猪人协作砍树刷树精(leif)",
                "available_now": False,
                "nearby_count": 0,
                "requires_axe": True,
                "has_axe": has_usable_axe,
                "note": "喂食猪人协同砍伐密林，或等冬/秋Boss(巨鹿/熊獾)撞树召唤树精白嫖活木。",
            }
        )
    if not is_full_moon:
        livinglog_sources.append(
            {
                "source": "full_moon_mushroom_trees",
                "label": "满月蘑菇树备选",
                "available_now": False,
                "nearby_count": nearby_mush_trees,
                "requires_axe": True,
                "has_axe": has_usable_axe,
                "note": "可在满月夜(full moon)砍伐蘑菇树补充活木。",
            }
        )

    livinglog_plan = {
        "owned": livinglog_owned,
        "needed_for_tier2": max(0, TIER2_RECIPE["livinglog"] - livinglog_owned) if not has_tier2 else 0,
        "needed_for_darksword": 0
        if pooled_usable.get("darksword", 0) > 0
        else max(0, 1 - livinglog_owned),
        "has_usable_axe": has_usable_axe,
        "nearby_sources": {
            "totallynormaltree": nearby_normal_trees,
            "leif": nearby_leifs,
            "mushroom_trees": nearby_mush_trees,
        },
        "is_full_moon": is_full_moon,
        "recommended_sources": livinglog_sources,
    }

    # ---- Boss-Cheese & Combat Magic Item Readiness ----
    item_readiness: dict[str, dict[str, Any]] = {}
    for item_prefab, item_spec in MAGIC_ITEM_RECIPES.items():
        item_readiness[item_prefab] = _evaluate_magic_item(
            item_prefab,
            item_spec,
            pooled_inventory=pooled_inventory,
            pooled_usable=pooled_usable,
            tier1_unlocked=tier1_unlocked,
            tier2_unlocked=tier2_unlocked,
        )

    book_sleep_ready = item_readiness["book_sleep"]["ready"]
    book_tentacles_ready = item_readiness["book_tentacles"]["ready"]
    panflute_ready = item_readiness["panflute"]["ready"]
    darksword_ready = item_readiness["darksword"]["ready"]

    # Character advisory for Wickerbottom books (non-blocking)
    known_chars = {c for c in (primary["character"], peer["character"]) if c}
    if known_chars and "wickerbottom" not in known_chars:
        if book_sleep_ready or book_tentacles_ready:
            warnings.append("当前队伍未检测到老奶奶(Wickerbottom)，魔法书需由Wickerbottom制作与阅读。")

    # ---- Stage, Next Milestone & Priority Actions ----
    priority_actions: list[str] = []
    if not tier1_unlocked:
        current_stage = "pre_tier1"
        next_milestone = "build_researchlab4"
        if t1_can_build:
            priority_actions.append("材料已齐，立即合成高礼帽/木板并建造灵子分解器(researchlab4)。")
        else:
            miss_txt = ", ".join(f"{k}x{v}" for k, v in t1_net_missing.items())
            priority_actions.append(f"优先补齐灵子分解器(researchlab4)缺口：{miss_txt}。")
    elif not tier2_unlocked:
        current_stage = "tier1_ready"
        next_milestone = "build_researchlab3"
        if t2_can_build:
            if t2_subitems:
                sub_txt = "/".join(t2_subitems.keys())
                priority_actions.append(
                    f"先在灵子分解器合成({sub_txt})，随后建造暗影操控器(researchlab3)。"
                )
            else:
                priority_actions.append("材料已齐，立即建造暗影操控器(researchlab3)解锁二本魔法。")
        else:
            miss_txt = ", ".join(f"{k}x{v}" for k, v in t2_net_missing.items())
            priority_actions.append(f"补齐暗影操控器(researchlab3)缺口：{miss_txt}。")
            if purplegem_status["can_craft_from_gems"] and purplegem_owned == 0:
                priority_actions.append("用1红宝石+1蓝宝石合成1紫宝石(purplegem)。")
    else:
        if book_sleep_ready and book_tentacles_ready and panflute_ready and darksword_ready:
            current_stage = "endgame_magic_ready"
            next_milestone = "magic_ready"
            priority_actions.append("暗影二本与Boss核心魔法套件全部就绪，可直接支援Boss逃课与战斗。")
        else:
            current_stage = "tier2_ready"
            next_milestone = "craft_boss_magic_kit"
            pending = [
                MAGIC_ITEM_RECIPES[p]["label"]
                for p, flag in (
                    ("panflute", panflute_ready),
                    ("book_sleep", book_sleep_ready),
                    ("book_tentacles", book_tentacles_ready),
                    ("darksword", darksword_ready),
                )
                if not flag
            ]
            priority_actions.append(f"暗影二本已建成，继续筹备Boss核心装备：{'、'.join(pending)}。")

    if recommended_fuel_method == "craft_petals_evil":
        priority_actions.append(
            f"在魔法科技旁将{nf_craftable_from_petals * PETALS_PER_NIGHTMAREFUEL}恶魔花瓣合成为{nf_craftable_from_petals}噩梦燃料。"
        )
    elif recommended_fuel_method == "passive_evil_flower":
        priority_actions.append(
            f"安全采摘恶魔花(最多{safe_picks}朵，严守35%理智底线)合成噩梦燃料。"
        )
    elif recommended_fuel_method == "active_shadow_farming":
        priority_actions.append(
            "血量/护甲/武器/回理智食物均达标，可受控刷取爬行恐惧(crawlinghorror)补充噩梦燃料。"
        )
    elif recommended_fuel_method == "recover_before_farming":
        priority_actions.append("暂勿采恶魔花或刷影怪，先恢复血量/理智并备齐护甲、武器与回理智食物。")

    if livinglog_plan["needed_for_tier2"] > 0 and livinglog_sources:
        priority_actions.append(livinglog_sources[0]["note"])

    inventory_summary = {
        "primary": {k: primary["inventory"][k] for k in TRACKED_MATERIAL_PREFABS if primary["inventory"].get(k, 0) > 0},
        "peer": {k: peer["inventory"][k] for k in TRACKED_MATERIAL_PREFABS if peer["inventory"].get(k, 0) > 0},
        "pooled": {k: pooled_inventory[k] for k in TRACKED_MATERIAL_PREFABS if pooled_inventory.get(k, 0) > 0},
        "peer_contributed": {k: peer_contributed[k] for k in TRACKED_MATERIAL_PREFABS if peer_contributed.get(k, 0) > 0},
        "peer_pooled": peer["present"] and not peer["inventory_unverified"] and len(peer_contributed) > 0,
    }

    return {
        "valid": not primary["malformed"],
        "input_warnings": input_warnings,
        "season": resolved_season,
        "moon_phase": resolved_moon,
        "is_full_moon": is_full_moon,
        "magic_tier": magic_tier,
        "current_stage": current_stage,
        "next_milestone": next_milestone,
        "tech_ladder": {
            "tier1": {
                "prefab": TIER1_STRUCTURE,
                "label": "灵子分解器(一本魔法)",
                "built": has_tier1,
                "unlocked": tier1_unlocked,
                "recipe": dict(TIER1_RECIPE),
                "direct_missing": t1_direct_missing,
                "net_missing": t1_net_missing,
                "craftable_subitems": t1_subitems,
                "materials_ready": t1_materials_ready,
                "can_build_direct": t1_can_build_direct,
                "can_build": t1_can_build,
                "unlocks": list(TIER1_UNLOCKS),
            },
            "tier2": {
                "prefab": TIER2_STRUCTURE,
                "label": "暗影操控器(二本魔法)",
                "built": has_tier2,
                "unlocked": tier2_unlocked,
                "requires_tier1": not tier1_unlocked,
                "recipe": dict(TIER2_RECIPE),
                "direct_missing": t2_direct_missing,
                "net_missing": t2_net_missing,
                "craftable_subitems": t2_subitems,
                "purplegem_status": purplegem_status,
                "materials_ready": t2_materials_ready,
                "can_build_direct": t2_can_build_direct,
                "can_build": t2_can_build,
                "unlocks": list(TIER2_UNLOCKS),
            },
        },
        "nightmarefuel_plan": nightmarefuel_plan,
        "livinglog_plan": livinglog_plan,
        "book_sleep_ready": book_sleep_ready,
        "book_tentacles_ready": book_tentacles_ready,
        "panflute_ready": panflute_ready,
        "darksword_ready": darksword_ready,
        "item_readiness": item_readiness,
        "inventory_summary": inventory_summary,
        "priority_actions": priority_actions,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Public API 2: format_magic_brief
# ---------------------------------------------------------------------------


def format_magic_brief(plan: Any) -> str:
    """Format a concise 1-3 line Chinese tactical brief from an evaluated magic plan."""
    if not isinstance(plan, dict) or not plan or "tech_ladder" not in plan:
        return "【暗影魔法】规划输入无效，暂无法生成魔法科技摘要。"

    ladder = _as_dict(plan.get("tech_ladder"))
    t1 = _as_dict(ladder.get("tier1"))
    t2 = _as_dict(ladder.get("tier2"))
    tier = plan.get("magic_tier", 0)

    if tier == 2:
        tech_str = "二本(暗影操控器)已建成"
        deficit_str = "科技毕业"
    elif tier == 1:
        tech_str = "一本(灵子分解器)已建成"
        t2_net = _as_dict(t2.get("net_missing"))
        if t2.get("can_build"):
            pg = _as_dict(t2.get("purplegem_status"))
            if pg.get("owned", 0) == 0 and pg.get("can_craft_from_gems"):
                deficit_str = "二本材料已齐(红+蓝可合紫宝石)"
            else:
                deficit_str = "二本材料已齐，可立即建造"
        else:
            miss = ", ".join(f"{k}x{v}" for k, v in t2_net.items()) or "未知"
            deficit_str = f"二本缺口：{miss}"
    else:
        tech_str = "未建魔法一本"
        t1_net = _as_dict(t1.get("net_missing"))
        if t1.get("can_build"):
            deficit_str = "一本材料已齐，可立即建造"
        else:
            miss = ", ".join(f"{k}x{v}" for k, v in t1_net.items()) or "未知"
            deficit_str = f"一本缺口：{miss}"

    line1 = f"【暗影魔法】{tech_str} | {deficit_str}"

    nf_plan = _as_dict(plan.get("nightmarefuel_plan"))
    passive = _as_dict(nf_plan.get("passive_evil_flower"))
    shadow = _as_dict(nf_plan.get("shadow_farming"))
    ll_plan = _as_dict(plan.get("livinglog_plan"))

    nf_owned = nf_plan.get("owned", 0)
    nf_craft = nf_plan.get("craftable_from_petals", 0)
    nf_text = f"{nf_owned}(+{nf_craft}花瓣可合)" if nf_craft else f"{nf_owned}"

    if passive.get("allowed"):
        flower_text = f"安全(可采{passive.get('safe_picks_before_floor', 0)}朵)"
    else:
        flower_text = "停采(理智<35%/未知)"

    shadow_text = "允许" if shadow.get("allowed") else "禁刷(shadow_farming_unsafe)"
    ll_owned = ll_plan.get("owned", 0)
    moon_tag = "·满月蘑菇树" if ll_plan.get("is_full_moon") else ""
    line2 = f"燃料：{nf_text} | 恶魔花：{flower_text} | 刷影怪：{shadow_text} | 活木：{ll_owned}{moon_tag}"

    mark = lambda ok: "✓" if ok else "✗"
    line3 = (
        f"Boss套件：催眠书{mark(plan.get('book_sleep_ready'))} "
        f"触手书{mark(plan.get('book_tentacles_ready'))} "
        f"排箫{mark(plan.get('panflute_ready'))} "
        f"影刀{mark(plan.get('darksword_ready'))}"
    )

    return f"{line1}\n{line2}\n{line3}"
