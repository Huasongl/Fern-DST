"""Pure, deterministic, zero-I/O hound wave, seasonal boss & full-moon planner for DST-Buddy.

Handles long-term DST base-wiping periodic events without mutating any inputs:
- Hound waves (including Fire Hound base-burning risk and Ice/Mutated Hounds).
- Seasonal bosses (Deerclops, Bearger, Moose/Goose, Antlion, Dragonfly), active
  spawns, audio/text growl warnings, and predictive high-risk windows (e.g.
  Winter Day >= 28 or remaining_days_in_season <= 6 for Deerclops).
- Full Moon detection (``world.moon_phase == "full"`` or Day 11/31/51/71
  fallback) with free full-night illumination and Pigman -> Werepig alerts.
- Lure-away-from-camp directives aligned with ``buddy_threat.compute_retreat_direction``
  and ``buddy_rendezvous.distance_2d`` so Fire Hounds and base-smashing giants
  are never kited back into chests, crockpots, or farms.
- Strict verified combat gear auditing from observed inventory & equipment only
  (never invents gear, never issues suicidal bare-handed defend directives).
"""
from __future__ import annotations

import math
from typing import Any

from team_capabilities.execution.buddy_rendezvous import distance_2d
from team_capabilities.perception.buddy_threat import AREA, compute_retreat_direction

# ---------------------------------------------------------------------------
# Event & Boss Knowledge Constants
# ---------------------------------------------------------------------------

HOUND_PREFABS: tuple[str, ...] = (
    "hound",
    "firehound",
    "icehound",
    "mutatedhound",
)
FIRE_HOUND_PREFABS: tuple[str, ...] = ("firehound",)
BASE_SMASHER_BOSSES: tuple[str, ...] = (
    "deerclops",
    "bearger",
    "antlion",
    "dragonfly",
)
SEASONAL_BOSSES: tuple[str, ...] = (
    "deerclops",
    "moose",
    "mossling",
    "antlion",
    "dragonfly",
    "bearger",
)
ARMOR_PREFABS: tuple[str, ...] = (
    "footballhat",
    "armorwood",
    "armormarble",
    "wathgrithrhat",
    "armor_sanity",
    "armordragonfly",
    "armorgrass",
)
WEAPON_PREFABS: tuple[str, ...] = (
    "darksword",
    "hambat",
    "tentaclespike",
    "batbat",
    "spear_wathgrithr",
    "spear",
)
CAMP_SAFE_LURE_DISTANCE: float = 36.0

FULL_MOON_DAYS: tuple[int, ...] = (11, 31, 51, 71)
DEERCLOPS_WINDOW_MIN_DAY: int = 28
DEERCLOPS_WINDOW_REMAINING_DAYS: float = 6.0
BEARGER_WINDOW_MIN_DAY: int = 72
BEARGER_WINDOW_REMAINING_DAYS: float = 6.0
LOW_HEALTH_RATIO: float = 0.35
LOW_HEALTH_FALLBACK_ABS: float = 35.0
UNARMED_HOUND_EVADE_THRESHOLD: int = 3

PIG_RISK_PREFABS: frozenset[str] = frozenset(
    {"pigman", "pighouse", "pigtorch", "werepig", "moonpig"}
)
FLAMMABLE_FIXTURE_PREFABS: frozenset[str] = frozenset(
    {
        "treasurechest",
        "dragonflychest",
        "cookpot",
        "icebox",
        "saltbox",
        "researchlab",
        "researchlab2",
        "researchlab3",
        "researchlab4",
        "siestahut",
        "tent",
        "birdcage",
        "beebox",
        "meatrack",
        "slow_farmplot",
        "fast_farmplot",
        "farm_plow",
        "firesuppressor",
        "pighouse",
        "rabbithouse",
        "homesign",
        "minisign",
    }
)

_HOUND_SET: frozenset[str] = frozenset(HOUND_PREFABS)
_FIRE_HOUND_SET: frozenset[str] = frozenset(FIRE_HOUND_PREFABS)
_BASE_SMASHER_SET: frozenset[str] = frozenset(BASE_SMASHER_BOSSES)
_SEASONAL_BOSS_SET: frozenset[str] = frozenset(SEASONAL_BOSSES)
_ARMOR_SET: frozenset[str] = frozenset(ARMOR_PREFABS)
_WEAPON_SET: frozenset[str] = frozenset(WEAPON_PREFABS)
_UNVERIFIED_STATUSES: frozenset[str] = frozenset(
    {"unverified", "guessed", "stale", "missing", "invalid"}
)

_BOSS_WARNING_RULES: tuple[tuple[str, str | None, tuple[str, ...]], ...] = (
    (
        "deerclops_warning",
        "deerclops",
        (
            "deerclops_warning",
            "deerclops",
            "独眼巨鹿",
            "巨鹿",
            "that sounded big",
            "sounded big",
            "好大的声音",
        ),
    ),
    (
        "bearger_warning",
        "bearger",
        (
            "bearger_warning",
            "bearger",
            "熊獾",
            "熊大",
        ),
    ),
    (
        "moose_warning",
        "moose",
        (
            "moose_warning",
            "moose",
            "鹿角鹅",
            "春鸭",
        ),
    ),
    (
        "antlion_warning",
        "antlion",
        (
            "antlion_warning",
            "antlion",
            "蚁狮",
        ),
    ),
    (
        "dragonfly_warning",
        "dragonfly",
        (
            "dragonfly_warning",
            "dragonfly",
            "龙蝇",
        ),
    ),
    (
        "boss_warning",
        None,
        (
            "boss_warning",
            "boss_growl",
            "giant_warning",
            "giant_growl",
            "boss来袭",
            "巨兽低吼",
        ),
    ),
)

