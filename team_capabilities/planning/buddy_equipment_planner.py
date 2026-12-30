"""Scenario-based DST equipment planner, durability alerts, and safety guards.

Pure, deterministic, zero-I/O, zero-mutation policy helper for DST-Buddy.

Protects against classic fatal Don't Starve Together equipment mistakes:
- Unequipping an active hand light at night without firepit / full moon / head light
  (Charlie death) -> Ironclad Night-Light Lock.
- Wearing winter warmth gear (e.g. beefalohat / winterhat) during summer heat ->
  unequip warning + cooling swap.
- Entering combat without armor or weapon, or silently dropping a backpack when
  swapping to body armor -> backpack_drop_warning.
- Letting critical gear break silently -> durability_warnings (< 20%, critical < 10%)
  and automatic exclusion of broken (0% / usable=False) items.
"""
from __future__ import annotations

from collections import Counter
import math
import re
from typing import Any

KEY_RE = re.compile(r"[a-z0-9_]{1,64}")

SLOTS: tuple[str, ...] = ("hands", "head", "body")

# ---- DST Item Knowledge (priority order: best first within each category) ----

HAND_LIGHTS: tuple[str, ...] = ("lantern", "torch")
HEAD_LIGHTS: tuple[str, ...] = ("minerhat", "molehat")
ALL_LIGHTS: frozenset[str] = frozenset(HAND_LIGHTS + HEAD_LIGHTS)

WEAPONS: tuple[str, ...] = (
    "darksword",
    "hambat",
    "tentaclespike",
    "batbat",
    "spear_wathgrithr",
    "spear",
)

TASK_TOOLS: dict[str, tuple[str, ...]] = {
    "chop": ("goldenaxe", "axe"),
    "mine": ("goldenpickaxe", "pickaxe"),
    "dig": ("goldenshovel", "shovel"),
    "hammer": ("hammer",),
    "farm_till": ("golden_farm_hoe", "farm_hoe"),
    "farm_water": ("premiumwateringcan", "wateringcan"),
}

TASK_ALIASES: dict[str, str] = {
    "chop": "chop",
    "chopping": "chop",
    "mine": "mine",
    "mining": "mine",
    "dig": "dig",
    "digging": "dig",
    "farm_level": "dig",
    "farm_weed": "dig",
    "hammer": "hammer",
    "hammering": "hammer",
    "farm_till": "farm_till",
    "till": "farm_till",
    "hoe": "farm_till",
    "farm_water": "farm_water",
    "water": "farm_water",
    "watering": "farm_water",
}

HEAD_ARMOR: tuple[str, ...] = (
    "ruinshat",
    "wathgrithrhat",
    "footballhat",
    "beehat",
)

BODY_ARMOR: tuple[str, ...] = (
    "armormarble",
    "armordragonfly",
    "armorwood",
    "armorgrass",
)

STORAGE_PACKS: tuple[str, ...] = (
    "krampus_sack",
    "backpack",
    "piggyback",
)
STORAGE_PACK_SET: frozenset[str] = frozenset(STORAGE_PACKS)

# Seasonal & weather gear (by slot, best first)
WINTER_WARMTH_HEAD: tuple[str, ...] = (
    "beefalohat",
    "winterhat",
    "walrushat",
    "earmuffshat",
)
WINTER_WARMTH_BODY: tuple[str, ...] = (
    "hibearnation_vest",
    "trunkvest_winter",
)
WINTER_WARMTH_GEAR: frozenset[str] = frozenset(WINTER_WARMTH_HEAD + WINTER_WARMTH_BODY)

SPRING_RAIN_HEAD: tuple[str, ...] = (
    "eyebrella",
    "rainhat",
    "footballhat",
    "strawhat",
)
SPRING_RAIN_HANDS: tuple[str, ...] = ("umbrella",)
SPRING_RAIN_BODY: tuple[str, ...] = ("raincoat",)

SUMMER_COOL_HEAD: tuple[str, ...] = (
    "eyebrella",
    "icehat",
    "strawhat",
)
SUMMER_COOL_HANDS: tuple[str, ...] = ("umbrella",)
SUMMER_COOL_BODY: tuple[str, ...] = ("floralshirt",)

SANITY_AURA_HEAD: tuple[str, ...] = (
    "walrushat",
    "tophat",
    "flowerhat",
    "garland",
)

PERISHABLE_EQUIPMENT: frozenset[str] = frozenset(("hambat", "icehat", "flowerhat", "garland"))

