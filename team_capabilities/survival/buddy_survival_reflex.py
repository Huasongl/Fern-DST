"""Zero-LLM Emergency Survival Reflex Module for DST-Buddy.

Pure, deterministic, zero-I/O, zero-network, thread-safe local crisis reflex
engine designed to protect companions instantaneously during 5-15s LLM planning
round-trips without waiting for model inference.

Key safety guarantees:
- **Ironclad Night-Light Lock**: NEVER swaps out an active handheld light
  (``torch``, ``lantern``, ``lighter``, ``yellowstaff``) in dark night without
  a full moon, a nearby lit fire source, or a working head light
  (``minerhat``, ``molehat``). Likewise NEVER swaps out the only active head
  light (``minerhat``, ``molehat``) in dark night.
- **Verified Inventory Only**: ONLY emits actions for carried/equipped items
  verified in ``obs["equipment"]`` or ``obs["buddy"]["inventory"]`` that are
  usable and equippable/unequippable. Never invents items.
- **Capability & Eligibility Guards**: Never fires when dead, unbound,
  human-controlled (``is_self``), or missing the required ``equip`` /
  ``unequip`` capability.
- **Strict Priority Order**:
  1. Combat Armor & Weapon Protection
  2. Severe Cold / Freezing
  3. Overheating
  4. Heavy Rain / Soaking Wet
- **Anti-Thrash Cooldown**: ``ReflexCooldownTracker`` deduplicates repeated
  reflex triggers per ``(world_id, slot, reason)`` and auto-resets on
  ``world_id`` change.
"""
from __future__ import annotations

from collections import Counter
import math
import re
import threading
import time
from typing import Any

_KEY_RE = re.compile(r"[a-z0-9_]{1,64}")
_UNSET = object()

SLOTS: tuple[str, ...] = ("hands", "head", "body")

# ---- Thresholds ----
DEFAULT_COOLDOWN_SECONDS: float = 12.0
COMBAT_HOSTILE_DISTANCE: float = 6.0
BODY_ARMOR_SURVIVAL_HP_RATIO: float = 0.70
COLD_TEMP_THRESHOLD: float = 12.0
WINTER_INSULATION_ADEQUATE: float = 120.0
OVERHEAT_TEMP_THRESHOLD: float = 62.0
RAIN_MOISTURE_THRESHOLD: float = 35.0
SOAKING_MOISTURE_THRESHOLD: float = 55.0
WATERPROOF_ADEQUATE: float = 0.70
LIT_FIRE_SAFE_RADIUS: float = 6.0

# ---- Authentic DST Gear Priority Tables (best first) ----
HAND_LIGHTS: tuple[str, ...] = ("torch", "lantern", "lighter", "yellowstaff")
HAND_LIGHT_SET: frozenset[str] = frozenset(HAND_LIGHTS)

HEAD_LIGHTS: tuple[str, ...] = ("minerhat", "molehat")
HEAD_LIGHT_SET: frozenset[str] = frozenset(HEAD_LIGHTS)

FIRE_SOURCE_PREFABS: frozenset[str] = frozenset(
    {
        "firepit",
        "campfire",
        "coldfire",
        "coldfirepit",
        "nightlight",
        "dwarfstar",
        "stafflight",
    }
)
ALWAYS_LIT_FIRE_PREFABS: frozenset[str] = frozenset({"dwarfstar", "stafflight"})

HEAD_ARMOR_PRIORITY: tuple[str, ...] = (
    "footballhat",
    "wathgrithrhat",
    "ruinshat",
    "slurtlehat",
)
KNOWN_HEAD_ARMOR: frozenset[str] = frozenset(HEAD_ARMOR_PRIORITY) | frozenset(
    {
        "beehat",
        "hivehat",
        "skeletonhat",
        "alterguardianhat",
        "dreadstonehat",
        "lunarplanthat",
        "voidclothhat",
        "wagpunkhat",
        "woodcarvedhat",
    }
)

BODY_ARMOR_PRIORITY: tuple[str, ...] = (
    "armormarble",
    "armorwood",
    "armorgrass",
    "armor_sanity",
)
KNOWN_BODY_ARMOR: frozenset[str] = frozenset(BODY_ARMOR_PRIORITY) | frozenset(
    {
        "armordragonfly",
        "armorsnurtleshell",
        "armorruins",
        "armordreadstone",
        "armor_lunarplant",
        "armor_voidcloth",
        "armorwagpunk",
        "armor_bramble",
        "armorskeleton",
    }
)

WEAPON_PRIORITY: tuple[str, ...] = (
    "darksword",
    "nightsword",
    "glasscutter",
    "ruins_bat",
    "hambat",
    "tentaclespike",
    "batbat",
    "spear_wathgrithr",
    "spear",
)
WEAPON_SET: frozenset[str] = frozenset(WEAPON_PRIORITY)

STORAGE_PACK_SET: frozenset[str] = frozenset(
    {
        "backpack",
        "piggyback",
        "krampus_sack",
        "icepack",
        "spicepack",
        "seedpouch",
    }
)

WARM_HAT_PRIORITY: tuple[str, ...] = (
    "beefalohat",
    "winterhat",
    "walrushat",
    "catcoonhat",
    "earmuffshat",
)
WARM_HAT_RANK: dict[str, int] = {p: idx for idx, p in enumerate(WARM_HAT_PRIORITY)}

WARM_VEST_PRIORITY: tuple[str, ...] = (
    "hibearnation_vest",
    "beargervest",
    "trunkvest_winter",
    "trunkvest_summer",
    "sweatervest",
)
WARM_VEST_SET: frozenset[str] = frozenset(WARM_VEST_PRIORITY)