_HOUND_WARNING_KEYWORDS: tuple[str, ...] = (
    "hound_warning",
    "hound_bark",
    "firehound",
    "icehound",
    "hounds",
    "hound",
    "barking",
    "bark",
    "did you hear that",
    "猎犬",
    "狗叫",
    "狗来了",
    "火狗",
    "冰狗",
)
_HOUND_WARNING_EXCLUDES: tuple[str, ...] = ("houndstooth", "houndmound")
_FIRE_WARNING_KEYWORDS: tuple[str, ...] = ("firehound", "火狗", "dragonfly", "龙蝇")
_BASE_SMASHER_WARNINGS: frozenset[str] = frozenset(
    {
        "deerclops_warning",
        "bearger_warning",
        "antlion_warning",
        "dragonfly_warning",
        "boss_warning",
    }
)

_EVENT_STATE_LABELS: dict[str, str] = {
    "boss_active": "巨兽来袭",
    "boss_warning": "巨兽预警",
    "hound_active": "猎犬交战",
    "hound_warning": "猎犬预警",
    "boss_window_prep": "季末巨兽窗口备战",
    "full_moon": "月圆之夜",
    "calm": "周期平稳",
}

_POSTURE_LABELS: dict[str, str] = {
    "evade_and_kite_away": "远离营地风筝回避",
    "equip_and_defend_away_from_camp": "穿戴装备于营地外迎战",
    "prepare_away_from_camp": "在营地外围整备待命",
    "normal": "常规作业",
}

_DIRECTION_LABELS: dict[str, str] = {
    "north": "北",
    "south": "南",
    "east": "东",
    "west": "西",
}