# Thresholds
DURABILITY_WARNING_THRESHOLD: float = 0.20
DURABILITY_CRITICAL_THRESHOLD: float = 0.10
SUMMER_HEAT_TEMP_THRESHOLD: float = 58.0
SUMMER_MILD_TEMP_THRESHOLD: float = 40.0
WINTER_COLD_TEMP_THRESHOLD: float = 18.0
WINTER_FREEZE_TEMP_THRESHOLD: float = 10.0
WINTER_MILD_TEMP_THRESHOLD: float = 30.0
RAIN_MOISTURE_THRESHOLD: float = 35.0
RAIN_ACTIVE_MOISTURE_THRESHOLD: float = 15.0
LOW_SANITY_RATIO_THRESHOLD: float = 0.45

# Canonical slot mapping for all known equipment prefabs
PREFAB_TO_SLOT: dict[str, str] = {}
for _p in (
    HAND_LIGHTS
    + WEAPONS
    + SPRING_RAIN_HANDS
    + SUMMER_COOL_HANDS
    + tuple(p for tools in TASK_TOOLS.values() for p in tools)
):
    PREFAB_TO_SLOT[_p] = "hands"
for _p in (
    HEAD_LIGHTS
    + HEAD_ARMOR
    + WINTER_WARMTH_HEAD
    + SPRING_RAIN_HEAD
    + SUMMER_COOL_HEAD
    + SANITY_AURA_HEAD
):
    PREFAB_TO_SLOT[_p] = "head"
for _p in (
    BODY_ARMOR
    + STORAGE_PACKS
    + WINTER_WARMTH_BODY
    + SPRING_RAIN_BODY
    + SUMMER_COOL_BODY
):
    PREFAB_TO_SLOT[_p] = "body"


# ---- Pure Normalization Helpers (aligned with buddy_sanitation.py) ----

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
    return isinstance(value, str) and bool(KEY_RE.fullmatch(value))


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
    """Normalize a 0..1 or 0..100 numeric ratio into [0.0, 1.0], or None."""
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


def _extract_durability(entry: Any, prefab: str | None = None) -> tuple[float | None, bool, bool]:
    """Extract normalized durability (0..1), usability flag, and low_durability flag."""
    row = _as_map(entry)
    usable = row.get("usable")
    usable_flag = False if usable is False else True

    dur: float | None = None
    for key in ("durability", "percent", "fuel_percent", "condition", "finiteuses"):
        if key in row and _valid_num(row[key]):
            dur = _normalize_ratio(row[key])
            break

    if dur is None and "uses" in row and _valid_num(row["uses"]):
        uses = float(row["uses"])
        max_uses = row.get("max_uses")
        if _valid_num(max_uses) and float(max_uses) > 0:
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

    low_flag = bool(row.get("low_durability") is True)
    return dur, usable_flag, low_flag