WINTER_INSULATING_HATS: frozenset[str] = frozenset(
    {
        "beefalohat",
        "winterhat",
        "earmuffshat",
        "catcoonhat",
        "walrushat",
    }
)

COOLING_HEAD_PRIORITY: tuple[str, ...] = (
    "eyebrella",
    "eyebrellahat",
    "icehat",
    "strawhat",
    "watermelonhat",
)
COOLING_HEAD_RANK: dict[str, int] = {
    "eyebrella": 0,
    "eyebrellahat": 0,
    "icehat": 1,
    "strawhat": 2,
    "watermelonhat": 3,
}

COOLING_HAND_PRIORITY: tuple[str, ...] = (
    "umbrella",
    "grass_umbrella",
)
COOLING_HAND_RANK: dict[str, int] = {p: idx for idx, p in enumerate(COOLING_HAND_PRIORITY)}

WATERPROOF_GEAR_PRIORITY: tuple[str, ...] = (
    "eyebrella",
    "eyebrellahat",
    "rainhat",
    "raincoat",
    "umbrella",
    "grass_umbrella",
)

PERISHABLE_EQUIPMENT: frozenset[str] = frozenset(
    {"hambat", "icehat", "watermelonhat", "garland", "flowerhat"}
)

DEFAULT_WINTER_INSULATION: dict[str, float] = {
    "beefalohat": 240.0,
    "winterhat": 120.0,
    "walrushat": 120.0,
    "catcoonhat": 60.0,
    "earmuffshat": 60.0,
    "hibearnation_vest": 240.0,
    "beargervest": 240.0,
    "trunkvest_winter": 240.0,
    "trunkvest_summer": 60.0,
    "sweatervest": 60.0,
}

DEFAULT_WATERPROOF: dict[str, float] = {
    "eyebrella": 1.0,
    "eyebrellahat": 1.0,
    "raincoat": 1.0,
    "umbrella": 0.9,
    "rainhat": 0.7,
    "grass_umbrella": 0.5,
    "footballhat": 0.2,
    "strawhat": 0.2,
    "minerhat": 0.2,
    "watermelonhat": 0.2,
}

PREFAB_TO_SLOT: dict[str, str] = {}
for _p in HAND_LIGHTS + WEAPON_PRIORITY + COOLING_HAND_PRIORITY:
    PREFAB_TO_SLOT[_p] = "hands"
for _p in (
    HEAD_LIGHTS
    + tuple(KNOWN_HEAD_ARMOR)
    + WARM_HAT_PRIORITY
    + COOLING_HEAD_PRIORITY
    + ("rainhat",)
):
    PREFAB_TO_SLOT[_p] = "head"
for _p in (
    tuple(KNOWN_BODY_ARMOR)
    + tuple(STORAGE_PACK_SET)
    + WARM_VEST_PRIORITY
    + ("raincoat", "floralshirt")
):
    PREFAB_TO_SLOT[_p] = "body"


# ---- Pure Validation & Parsing Helpers ----