# ---------------------------------------------------------------------------
# Pure Defensive Helpers
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _clean_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _clean_prefab(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip().lower()
        if text:
            return text
    return None


def _qty(value: Any) -> int:
    if not _valid_num(value):
        return 0
    count = int(value)
    return count if count > 0 else 0


def _parse_pos(point: Any) -> dict[str, float] | None:
    """Extract ``{'x': float, 'z': float}`` from dict or 2-sequence without mutation."""
    if isinstance(point, dict):
        if point.get("verified") is False:
            return None
        status = point.get("status")
        if isinstance(status, str) and status.strip().lower() in _UNVERIFIED_STATUSES:
            return None
        x = point.get("x")
        z = point.get("z")
        if _valid_num(x) and _valid_num(z):
            return {"x": float(x), "z": float(z)}
        return None
    if isinstance(point, (tuple, list)) and len(point) == 2:
        x, z = point[0], point[1]
        if _valid_num(x) and _valid_num(z):
            return {"x": float(x), "z": float(z)}
        return None
    return None


def _extract_buddy(obs: Any) -> dict[str, Any]:
    obs_map = _as_dict(obs)
    nested = obs_map.get("buddy")
    if isinstance(nested, dict):
        return nested
    return obs_map


def _extract_buddy_pos(obs: Any) -> dict[str, float] | None:
    obs_map = _as_dict(obs)
    buddy = _extract_buddy(obs_map)
    pos = _parse_pos(buddy.get("position"))
    if pos is not None:
        return pos
    return _parse_pos(obs_map.get("position"))


def _extract_world(obs: Any, peer_obs: Any) -> dict[str, Any]:
    primary = _as_dict(_as_dict(obs).get("world"))
    peer = _as_dict(_as_dict(peer_obs).get("world"))
    if not peer:
        return dict(primary)
    merged = dict(peer)
    merged.update({k: v for k, v in primary.items() if v is not None})
    return merged


def _extract_fixture_info(
    camp_fixtures: Any,
    obs: Any,
    peer_obs: Any,
) -> tuple[list[str], list[dict[str, float]]]:
    """Collect known flammable fixture prefabs and valid fixture coordinates."""
    flammable: set[str] = set()
    positions: list[dict[str, float]] = []

    def _scan_collection(items: Any, *, record_pos: bool) -> None:
        if not isinstance(items, (list, tuple, set)):
            return
        for item in items:
            if isinstance(item, str):
                prefab = _clean_prefab(item)
                if prefab and prefab in FLAMMABLE_FIXTURE_PREFABS:
                    flammable.add(prefab)
            elif isinstance(item, dict):
                prefab = _clean_prefab(item.get("prefab") or item.get("name"))
                if prefab and prefab in FLAMMABLE_FIXTURE_PREFABS:
                    flammable.add(prefab)
                if record_pos:
                    pos = _parse_pos(item.get("position")) or _parse_pos(item)
                    if pos is not None:
                        positions.append(pos)

    _scan_collection(camp_fixtures, record_pos=True)
    for src in (obs, peer_obs):
        places = _as_dict(_as_dict(src).get("places"))
        _scan_collection(places.get("buildings"), record_pos=False)

    return sorted(flammable), positions


def _resolve_camp_anchor(
    camp_anchor: Any,
    obs: Any,
    peer_obs: Any,
    fixture_positions: list[dict[str, float]],
) -> dict[str, float] | None:
    if camp_anchor is not None:
        return _parse_pos(camp_anchor)
    for src in (obs, peer_obs):
        places = _as_dict(_as_dict(src).get("places"))
        home = _parse_pos(places.get("home"))
        if home is not None:
            return home
    if fixture_positions:
        cx = sum(p["x"] for p in fixture_positions) / len(fixture_positions)
        cz = sum(p["z"] for p in fixture_positions) / len(fixture_positions)
        return {"x": round(cx, 3), "z": round(cz, 3)}
    return None


def _is_entry_dead(entry: dict[str, Any]) -> bool:
    return bool(entry.get("dead") or entry.get("is_dead"))


def _is_low_health(obs: Any) -> bool:
    buddy = _extract_buddy(obs)
    if buddy.get("dead"):
        return True
    hp = buddy.get("health")
    hp_max = buddy.get("health_max")
    if _valid_num(hp) and _valid_num(hp_max) and float(hp_max) > 0:
        return float(hp) <= LOW_HEALTH_RATIO * float(hp_max)
    if _valid_num(hp) and hp_max is None:
        return float(hp) <= LOW_HEALTH_FALLBACK_ABS
    return False


# ---------------------------------------------------------------------------
# Warning & Threat Classification
# ---------------------------------------------------------------------------


def _collect_warning_texts(
    warnings: Any,
    obs: Any,
    peer_obs: Any,
) -> list[str]:
    texts: list[str] = []

    def _consume(raw: Any) -> None:
        if raw is None:
            return
        if isinstance(raw, str):
            cleaned = raw.strip()
            if cleaned:
                texts.append(cleaned)
            return
        if isinstance(raw, dict):
            for key in ("type", "kind", "event", "code", "warning", "message", "text", "name"):
                val = raw.get(key)
                if isinstance(val, str) and val.strip():
                    texts.append(val.strip())
            return
        if isinstance(raw, (list, tuple, set)):
            for item in raw:
                _consume(item)

    _consume(warnings)
    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        _consume(src_map.get("warnings"))
        _consume(src_map.get("announcements"))
        world = _as_dict(src_map.get("world"))
        _consume(world.get("warnings"))
        _consume(world.get("announcements"))

    return texts


def _classify_warnings(warning_texts: list[str]) -> dict[str, Any]:
    boss_warnings: list[str] = []
    warned_boss_prefabs: list[str] = []
    hound_warning = False
    fire_warning = False

    seen_boss_warnings: set[str] = set()
    seen_boss_prefabs: set[str] = set()

    for raw_text in warning_texts:
        lowered = raw_text.lower()

        if any(kw in lowered for kw in _FIRE_WARNING_KEYWORDS):
            fire_warning = True

        for code, prefab, keywords in _BOSS_WARNING_RULES:
            if any(kw in lowered for kw in keywords):
                if code not in seen_boss_warnings:
                    seen_boss_warnings.add(code)
                    boss_warnings.append(code)
                if prefab is not None and prefab not in seen_boss_prefabs:
                    seen_boss_prefabs.add(prefab)
                    warned_boss_prefabs.append(prefab)

        if not any(excl in lowered for excl in _HOUND_WARNING_EXCLUDES):
            if any(kw in lowered for kw in _HOUND_WARNING_KEYWORDS):
                hound_warning = True

    all_warnings = list(boss_warnings)
    if hound_warning:
        all_warnings.append("hound_warning")

    base_smasher_imminent = any(w in _BASE_SMASHER_WARNINGS for w in boss_warnings)

    return {
        "boss_warnings": boss_warnings,
        "warned_boss_prefabs": sorted(warned_boss_prefabs),
        "hound_warning": hound_warning,
        "fire_warning": fire_warning,
        "base_smasher_imminent": base_smasher_imminent,
        "all_warnings": all_warnings,
    }


def _collect_active_threats(obs: Any, peer_obs: Any) -> dict[str, Any]:
    boss_prefabs: set[str] = set()
    base_smasher_prefabs: set[str] = set()
    hound_prefabs: set[str] = set()
    fire_hound_prefabs: set[str] = set()
    threat_positions: list[dict[str, float]] = []

    boss_count = 0
    hound_count = 0
    seen_keys: set[tuple[Any, ...]] = set()
    primary_prefabs_without_key: set[str] = set()

    def _scan_entries(entries: Any, *, is_primary: bool, from_enemies: bool) -> None:
        nonlocal boss_count, hound_count
        if not isinstance(entries, (list, tuple)):
            return
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict) or _is_entry_dead(entry):
                continue
            prefab = _clean_prefab(entry.get("prefab"))
            if not prefab:
                continue
            is_boss = prefab in _SEASONAL_BOSS_SET or prefab in _BASE_SMASHER_SET
            is_hound = prefab in _HOUND_SET
            if not (is_boss or is_hound):
                continue

            pos = _parse_pos(entry.get("position")) or _parse_pos(entry)
            ent_id = entry.get("id") if entry.get("id") is not None else entry.get("guid")

            dedup_key: tuple[Any, ...] | None = None
            if ent_id is not None:
                dedup_key = ("id", prefab, str(ent_id))
            elif pos is not None:
                dedup_key = ("pos", prefab, round(pos["x"], 1), round(pos["z"], 1))

            if dedup_key is not None:
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
            else:
                if not is_primary and prefab in primary_prefabs_without_key:
                    continue
                if not from_enemies and prefab in primary_prefabs_without_key:
                    continue
                if is_primary and from_enemies:
                    primary_prefabs_without_key.add(prefab)
                elif not is_primary:
                    # Deduplicate peer-only entries without id/pos per index.
                    dedup_key = ("peer_noid", prefab, idx)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)

            if pos is not None:
                threat_positions.append(pos)

            if is_boss:
                boss_prefabs.add(prefab)
                boss_count += 1
                if prefab in _BASE_SMASHER_SET:
                    base_smasher_prefabs.add(prefab)
            if is_hound:
                hound_prefabs.add(prefab)
                hound_count += 1
                if prefab in _FIRE_HOUND_SET:
                    fire_hound_prefabs.add(prefab)

    obs_map = _as_dict(obs)
    peer_map = _as_dict(peer_obs)
    _scan_entries(obs_map.get("enemies"), is_primary=True, from_enemies=True)
    _scan_entries(obs_map.get("nearby"), is_primary=True, from_enemies=False)
    if peer_map:
        _scan_entries(peer_map.get("enemies"), is_primary=False, from_enemies=True)
        _scan_entries(peer_map.get("nearby"), is_primary=False, from_enemies=False)

    return {
        "bosses": sorted(boss_prefabs),
        "base_smasher_bosses": sorted(base_smasher_prefabs),
        "hounds": sorted(hound_prefabs),
        "fire_hounds": sorted(fire_hound_prefabs),
        "hound_count": hound_count,
        "boss_count": boss_count,
        "threat_positions": threat_positions,
        "all_prefabs": sorted(boss_prefabs | hound_prefabs),
    }


# ---------------------------------------------------------------------------
# Verified Combat Gear Auditing
# ---------------------------------------------------------------------------