def _collect_inventory_and_equipment(obs: Any) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any] | None]]:
    """Collect all verified carried & equipped gear instances without double-counting.

    Supports both:
    - Standard DST-Buddy ``obs["equipment"]`` list of item dicts + ``obs["buddy"]["inventory"]`` counts dict.
    - Simplified slot-keyed ``obs["equipment"]`` dict (``{"hands": "torch"}`` or ``{"hands": {"prefab": ...}}``)
      and list-based ``obs["buddy"]["inventory"]``.
    """
    obs_map = _as_map(obs)
    buddy = _as_map(obs_map.get("buddy"))

    # 1. Parse inventory counts & optional rich item records from buddy["inventory"]
    inv_counts: Counter[str] = Counter()
    extra_inv_records: list[dict[str, Any]] = []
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
                    extra_inv_records.append(entry)

    # 2. Parse equipment entries (list or slot-keyed dict)
    raw_equipment = obs_map.get("equipment")
    if raw_equipment is None:
        raw_equipment = buddy.get("equipment")

    by_prefab: dict[str, list[dict[str, Any]]] = {}
    seen_guids: set[int] = set()
    current_slot_inst: dict[str, dict[str, Any] | None] = {s: None for s in SLOTS}

    def _register_instance(
        prefab: str,
        *,
        slot: str | None,
        equipped: bool,
        guid: int | None,
        dur: float | None,
        usable: bool,
        low_flag: bool,
    ) -> None:
        inst = {
            "prefab": prefab,
            "slot": slot or PREFAB_TO_SLOT.get(prefab),
            "guid": guid,
            "equipped": equipped,
            "durability": dur,
            "usable": usable,
            "low_durability": low_flag,
        }
        by_prefab.setdefault(prefab, []).append(inst)
        if equipped and inst["slot"] in current_slot_inst:
            prev = current_slot_inst[inst["slot"]]
            # Prefer usable instance if duplicate malformed slot entries exist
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
            dur, usable, low_flag = _extract_durability(row, prefab=prefab)
            slot = _normalize_slot(row.get("slot"), prefab=prefab)
            _register_instance(
                prefab,
                slot=slot,
                equipped=bool(row.get("equipped") is True),
                guid=valid_g,
                dur=dur,
                usable=usable,
                low_flag=low_flag,
            )
    elif isinstance(raw_equipment, dict):
        for raw_slot, val in raw_equipment.items():
            norm_slot = _normalize_slot(raw_slot)
            if _valid_prefab(val):
                _register_instance(
                    val,
                    slot=norm_slot,
                    equipped=True,
                    guid=None,
                    dur=None,
                    usable=True,
                    low_flag=False,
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
                dur, usable, low_flag = _extract_durability(val, prefab=prefab)
                slot = _normalize_slot(val.get("slot"), prefab=prefab) or norm_slot
                equipped = False if val.get("equipped") is False else True
                _register_instance(
                    prefab,
                    slot=slot,
                    equipped=equipped,
                    guid=valid_g,
                    dur=dur,
                    usable=usable,
                    low_flag=low_flag,
                )

    # 3. Enrich from buddy["items"] and list-based inventory metadata
    for raw in _as_list(buddy.get("items")) + extra_inv_records:
        row = _as_map(raw)
        prefab = row.get("prefab")
        if not _valid_prefab(prefab):
            continue
        guid = row.get("guid")
        valid_g = guid if _valid_guid(guid) else None
        if valid_g is not None and valid_g in seen_guids:
            continue
        dur, usable, low_flag = _extract_durability(row, prefab=prefab)
        if dur is not None or usable is False or low_flag or valid_g is not None:
            if valid_g is not None:
                seen_guids.add(valid_g)
            slot = _normalize_slot(row.get("slot"), prefab=prefab)
            _register_instance(
                prefab,
                slot=slot,
                equipped=bool(row.get("equipped") is True),
                guid=valid_g,
                dur=dur,
                usable=usable,
                low_flag=low_flag,
            )

    # 4. Reconcile remaining inventory counts (same max(inv_count, len) rule as buddy_sanitation)
    for prefab, count in inv_counts.items():
        existing = by_prefab.get(prefab, [])
        missing = max(0, count - len(existing))
        for _ in range(missing):
            _register_instance(
                prefab,
                slot=PREFAB_TO_SLOT.get(prefab),
                equipped=False,
                guid=None,
                dur=None,
                usable=True,
                low_flag=False,
            )

    return by_prefab, current_slot_inst


def _extract_sanity_ratio(obs_map: dict[str, Any]) -> float | None:
    buddy = _as_map(obs_map.get("buddy"))
    vitals = _as_map(_as_map(obs_map.get("player")).get("vitals"))

    for container in (buddy, vitals):
        for key in ("sanity_ratio", "sanity_percent"):
            if key in container and _valid_num(container[key]):
                return _normalize_ratio(container[key])
        san = container.get("sanity")
        san_max = container.get("sanity_max")
        if _valid_num(san):
            if _valid_num(san_max) and float(san_max) > 0.0:
                return round(max(0.0, min(1.0, float(san) / float(san_max))), 4)
            return _normalize_ratio(san)
    return None


def _detect_hostile_combat(obs_map: dict[str, Any], threat_active: bool) -> bool:
    if bool(threat_active):
        return True
    buddy = _as_map(obs_map.get("buddy"))
    if (
        buddy.get("in_combat") is True
        or buddy.get("under_attack") is True
        or buddy.get("targeted_by_hostile") is True
    ):
        return True

    for list_key in ("threats", "hostiles", "enemies", "entities", "nearby_entities"):
        for raw in _as_list(obs_map.get(list_key)):
            row = _as_map(raw)
            if (
                row.get("targeting_buddy") is True
                or row.get("targeting_me") is True
                or _clean_lower(row.get("target")) in ("buddy", "self", "me")
            ):
                return True
            if list_key == "threats" and _clean_lower(row.get("kind")) == "hostile":
                if row.get("targeting_buddy") is not False:
                    return True
    return False


def _extract_environment(
    obs_map: dict[str, Any],
    *,
    season: str | None,
    nearby_firepit: bool,
    moisture: float | None,
    temperature: float | None,
) -> dict[str, Any]:
    world = _as_map(obs_map.get("world"))
    buddy = _as_map(obs_map.get("buddy"))
    vitals = _as_map(_as_map(obs_map.get("player")).get("vitals"))

    phase = _clean_lower(world.get("phase") or obs_map.get("phase"))
    raw_moon = _clean_lower(world.get("moon_phase") or obs_map.get("moon_phase"))
    if raw_moon in ("full", "full_moon", "fullmoon"):
        moon_phase = "full"
    else:
        moon_phase = raw_moon

    resolved_season = _clean_lower(season) or _clean_lower(world.get("season") or obs_map.get("season"))

    resolved_temp: float | None = None
    if _valid_num(temperature):
        resolved_temp = float(temperature)
    elif _valid_num(buddy.get("temperature")):
        resolved_temp = float(buddy["temperature"])
    elif _valid_num(vitals.get("temperature")):
        resolved_temp = float(vitals["temperature"])

    resolved_moisture: float | None = None
    if _valid_num(moisture):
        resolved_moisture = float(moisture)
    elif _valid_num(buddy.get("moisture")):
        resolved_moisture = float(buddy["moisture"])
    elif _valid_num(vitals.get("moisture")):
        resolved_moisture = float(vitals["moisture"])

    overheating = bool(buddy.get("overheating") is True or vitals.get("overheating") is True)
    freezing = bool(buddy.get("freezing") is True or vitals.get("freezing") is True)
    israining = bool(world.get("israining") is True or obs_map.get("israining") is True)
    has_firepit = bool(nearby_firepit) or (obs_map.get("nearby_firepit") is True)

    return {
        "phase": phase,
        "moon_phase": moon_phase,
        "season": resolved_season,
        "temperature": resolved_temp,
        "moisture": resolved_moisture,
        "overheating": overheating,
        "freezing": freezing,
        "israining": israining,
        "nearby_firepit": has_firepit,
        "sanity_ratio": _extract_sanity_ratio(obs_map),
    }


def _instance_usable(inst: dict[str, Any]) -> bool:
    if not inst.get("usable", True):
        return False
    dur = inst.get("durability")
    if dur is not None and dur <= 0.0:
        return False
    return True


def _pick_best_usable(
    candidates: tuple[str, ...],
    by_prefab: dict[str, list[dict[str, Any]]],
    *,
    exclude: frozenset[str] = frozenset(),
) -> str | None:
    """Return the highest-priority candidate prefab that buddy owns in a usable copy."""
    for prefab in candidates:
        if prefab in exclude:
            continue
        instances = by_prefab.get(prefab)
        if not instances:
            continue
        if any(_instance_usable(inst) for inst in instances):
            return prefab
    return None


def _pick_best_unequipped_instance(
    prefab: str,
    by_prefab: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    """Pick the best usable unequipped instance of a prefab (highest durability first)."""
    candidates = [
        inst for inst in by_prefab.get(prefab, [])
        if (not inst.get("equipped")) and _instance_usable(inst)
    ]
    if not candidates:
        return None
    # Prefer highest known durability; treat unknown durability as 0.99 (slightly below explicit 1.0)
    return max(
        candidates,
        key=lambda inst: (
            1.0 if inst["durability"] is None else float(inst["durability"]),
            1 if inst["guid"] is not None else 0,
        ),
    )


def _compute_durability_warnings(
    by_prefab: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Collect warnings for all owned/equipped items with known durability < 20%."""
    warnings: list[dict[str, Any]] = []
    for prefab, instances in by_prefab.items():
        for inst in instances:
            dur = inst.get("durability")
            if dur is None:
                continue
            if dur < DURABILITY_WARNING_THRESHOLD:
                is_critical = dur < DURABILITY_CRITICAL_THRESHOLD
                warnings.append({
                    "prefab": prefab,
                    "slot": inst.get("slot"),
                    "guid": inst.get("guid"),
                    "equipped": bool(inst.get("equipped")),
                    "durability": dur,
                    "percent": round(dur * 100.0, 1),
                    "severity": "critical" if is_critical else "warning",
                    "critical": is_critical,
                    "usable": _instance_usable(inst),
                })

    warnings.sort(
        key=lambda w: (
            0 if w["critical"] else 1,
            0 if w["equipped"] else 1,
            w["durability"],
            w["prefab"],
        )
    )
    return warnings


# ---- Core Public API ----

def evaluate_equipment(
    obs: Any,
    *,
    season: str | None = None,
    threat_active: bool = False,
    working_task: str | None = None,
    nearby_firepit: bool = False,
    moisture: float | None = None,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Evaluate desired DST equipment per slot with safety locks and warnings.

    Pure, deterministic, zero-I/O, zero-mutation. Reads ONLY verified carried and
    equipped items from ``obs["equipment"]`` and ``obs["buddy"]["inventory"]``.
    """
    obs_map = _as_map(obs)
    by_prefab, current_slot_inst = _collect_inventory_and_equipment(obs_map)
    env = _extract_environment(
        obs_map,
        season=season,
        nearby_firepit=nearby_firepit,
        moisture=moisture,
        temperature=temperature,
    )
    combat_active = _detect_hostile_combat(obs_map, threat_active)
    task_key = TASK_ALIASES.get(_clean_lower(working_task), "")

    current_slots: dict[str, str | None] = {
        slot: (inst["prefab"] if inst is not None else None)
        for slot, inst in current_slot_inst.items()
    }
    current_usable: dict[str, bool] = {
        slot: (inst is not None and _instance_usable(inst))
        for slot, inst in current_slot_inst.items()
    }

    # Start by preserving currently equipped usable items (never keep broken ones as desired)
    desired_slots: dict[str, str | None] = {
        slot: (current_slots[slot] if current_usable[slot] else None)
        for slot in SLOTS
    }
    slot_locked: dict[str, bool] = {slot: False for slot in SLOTS}
    slot_reason: dict[str, str | None] = {slot: None for slot in SLOTS}

    night_light_locked = False
    darkness_no_light = False
    unequip_warnings: list[dict[str, Any]] = []

    def _assign(slot: str, prefab: str, reason: str, *, lock: bool = True) -> None:
        desired_slots[slot] = prefab
        slot_reason[slot] = reason
        if lock:
            slot_locked[slot] = True

    # ---- Environmental hazard classification ----
    temp = env["temperature"]
    moist = env["moisture"]
    eff_season = env["season"]

    heat_hazard = bool(
        env["overheating"]
        or (temp is not None and temp >= SUMMER_HEAT_TEMP_THRESHOLD)
    )
    summer_cooling_needed = bool(
        heat_hazard
        or (eff_season == "summer" and (temp is None or temp >= SUMMER_MILD_TEMP_THRESHOLD))
    )

    rain_hazard = bool(
        (moist is not None and moist >= RAIN_MOISTURE_THRESHOLD)
        or (env["israining"] and (moist is None or moist >= RAIN_ACTIVE_MOISTURE_THRESHOLD))
        or (eff_season == "spring" and env["israining"])
    )

    cold_hazard = bool(
        env["freezing"]
        or (temp is not None and temp <= WINTER_COLD_TEMP_THRESHOLD)
    )
    winter_warmth_needed = bool(
        (not summer_cooling_needed)
        and (
            cold_hazard
            or (eff_season == "winter" and (temp is None or temp <= WINTER_MILD_TEMP_THRESHOLD))
        )
    )

    # ---- Pre-check: Unsafe seasonal gear currently worn ----
    if summer_cooling_needed:
        for slot in ("head", "body"):
            worn = current_slots[slot]
            if worn in WINTER_WARMTH_GEAR:
                unequip_warnings.append({
                    "slot": slot,
                    "prefab": worn,
                    "reason": "summer_overheat_warmth_gear",
                    "message": f"高温/夏季佩戴保暖装备 {worn} 会加速中暑，建议脱下或更换散热装备",
                })
                desired_slots[slot] = None

    if winter_warmth_needed and current_slots["head"] == "icehat":
        unequip_warnings.append({
            "slot": "head",
            "prefab": "icehat",
            "reason": "winter_cold_icehat",
            "message": "低温/冬季佩戴 icehat 会加速过冷与潮湿，建议立即脱下或更换保暖帽",
        })
        desired_slots["head"] = None

    # ---- Priority 1: Night Light Safety (Ironclad Night-Light Lock) ----
    dark_night = (
        env["phase"] == "night"
        and env["moon_phase"] != "full"
        and not env["nearby_firepit"]
    )
    active_head_light = bool(
        current_slots["head"] in HEAD_LIGHTS and current_usable["head"]
    )
    active_hand_light = bool(
        current_slots["hands"] in HAND_LIGHTS and current_usable["hands"]
    )
    best_hand_light = _pick_best_usable(HAND_LIGHTS, by_prefab)
    best_head_light = _pick_best_usable(HEAD_LIGHTS, by_prefab)

    if dark_night:
        if active_head_light:
            # Head light already active -> protect head light (or upgrade molehat -> minerhat)
            # and keep hands unlocked so tools / weapons can be used safely!
            target_head_light = best_head_light or current_slots["head"]
            if target_head_light is not None:
                reason = (
                    "night_light_upgrade"
                    if target_head_light != current_slots["head"]
                    else "night_light_safety"
                )
                _assign("head", target_head_light, reason, lock=True)
        else:
            # No active head light -> hands MUST hold a usable light source
            if best_hand_light is not None:
                if active_hand_light and best_hand_light != current_slots["hands"]:
                    hand_reason = "night_light_upgrade"
                elif active_hand_light:
                    hand_reason = "night_light_safety"
                else:
                    hand_reason = "night_darkness_emergency"
                _assign("hands", best_hand_light, hand_reason, lock=True)

                # If a head light (minerhat/molehat) is also carried in bag, upgrade head
                # (keeping hand light active this tick until head light is confirmed equipped)
                if best_head_light is not None and (
                    task_key or combat_active or current_slots["hands"] == "torch"
                ):
                    _assign("head", best_head_light, "night_light_upgrade", lock=True)
            elif best_head_light is not None:
                # No hand light, only head light in bag -> emergency equip head light
                _assign("head", best_head_light, "night_darkness_emergency", lock=True)
            else:
                darkness_no_light = True

    # ---- Priority 2: Combat ----
    if combat_active:
        if not slot_locked["head"]:
            best_head_armor = _pick_best_usable(HEAD_ARMOR, by_prefab)
            if best_head_armor is not None:
                _assign("head", best_head_armor, "combat_head_armor", lock=True)

        best_weapon = _pick_best_usable(WEAPONS, by_prefab)
        if best_weapon is not None:
            if slot_locked["hands"]:
                if slot_reason["hands"] in (
                    "night_light_safety",
                    "night_light_upgrade",
                    "night_darkness_emergency",
                ):
                    night_light_locked = True
            else:
                _assign("hands", best_weapon, "combat_weapon", lock=True)

        if not slot_locked["body"]:
            best_body_armor = _pick_best_usable(BODY_ARMOR, by_prefab)
            if best_body_armor is not None:
                _assign("body", best_body_armor, "combat_body_armor", lock=True)

    # ---- Priority 3: Thermal & Weather Hazards ----
    if summer_cooling_needed:
        if not slot_locked["head"]:
            best_cool_head = _pick_best_usable(SUMMER_COOL_HEAD, by_prefab)
            if best_cool_head is not None:
                _assign("head", best_cool_head, "summer_cooling", lock=True)

        if heat_hazard or not task_key:
            best_cool_hand = _pick_best_usable(SUMMER_COOL_HANDS, by_prefab)
            if best_cool_hand is not None:
                if slot_locked["hands"]:
                    if slot_reason["hands"] in (
                        "night_light_safety",
                        "night_light_upgrade",
                        "night_darkness_emergency",
                    ):
                        night_light_locked = True
                else:
                    _assign("hands", best_cool_hand, "summer_cooling", lock=True)

        if not slot_locked["body"]:
            best_cool_body = _pick_best_usable(SUMMER_COOL_BODY, by_prefab)
            if best_cool_body is not None:
                body_is_pack = current_slots["body"] in STORAGE_PACK_SET
                severe_unprotected = bool(
                    heat_hazard
                    and desired_slots["head"] not in SUMMER_COOL_HEAD
                    and desired_slots["hands"] not in SUMMER_COOL_HANDS
                )
                if (not body_is_pack) or severe_unprotected:
                    _assign("body", best_cool_body, "summer_cooling", lock=True)

    if rain_hazard:
        if not slot_locked["head"]:
            best_rain_head = _pick_best_usable(SPRING_RAIN_HEAD, by_prefab)
            if best_rain_head is not None:
                _assign("head", best_rain_head, "rain_protection", lock=True)

        # Eyebrella already provides 100% waterproofing by itself
        if desired_slots["head"] != "eyebrella":
            if (moist is not None and moist >= RAIN_MOISTURE_THRESHOLD) or not task_key:
                best_rain_hand = _pick_best_usable(SPRING_RAIN_HANDS, by_prefab)
                if best_rain_hand is not None:
                    if slot_locked["hands"]:
                        if slot_reason["hands"] in (
                            "night_light_safety",
                            "night_light_upgrade",
                            "night_darkness_emergency",
                        ):
                            night_light_locked = True
                    else:
                        _assign("hands", best_rain_hand, "rain_protection", lock=True)

            if not slot_locked["body"]:
                best_rain_body = _pick_best_usable(SPRING_RAIN_BODY, by_prefab)
                if best_rain_body is not None:
                    body_is_pack = current_slots["body"] in STORAGE_PACK_SET
                    unprotected_wet = bool(
                        moist is not None
                        and moist >= 50.0
                        and desired_slots["head"] not in ("eyebrella", "rainhat")
                        and desired_slots["hands"] != "umbrella"
                    )
                    if (not body_is_pack) or unprotected_wet:
                        _assign("body", best_rain_body, "rain_protection", lock=True)

    if winter_warmth_needed:
        if not slot_locked["head"]:
            best_winter_head = _pick_best_usable(WINTER_WARMTH_HEAD, by_prefab)
            if best_winter_head is not None:
                _assign("head", best_winter_head, "winter_warmth", lock=True)

        if not slot_locked["body"]:
            best_winter_body = _pick_best_usable(WINTER_WARMTH_BODY, by_prefab)
            if best_winter_body is not None:
                body_is_pack = current_slots["body"] in STORAGE_PACK_SET
                freezing_unprotected = bool(
                    (env["freezing"] or (temp is not None and temp <= WINTER_FREEZE_TEMP_THRESHOLD))
                    and desired_slots["head"] not in WINTER_WARMTH_HEAD
                )
                if (not body_is_pack) or freezing_unprotected:
                    _assign("body", best_winter_body, "winter_warmth", lock=True)

    # ---- Priority 4: Low Sanity (< 45%) Peaceful Fallback ----
    sanity_ratio = env["sanity_ratio"]
    if (
        not combat_active
        and sanity_ratio is not None
        and sanity_ratio < LOW_SANITY_RATIO_THRESHOLD
        and not slot_locked["head"]
    ):
        exclude_hats = frozenset(("walrushat",)) if summer_cooling_needed else frozenset()
        best_sanity_head = _pick_best_usable(SANITY_AURA_HEAD, by_prefab, exclude=exclude_hats)
        if best_sanity_head is not None:
            _assign("head", best_sanity_head, "low_sanity_recovery", lock=True)

    # ---- Priority 5: Peaceful Working Task & Storage Pack Preservation ----
    if not combat_active and task_key in TASK_TOOLS:
        best_tool = _pick_best_usable(TASK_TOOLS[task_key], by_prefab)
        if best_tool is not None:
            if slot_locked["hands"]:
                if slot_reason["hands"] in (
                    "night_light_safety",
                    "night_light_upgrade",
                    "night_darkness_emergency",
                ):
                    night_light_locked = True
            else:
                _assign("hands", best_tool, f"working_task:{task_key}", lock=True)

    if not combat_active and not slot_locked["body"]:
        if current_slots["body"] in STORAGE_PACK_SET and current_usable["body"]:
            desired_slots["body"] = current_slots["body"]

    # ---- Backpack Drop Guard ----
    backpack_drop_warning = bool(
        current_slots["body"] in STORAGE_PACK_SET
        and desired_slots["body"] is not None
        and desired_slots["body"] != current_slots["body"]
        and desired_slots["body"] not in STORAGE_PACK_SET
    )

    # ---- Concrete Swap Actions (ONLY when desired item is NOT already equipped & usable) ----
    swap_actions: list[dict[str, Any]] = []
    # Put night-light equips first so safety actions execute before anything else
    ordered_slots = sorted(
        SLOTS,
        key=lambda s: (
            0 if slot_reason[s] in (
                "night_darkness_emergency",
                "night_light_upgrade",
                "night_light_safety",
            ) else 1,
            SLOTS.index(s),
        ),
    )
    for slot in ordered_slots:
        target = desired_slots[slot]
        if target is None:
            continue
        if target == current_slots[slot] and current_usable[slot]:
            continue
        chosen_inst = _pick_best_unequipped_instance(target, by_prefab)
        if chosen_inst is None:
            continue
        action: dict[str, Any] = {
            "type": "equip",
            "prefab": target,
            "slot": slot,
            "reason": slot_reason[slot] or "recommended_equipment",
        }
        if chosen_inst.get("guid") is not None:
            action["guid"] = chosen_inst["guid"]
        swap_actions.append(action)

    # ---- Durability Warnings ----
    durability_warnings = _compute_durability_warnings(by_prefab)

    # ---- Summary Lines ----
    summary_lines = _build_summary_lines(
        swap_actions=swap_actions,
        night_light_locked=night_light_locked,
        darkness_no_light=darkness_no_light,
        backpack_drop_warning=backpack_drop_warning,
        current_body=current_slots["body"],
        desired_body=desired_slots["body"],
        unequip_warnings=unequip_warnings,
        durability_warnings=durability_warnings,
    )

    return {
        "desired_slots": desired_slots,
        "current_slots": current_slots,
        "swap_actions": swap_actions,
        "night_light_locked": night_light_locked,
        "backpack_drop_warning": backpack_drop_warning,
        "unequip_warnings": unequip_warnings,
        "durability_warnings": durability_warnings,
        "summary_lines": summary_lines,
    }


def _build_summary_lines(
    *,
    swap_actions: list[dict[str, Any]],
    night_light_locked: bool,
    darkness_no_light: bool,
    backpack_drop_warning: bool,
    current_body: str | None,
    desired_body: str | None,
    unequip_warnings: list[dict[str, Any]],
    durability_warnings: list[dict[str, Any]],
) -> list[str]:
    lines: list[str] = []

    if swap_actions:
        parts = [f"{a['slot']}->{a['prefab']}({a['reason']})" for a in swap_actions]
        lines.append("建议换装：" + "，".join(parts))
    else:
        lines.append("当前装备已匹配场景，无需换装")

    guard_notes: list[str] = []
    if darkness_no_light:
        guard_notes.append("紧急：夜间无可用光源，请立即制作火把或靠近火堆")
    if night_light_locked:
        guard_notes.append("夜间光源锁定：已阻止卸下手持光源，防止查理袭击")
    if backpack_drop_warning:
        guard_notes.append(
            f"背包掉落预警：将 {current_body} 换为 {desired_body} 会卸下背包，请留意位置"
        )
    if unequip_warnings:
        warn_items = "、".join(w["prefab"] for w in unequip_warnings)
        guard_notes.append(f"脱装预警：请尽快脱下不适季节装备 {warn_items}")
    if guard_notes:
        lines.append("；".join(guard_notes))

    if durability_warnings:
        top = durability_warnings[:3]
        dur_parts = [
            f"{w['prefab']}({w['percent']:.0f}%{'!' if w['critical'] else ''})"
            for w in top
        ]
        extra = f" 等{len(durability_warnings)}件" if len(durability_warnings) > 3 else ""
        lines.append("耐久预警：" + "、".join(dur_parts) + extra)

    return lines


def format_equipment_brief(plan: Any) -> str:
    """Format an equipment plan dict into a concise 1-3 line Chinese brief."""
    if not isinstance(plan, dict):
        return "装备评估不可用：输入数据异常。"

    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        clean = [str(line).strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if clean:
            return "\n".join(clean[:3])

    swap_actions = _as_list(plan.get("swap_actions"))
    unequip_warnings = _as_list(plan.get("unequip_warnings"))
    durability_warnings = _as_list(plan.get("durability_warnings"))
    current_slots = _as_map(plan.get("current_slots"))
    desired_slots = _as_map(plan.get("desired_slots"))

    lines = _build_summary_lines(
        swap_actions=[a for a in swap_actions if isinstance(a, dict) and "slot" in a and "prefab" in a and "reason" in a],
        night_light_locked=bool(plan.get("night_light_locked")),
        darkness_no_light=False,
        backpack_drop_warning=bool(plan.get("backpack_drop_warning")),
        current_body=current_slots.get("body"),
        desired_body=desired_slots.get("body"),
        unequip_warnings=[w for w in unequip_warnings if isinstance(w, dict) and "prefab" in w],
        durability_warnings=[
            w for w in durability_warnings
            if isinstance(w, dict) and "prefab" in w and _valid_num(w.get("percent"))
        ],
    )
    return "\n".join(lines[:3])