def _as_map(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _pos_int(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def _valid_guid(value: Any) -> bool:
    return type(value) is int and 0 < value < 2**53


def _valid_prefab(value: Any) -> bool:
    return isinstance(value, str) and bool(_KEY_RE.fullmatch(value))


def _clean_lower(value: Any) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def _normalize_slot(value: Any, prefab: str | None = None) -> str | None:
    s = _clean_lower(value)
    if s in ("hands", "hand", "equipslot_hands"):
        return "hands"
    if s in ("head", "equipslot_head"):
        return "head"
    if s in ("body", "equipslot_body"):
        return "body"
    if prefab and prefab in PREFAB_TO_SLOT:
        return PREFAB_TO_SLOT[prefab]
    return None


def _normalize_ratio(value: Any) -> float | None:
    if not _valid_num(value):
        return None
    val = float(value)
    if val < 0.0:
        return 0.0
    if val <= 1.0:
        return round(val, 4)
    if val <= 100.0:
        return round(val / 100.0, 4)
    return 1.0


def _extract_durability_and_flags(
    row: dict[str, Any],
    *,
    prefab: str,
) -> tuple[float | None, bool, bool, bool]:
    """Return ``(durability, usable, can_equip, can_unequip)``."""
    usable_flag = row.get("usable") is not False
    can_equip_flag = row.get("can_equip") is not False
    can_unequip_flag = row.get("can_unequip") is not False

    dur: float | None = None
    for key in ("durability", "percent", "fuel_percent", "condition", "finiteuses"):
        if key in row and _valid_num(row[key]):
            dur = _normalize_ratio(row[key])
            break

    if dur is None and "uses" in row and _valid_num(row["uses"]):
        uses = float(row["uses"])
        max_uses = row.get("max_uses")
        if _valid_num(max_uses) and float(max_uses) > 0.0:
            dur = _normalize_ratio(max(0.0, min(1.0, uses / float(max_uses))))
        elif uses <= 0.0:
            dur = 0.0
        else:
            dur = _normalize_ratio(uses)

    if dur is None and prefab in PERISHABLE_EQUIPMENT:
        for key in ("freshness", "perish_percent", "spoilage"):
            if key in row and _valid_num(row[key]):
                dur = _normalize_ratio(row[key])
                break

    if dur is not None and dur <= 0.0:
        usable_flag = False

    return dur, usable_flag, can_equip_flag, can_unequip_flag


def _collect_gear(
    obs_map: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any] | None]]:
    """Collect verified carried & equipped gear without double-counting."""
    buddy = _as_map(obs_map.get("buddy"))

    inv_counts: Counter[str] = Counter()
    raw_inv = buddy.get("inventory")
    if isinstance(raw_inv, dict):
        for k, n in raw_inv.items():
            if _valid_prefab(k) and _pos_int(n) > 0:
                inv_counts[k] += _pos_int(n)
    elif isinstance(raw_inv, list):
        for entry in raw_inv:
            if _valid_prefab(entry):
                inv_counts[entry] += 1
            elif isinstance(entry, dict):
                prefab = entry.get("prefab")
                if _valid_prefab(prefab):
                    cnt = _pos_int(entry.get("count")) or 1
                    inv_counts[prefab] += cnt

    raw_equipment = obs_map.get("equipment")
    if raw_equipment is None:
        raw_equipment = buddy.get("equipment")

    by_prefab: dict[str, list[dict[str, Any]]] = {}
    seen_guids: set[int] = set()
    current_slot_inst: dict[str, dict[str, Any] | None] = {s: None for s in SLOTS}

    def _register(
        prefab: str,
        *,
        slot: str | None,
        equipped: bool,
        guid: int | None,
        dur: float | None,
        usable: bool,
        can_equip: bool,
        can_unequip: bool,
        armor: float | None = None,
        damage: float | None = None,
        insulation: float | None = None,
        insulation_type: str | None = None,
        waterproof: float | None = None,
    ) -> None:
        inst = {
            "prefab": prefab,
            "slot": slot or PREFAB_TO_SLOT.get(prefab),
            "guid": guid,
            "equipped": equipped,
            "durability": dur,
            "usable": usable,
            "can_equip": can_equip,
            "can_unequip": can_unequip,
            "armor": armor,
            "damage": damage,
            "insulation": insulation,
            "insulation_type": insulation_type,
            "waterproof": waterproof,
        }
        by_prefab.setdefault(prefab, []).append(inst)
        if equipped and inst["slot"] in current_slot_inst:
            prev = current_slot_inst[inst["slot"]]
            if prev is None or (inst["usable"] and not prev["usable"]):
                current_slot_inst[inst["slot"]] = inst

    if isinstance(raw_equipment, list):
        for raw in raw_equipment:
            row = _as_map(raw)
            prefab = row.get("prefab")
            if not _valid_prefab(prefab):
                continue
            guid = row.get("guid")
            valid_g = guid if _valid_guid(guid) else None
            if valid_g is not None:
                if valid_g in seen_guids:
                    continue
                seen_guids.add(valid_g)
            dur, usable, can_eq, can_uneq = _extract_durability_and_flags(
                row, prefab=prefab
            )
            slot = _normalize_slot(row.get("slot"), prefab=prefab)
            _register(
                prefab,
                slot=slot,
                equipped=bool(row.get("equipped") is True),
                guid=valid_g,
                dur=dur,
                usable=usable,
                can_equip=can_eq,
                can_unequip=can_uneq,
                armor=float(row["armor"]) if _valid_num(row.get("armor")) else None,
                damage=float(row["damage"]) if _valid_num(row.get("damage")) else None,
                insulation=(
                    float(row["insulation"])
                    if _valid_num(row.get("insulation"))
                    else None
                ),
                insulation_type=_clean_lower(row.get("insulation_type")) or None,
                waterproof=(
                    _normalize_ratio(row.get("waterproof"))
                    if _valid_num(row.get("waterproof"))
                    else None
                ),
            )
    elif isinstance(raw_equipment, dict):
        for raw_slot, val in raw_equipment.items():
            norm_slot = _normalize_slot(raw_slot)
            if _valid_prefab(val):
                _register(
                    val,
                    slot=norm_slot or PREFAB_TO_SLOT.get(val),
                    equipped=True,
                    guid=None,
                    dur=None,
                    usable=True,
                    can_equip=True,
                    can_unequip=True,
                )
            elif isinstance(val, dict):
                prefab = val.get("prefab")
                if not _valid_prefab(prefab):
                    continue
                guid = val.get("guid")
                valid_g = guid if _valid_guid(guid) else None
                if valid_g is not None:
                    if valid_g in seen_guids:
                        continue
                    seen_guids.add(valid_g)
                dur, usable, can_eq, can_uneq = _extract_durability_and_flags(
                    val, prefab=prefab
                )
                slot = _normalize_slot(val.get("slot"), prefab=prefab) or norm_slot
                equipped = val.get("equipped") is not False
                _register(
                    prefab,
                    slot=slot,
                    equipped=equipped,
                    guid=valid_g,
                    dur=dur,
                    usable=usable,
                    can_equip=can_eq,
                    can_unequip=can_uneq,
                    armor=float(val["armor"]) if _valid_num(val.get("armor")) else None,
                    damage=(
                        float(val["damage"]) if _valid_num(val.get("damage")) else None
                    ),
                    insulation=(
                        float(val["insulation"])
                        if _valid_num(val.get("insulation"))
                        else None
                    ),
                    insulation_type=_clean_lower(val.get("insulation_type")) or None,
                    waterproof=(
                        _normalize_ratio(val.get("waterproof"))
                        if _valid_num(val.get("waterproof"))
                        else None
                    ),
                )

    # Reconcile remaining verified inventory counts not already represented in obs["equipment"].
    for prefab, count in inv_counts.items():
        existing = by_prefab.get(prefab, [])
        missing = max(0, count - len(existing))
        for _ in range(missing):
            _register(
                prefab,
                slot=PREFAB_TO_SLOT.get(prefab),
                equipped=False,
                guid=None,
                dur=None,
                usable=True,
                can_equip=True,
                can_unequip=True,
            )

    return by_prefab, current_slot_inst


def _inst_usable(inst: dict[str, Any] | None) -> bool:
    if not inst:
        return False
    if not inst.get("usable", True):
        return False
    dur = inst.get("durability")
    if dur is not None and dur <= 0.0:
        return False
    return True


def _inst_equippable(inst: dict[str, Any] | None) -> bool:
    return _inst_usable(inst) and bool(inst and inst.get("can_equip", True))