def _order_prefabs(prefabs: set[str], reference_order: tuple[str, ...]) -> list[str]:
    rank = {name: i for i, name in enumerate(reference_order)}
    return sorted(prefabs, key=lambda p: (rank.get(p, len(reference_order)), p))


def _is_usable_equipment_entry(entry: dict[str, Any]) -> bool:
    if entry.get("verified") is False:
        return False
    if entry.get("usable") is False:
        return False
    for dur_key in ("percent", "durability", "uses"):
        val = entry.get(dur_key)
        if _valid_num(val) and float(val) <= 0.0:
            return False
    return True


def _audit_single_buddy_gear(obs: Any) -> dict[str, Any]:
    obs_map = _as_dict(obs)
    buddy = _extract_buddy(obs_map)

    equipped_armor_set: set[str] = set()
    unequipped_armor_set: set[str] = set()
    equipped_weapon_set: set[str] = set()
    unequipped_weapon_set: set[str] = set()

    # 1. Verified carried inventory items in obs["buddy"]["inventory"].
    raw_inv = buddy.get("inventory")
    if isinstance(raw_inv, dict):
        for raw_key, raw_val in raw_inv.items():
            prefab = _clean_prefab(raw_key)
            if not prefab or _qty(raw_val) <= 0:
                continue
            if prefab in _ARMOR_SET:
                unequipped_armor_set.add(prefab)
            if prefab in _WEAPON_SET:
                unequipped_weapon_set.add(prefab)
    elif isinstance(raw_inv, list):
        for item in raw_inv:
            if not isinstance(item, dict):
                continue
            if not _is_usable_equipment_entry(item):
                continue
            prefab = _clean_prefab(item.get("prefab"))
            if not prefab:
                continue
            raw_count = item.get("count", item.get("qty", 1))
            if _qty(raw_count) <= 0:
                continue
            if prefab in _ARMOR_SET:
                unequipped_armor_set.add(prefab)
            if prefab in _WEAPON_SET:
                unequipped_weapon_set.add(prefab)

    # 2. Verified equipped/carried entries in obs["equipment"] (or obs["buddy"]["equipment"]).
    raw_equip = obs_map.get("equipment")
    if raw_equip is None:
        raw_equip = buddy.get("equipment")

    if isinstance(raw_equip, list):
        for item in raw_equip:
            if not isinstance(item, dict) or not _is_usable_equipment_entry(item):
                continue
            prefab = _clean_prefab(item.get("prefab"))
            if not prefab:
                continue
            is_equipped = item.get("equipped")
            if is_equipped is None:
                slot_name = _clean_str(item.get("slot")).lower()
                is_equipped = slot_name in ("head", "body", "hands")
            if bool(is_equipped):
                if prefab in _ARMOR_SET:
                    equipped_armor_set.add(prefab)
                if prefab in _WEAPON_SET:
                    equipped_weapon_set.add(prefab)
            else:
                if prefab in _ARMOR_SET:
                    unequipped_armor_set.add(prefab)
                if prefab in _WEAPON_SET:
                    unequipped_weapon_set.add(prefab)
    elif isinstance(raw_equip, dict):
        for _slot_key, val in raw_equip.items():
            if isinstance(val, str):
                prefab = _clean_prefab(val)
                if not prefab:
                    continue
                if prefab in _ARMOR_SET:
                    equipped_armor_set.add(prefab)
                if prefab in _WEAPON_SET:
                    equipped_weapon_set.add(prefab)
            elif isinstance(val, dict) and _is_usable_equipment_entry(val):
                prefab = _clean_prefab(val.get("prefab"))
                if not prefab:
                    continue
                is_equipped = val.get("equipped", True)
                if bool(is_equipped):
                    if prefab in _ARMOR_SET:
                        equipped_armor_set.add(prefab)
                    if prefab in _WEAPON_SET:
                        equipped_weapon_set.add(prefab)
                else:
                    if prefab in _ARMOR_SET:
                        unequipped_armor_set.add(prefab)
                    if prefab in _WEAPON_SET:
                        unequipped_weapon_set.add(prefab)

    equipped_armor = _order_prefabs(equipped_armor_set, ARMOR_PREFABS)
    unequipped_armor = _order_prefabs(unequipped_armor_set, ARMOR_PREFABS)
    equipped_weapon = _order_prefabs(equipped_weapon_set, WEAPON_PREFABS)
    unequipped_weapon = _order_prefabs(unequipped_weapon_set, WEAPON_PREFABS)

    has_armor = bool(equipped_armor or unequipped_armor)
    has_weapon = bool(equipped_weapon or unequipped_weapon)
    combat_ready = bool(has_armor and has_weapon)
    equipped_ready = bool(equipped_armor and equipped_weapon)

    recommended_equip: list[str] = []
    if not equipped_armor and unequipped_armor:
        recommended_equip.append(unequipped_armor[0])
    if not equipped_weapon and unequipped_weapon:
        recommended_equip.append(unequipped_weapon[0])

    return {
        "has_armor": has_armor,
        "equipped_armor": equipped_armor,
        "unequipped_armor": unequipped_armor,
        "has_weapon": has_weapon,
        "equipped_weapon": equipped_weapon,
        "unequipped_weapon": unequipped_weapon,
        "combat_ready": combat_ready,
        "equipped_ready": equipped_ready,
        "needs_equip": bool(recommended_equip),
        "recommended_equip": recommended_equip,
    }


def _evaluate_gear_readiness(obs: Any, peer_obs: Any) -> dict[str, Any]:
    readiness = _audit_single_buddy_gear(obs)
    peer_summary = _audit_single_buddy_gear(peer_obs) if isinstance(peer_obs, dict) and peer_obs else None
    readiness["peer"] = peer_summary
    return readiness


# ---------------------------------------------------------------------------
# Full Moon & Seasonal Boss Window Detection
# ---------------------------------------------------------------------------


def _evaluate_full_moon(
    world: dict[str, Any],
    obs: Any,
    peer_obs: Any,
    camp_fixtures: Any,
) -> dict[str, Any]:
    moon_phase = _clean_str(world.get("moon_phase")).lower()
    raw_day = world.get("day")
    day_int = int(raw_day) if _valid_num(raw_day) and float(raw_day) >= 1 else None

    is_full_moon = False
    source: str | None = None
    if moon_phase:
        if moon_phase in ("full", "full_moon", "fullmoon"):
            is_full_moon = True
            source = "moon_phase"
    elif day_int is not None:
        if day_int in FULL_MOON_DAYS or (day_int >= 11 and (day_int - 11) % 20 == 0):
            is_full_moon = True
            source = "day_fallback"

    nearby_pigs: set[str] = set()

    def _scan_pigs(collection: Any) -> None:
        if not isinstance(collection, (list, tuple, set)):
            return
        for item in collection:
            if isinstance(item, str):
                prefab = _clean_prefab(item)
                if prefab and prefab in PIG_RISK_PREFABS:
                    nearby_pigs.add(prefab)
            elif isinstance(item, dict) and not _is_entry_dead(item):
                prefab = _clean_prefab(item.get("prefab") or item.get("name"))
                if prefab and prefab in PIG_RISK_PREFABS:
                    nearby_pigs.add(prefab)

    _scan_pigs(camp_fixtures)
    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        _scan_pigs(src_map.get("nearby"))
        _scan_pigs(src_map.get("enemies"))
        _scan_pigs(src_map.get("entities"))
        places = _as_dict(src_map.get("places"))
        _scan_pigs(places.get("buildings"))

    pig_list = sorted(nearby_pigs)
    return {
        "is_full_moon": is_full_moon,
        "source": source,
        "moon_phase": moon_phase or None,
        "day": day_int,
        "free_night_light": is_full_moon,
        "no_darkness_panic": is_full_moon,
        "werepig_warning": is_full_moon,
        "nearby_pig_entities": pig_list,
        "nearby_pig_risk": bool(is_full_moon and pig_list),
    }