def _has_carried_equippable(
    prefab: str,
    by_prefab: dict[str, list[dict[str, Any]]],
) -> bool:
    return any(
        (not inst.get("equipped")) and _inst_equippable(inst)
        for inst in by_prefab.get(prefab, ())
    )


def _pick_best_carried(
    priority_list: tuple[str, ...],
    by_prefab: dict[str, list[dict[str, Any]]],
) -> str | None:
    for prefab in priority_list:
        if _has_carried_equippable(prefab, by_prefab):
            return prefab
    return None


def _point_distance(p1: Any, p2: Any) -> float | None:
    m1, m2 = _as_map(p1), _as_map(p2)
    x1, z1 = m1.get("x"), m1.get("z")
    x2, z2 = m2.get("x"), m2.get("z")
    if _valid_num(x1) and _valid_num(z1) and _valid_num(x2) and _valid_num(z2):
        return math.hypot(float(x1) - float(x2), float(z1) - float(z2))
    return None


def _is_row_near_buddy(
    row: dict[str, Any],
    buddy_pos: dict[str, Any],
    *,
    radius: float = LIT_FIRE_SAFE_RADIUS,
) -> bool:
    if row.get("arrived") is True:
        return True
    dist = row.get("distance")
    if _valid_num(dist):
        return float(dist) <= radius
    computed = _point_distance(row, buddy_pos)
    if computed is not None:
        return computed <= radius
    return False


def _is_fire_row_lit(row: dict[str, Any], prefab: str) -> bool:
    if prefab in ALWAYS_LIT_FIRE_PREFABS:
        return row.get("lit") is not False
    if row.get("lit") is True or row.get("burning") is True:
        return True
    if row.get("lit") is False:
        return False
    fuel = row.get("fuel_percent")
    if _valid_num(fuel) and float(fuel) > 0.02:
        return True
    return False


def _is_near_lit_fire(obs_map: dict[str, Any]) -> bool:
    buddy = _as_map(obs_map.get("buddy"))
    if (
        obs_map.get("nearby_firepit") is True
        or obs_map.get("near_lit_fire") is True
        or buddy.get("near_lit_fire") is True
    ):
        return True

    buddy_pos = _as_map(buddy.get("position"))

    # Index known building/structure locations by building_id and guid so
    # refueling.targets (which carry lit/fuel_percent) can be paired with coordinates.
    location_by_bid: dict[str, dict[str, Any]] = {}
    location_by_guid: dict[int, dict[str, Any]] = {}

    places = _as_map(obs_map.get("places"))
    buildings = _as_list(places.get("buildings"))
    structures = _as_list(obs_map.get("structures"))

    for row in buildings:
        r = _as_map(row)
        if r.get("status") in ("missing", "unavailable"):
            continue
        bid = r.get("id") or r.get("building_id")
        if isinstance(bid, str) and bid:
            location_by_bid[bid] = r
        guid = r.get("guid")
        if _valid_guid(guid):
            location_by_guid[guid] = r

    for row in structures:
        r = _as_map(row)
        guid = r.get("guid")
        if _valid_guid(guid) and guid not in location_by_guid:
            location_by_guid[guid] = r
        bid = r.get("building_id") or (f"building:{guid}" if _valid_guid(guid) else None)
        if isinstance(bid, str) and bid not in location_by_bid:
            location_by_bid[bid] = r

    # 1. Check refueling.targets (authoritative server fueled/lit data in Fern-DST)
    refueling = _as_map(obs_map.get("refueling"))
    for raw in _as_list(refueling.get("targets")):
        row = _as_map(raw)
        prefab = _clean_lower(row.get("prefab"))
        if prefab not in FIRE_SOURCE_PREFABS:
            continue
        if not _is_fire_row_lit(row, prefab):
            continue
        if _is_row_near_buddy(row, buddy_pos):
            return True
        bid = row.get("building_id")
        if isinstance(bid, str) and bid in location_by_bid:
            if _is_row_near_buddy(location_by_bid[bid], buddy_pos):
                return True
        guid = row.get("guid")
        if _valid_guid(guid) and guid in location_by_guid:
            if _is_row_near_buddy(location_by_guid[guid], buddy_pos):
                return True

    # 2. Check places.buildings, structures, nearby, entities directly for explicit lit fire rows
    for collection in (
        buildings,
        structures,
        _as_list(obs_map.get("nearby")),
        _as_list(obs_map.get("entities")),
        _as_list(obs_map.get("nearby_entities")),
    ):
        for raw in collection:
            row = _as_map(raw)
            if row.get("status") in ("missing", "unavailable"):
                continue
            prefab = _clean_lower(row.get("prefab"))
            if prefab not in FIRE_SOURCE_PREFABS:
                continue
            if _is_fire_row_lit(row, prefab) and _is_row_near_buddy(row, buddy_pos):
                return True

    return False


def _is_dark_night(obs_map: dict[str, Any]) -> bool:
    world = _as_map(obs_map.get("world"))
    phase = _clean_lower(world.get("phase") or obs_map.get("phase"))
    is_night = (phase == "night") or (not phase and world.get("isnight") is True)
    if not is_night:
        return False

    moon_phase = _clean_lower(world.get("moon_phase") or obs_map.get("moon_phase"))
    is_full_moon = (
        world.get("isfullmoon") is True
        or world.get("is_fullmoon") is True
        or moon_phase in ("full", "full_moon", "fullmoon")
    )
    if is_full_moon:
        return False

    if _is_near_lit_fire(obs_map):
        return False

    return True


# ---- Ironclad Night-Light Lock Public API ----


def is_darkness_light_locked(obs: Any) -> bool:
    """Return True when the hands slot holds the ONLY active working night light.

    Ironclad Night-Light Lock:
    Returns ``True`` when ``world.phase == "night"`` and NOT full moon
    (``not isfullmoon``), and buddy is NOT safely next to a lit fire source,
    and buddy's ONLY working light is in the ``hands`` slot
    (``torch``, ``lantern``, ``lighter``, ``yellowstaff``) without a working
    head light (``minerhat``, ``molehat``).
    """
    if not isinstance(obs, dict):
        return False
    if not _is_dark_night(obs):
        return False

    _, current_slots = _collect_gear(obs)
    head_inst = current_slots["head"]
    hands_inst = current_slots["hands"]

    has_working_head_light = bool(
        head_inst is not None
        and head_inst["prefab"] in HEAD_LIGHT_SET
        and _inst_usable(head_inst)
    )
    if has_working_head_light:
        return False

    has_working_hand_light = bool(
        hands_inst is not None
        and hands_inst["prefab"] in HAND_LIGHT_SET
        and _inst_usable(hands_inst)
    )
    return has_working_hand_light


def is_head_light_locked(obs: Any) -> bool:
    """Return True when the head slot holds the ONLY active working night light."""
    if not isinstance(obs, dict):
        return False
    if not _is_dark_night(obs):
        return False

    _, current_slots = _collect_gear(obs)
    head_inst = current_slots["head"]
    hands_inst = current_slots["hands"]

    has_working_head_light = bool(
        head_inst is not None
        and head_inst["prefab"] in HEAD_LIGHT_SET
        and _inst_usable(head_inst)
    )
    if not has_working_head_light:
        return False

    has_working_hand_light = bool(
        hands_inst is not None
        and hands_inst["prefab"] in HAND_LIGHT_SET
        and _inst_usable(hands_inst)
    )
    return not has_working_hand_light


# ---- Thread-Safe Anti-Thrash Cooldown Tracker ----


class ReflexCooldownTracker:
    """Thread-safe reflex cooldown tracker keyed by ``(world_id, slot, reason)``.

    Automatically resets all stored cooldown timestamps whenever ``world_id``
    changes, and defaults to a 12.0-second cooldown to prevent equip/unequip
    thrashing across rapid observation ticks.
    """

    def __init__(self, cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS) -> None:
        if not _valid_num(cooldown_seconds) or float(cooldown_seconds) < 0.0:
            raise ValueError("cooldown_seconds must be a finite non-negative number")
        self._lock = threading.Lock()
        self._cooldown_seconds: float = float(cooldown_seconds)
        self._world_id: Any = _UNSET
        self._last_fired: dict[tuple[Any, str, str], float] = {}

    @property
    def cooldown_seconds(self) -> float:
        return self._cooldown_seconds

    @property
    def world_id(self) -> Any:
        with self._lock:
            return None if self._world_id is _UNSET else self._world_id

    def _sync_world_locked(self, world_id: Any) -> None:
        if self._world_id is not _UNSET and world_id != self._world_id:
            self._last_fired.clear()
        self._world_id = world_id

    def _resolve_now(self, now: float | None) -> float:
        if now is not None and _valid_num(now):
            return float(now)
        return time.monotonic()

    def is_on_cooldown(
        self,
        world_id: Any,
        slot: str,
        reason: str,
        *,
        now: float | None = None,
        cooldown_seconds: float | None = None,
    ) -> bool:
        ts = self._resolve_now(now)
        cd = (
            float(cooldown_seconds)
            if cooldown_seconds is not None and _valid_num(cooldown_seconds)
            else self._cooldown_seconds
        )
        key = (world_id, str(slot), str(reason))
        with self._lock:
            self._sync_world_locked(world_id)
            last_ts = self._last_fired.get(key)
            if last_ts is None:
                return False
            elapsed = ts - last_ts
            if elapsed < 0.0:
                # Clock moved backwards (e.g. deterministic test clock reset)
                self._last_fired.pop(key, None)
                return False
            return elapsed < cd

    def record(
        self,
        world_id: Any,
        slot: str,
        reason: str,
        *,
        now: float | None = None,
    ) -> None:
        ts = self._resolve_now(now)
        key = (world_id, str(slot), str(reason))
        with self._lock:
            self._sync_world_locked(world_id)
            self._last_fired[key] = ts

    def allow_and_record(
        self,
        world_id: Any,
        slot: str,
        reason: str,
        *,
        now: float | None = None,
        cooldown_seconds: float | None = None,
    ) -> bool:
        """Atomically check cooldown and record trigger if allowed."""
        ts = self._resolve_now(now)
        cd = (
            float(cooldown_seconds)
            if cooldown_seconds is not None and _valid_num(cooldown_seconds)
            else self._cooldown_seconds
        )
        key = (world_id, str(slot), str(reason))
        with self._lock:
            self._sync_world_locked(world_id)
            last_ts = self._last_fired.get(key)
            if last_ts is not None:
                elapsed = ts - last_ts
                if 0.0 <= elapsed < cd:
                    return False
            self._last_fired[key] = ts
            return True

    def reset(self) -> None:
        with self._lock:
            self._last_fired.clear()
            self._world_id = _UNSET


# ---- Internal Domain Evaluators ----


def _has_combat_threat(obs_map: dict[str, Any]) -> bool:
    for raw in _as_list(obs_map.get("enemies")):
        enemy = _as_map(raw)
        if enemy.get("targeting_buddy") is True or enemy.get("targeting_me") is True:
            return True
        if enemy.get("hostile") is True:
            dist = enemy.get("distance")
            if _valid_num(dist) and float(dist) <= COMBAT_HOSTILE_DISTANCE:
                return True
    return False