def _evaluate_boss_window(world: dict[str, Any]) -> dict[str, Any]:
    season = _clean_str(world.get("season")).lower() or None
    raw_day = world.get("day")
    day = int(raw_day) if _valid_num(raw_day) and float(raw_day) >= 1 else None

    raw_rem = world.get("remaining_days_in_season")
    if raw_rem is None:
        raw_rem = world.get("days_left_in_season")
    if raw_rem is None:
        raw_rem = world.get("season_remaining_days")
    remaining_days = float(raw_rem) if _valid_num(raw_rem) and float(raw_rem) >= 0 else None

    in_window = False
    expected_boss: str | None = None
    reason: str | None = None

    if season == "winter":
        by_day = day is not None and day >= DEERCLOPS_WINDOW_MIN_DAY
        by_rem = remaining_days is not None and remaining_days <= DEERCLOPS_WINDOW_REMAINING_DAYS
        if by_day or by_rem:
            in_window = True
            expected_boss = "deerclops"
            parts: list[str] = []
            if by_day:
                parts.append(f"冬季第{day}天(>=28)")
            if by_rem and remaining_days is not None:
                parts.append(f"冬季剩余{remaining_days:g}天(<=6)")
            reason = f"进入独眼巨鹿高危刷新窗口（{'，'.join(parts)}），随时准备远离营地拉扯"
    elif season == "autumn":
        # Year 2+ Autumn Bearger window (never triggers during Year 1 Autumn days 1-20).
        by_year2 = day is not None and day >= BEARGER_WINDOW_MIN_DAY
        if by_year2 and (remaining_days is None or remaining_days <= BEARGER_WINDOW_REMAINING_DAYS):
            in_window = True
            expected_boss = "bearger"
            reason = f"第二年及以后秋季第{day}天，进入熊獾刷新高危窗口，做好远离营地拉扯准备"

    return {
        "in_window": in_window,
        "expected_boss": expected_boss,
        "season": season,
        "day": day,
        "remaining_days_in_season": remaining_days,
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Lure-Away-From-Camp Computation
# ---------------------------------------------------------------------------


def _compute_lure_direction(
    buddy_pos: dict[str, float] | None,
    camp_pos: dict[str, float] | None,
    fixture_positions: list[dict[str, float]],
    threat_positions: list[dict[str, float]],
    *,
    fallback_when_coincident: bool,
) -> tuple[str | None, tuple[float, float] | None]:
    if buddy_pos is None:
        return (None, None)

    if camp_pos is not None:
        cardinal, vec = compute_retreat_direction(buddy_pos, [camp_pos])
        if cardinal is not None:
            return (cardinal, vec)

    if fixture_positions:
        cardinal, vec = compute_retreat_direction(buddy_pos, fixture_positions)
        if cardinal is not None:
            return (cardinal, vec)

    if threat_positions:
        cardinal, vec = compute_retreat_direction(buddy_pos, threat_positions)
        if cardinal is not None:
            return (cardinal, vec)

    if fallback_when_coincident and camp_pos is not None:
        return ("east", (1.0, 0.0))

    return (None, None)


# ---------------------------------------------------------------------------
# Core Public API
# ---------------------------------------------------------------------------


def evaluate_periodic_events(
    obs: Any,
    peer_obs: Any = None,
    *,
    camp_anchor: Any = None,
    warnings: Any = None,
    camp_fixtures: Any = None,
) -> dict[str, Any]:
    """Evaluate hound waves, seasonal bosses, lure-away directives, gear & full moon.

    Pure, deterministic, zero-I/O, zero-mutation.
    """
    world = _extract_world(obs, peer_obs)
    buddy_pos = _extract_buddy_pos(obs)
    flammable_fixtures, fixture_positions = _extract_fixture_info(camp_fixtures, obs, peer_obs)
    resolved_camp = _resolve_camp_anchor(camp_anchor, obs, peer_obs, fixture_positions)

    warning_texts = _collect_warning_texts(warnings, obs, peer_obs)
    warning_info = _classify_warnings(warning_texts)
    threat_info = _collect_active_threats(obs, peer_obs)
    gear_readiness = _evaluate_gear_readiness(obs, peer_obs)
    full_moon_info = _evaluate_full_moon(world, obs, peer_obs, camp_fixtures)
    boss_window_info = _evaluate_boss_window(world)

    has_active_boss = bool(threat_info["bosses"])
    has_active_base_smasher = bool(threat_info["base_smasher_bosses"])
    has_active_hounds = bool(threat_info["hounds"])
    has_active_fire_hounds = bool(threat_info["fire_hounds"])
    has_boss_warning = bool(warning_info["boss_warnings"])
    has_hound_warning = bool(warning_info["hound_warning"])
    season = boss_window_info["season"]

    # 1. Event state classification (strict priority order).
    if has_active_boss:
        event_state = "boss_active"
    elif has_active_hounds:
        event_state = "hound_active"
    elif has_boss_warning:
        event_state = "boss_warning"
    elif has_hound_warning:
        event_state = "hound_warning"
    elif boss_window_info["in_window"]:
        event_state = "boss_window_prep"
    elif full_moon_info["is_full_moon"]:
        event_state = "full_moon"
    else:
        event_state = "calm"

    # 2. Fire risk evaluation.
    fire_risk = bool(
        has_active_fire_hounds
        or ("dragonfly" in threat_info["bosses"])
        or warning_info["fire_warning"]
        or (has_hound_warning and season == "summer")
    )

    # 3. Distance to camp & lure-away-from-camp directive.
    dist_to_camp: float | None = None
    if buddy_pos is not None and resolved_camp is not None:
        dist_to_camp = distance_2d(buddy_pos, resolved_camp)

    threat_near_camp = False
    if resolved_camp is not None and threat_info["threat_positions"]:
        for tpos in threat_info["threat_positions"]:
            tdist = distance_2d(tpos, resolved_camp)
            if tdist is not None and tdist <= CAMP_SAFE_LURE_DISTANCE:
                threat_near_camp = True
                break

    near_camp = (
        (dist_to_camp is not None and dist_to_camp <= CAMP_SAFE_LURE_DISTANCE)
        or (dist_to_camp is None and threat_near_camp)
    )

    camp_endangering_event = bool(
        has_active_boss
        or has_active_base_smasher
        or has_active_fire_hounds
        or has_active_hounds
        or warning_info["base_smasher_imminent"]
        or has_boss_warning
        or has_hound_warning
    )
    must_leave_camp = bool(camp_endangering_event and near_camp)

    if must_leave_camp:
        lure_action = "lure_away_from_camp"
        lure_direction, lure_vector = _compute_lure_direction(
            buddy_pos,
            resolved_camp,
            fixture_positions,
            threat_info["threat_positions"],
            fallback_when_coincident=True,
        )
    elif camp_endangering_event:
        lure_action = "hold_outside_camp"
        lure_direction, lure_vector = _compute_lure_direction(
            buddy_pos,
            resolved_camp,
            fixture_positions,
            threat_info["threat_positions"],
            fallback_when_coincident=False,
        )
    elif event_state == "boss_window_prep":
        lure_action = "prepare_lure_route"
        lure_direction, lure_vector = _compute_lure_direction(
            buddy_pos,
            resolved_camp,
            fixture_positions,
            threat_info["threat_positions"],
            fallback_when_coincident=False,
        )
    else:
        lure_action = "none"
        lure_direction = None
        lure_vector = None

    if must_leave_camp:
        if fire_risk:
            lure_reason = "火猎犬/火焰威胁距营地过近，必须立刻拉离营地外36格再处理，严禁在箱子/锅/农田旁击杀"
        elif has_active_base_smasher or warning_info["base_smasher_imminent"]:
            lure_reason = "拆家巨兽已现身或临近，必须立刻离开营地36格以外拉扯，切勿将巨兽引回箱子与建筑群"
        else:
            lure_reason = "猎犬波次/威胁位于营地警戒范围内，立即撤出营地36格以外迎战或拉扯"
    elif camp_endangering_event:
        lure_reason = "当前已处于营地36格安全圈外，保持背向营地方向拉扯或迎战，切勿退回营地"
    elif event_state == "boss_window_prep":
        lure_reason = "处于巨兽高危刷新窗口，提前规划背向营地的拉扯撤离方向并备好装备"
    else:
        lure_reason = "当前无需撤离营地"

    lure_directive: dict[str, Any] = {
        "must_leave_camp": must_leave_camp,
        "lure_action": lure_action,
        "lure_direction": lure_direction,
        "lure_vector": lure_vector,
        "camp_anchor": dict(resolved_camp) if resolved_camp is not None else None,
        "distance_to_camp": round(dist_to_camp, 2) if dist_to_camp is not None else None,
        "safe_distance": CAMP_SAFE_LURE_DISTANCE,
        "fire_risk": fire_risk,
        "flammable_fixtures_at_risk": flammable_fixtures if fire_risk else [],
        "reason": lure_reason,
    }

    # 4. Combat posture decision (never suicidal melee when unarmed/unarmored!).
    has_armor = gear_readiness["has_armor"]
    has_weapon = gear_readiness["has_weapon"]
    combat_ready = gear_readiness["combat_ready"]
    unarmed_and_unarmored = (not has_armor) and (not has_weapon)
    low_health = _is_low_health(obs)
    hound_count = threat_info["hound_count"]

    if event_state == "boss_active":
        if (not combat_ready) or low_health or must_leave_camp:
            posture = "evade_and_kite_away"
        else:
            posture = "equip_and_defend_away_from_camp"
    elif event_state == "hound_active":
        if (
            unarmed_and_unarmored
            or (not combat_ready)
            or (hound_count >= UNARMED_HOUND_EVADE_THRESHOLD and not combat_ready)
            or low_health
            or must_leave_camp
        ):
            posture = "evade_and_kite_away"
        else:
            posture = "equip_and_defend_away_from_camp"
    elif event_state == "boss_warning":
        if unarmed_and_unarmored or low_health:
            posture = "evade_and_kite_away"
        else:
            posture = "prepare_away_from_camp"
    elif event_state == "hound_warning":
        if unarmed_and_unarmored or low_health:
            posture = "evade_and_kite_away"
        elif combat_ready:
            posture = "equip_and_defend_away_from_camp"
        else:
            posture = "prepare_away_from_camp"
    elif event_state == "boss_window_prep":
        posture = "prepare_away_from_camp"
    else:
        posture = "normal"

    # 5. Structured active_threats output.
    active_threats: dict[str, Any] = {
        "bosses": threat_info["bosses"],
        "base_smasher_bosses": threat_info["base_smasher_bosses"],
        "hounds": threat_info["hounds"],
        "fire_hounds": threat_info["fire_hounds"],
        "hound_count": hound_count,
        "boss_count": threat_info["boss_count"],
        "warnings": warning_info["all_warnings"],
        "all_prefabs": threat_info["all_prefabs"],
    }

    # 6. Priority actions.
    priority_actions: list[dict[str, Any]] = []
    dir_cn = _DIRECTION_LABELS.get(lure_direction) if lure_direction else None

    if must_leave_camp:
        dir_hint = f"向{dir_cn}方撤离营地至{CAMP_SAFE_LURE_DISTANCE:.0f}格以外" if dir_cn else f"立刻撤离营地至{CAMP_SAFE_LURE_DISTANCE:.0f}格以外"
        priority_actions.append(
            {
                "priority": 10,
                "action": "lure_away_from_camp",
                "direction": lure_direction,
                "reason": f"{dir_hint}（{lure_reason}）",
            }
        )

    if fire_risk:
        fixture_note = (
            f"（附近易燃建筑：{'、'.join(flammable_fixtures[:4])}）"
            if flammable_fixtures
            else ""
        )
        priority_actions.append(
            {
                "priority": 15,
                "action": "avoid_fire_near_camp",
                "prefabs": list(threat_info["fire_hounds"]) or ["firehound"],
                "reason": f"存在火焰引燃风险，严禁在营地建筑或树林旁击杀火猎犬{fixture_note}",
            }
        )

    if (
        event_state in ("boss_active", "boss_warning", "hound_active", "hound_warning", "boss_window_prep")
        and gear_readiness["recommended_equip"]
    ):
        rec_items = list(gear_readiness["recommended_equip"])
        priority_actions.append(
            {
                "priority": 20,
                "action": "equip_combat_gear",
                "prefabs": rec_items,
                "reason": f"接敌前先穿戴已核实携带装备：{'、'.join(rec_items)}",
            }
        )

    if posture == "evade_and_kite_away":
        if unarmed_and_unarmored:
            evade_reason = "当前无甲无武器，禁止徒手硬拼，持续背向营地风筝拉扯并寻找脱战/支援机会"
        elif not combat_ready:
            missing_parts: list[str] = []
            if not has_armor:
                missing_parts.append("护甲")
            if not has_weapon:
                missing_parts.append("武器")
            evade_reason = f"当前缺少{'与'.join(missing_parts)}，禁止硬刚，保持背向营地风筝回避"
        elif low_health:
            evade_reason = "当前血量偏低，先风筝拉开距离保命，避免正面硬拼"
        else:
            evade_reason = "先将目标拉出营地36格安全范围之外，严禁把火狗或巨兽带回基地"
        priority_actions.append(
            {
                "priority": 25,
                "action": "evade_and_kite_away",
                "direction": lure_direction,
                "reason": evade_reason,
            }
        )
    elif posture == "equip_and_defend_away_from_camp":
        priority_actions.append(
            {
                "priority": 30,
                "action": "defend_away_from_camp",
                "direction": lure_direction,
                "reason": "已核实具备护甲与武器且远离营地核心区，可在营地外稳健走位清剿",
            }
        )
    elif posture == "prepare_away_from_camp":
        if event_state == "boss_window_prep":
            prep_reason = boss_window_info["reason"] or "临近季末巨兽刷新窗口，备好护甲武器与远离营地拉扯路线"
        else:
            prep_reason = "收到来袭预警，移至营地外围空旷处整备护甲武器与火源"
        if not combat_ready:
            prep_reason += "（当前战斗装备未齐，优先补齐护甲与武器，勿徒手硬拼）"
        priority_actions.append(
            {
                "priority": 35,
                "action": "prepare_away_from_camp",
                "direction": lure_direction,
                "reason": prep_reason,
            }
        )

    if full_moon_info["is_full_moon"]:
        if full_moon_info["nearby_pig_risk"]:
            pigs_str = "、".join(full_moon_info["nearby_pig_entities"])
            priority_actions.append(
                {
                    "priority": 40,
                    "action": "avoid_werepig_danger",
                    "prefabs": list(full_moon_info["nearby_pig_entities"]),
                    "reason": f"月圆之夜全场免费照明无需怕黑，但附近检测到 {pigs_str}，警惕猪人变身疯猪立即远离猪屋",
                }
            )
        else:
            priority_actions.append(
                {
                    "priority": 45,
                    "action": "full_moon_advisory",
                    "reason": "月圆之夜整夜自带照明（无需因黑暗恐慌），夜间切勿靠近猪人与猪屋以防疯猪袭击",
                }
            )

    priority_actions.sort(key=lambda row: (row["priority"], row["action"]))

    # 7. Concise Chinese summary lines.
    summary_lines = _build_summary_lines(
        event_state=event_state,
        active_threats=active_threats,
        must_leave_camp=must_leave_camp,
        lure_direction=lure_direction,
        dist_to_camp=dist_to_camp,
        fire_risk=fire_risk,
        posture=posture,
        gear_readiness=gear_readiness,
        full_moon_info=full_moon_info,
        boss_window_info=boss_window_info,
    )

    return {
        "event_state": event_state,
        "active_threats": active_threats,
        "must_leave_camp": must_leave_camp,
        "lure_direction": lure_direction,
        "lure_vector": lure_vector,
        "lure_directive": lure_directive,
        "fire_risk": fire_risk,
        "posture": posture,
        "gear_readiness": gear_readiness,
        "full_moon_info": full_moon_info,
        "boss_window_info": boss_window_info,
        "priority_actions": priority_actions,
        "summary_lines": summary_lines,
    }


def _build_summary_lines(
    *,
    event_state: str,
    active_threats: dict[str, Any],
    must_leave_camp: bool,
    lure_direction: str | None,
    dist_to_camp: float | None,
    fire_risk: bool,
    posture: str,
    gear_readiness: dict[str, Any],
    full_moon_info: dict[str, Any],
    boss_window_info: dict[str, Any],
) -> list[str]:
    state_cn = _EVENT_STATE_LABELS.get(event_state, event_state)
    posture_cn = _POSTURE_LABELS.get(posture, posture)
    dir_cn = _DIRECTION_LABELS.get(lure_direction) if lure_direction else None

    lines: list[str] = []

    # Line 1: Core event state + lure/fire urgency.
    if event_state == "calm":
        lines.append(f"【猎犬与Boss·{state_cn}】无猎犬/巨兽预警或月圆异常，姿态：{posture_cn}。")
    else:
        tags: list[str] = []
        if active_threats["bosses"]:
            tags.append(f"巨兽:{'/'.join(active_threats['bosses'])}")
        if active_threats["hounds"]:
            cnt = active_threats["hound_count"]
            tags.append(f"猎犬:{'/'.join(active_threats['hounds'])}×{cnt}")
        if active_threats["warnings"]:
            tags.append(f"预警:{'/'.join(active_threats['warnings'])}")
        if event_state == "boss_window_prep" and boss_window_info.get("expected_boss"):
            tags.append(f"高危窗口:{boss_window_info['expected_boss']}")
        tag_part = f"（{'，'.join(tags)}）" if tags else ""

        lure_part = ""
        if must_leave_camp:
            dist_txt = f"距营地{dist_to_camp:.1f}格" if dist_to_camp is not None else "营地警戒圈内"
            dir_txt = f"向{dir_cn}方拉离" if dir_cn else "立即拉离"
            lure_part = f"；{dist_txt}，必须{dir_txt}营地>{CAMP_SAFE_LURE_DISTANCE:.0f}格"
        fire_part = "；【防火警报】严禁在基地/树林旁击杀火猎犬" if fire_risk else ""

        lines.append(
            f"【猎犬与Boss·{state_cn}】{tag_part}姿态：{posture_cn}{lure_part}{fire_part}。"
        )

    # Line 2: Combat gear readiness (only when non-calm non-full_moon or when gear action needed).
    if event_state in ("boss_active", "boss_warning", "hound_active", "hound_warning", "boss_window_prep"):
        if gear_readiness["recommended_equip"]:
            rec = "、".join(gear_readiness["recommended_equip"])
            lines.append(f"装备核查：背包已有 {rec} 未穿戴，接敌前立即装备。")
        elif gear_readiness["combat_ready"]:
            eq_list = gear_readiness["equipped_armor"][:1] + gear_readiness["equipped_weapon"][:1]
            eq_txt = "、".join(eq_list) if eq_list else "护甲与武器"
            lines.append(f"装备核查：已核实具备战备（{eq_txt}），切勿在营地内缠斗。")
        else:
            missing: list[str] = []
            if not gear_readiness["has_armor"]:
                missing.append("护甲")
            if not gear_readiness["has_weapon"]:
                missing.append("武器")
            lines.append(f"装备核查：缺少{'与'.join(missing)}，严禁徒手硬拼，以风筝拉扯脱险为先。")

    # Line 3: Full moon illumination + werepig warning.
    if full_moon_info["is_full_moon"]:
        if full_moon_info["nearby_pig_risk"]:
            pigs = "、".join(full_moon_info["nearby_pig_entities"])
            lines.append(f"月圆提示：整夜免费照明（无需怕黑），但附近发现 {pigs}，警惕变身疯猪远离猪屋！")
        else:
            lines.append("月圆提示：整夜免费照明（无需怕黑），夜间请远离猪人与猪屋以防疯猪。")

    return lines[:3]


def format_boss_hound_brief(result: dict[str, Any] | None) -> str:
    """Format a concise 1-3 line Chinese brief from ``evaluate_periodic_events``."""
    if not isinstance(result, dict) or not result:
        return "【猎犬与Boss·状态未知】观测不足，保持远离营地警戒并先核实护甲武器。"

    raw_lines = result.get("summary_lines")
    if isinstance(raw_lines, list):
        cleaned = [line.strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if cleaned:
            return "\n".join(cleaned[:3])

    event_state = _clean_str(result.get("event_state"), default="calm")
    state_cn = _EVENT_STATE_LABELS.get(event_state, event_state)
    posture = _clean_str(result.get("posture"), default="normal")
    posture_cn = _POSTURE_LABELS.get(posture, posture)
    lure_dir = result.get("lure_direction")
    dir_cn = _DIRECTION_LABELS.get(lure_dir) if isinstance(lure_dir, str) else None

    leave_part = ""
    if result.get("must_leave_camp"):
        leave_part = f"，向{dir_cn}方撤离营地>{CAMP_SAFE_LURE_DISTANCE:.0f}格" if dir_cn else "，立即远离营地"
    fire_part = "，注意防火勿在营地内杀火狗" if result.get("fire_risk") else ""
    return f"【猎犬与Boss·{state_cn}】姿态：{posture_cn}{leave_part}{fire_part}。"


__all__ = [
    "AREA",
    "ARMOR_PREFABS",
    "BASE_SMASHER_BOSSES",
    "CAMP_SAFE_LURE_DISTANCE",
    "FIRE_HOUND_PREFABS",
    "FULL_MOON_DAYS",
    "HOUND_PREFABS",
    "SEASONAL_BOSSES",
    "WEAPON_PREFABS",
    "evaluate_periodic_events",
    "format_boss_hound_brief",
]