def _has_usable_head_armor(head_inst: dict[str, Any] | None) -> bool:
    if not _inst_usable(head_inst):
        return False
    assert head_inst is not None
    if head_inst["prefab"] in KNOWN_HEAD_ARMOR:
        return True
    armor = head_inst.get("armor")
    return _valid_num(armor) and float(armor) > 0.0


def _has_usable_body_armor(body_inst: dict[str, Any] | None) -> bool:
    if not _inst_usable(body_inst):
        return False
    assert body_inst is not None
    if body_inst["prefab"] in KNOWN_BODY_ARMOR:
        return True
    armor = body_inst.get("armor")
    return _valid_num(armor) and float(armor) > 0.0


def _has_usable_weapon(hands_inst: dict[str, Any] | None) -> bool:
    if not _inst_usable(hands_inst):
        return False
    assert hands_inst is not None
    if hands_inst["prefab"] in WEAPON_SET:
        return True
    dmg = hands_inst.get("damage")
    return _valid_num(dmg) and float(dmg) >= 30.0


def _current_winter_insulation(
    obs_map: dict[str, Any],
    current_slots: dict[str, dict[str, Any] | None],
) -> float:
    thermal = _as_map(obs_map.get("thermal"))
    raw_ins = thermal.get("winter_insulation")
    if _valid_num(raw_ins):
        return max(0.0, float(raw_ins))

    total = 0.0
    for slot in SLOTS:
        inst = current_slots[slot]
        if not _inst_usable(inst):
            continue
        assert inst is not None
        if (
            inst.get("insulation_type") == "winter"
            and _valid_num(inst.get("insulation"))
            and float(inst["insulation"]) > 0.0
        ):
            total += float(inst["insulation"])
        elif inst["prefab"] in DEFAULT_WINTER_INSULATION:
            total += DEFAULT_WINTER_INSULATION[inst["prefab"]]
    return total


def _current_waterproof(
    obs_map: dict[str, Any],
    current_slots: dict[str, dict[str, Any] | None],
) -> float:
    thermal = _as_map(obs_map.get("thermal"))
    raw_wp = thermal.get("waterproof")
    if _valid_num(raw_wp):
        norm = _normalize_ratio(raw_wp)
        return norm if norm is not None else 0.0

    total = 0.0
    for slot in SLOTS:
        inst = current_slots[slot]
        if not _inst_usable(inst):
            continue
        assert inst is not None
        wp = inst.get("waterproof")
        if _valid_num(wp) and float(wp) > 0.0:
            total += float(wp)
        elif inst["prefab"] in DEFAULT_WATERPROOF:
            total += DEFAULT_WATERPROOF[inst["prefab"]]
    return min(1.0, round(total, 4))


def _is_winter_insulating_hat(head_inst: dict[str, Any] | None) -> bool:
    if head_inst is None:
        return False
    if head_inst["prefab"] in WINTER_INSULATING_HATS:
        return True
    return bool(
        head_inst.get("insulation_type") == "winter"
        and _valid_num(head_inst.get("insulation"))
        and float(head_inst["insulation"]) > 0.0
    )


def _health_ratio(buddy: dict[str, Any]) -> float | None:
    hp = buddy.get("health")
    hp_max = buddy.get("health_max")
    if _valid_num(hp) and _valid_num(hp_max) and float(hp_max) > 0.0:
        return max(0.0, min(1.0, float(hp) / float(hp_max)))
    return None


def _make_reflex(
    *,
    reason: str,
    priority: int,
    action_type: str,
    prefab: str,
    explanation_zh: str,
    slot: str,
    replaced_prefab: str | None = None,
    backpack_drop_warning: bool = False,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "slot": slot,
        "replaced_prefab": replaced_prefab,
        "backpack_drop_warning": backpack_drop_warning,
    }
    if backpack_drop_warning and replaced_prefab:
        metadata["dropped_backpack"] = replaced_prefab
    return {
        "reason": reason,
        "priority": priority,
        "action": {"type": action_type, "prefab": prefab},
        "explanation_zh": explanation_zh,
        "metadata": metadata,
    }


def _evaluate_candidate_reflex(obs_map: dict[str, Any]) -> dict[str, Any] | None:
    # ---- Strict Eligibility & Capability Guards ----
    if obs_map.get("is_self") is True:
        return None
    if obs_map.get("bound") is not True:
        return None

    buddy = obs_map.get("buddy")
    if not isinstance(buddy, dict) or not buddy:
        return None
    if buddy.get("dead") is True or buddy.get("is_self") is True:
        return None

    raw_caps = obs_map.get("capabilities")
    if not isinstance(raw_caps, (list, tuple, set, frozenset)):
        return None
    caps = {c for c in raw_caps if isinstance(c, str)}
    can_equip_cap = "equip" in caps
    can_unequip_cap = "unequip" in caps
    if not (can_equip_cap or can_unequip_cap):
        return None

    by_prefab, current_slots = _collect_gear(obs_map)
    head_inst = current_slots["head"]
    body_inst = current_slots["body"]
    hands_inst = current_slots["hands"]

    current_head = head_inst["prefab"] if head_inst is not None else None
    current_body = body_inst["prefab"] if body_inst is not None else None
    current_hands = hands_inst["prefab"] if hands_inst is not None else None

    hand_light_locked = is_darkness_light_locked(obs_map)
    head_light_locked = is_head_light_locked(obs_map)

    # =========================================================================
    # Priority 1 — Combat Armor & Weapon Protection
    # =========================================================================
    if _has_combat_threat(obs_map) and can_equip_cap:
        has_head_armor = _has_usable_head_armor(head_inst)
        has_body_armor = _has_usable_body_armor(body_inst)

        # 1a. Head armor (respecting head-light lock in dark night)
        if not has_head_armor and not head_light_locked:
            best_head = _pick_best_carried(HEAD_ARMOR_PRIORITY, by_prefab)
            if best_head is not None:
                return _make_reflex(
                    reason="combat_head_armor",
                    priority=1,
                    action_type="equip",
                    prefab=best_head,
                    explanation_zh=f"遭遇近身敌对威胁，立即装备头部护甲 {best_head} 保命",
                    slot="head",
                    replaced_prefab=current_head,
                )

        # 1b. Body armor (with backpack drop guard & survival priority)
        if not has_body_armor:
            best_body = _pick_best_carried(BODY_ARMOR_PRIORITY, by_prefab)
            if best_body is not None:
                wearing_pack = current_body in STORAGE_PACK_SET and _inst_usable(body_inst)
                hp_ratio = _health_ratio(buddy)
                low_hp = hp_ratio is not None and hp_ratio <= BODY_ARMOR_SURVIVAL_HP_RATIO
                if (not wearing_pack) or low_hp or (not has_head_armor):
                    if wearing_pack:
                        note = (
                            f"遭遇敌对威胁且急需护甲保命，立即装备护甲 {best_body}"
                            f"（注意：将卸下背包 {current_body}）"
                        )
                    else:
                        note = f"遭遇近身敌对威胁，立即装备身体护甲 {best_body} 保命"
                    return _make_reflex(
                        reason="combat_body_armor",
                        priority=1,
                        action_type="equip",
                        prefab=best_body,
                        explanation_zh=note,
                        slot="body",
                        replaced_prefab=current_body,
                        backpack_drop_warning=wearing_pack,
                    )

        # 1c. Combat weapon (strictly blocked if handheld night-light locked)
        if (not hand_light_locked) and (not _has_usable_weapon(hands_inst)):
            best_weapon = _pick_best_carried(WEAPON_PRIORITY, by_prefab)
            if best_weapon is not None:
                return _make_reflex(
                    reason="combat_weapon",
                    priority=1,
                    action_type="equip",
                    prefab=best_weapon,
                    explanation_zh=f"遭遇近身敌对威胁，立即切换武器 {best_weapon} 自卫",
                    slot="hands",
                    replaced_prefab=current_hands,
                )

    # =========================================================================
    # Priority 2 — Severe Cold / Freezing
    # =========================================================================
    raw_temp = buddy.get("temperature")
    temp = float(raw_temp) if _valid_num(raw_temp) else None
    is_cold_emergency = bool(
        buddy.get("freezing") is True
        or (temp is not None and temp <= COLD_TEMP_THRESHOLD)
    )
    if is_cold_emergency and can_equip_cap:
        winter_ins = _current_winter_insulation(obs_map, current_slots)

        # 2a. Warm hat if winter insulation < 120 (respecting head-light lock)
        if winter_ins < WINTER_INSULATION_ADEQUATE and not head_light_locked:
            best_warm_hat = _pick_best_carried(WARM_HAT_PRIORITY, by_prefab)
            if best_warm_hat is not None:
                cur_rank = (
                    WARM_HAT_RANK.get(current_head)
                    if (current_head is not None and _inst_usable(head_inst))
                    else None
                )
                best_rank = WARM_HAT_RANK[best_warm_hat]
                if cur_rank is None or best_rank < cur_rank:
                    return _make_reflex(
                        reason="cold_warm_hat",
                        priority=2,
                        action_type="equip",
                        prefab=best_warm_hat,
                        explanation_zh=f"体温过低/结冰风险，立即戴上保暖帽 {best_warm_hat} 防寒",
                        slot="head",
                        replaced_prefab=current_head,
                    )

        # 2b. Winter vest if body slot is free of armor/vest
        body_has_armor = _has_usable_body_armor(body_inst)
        body_has_vest = bool(
            current_body in WARM_VEST_SET and _inst_usable(body_inst)
        )
        if not body_has_armor and not body_has_vest:
            best_vest = _pick_best_carried(WARM_VEST_PRIORITY, by_prefab)
            if best_vest is not None:
                wearing_pack = current_body in STORAGE_PACK_SET and _inst_usable(body_inst)
                if (not wearing_pack) or (winter_ins < WINTER_INSULATION_ADEQUATE):
                    note = (
                        f"严重受寒且保暖不足，立即穿上冬衣 {best_vest}"
                        f"（注意：将卸下背包 {current_body}）"
                        if wearing_pack
                        else f"体温过低/结冰风险，立即穿上冬衣 {best_vest} 防寒"
                    )
                    return _make_reflex(
                        reason="cold_warm_vest",
                        priority=2,
                        action_type="equip",
                        prefab=best_vest,
                        explanation_zh=note,
                        slot="body",
                        replaced_prefab=current_body,
                        backpack_drop_warning=wearing_pack,
                    )

    # =========================================================================
    # Priority 3 — Overheating
    # =========================================================================
    is_overheating = bool(
        buddy.get("overheating") is True
        or (temp is not None and temp >= OVERHEAT_TEMP_THRESHOLD)
    )
    if is_overheating:
        # 3a. Direct swap to best cooling hat (preferred over bare unequip)
        if can_equip_cap and not head_light_locked:
            best_cool_head = _pick_best_carried(COOLING_HEAD_PRIORITY, by_prefab)
            if best_cool_head is not None:
                cur_rank = (
                    COOLING_HEAD_RANK.get(current_head)
                    if (current_head is not None and _inst_usable(head_inst))
                    else None
                )
                best_rank = COOLING_HEAD_RANK[best_cool_head]
                if cur_rank is None or best_rank < cur_rank:
                    return _make_reflex(
                        reason="overheating_cooling_hat",
                        priority=3,
                        action_type="equip",
                        prefab=best_cool_head,
                        explanation_zh=f"体温过高/中暑风险，立即换上防暑头饰 {best_cool_head} 降温",
                        slot="head",
                        replaced_prefab=current_head,
                    )

        # 3b. Unequip winter-insulating hat if no cooling hat was available to swap directly
        if (
            can_unequip_cap
            and head_inst is not None
            and _is_winter_insulating_hat(head_inst)
            and head_inst.get("can_unequip", True) is not False
        ):
            return _make_reflex(
                reason="overheating_unequip_winter_hat",
                priority=3,
                action_type="unequip",
                prefab=head_inst["prefab"],
                explanation_zh=f"体温过高/中暑风险，立即脱下保暖帽 {head_inst['prefab']} 防止加速过热",
                slot="head",
                replaced_prefab=head_inst["prefab"],
            )

        # 3c. Equip cooling umbrella/parasol in hands (STRICTLY blocked if night-light locked!)
        if can_equip_cap and not hand_light_locked:
            best_cool_hand = _pick_best_carried(COOLING_HAND_PRIORITY, by_prefab)
            if best_cool_hand is not None:
                cur_rank = (
                    COOLING_HAND_RANK.get(current_hands)
                    if (current_hands is not None and _inst_usable(hands_inst))
                    else None
                )
                best_rank = COOLING_HAND_RANK[best_cool_hand]
                if cur_rank is None or best_rank < cur_rank:
                    return _make_reflex(
                        reason="overheating_cooling_hand",
                        priority=3,
                        action_type="equip",
                        prefab=best_cool_hand,
                        explanation_zh=f"体温过高/中暑风险，立即撑起 {best_cool_hand} 遮阳降温",
                        slot="hands",
                        replaced_prefab=current_hands,
                    )

    # =========================================================================
    # Priority 4 — Heavy Rain / Soaking Wet
    # =========================================================================
    world = _as_map(obs_map.get("world"))
    israining = bool(
        world.get("israining") is True
        or world.get("is_raining") is True
        or obs_map.get("israining") is True
    )
    raw_moisture = buddy.get("moisture")
    if not _valid_num(raw_moisture):
        raw_moisture = buddy.get("wetness")
    moisture = float(raw_moisture) if _valid_num(raw_moisture) else None

    is_rain_emergency = bool(
        moisture is not None
        and (
            (israining and moisture >= RAIN_MOISTURE_THRESHOLD)
            or moisture >= SOAKING_MOISTURE_THRESHOLD
        )
    )
    if is_rain_emergency and can_equip_cap:
        waterproof = _current_waterproof(obs_map, current_slots)
        if waterproof < WATERPROOF_ADEQUATE:
            for prefab in WATERPROOF_GEAR_PRIORITY:
                if not _has_carried_equippable(prefab, by_prefab):
                    continue
                target_slot = PREFAB_TO_SLOT.get(prefab, "head")
                if target_slot == "head":
                    if head_light_locked:
                        continue
                    if current_head == prefab and _inst_usable(head_inst):
                        continue
                    return _make_reflex(
                        reason="rain_waterproof_gear",
                        priority=4,
                        action_type="equip",
                        prefab=prefab,
                        explanation_zh=f"暴雨/潮湿风险（潮湿度 {moisture:.0f}%），立即装备防雨头饰 {prefab}",
                        slot="head",
                        replaced_prefab=current_head,
                    )
                if target_slot == "body":
                    if _has_usable_body_armor(body_inst):
                        continue
                    if current_body == prefab and _inst_usable(body_inst):
                        continue
                    wearing_pack = current_body in STORAGE_PACK_SET and _inst_usable(body_inst)
                    note = (
                        f"暴雨/潮湿风险（潮湿度 {moisture:.0f}%），立即穿上雨衣 {prefab}"
                        f"（注意：将卸下背包 {current_body}）"
                        if wearing_pack
                        else f"暴雨/潮湿风险（潮湿度 {moisture:.0f}%），立即穿上雨衣 {prefab}"
                    )
                    return _make_reflex(
                        reason="rain_waterproof_gear",
                        priority=4,
                        action_type="equip",
                        prefab=prefab,
                        explanation_zh=note,
                        slot="body",
                        replaced_prefab=current_body,
                        backpack_drop_warning=wearing_pack,
                    )
                if target_slot == "hands":
                    # Ironclad Night-Light Lock strictly blocks hand umbrellas!
                    if hand_light_locked:
                        continue
                    if current_hands == prefab and _inst_usable(hands_inst):
                        continue
                    return _make_reflex(
                        reason="rain_waterproof_gear",
                        priority=4,
                        action_type="equip",
                        prefab=prefab,
                        explanation_zh=f"暴雨/潮湿风险（潮湿度 {moisture:.0f}%），立即撑起 {prefab} 防雨",
                        slot="hands",
                        replaced_prefab=current_hands,
                    )

    return None


def evaluate_survival_reflex(
    obs: Any,
    *,
    cooldown_tracker: ReflexCooldownTracker | None = None,
    now: float | None = None,
    slot: str = "buddy1",
) -> dict[str, Any] | None:
    """Evaluate immediate zero-LLM survival reflexes for one companion observation.

    Pure, deterministic, zero-I/O, zero-network, zero-mutation on ``obs``.
    Returns ``None`` when safe, ineligible, missing capability, or on cooldown;
    otherwise returns::

        {
            "reason": str,
            "priority": int,
            "action": {"type": "equip" | "unequip", "prefab": str},
            "explanation_zh": str,
            "metadata": {...},
        }
    """
    if not isinstance(obs, dict):
        return None

    result = _evaluate_candidate_reflex(obs)
    if result is None:
        return None

    if cooldown_tracker is not None:
        world = _as_map(obs.get("world"))
        world_id = world.get("world_id")
        if not cooldown_tracker.allow_and_record(
            world_id, slot, result["reason"], now=now
        ):
            return None

    return result
