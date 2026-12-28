"""Thread-safe, fault-isolated controller bridge connecting ExtendedAdvisorHub,
buddy_action_validator, buddy_mod_primitives_spec, and buddy_decision_explainer
into buddy_camp.py and controller.py.

Design guarantees:
- Singleton thread-safe ExtendedAdvisorHub with automatic world_id reset.
- Zero exceptions leaked into the live hot path for evaluation / spectator output.
- Strictly bounded compact Chinese prompt blocks (<= 420 chars by default) that
  never invent items, coordinates, or completed states.
- Per-(world_id, slot) deduplicated, secret-sanitized spectator lines (<= 120 chars).
- Hard safety plan firewall raising ValueError with concise Chinese feedback so
  controller.py's 2-attempt retry loop can immediately self-correct, while avoiding
  false positives on minimal mock observations in unit tests.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

from collections.abc import Mapping
import json
import math
import os
import re
import sys
import threading
import time
from typing import Any

_ROOT_DIR = str(PROJECT_ROOT)
_FERN_PY = os.path.join(_ROOT_DIR, "Fern-DST", "python")
for _p in (_ROOT_DIR, _FERN_PY):
    if _p not in sys.path:
        sys.path.append(_p)

from team_capabilities.execution.buddy_action_validator import (  # noqa: E402
    RULE_HALLUCINATED_BUILDING,
    RULE_HALLUCINATED_CONTAINER,
    RULE_HALLUCINATED_PLOT,
    RULE_REFUEL_SAFETY,
    RULE_UNVERIFIED_CONTAINER,
    format_rejection_feedback,
    validate_and_sanitize_plan,
)
from team_capabilities.planning.buddy_advisor_hub import adapt_avoid_zones_for_rendezvous  # noqa: E402
from team_capabilities.planning.buddy_advisor_hub_v2_adapter import ExtendedAdvisorHub  # noqa: E402
from team_capabilities.runtime.buddy_config import (  # noqa: E402
    buddy_entry,
    buddy_names,
    load_config,
    role_of,
)
from team_capabilities.observability.buddy_decision_explainer import (  # noqa: E402
    _sanitize_text,
    _truncate_zh,
    explain_turn,
    format_player_feed,
)
from team_capabilities.camp.buddy_fuel_manager import is_forbidden_fuel  # noqa: E402
from team_capabilities.execution.buddy_mod_primitives_spec import (  # noqa: E402
    NEXTGEN_PRIMITIVES,
    PORTABLE_LIGHT_ITEMS,
    PROTECTED_DROP_ITEMS,
    validate_nextgen_action,
)

DEFAULT_PROMPT_MAX_CHARS: int = 420
DEFAULT_SPECTATOR_MAX_CHARS: int = 120

_LOCK = threading.RLock()
_HUB: ExtendedAdvisorHub | None = None
_CURRENT_WORLD_ID: str | None = None
_LAST_EXPLAIN: dict[tuple[str, str], str] = {}
_THREAD_LOCAL = threading.local()

_SEASON_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
}

_EXTRA_SECRET_RE = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{4,}"
    r"|gh[pousr]_[A-Za-z0-9_]{4,}"
    r"|AIza[0-9A-Za-z_-]{6,}"
    r"|AKIA[0-9A-Z]{8,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{4,}"
    r"|(?:api[_-]?key|token|secret|password|passwd)\s*[:=]\s*\S+"
    r")",
    re.IGNORECASE,
)

_CRAFT_ITEM_ZH: dict[str, str] = {
    "torch": "火把",
    "axe": "斧头",
    "pickaxe": "鹤嘴锄",
    "shovel": "铲子",
    "spear": "长矛",
    "backpack": "背包",
    "campfire": "营火",
    "firepit": "石头火坑",
    "hammer": "锤子",
    "farm_hoe": "园艺锄",
    "wateringcan": "浇水壶",
}

_SUPPRESSED_ZH: dict[str, str] = {
    "harvest": "农活",
    "rendezvous": "物资交接",
    "chatter": "闲聊",
}

STARVATION_EMPTY_HUNGER_RATIO: float = 0.45
STARVATION_CRITICAL_HUNGER_RATIO: float = 0.25

STARVATION_ALERT_DEFAULT: str = (
    "断粮急警：饱食低且无安全口粮，立即停探索/施工就近采食或回营向队友求援"
)
STARVATION_ALERT_WATHGRITHR: str = (
    "断粮急警：女武神仅吃肉/肉蛋料理，立即向营地锅/队友取肉或清近处小怪"
)
TORCH_LOW_FUEL_THRESHOLD: float = 0.55
TORCH_RESERVE_ALERT_LOW: str = (
    "火把余量预警：随身火把燃料不足55%，入夜前务必攒草×2+树枝×2造新火把防熄灭"
)
TORCH_RESERVE_ALERT_DUSK_EMPTY: str = (
    "火把缺口预警：黄昏尚无随身火把，入夜前务必攒草×2+树枝×2造火把防查理"
)
CARNIVORE_PREP_HUNGER_RATIO: float = 0.68
CARNIVORE_PREP_ALERT: str = (
    "女武神提前备肉：仅吃肉/肉蛋料理，尽早猎蜘蛛/青蛙/兔子或向营地烹饪锅取肉丸"
)
WATHGRITHR_ARM_READY_ALERT: str = (
    "女武神神装材料已齐：立刻0科技造战斗长矛/头盔(无配方先查recipes wathgrithr)并装备守营"
)
WATHGRITHR_ARM_GATHER_ALERT: str = (
    "女武神先备头盔(2金2石)与战斗长矛(2枝2燧2金)，守营拦犬，余暇再制陷阱"
)
_DURABLE_LIGHT_PREFABS: frozenset[str] = frozenset({"lantern", "minerhat", "molehat", "lighter"})

_CARNIVORE_CHARACTERS: frozenset[str] = frozenset({"wathgrithr", "wigfrid"})

_DEFAULT_SLOT_DISPLAY_NAMES: dict[str, str] = {
    "buddy1": "肥鱼",
    "buddy2": "小克",
    "buddy3": "阿吉",
    "buddy4": "小妮",
}

_UNVERIFIED_ANCHOR_STATUSES: frozenset[str] = frozenset(
    {"unverified", "guessed", "stale", "missing", "invalid"}
)

_UNSAFE_FOOD_PREFABS: frozenset[str] = frozenset(
    {
        "monstermeat",
        "cookedmonstermeat",
        "monstermeat_dried",
        "monsterlasagna",
        "wetgoop",
        "spoiled_food",
        "rot",
        "spoiled_fish",
        "spoiled_fish_small",
        "red_cap",
        "red_cap_cooked",
        "green_cap",
        "durian",
        "durian_cooked",
        "batwing",
        "deerclops_eyeball",
        "minotaurhorn",
        "glommerfuel",
        "phlegm",
        "rottenegg",
    }
)

_SAFE_MEAT_EGG_FOODS: frozenset[str] = frozenset(
    {
        "cookedmeat",
        "cookedsmallmeat",
        "meat_dried",
        "smallmeat_dried",
        "drumstick_cooked",
        "froglegs_cooked",
        "fish_cooked",
        "fishmeat_cooked",
        "fishmeat_small_cooked",
        "eel_cooked",
        "barnacle_cooked",
        "batwing_cooked",
        "trunk_cooked",
        "plantmeat_cooked",
        "bird_egg_cooked",
        "tallbirdegg_cooked",
        "meatballs",
        "meaty_stew",
        "bonestew",
        "pierogi",
        "perogies",
        "baconeggs",
        "baconandeggs",
        "honeyham",
        "honeynuggets",
        "turkeydinner",
        "frogglebunwich",
        "kabobs",
        "fishsticks",
        "fishtacos",
        "surfnturf",
        "seafoodgumbo",
        "californiaroll",
        "ceviche",
        "unagi",
        "hotchili",
        "bunnystew",
        "justeggs",
        "talleggs",
        "lobsterbisque",
        "lobsterdinner",
        "pepperpopper",
        "figkabab",
        "barnaclesushi",
        "barnaclinguine",
        "barnaclepita",
        "koalefig_trunk",
        "frogfishbowl",
        "moqueca",
    }
)

_SAFE_FALLBACK_FOODS: frozenset[str] = _SAFE_MEAT_EGG_FOODS | frozenset(
    {
        "berries",
        "berries_cooked",
        "berries_juicy",
        "berries_juicy_cooked",
        "carrot",
        "carrot_cooked",
        "potato",
        "potato_cooked",
        "tomato",
        "tomato_cooked",
        "corn",
        "corn_cooked",
        "pumpkin",
        "pumpkin_cooked",
        "eggplant",
        "eggplant_cooked",
        "dragonfruit",
        "dragonfruit_cooked",
        "watermelon",
        "watermelon_cooked",
        "asparagus",
        "asparagus_cooked",
        "garlic_cooked",
        "onion_cooked",
        "pepper_cooked",
        "cactus_meat_cooked",
        "cactus_flower",
        "green_cap_cooked",
        "cookedgreen_cap",
        "blue_cap_cooked",
        "butterflywings",
        "honey",
        "ratatouille",
        "dragonpie",
        "trailmix",
        "fistfullofjam",
        "fruitmedley",
        "jammypreserves",
        "pumpkincookie",
        "taffy",
        "waffles",
        "bananapop",
        "icecream",
        "watermelonicle",
        "stuffedeggplant",
        "flowersalad",
        "guacamole",
        "mandrakesoup",
        "powcake",
        "potatotornado",
        "salsa",
        "mashedpotatoes",
        "vegstinger",
        "asparagussoup",
        "gazpacho",
        "freshfruitcrepes",
        "figatoni",
        "beefalotreat",
    }
)


# ---------------------------------------------------------------------------
# Pure Defensive Helpers
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _clean_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _normalize_world_id(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if type(value) is int:
        return str(value)
    return ""


def _sanitize_line(text: Any, *, max_chars: int = DEFAULT_SPECTATOR_MAX_CHARS) -> str:
    if not isinstance(text, str):
        return ""
    flat = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "｜")
    scrubbed = _EXTRA_SECRET_RE.sub("", flat)
    cleaned = _sanitize_text(scrubbed, strip_snake_jargon=True)
    cleaned = _EXTRA_SECRET_RE.sub("", cleaned).strip(" ｜，。；：、,;:")
    if not cleaned:
        return ""
    return _truncate_zh(cleaned, max_chars)


def _json_len(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False))


def _dedup_clean_items(items: list[str], *, limit: int, item_max_chars: int = 44) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        clean = _sanitize_line(raw, max_chars=item_max_chars)
        if not clean or clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# Live Telemetry Crisis Guards (Starvation Cliff & Distance Telemetry)
# ---------------------------------------------------------------------------


def _extract_xy(point: Any) -> tuple[float, float] | None:
    if not isinstance(point, Mapping):
        return None
    x = point.get("x")
    z = point.get("z")
    if not (_valid_num(x) and _valid_num(z)):
        return None
    return (float(x), float(z))


def _is_verified_anchor(point: Any) -> bool:
    if not isinstance(point, Mapping):
        return False
    if point.get("verified") is False:
        return False
    status = point.get("status")
    if isinstance(status, str) and status.strip().lower() in _UNVERIFIED_ANCHOR_STATUSES:
        return False
    return _extract_xy(point) is not None


def _extract_obs_xy(obs: Any) -> tuple[float, float] | None:
    obs_dict = _as_dict(obs)
    buddy = _as_dict(obs_dict.get("buddy"))
    for candidate in (
        buddy.get("position"),
        buddy.get("pos"),
        obs_dict.get("position"),
        obs_dict.get("pos"),
    ):
        xy = _extract_xy(candidate)
        if xy is not None:
            return xy
    return None


def _extract_inventory_map(obs: dict[str, Any]) -> tuple[dict[str, int], set[str]]:
    buddy = _as_dict(obs.get("buddy"))
    raw_inv = buddy.get("inventory") if "inventory" in buddy else obs.get("inventory")
    counts: dict[str, int] = {}
    explicit_zero: set[str] = set()
    if isinstance(raw_inv, Mapping):
        for k, v in raw_inv.items():
            prefab = _clean_str(k).lower()
            if not prefab or not _valid_num(v):
                continue
            qty = int(v)
            if qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
            else:
                explicit_zero.add(prefab)
    elif isinstance(raw_inv, list):
        for entry in raw_inv:
            if not isinstance(entry, Mapping):
                continue
            prefab = _clean_str(entry.get("prefab") or entry.get("name") or entry.get("item")).lower()
            if not prefab:
                continue
            raw_qty = entry.get("count", 1)
            if not _valid_num(raw_qty):
                continue
            qty = int(raw_qty)
            if qty > 0:
                counts[prefab] = counts.get(prefab, 0) + qty
            else:
                explicit_zero.add(prefab)
    explicit_zero.difference_update(counts.keys())
    return counts, explicit_zero


def _count_safe_carried_foods(obs: dict[str, Any], *, is_carnivore: bool) -> int:
    inv_counts, explicit_zero = _extract_inventory_map(obs)
    raw_foods = obs.get("foods")

    if isinstance(raw_foods, list):
        total = 0
        for entry in raw_foods:
            if not isinstance(entry, Mapping):
                continue
            prefab = _clean_str(entry.get("prefab") or entry.get("name")).lower()
            if not prefab or "seeds" in prefab or prefab in _UNSAFE_FOOD_PREFABS:
                continue

            hd = entry.get("hunger_delta")
            if not (_valid_num(hd) and float(hd) > 0.0):
                continue

            hl = entry.get("health_delta")
            if hl is not None:
                if not (_valid_num(hl) and float(hl) >= 0.0):
                    continue
            elif prefab not in _SAFE_FALLBACK_FOODS:
                continue

            sn = entry.get("sanity_delta")
            if sn is not None:
                if not (_valid_num(sn) and float(sn) >= 0.0):
                    continue
            elif prefab not in _SAFE_FALLBACK_FOODS:
                continue

            if is_carnivore:
                foodtype = _clean_str(entry.get("foodtype") or entry.get("food_type")).lower()
                if foodtype:
                    if foodtype not in ("meat", "egg"):
                        continue
                elif prefab not in _SAFE_MEAT_EGG_FOODS:
                    continue

            if prefab in explicit_zero:
                continue

            raw_cnt = entry.get("count")
            if raw_cnt is not None:
                if not (_valid_num(raw_cnt) and int(raw_cnt) > 0):
                    continue
                qty = int(raw_cnt)
                if prefab in inv_counts:
                    qty = min(qty, inv_counts[prefab])
            else:
                qty = inv_counts.get(prefab, 1)

            if qty > 0:
                total += qty
        return total

    # Fallback ONLY when obs omits the "foods" key completely (raw_foods is None).
    if raw_foods is None:
        allowed = _SAFE_MEAT_EGG_FOODS if is_carnivore else _SAFE_FALLBACK_FOODS
        return sum(qty for prefab, qty in inv_counts.items() if prefab in allowed and qty > 0)

    return 0


def _is_active_escape_or_threat(obs: dict[str, Any]) -> bool:
    buddy = _as_dict(obs.get("buddy"))
    if obs.get("escape") or buddy.get("escape"):
        return True
    for enemy in _as_list(obs.get("enemies")):
        if not isinstance(enemy, Mapping):
            continue
        if enemy.get("targeting_buddy"):
            return True
        if enemy.get("hostile"):
            dist = enemy.get("distance")
            if dist is None or (_valid_num(dist) and float(dist) < 12.0):
                return True
    return False


def _compute_live_crisis_guards(
    slot: str,
    obs: dict[str, Any] | None,
    all_alive_obs: Mapping[str, Any] | None,
    *,
    camp_anchor: Any = None,
) -> dict[str, Any]:
    """Pure, zero-I/O live-telemetry guard for starvation cliffs and position telemetry.

    Never mutates inputs and never raises.
    """
    safe_slot = _clean_str(slot, default="buddy1")
    obs_dict = _as_dict(obs)
    buddy = _as_dict(obs_dict.get("buddy"))
    world = _as_dict(obs_dict.get("world"))
    places = _as_dict(obs_dict.get("places"))

    char = _clean_str(
        buddy.get("prefab") or buddy.get("character") or obs_dict.get("character")
    ).lower()
    is_carnivore = char in _CARNIVORE_CHARACTERS

    # 1. Starvation Cliff Guard (Tier-0)
    hunger = buddy.get("hunger")
    hunger_max = buddy.get("hunger_max")
    hunger_ratio: float | None = None
    if _valid_num(hunger) and _valid_num(hunger_max) and float(hunger_max) > 0.0:
        hunger_ratio = max(0.0, float(hunger) / float(hunger_max))

    safe_food_count = _count_safe_carried_foods(obs_dict, is_carnivore=is_carnivore)

    starvation_alert: str | None = None
    if hunger_ratio is not None and (
        (hunger_ratio <= STARVATION_EMPTY_HUNGER_RATIO and safe_food_count == 0)
        or hunger_ratio <= STARVATION_CRITICAL_HUNGER_RATIO
    ):
        starvation_alert = (
            STARVATION_ALERT_WATHGRITHR if is_carnivore else STARVATION_ALERT_DEFAULT
        )

    # 2. Distances for diagnostics only
    self_xy = _extract_obs_xy(obs_dict)
    anchor_xy: tuple[float, float] | None = None
    for candidate in (
        camp_anchor,
        places.get("home"),
        obs_dict.get("camp_portal"),
        places.get("portal"),
    ):
        if _is_verified_anchor(candidate):
            anchor_xy = _extract_xy(candidate)
            if anchor_xy is not None:
                break

    camp_distance: float | None = None
    if self_xy is not None and anchor_xy is not None:
        camp_distance = round(math.hypot(self_xy[0] - anchor_xy[0], self_xy[1] - anchor_xy[1]), 2)

    self_wid = _normalize_world_id(world.get("world_id"))
    max_peer_distance: float | None = None
    if self_xy is not None and isinstance(all_alive_obs, Mapping):
        for other_slot, other_entry in all_alive_obs.items():
            if not isinstance(other_slot, str) or other_slot == safe_slot:
                continue
            if isinstance(other_entry, Mapping) and isinstance(other_entry.get("observation"), Mapping):
                other_obs = dict(other_entry["observation"])
            elif isinstance(other_entry, Mapping):
                other_obs = dict(other_entry)
            else:
                continue
            if _as_dict(other_obs.get("buddy")).get("dead"):
                continue
            other_wid = _normalize_world_id(_as_dict(other_obs.get("world")).get("world_id"))
            if self_wid and other_wid and other_wid != self_wid:
                continue
            other_xy = _extract_obs_xy(other_obs)
            if other_xy is None:
                continue
            dist = round(math.hypot(self_xy[0] - other_xy[0], self_xy[1] - other_xy[1]), 2)
            if max_peer_distance is None or dist > max_peer_distance:
                max_peer_distance = dist

    in_escape = _is_active_escape_or_threat(obs_dict)

    # 3. Low-fuel torch reserve guard & proactive carnivore early-meat prep
    phase_str = _clean_str(world.get("phase")).lower()
    is_dead = bool(buddy.get("dead"))
    torch_reserve_alert: str | None = None
    torch_min_fuel: float | None = None
    if not is_dead and phase_str in ("day", "dusk"):
        equip_list = _as_list(obs_dict.get("equipment"))
        inv_map = _as_dict(buddy.get("inventory"))
        has_durable_light = any(
            _clean_str(e.get("prefab")).lower() in _DURABLE_LIGHT_PREFABS and e.get("usable", True)
            for e in equip_list
            if isinstance(e, Mapping)
        ) or any(_valid_num(inv_map.get(p)) and float(inv_map[p]) >= 1 for p in _DURABLE_LIGHT_PREFABS)
        if not has_durable_light:
            torches = [
                e
                for e in equip_list
                if isinstance(e, Mapping) and _clean_str(e.get("prefab")).lower() == "torch"
            ]
            torch_inv_cnt = int(inv_map.get("torch")) if _valid_num(inv_map.get("torch")) and float(inv_map["torch"]) > 0 else 0
            torch_cnt = max(len(torches), torch_inv_cnt)
            fuels = [
                float(e["fuel_percent"])
                for e in torches
                if _valid_num(e.get("fuel_percent"))
            ]
            if fuels:
                torch_min_fuel = round(min(fuels), 3)
            if torch_cnt == 0 and phase_str == "dusk":
                torch_reserve_alert = TORCH_RESERVE_ALERT_DUSK_EMPTY
            elif torch_cnt == 1 and torch_min_fuel is not None and torch_min_fuel < TORCH_LOW_FUEL_THRESHOLD:
                torch_reserve_alert = TORCH_RESERVE_ALERT_LOW

    carnivore_prep_alert: str | None = None
    if (
        not is_dead
        and is_carnivore
        and not starvation_alert
        and hunger_ratio is not None
        and hunger_ratio <= CARNIVORE_PREP_HUNGER_RATIO
        and safe_food_count == 0
    ):
        carnivore_prep_alert = CARNIVORE_PREP_ALERT

    wathgrithr_arm_alert: str | None = None
    if not is_dead and is_carnivore and not starvation_alert:
        inv_map = _as_dict(buddy.get("inventory"))
        equip_prefabs = {
            _clean_str(e.get("prefab")).lower()
            for e in _as_list(obs_dict.get("equipment"))
            if isinstance(e, Mapping)
        }
        has_spear = (
            "spear_wathgrithr" in equip_prefabs
            or (_valid_num(inv_map.get("spear_wathgrithr")) and float(inv_map["spear_wathgrithr"]) >= 1)
        )
        has_hat = (
            "wathgrithrhat" in equip_prefabs
            or (_valid_num(inv_map.get("wathgrithrhat")) and float(inv_map["wathgrithrhat"]) >= 1)
        )
        if not has_spear or not has_hat:
            gold = float(inv_map["goldnugget"]) if _valid_num(inv_map.get("goldnugget")) else 0.0
            twigs = float(inv_map["twigs"]) if _valid_num(inv_map.get("twigs")) else 0.0
            flint = float(inv_map["flint"]) if _valid_num(inv_map.get("flint")) else 0.0
            rocks = float(inv_map["rocks"]) if _valid_num(inv_map.get("rocks")) else 0.0
            spear_ready = (not has_spear) and gold >= 2 and twigs >= 2 and flint >= 2
            hat_ready = (not has_hat) and gold >= 2 and rocks >= 2
            wathgrithr_arm_alert = WATHGRITHR_ARM_READY_ALERT if (spear_ready or hat_ready) else WATHGRITHR_ARM_GATHER_ALERT

    return {
        "slot": safe_slot,
        "character": char,
        "hunger_ratio": round(hunger_ratio, 4) if hunger_ratio is not None else None,
        "safe_food_count": safe_food_count,
        "starvation_alert": starvation_alert,
        "starvation_tier": 0 if starvation_alert else None,
        "camp_distance": camp_distance,
        "max_peer_distance": max_peer_distance,
        # Retain the old telemetry schema without steering exploration.
        "drift_alert": None,
        "drift_tier": None,
        "radius_cap": None,
        "in_escape_or_threat": in_escape,
        "torch_min_fuel": torch_min_fuel,
        "torch_reserve_alert": torch_reserve_alert,
        "carnivore_prep_alert": carnivore_prep_alert,
        "wathgrithr_arm_alert": wathgrithr_arm_alert,
    }


def _resolve_member_names(
    cfg: dict[str, Any] | None,
    members: Mapping[str, Any],
    explicit_names: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Resolve display names for 2..4 buddy slots without dropping buddy3/buddy4."""
    resolved: dict[str, str] = {}
    try:
        resolved.update(buddy_names(cfg, dict(members)))
    except Exception:
        pass
    for slot, row in members.items():
        if not isinstance(slot, str) or not slot:
            continue
        live_name = ""
        if isinstance(row, Mapping):
            obs = _as_dict(row.get("observation"))
            live_name = _clean_str(
                obs.get("buddy_name")
                or _as_dict(obs.get("buddy")).get("name")
                or row.get("name")
            )
        if live_name:
            resolved[slot] = live_name
        elif slot not in resolved or not resolved[slot]:
            resolved[slot] = _DEFAULT_SLOT_DISPLAY_NAMES.get(slot, slot)
    if isinstance(explicit_names, Mapping):
        for k, v in explicit_names.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                resolved[k] = v.strip()
    return resolved


# ---------------------------------------------------------------------------
# Singleton Hub & World Lifecycle Management
# ---------------------------------------------------------------------------


def get_hub() -> ExtendedAdvisorHub:
    """Return the process-wide thread-safe ExtendedAdvisorHub singleton."""
    global _HUB
    with _LOCK:
        if _HUB is None:
            hub = ExtendedAdvisorHub()
            try:
                from team_capabilities.planning.buddy_advisor_hub_v3_plugins import register_v3_plugins

                register_v3_plugins(hub)
            except ImportError:
                pass
            _HUB = hub
        return _HUB


def reset_world(world_id: str | None = None) -> None:
    """Reset hub state and spectator dedup cache for a world transition."""
    global _CURRENT_WORLD_ID
    norm = _normalize_world_id(world_id) if world_id is not None else None
    with _LOCK:
        hub = get_hub()
        hub.reset(norm)
        _CURRENT_WORLD_ID = norm
        _LAST_EXPLAIN.clear()
    _THREAD_LOCAL.last_attach = None


def reset_all() -> None:
    """Full state reset helper for unit tests and clean restarts."""
    global _HUB, _CURRENT_WORLD_ID
    with _LOCK:
        if _HUB is not None:
            _HUB.reset(None)
        _HUB = None
        _CURRENT_WORLD_ID = None
        _LAST_EXPLAIN.clear()
    _THREAD_LOCAL.last_attach = None


def _ensure_world_synced(world_id: str) -> None:
    global _CURRENT_WORLD_ID
    with _LOCK:
        if _CURRENT_WORLD_ID is not None and world_id != _CURRENT_WORLD_ID:
            hub = get_hub()
            hub.reset(world_id)
            _LAST_EXPLAIN.clear()
            _THREAD_LOCAL.last_attach = None
        _CURRENT_WORLD_ID = world_id


# ---------------------------------------------------------------------------
# Compact Prompt Block Builder (<= max_chars)
# ---------------------------------------------------------------------------


def _shrink_prompt_block(block: dict[str, Any], max_chars: int) -> dict[str, Any]:
    """Deterministically enforce ``len(json.dumps(block, ensure_ascii=False)) <= max_chars``."""
    cap = max(48, int(max_chars)) if _valid_num(max_chars) else DEFAULT_PROMPT_MAX_CHARS
    out = dict(block)
    for key in ("警戒", "重点提示", "禁止项", "下一步建议"):
        if isinstance(out.get(key), list):
            out[key] = list(out[key])

    if _json_len(out) <= cap:
        return out

    # Step 1: Trim list entries from lowest-priority fields first.
    for key in ("下一步建议", "重点提示", "禁止项", "警戒"):
        while isinstance(out.get(key), list) and out[key] and _json_len(out) > cap:
            out[key].pop()
            if not out[key]:
                out.pop(key, None)

    if _json_len(out) <= cap:
        return out

    # Step 2: Shrink string lengths inside remaining lists/fields.
    for key in ("重点提示", "禁止项", "下一步建议", "警戒"):
        if _json_len(out) <= cap:
            break
        val = out.get(key)
        if isinstance(val, list):
            out[key] = [_truncate_zh(str(x), 18) for x in val if x]
        elif isinstance(val, str):
            out[key] = _truncate_zh(val, 18)

    if _json_len(out) <= cap:
        return out

    # Step 3: Drop optional keys in reverse priority order until under budget.
    for key in ("下一步建议", "建议半径", "禁止项", "警戒", "重点提示"):
        if _json_len(out) <= cap:
            break
        out.pop(key, None)

    if _json_len(out) > cap and isinstance(out.get("阶段"), str):
        avail = max(4, cap - 16)
        out["阶段"] = _truncate_zh(out["阶段"], avail)

    return out


def compact_prompt_block(
    hub_result: dict[str, Any] | None,
    max_chars: int = DEFAULT_PROMPT_MAX_CHARS,
) -> dict[str, Any]:
    """Extract compact, high-signal, non-redundant Chinese guidance for the LLM prompt.

    Never invents items, coordinates, or completed states.
    Strictly capped so ``len(json.dumps(result, ensure_ascii=False)) <= max_chars``.
    """
    if not isinstance(hub_result, dict) or not hub_result:
        return {}

    raw_core = hub_result.get("core")
    core = raw_core if isinstance(raw_core, dict) else hub_result
    plugins = _as_dict(hub_result.get("plugins"))
    directives = _as_dict(core.get("directives"))
    modules = _as_dict(core.get("modules"))

    season = _clean_str(hub_result.get("season") or core.get("season"), default="autumn").lower()
    season_zh = _SEASON_ZH.get(season, "当前")
    slot = _clean_str(hub_result.get("slot") or core.get("slot"), default="buddy1")

    exp = explain_turn(hub_result, slot=slot, max_chars=72)
    category = _clean_str(exp.get("category"), default="normal_routine")
    severity = _clean_str(exp.get("severity"), default="info")
    headline = _clean_str(exp.get("headline"))

    night = _as_dict(plugins.get("night_safety"))
    boss = _as_dict(plugins.get("boss_hound"))
    equip = _as_dict(plugins.get("equipment_planner"))
    fuel = _as_dict(plugins.get("fuel_manager"))
    wicker = _as_dict(plugins.get("wicker_books"))
    respawn = _as_dict(plugins.get("respawn_recovery"))
    recipes = _as_dict(plugins.get("recipes_planner"))

    threat = _as_dict(modules.get("threat"))
    medical = _as_dict(modules.get("medical"))
    winter = _as_dict(modules.get("winter"))
    warm = _as_dict(modules.get("warm"))
    sanitation = _as_dict(modules.get("sanitation"))

    live_guards = _as_dict(hub_result.get("live_guards"))
    starvation_alert = _clean_str(live_guards.get("starvation_alert"))
    torch_reserve_alert = _clean_str(live_guards.get("torch_reserve_alert"))
    carnivore_prep_alert = _clean_str(live_guards.get("carnivore_prep_alert"))
    wathgrithr_arm_alert = _clean_str(live_guards.get("wathgrithr_arm_alert"))
    guard_char = _clean_str(live_guards.get("character")).lower()

    # 1. Stage / phase label (阶段)
    stage_map = {
        "manual": "手动指令",
        "charlie_darkness": "暗夜保命",
        "boss_lure": "巨兽/猎犬警戒",
        "threat_evade": "威胁避险",
        "emergency_rescue": "紧急救援",
        "medical_sanity": "伤病恢复",
        "thermal_crisis": "温控警戒",
        "respawn_recovery": "复活恢复",
        "harvest_farm": "农田收种",
        "rendezvous": "队友会合",
        "sanitation": "背包整理",
    }
    mode_zh = stage_map.get(category)
    if not mode_zh:
        if bool(directives.get("emergency_mode")):
            mode_zh = "紧急避险"
        elif starvation_alert:
            mode_zh = "断粮急救"
        elif winter and _clean_str(winter.get("phase")) in ("late_autumn_prep", "winter"):
            mode_zh = "备冬/过冬"
        else:
            mode_zh = "常规推进"
    stage_label = f"{season_zh}·{mode_zh}"

    # 2. Alerts (警戒)
    alerts: list[str] = []
    if starvation_alert:
        alerts.append("断粮急警")

    night_risk = _clean_str(night.get("risk_level")).lower()
    if bool(night.get("charlie_imminent")) or night_risk == "critical":
        alerts.append("暗夜无光防查理")
    elif night_risk == "urgent" or bool(night.get("must_return_to_firepit")):
        alerts.append("天黑前返火源")

    boss_state = _clean_str(boss.get("event_state")).lower()
    if bool(boss.get("fire_risk")):
        alerts.append("火猎犬防纵火")
    elif bool(boss.get("must_leave_camp")) or boss_state in (
        "boss_active",
        "boss_warning",
        "hound_active",
        "hound_warning",
    ):
        alerts.append("巨兽/猎犬来袭")
    elif boss_state == "boss_window_prep":
        alerts.append("临近巨兽刷新")

    threat_status = _clean_str(threat.get("status"), default="clear").lower()
    if threat_status != "clear":
        alerts.append("附近有敌对威胁")

    if torch_reserve_alert:
        alerts.append("火把余量不足")

    if bool(medical.get("pause_risky_work")) or _clean_str(medical.get("health_tier")).lower() == "critical":
        alerts.append("生命/理智偏低")
    elif _clean_str(medical.get("sanity_tier")).lower() == "shadow_danger":
        alerts.append("理智过低防影怪")

    if bool(_as_dict(winter.get("thermal_status")).get("needs_immediate_warmup")):
        alerts.append("严寒失温风险")
    if warm and warm.get("active") is not False:
        summer = _as_dict(warm.get("summer_status"))
        spring = _as_dict(warm.get("spring_status"))
        if bool(_as_dict(summer.get("wildfire_alert")).get("smoldering_detected")):
            alerts.append("营地冒烟防自燃")
        elif bool(summer.get("any_overheating")):
            alerts.append("高温过热风险")
        if _clean_str(spring.get("worst_moisture_tier")).lower() == "wet_critical":
            alerts.append("春雨潮湿")

    fuel_urgency = _clean_str(fuel.get("urgency")).lower()
    if fuel_urgency == "critical":
        alerts.append("营地火源告急")

    # Collect standardized V3 specialist plugin signals (safety-alerting plugins first).
    v3_payloads: list[dict[str, Any]] = [
        val
        for val in plugins.values()
        if isinstance(val, dict)
        and val.get("active") is True
        and any(k in val for k in ("alerts", "tips", "avoid", "next_steps"))
    ]
    v3_payloads.sort(key=lambda item: 0 if item.get("alerts") else 1)

    for vp in v3_payloads:
        for item in _as_list(vp.get("alerts")):
            if isinstance(item, str) and item.strip():
                alerts.append(item.strip())

    clean_alerts = _dedup_clean_items(alerts, limit=3, item_max_chars=16)

    # 3. High-signal highlights (重点提示 <= 4)
    highlights: list[str] = []
    if starvation_alert:
        highlights.append(starvation_alert)
    if torch_reserve_alert:
        highlights.append(torch_reserve_alert)
    if carnivore_prep_alert:
        highlights.append(carnivore_prep_alert)
    if wathgrithr_arm_alert:
        highlights.append(wathgrithr_arm_alert)
    if headline:
        highlights.append(headline)
    for reason in _as_list(exp.get("reasons"))[:2]:
        if isinstance(reason, str) and reason.strip() and reason.strip() != headline:
            highlights.append(reason.strip())

    if fuel_urgency in ("critical", "high") and len(highlights) < 4:
        highlights.append("火坑或便携光源燃料偏低，优先按经济顺序补柴")
    if (equip.get("swap_actions") or equip.get("durability_warnings")) and len(highlights) < 4:
        highlights.append("注意及时切换或修补低耐久装备")
    if (wicker.get("recommended_actions") or wicker.get("warnings")) and len(highlights) < 4:
        highlights.append("结合角色特性与理智余量谨慎使用专属能力")
    if recipes.get("dish") and recipes.get("safe", True) and not directives.get("suppress_production") and len(highlights) < 4:
        highlights.append("已有安全料理组合，可在空闲烹饪锅制作")
    if _clean_str(sanitation.get("inventory_pressure")).lower() in ("tight", "full") and len(highlights) < 4:
        highlights.append("背包空间紧张，优先清理冗余或临期食物")
    for vp in v3_payloads:
        if len(highlights) >= 4:
            break
        if directives.get("suppress_production") and not vp.get("alerts"):
            continue
        for item in _as_list(vp.get("tips")):
            if isinstance(item, str) and item.strip():
                highlights.append(item.strip())
                if len(highlights) >= 4:
                    break

    clean_highlights = _dedup_clean_items(highlights, limit=4, item_max_chars=44)

    # 4. Prohibitions / guardrails (禁止项 <= 3)
    prohibitions: list[str] = []
    if starvation_alert:
        prohibitions.append("断粮急警期间禁止继续远行探索或非紧急施工")
    if bool(night.get("charlie_imminent")) or night_risk in ("critical", "urgent"):
        prohibitions.append("黑夜无火源时严禁卸下或切掉手持照明")
    if bool(boss.get("must_leave_camp")) or bool(boss.get("fire_risk")):
        prohibitions.append("严禁将巨兽或猎犬引向营地建筑区")

    suppressed_mods = [
        _SUPPRESSED_ZH.get(_clean_str(m).lower())
        for m in _as_list(directives.get("suppressed_modules"))
        if _SUPPRESSED_ZH.get(_clean_str(m).lower())
    ]
    if bool(directives.get("suppress_production")):
        if suppressed_mods:
            prohibitions.append(f"危机期间暂停{'、'.join(dict.fromkeys(suppressed_mods))}")
        else:
            prohibitions.append("危机期间暂停常规生产与远行")

    blocked_crafts = _as_dict(directives.get("blocked_crafts"))
    if blocked_crafts:
        labels = [_CRAFT_ITEM_ZH.get(k, k) for k in list(blocked_crafts.keys())[:3]]
        prohibitions.append(f"勿重复制作{'、'.join(labels)}")

    if equip.get("unequip_warnings") or equip.get("backpack_drop_warning"):
        prohibitions.append("切甲或换工具前避免无照明或误丢背包")

    for vp in v3_payloads:
        for item in _as_list(vp.get("avoid")):
            if isinstance(item, str) and item.strip():
                prohibitions.append(item.strip())

    clean_prohibitions = _dedup_clean_items(prohibitions, limit=3, item_max_chars=36)

    # 5. Next-step guidance (下一步建议 <= 2)
    next_steps: list[str] = []
    respawn_stage = _clean_str(respawn.get("stage")).lower()
    if respawn_stage == "dead_waiting_revive":
        next_steps.append("保持等待复活，暂不派发移动和生产")
    elif respawn_stage == "post_revive_stabilize":
        next_steps.append("先稳住生命、饱食与基础照明再考虑捡包")
    elif bool(night.get("charlie_imminent")) or night_risk == "critical":
        next_steps.append("立刻确保火把/提灯点亮或回到火坑光圈内")
    elif bool(boss.get("must_leave_camp")) or bool(boss.get("fire_risk")):
        next_steps.append("立即拉离营地并在开阔处周旋避险")
    elif starvation_alert:
        if guard_char in _CARNIVORE_CHARACTERS:
            next_steps.append("立即向营地锅/队友取肉或清近处小怪补食")
        else:
            next_steps.append("立即停探索/施工，就近采食或回营求援")
    elif threat_status != "clear":
        next_steps.append("先脱离敌对生物仇恨范围并复查状态")
    elif bool(medical.get("pause_risky_work")):
        next_steps.append("优先使用安全食物或回血道具恢复状态")
    elif bool(_as_dict(winter.get("thermal_status")).get("needs_immediate_warmup")):
        next_steps.append("尽快靠近火源烤暖或穿戴保暖装备")
    elif warm and warm.get("active") is not False and bool(_as_dict(_as_dict(warm.get("summer_status")).get("wildfire_alert")).get("smoldering_detected")):
        next_steps.append("优先扑灭冒烟点并检查雪球机燃料")
    elif night_risk == "urgent" or bool(night.get("must_return_to_firepit")):
        next_steps.append("天黑前返回火坑或备好火把")
    elif fuel_urgency in ("critical", "high"):
        next_steps.append("优先用松果/草/树枝/木头补充营地火源")
    elif torch_reserve_alert:
        next_steps.append("入夜前攒草×2+树枝×2造新火把收包备用")
    elif carnivore_prep_alert:
        next_steps.append("优先战斗头盔与战斗长矛，守营取肉丸，战后帐篷休养")
    elif wathgrithr_arm_alert:
        next_steps.append("优先0科技造战斗长矛+战斗头盔并装备，随后主动猎怪补肉")
    elif severity == "info" and not directives.get("suppress_production"):
        next_steps.append("按当前分工安全推进采集、备餐或营地建设")


    for vp in v3_payloads:
        if len(next_steps) >= 2:
            break
        if directives.get("suppress_production") and not vp.get("alerts"):
            continue
        for item in _as_list(vp.get("next_steps")):
            if isinstance(item, str) and item.strip():
                next_steps.append(item.strip())
                if len(next_steps) >= 2:
                    break

    suppressed_summary = _clean_str(exp.get("suppressed_summary"))
    if suppressed_summary and len(next_steps) < 2 and suppressed_summary not in clean_prohibitions:
        next_steps.append(suppressed_summary)

    clean_next = _dedup_clean_items(next_steps, limit=2, item_max_chars=38)

    # Assemble compact block
    block: dict[str, Any] = {
        "阶段": stage_label,
        "警戒": clean_alerts if clean_alerts else "正常",
    }

    radius = directives.get("effective_forage_radius_limit")
    effective_radius: int | None = (
        int(round(float(radius))) if (_valid_num(radius) and float(radius) > 0) else None
    )
    if effective_radius is not None and effective_radius > 0:
        block["建议半径"] = effective_radius

    if clean_highlights:
        block["重点提示"] = clean_highlights
    if clean_prohibitions:
        block["禁止项"] = clean_prohibitions
    if clean_next:
        block["下一步建议"] = clean_next

    return _shrink_prompt_block(block, max_chars=max_chars)


# ---------------------------------------------------------------------------
# Spectator Readout & Deduplication
# ---------------------------------------------------------------------------


def format_spectator_log(
    slot: str,
    name: str | None,
    hub_result: dict[str, Any] | None,
    *,
    world_id: str | None = None,
    dedup: bool = True,
    max_chars: int = DEFAULT_SPECTATOR_MAX_CHARS,
) -> str | None:
    """Produce a concise, sanitized one-line Chinese spectator readout (<= 120 chars).

    Deduplicates consecutive identical lines per ``(world_id, slot)`` via ``_LAST_EXPLAIN``
    so unchanged ticks do not spam the console.
    """
    if not isinstance(hub_result, dict) or not hub_result:
        return None

    cap = max(24, int(max_chars)) if _valid_num(max_chars) else DEFAULT_SPECTATOR_MAX_CHARS
    safe_slot = _clean_str(slot, default="unknown")
    safe_name = _sanitize_line(name, max_chars=20) if isinstance(name, str) else None
    resolved_name = safe_name or _DEFAULT_SLOT_DISPLAY_NAMES.get(safe_slot)

    try:
        exp = explain_turn(
            hub_result,
            slot=safe_slot,
            buddy_name=resolved_name or None,
            max_chars=cap,
        )
        raw_feed = format_player_feed(exp)
    except Exception:
        return None

    live_guards = _as_dict(hub_result.get("live_guards"))
    guard_msgs = [
        msg
        for msg in (
            _clean_str(live_guards.get("starvation_alert")),
        )
        if msg
    ]
    if guard_msgs:
        disp = resolved_name or _clean_str(exp.get("buddy_name")) or safe_slot
        prefix = f"[{disp}]"
        body = raw_feed.strip() if isinstance(raw_feed, str) else ""
        if body.startswith(prefix):
            body = body[len(prefix) :].lstrip(" ：:")
        guard_text = "｜".join(guard_msgs)
        combined = f"{prefix} {guard_text}"
        if body and body not in guard_text:
            combined = f"{combined}｜{body}"
        raw_feed = combined

    line = _sanitize_line(raw_feed, max_chars=cap)
    if not line:
        return None

    if not dedup:
        return line

    wid = _normalize_world_id(
        world_id
        if world_id is not None
        else (hub_result.get("world_id") or _as_dict(hub_result.get("core")).get("world_id") or "")
    )
    dedup_key = (wid, safe_slot)
    with _LOCK:
        if _LAST_EXPLAIN.get(dedup_key) == line:
            return None
        _LAST_EXPLAIN[dedup_key] = line
    return line


# ---------------------------------------------------------------------------
# Context Snapshot Evaluation (Fault-Isolated Hot Path)
# ---------------------------------------------------------------------------


def _extract_world_id(context: dict[str, Any], members: Mapping[str, Any]) -> str:
    world_ids: set[str] = set()
    for row in members.values():
        if not isinstance(row, Mapping):
            continue
        obs = _as_dict(row.get("observation"))
        wid = _normalize_world_id(_as_dict(obs.get("world")).get("world_id"))
        if wid:
            world_ids.add(wid)
    if len(world_ids) == 1:
        return next(iter(world_ids))
    if world_ids:
        return sorted(world_ids)[0]
    for fallback_key in ("world_id", "session_id"):
        wid = _normalize_world_id(context.get(fallback_key))
        if wid:
            return wid
    return ""


def _extract_manual_command(
    slot: str,
    row: Mapping[str, Any],
    request_ids: set[str] | None,
) -> str | None:
    """Only expose explicit manual instructions for requested slots to preserve slot isolation."""
    if request_ids is not None and slot not in request_ids:
        return None
    interaction = _as_dict(row.get("interaction"))
    if _clean_str(interaction.get("mode")).lower() != "manual":
        return None
    for key in ("instruction", "goal"):
        text = _clean_str(interaction.get(key))
        if text:
            return text
    return None


def evaluate_context(context: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Evaluate all alive buddies in ``context['members']`` through ExtendedAdvisorHub.

    Never raises into the live controller hot path. Returns per-slot:
    ``{"hub": ..., "prompt_block": ..., "spectator_line": ..., "elapsed_ms": float}``.
    """
    if not isinstance(context, Mapping):
        return {}
    members = context.get("members")
    if not isinstance(members, Mapping) or not members:
        return {}

    try:
        cfg = load_config()
    except Exception:
        cfg = None

    names = _resolve_member_names(cfg, members)

    world_id = _extract_world_id(dict(context), members)
    _ensure_world_synced(world_id)
    hub = get_hub()

    raw_req_ids = context.get("request_ids")
    request_ids: set[str] | None = (
        {str(s) for s in raw_req_ids if isinstance(s, str) and s}
        if isinstance(raw_req_ids, (list, tuple, set)) and raw_req_ids
        else None
    )

    # Collect alive member observations and resolved roles for 2..4 buddy pairing.
    alive_obs: dict[str, dict[str, Any]] = {}
    alive_roles: dict[str, str] = {}
    for slot, row in members.items():
        if not isinstance(slot, str) or not isinstance(row, Mapping):
            continue
        obs = _as_dict(row.get("observation"))
        if _as_dict(obs.get("buddy")).get("dead"):
            continue
        alive_obs[slot] = obs
        alive_roles[slot] = _clean_str(row.get("role")) or role_of(slot, cfg)

    results: dict[str, dict[str, Any]] = {}
    for slot, obs in alive_obs.items():
        t0 = time.perf_counter()
        row = members[slot]
        try:
            slot_wid = _normalize_world_id(_as_dict(obs.get("world")).get("world_id")) or world_id
            role = alive_roles.get(slot) or role_of(slot, cfg)

            peer_obs: dict[str, Any] | None = None
            fallback_peer_obs: dict[str, Any] | None = None
            prefer_role = "forager" if role == "camp_manager" else "camp_manager"
            for other_slot, other_obs in alive_obs.items():
                if other_slot == slot:
                    continue
                other_wid = _normalize_world_id(_as_dict(other_obs.get("world")).get("world_id"))
                if slot_wid and other_wid and other_wid != slot_wid:
                    continue
                if fallback_peer_obs is None:
                    fallback_peer_obs = other_obs
                if alive_roles.get(other_slot) == prefer_role:
                    peer_obs = other_obs
                    break
            if peer_obs is None:
                peer_obs = fallback_peer_obs

            places = _as_dict(obs.get("places"))
            camp_anchor = places.get("home") or row.get("camp_portal")
            portal = row.get("camp_portal")
            camp_work = _as_dict(obs.get("camp_work"))
            camp_fixtures = camp_work.get("fixtures") or places.get("buildings")

            hh = row.get("household")
            if isinstance(hh, dict) and slot_wid and hh.get("world_id") and hh.get("world_id") != slot_wid:
                hh = None
            elif not isinstance(hh, dict):
                hh = None

            manual_cmd = _extract_manual_command(slot, row, request_ids)
            from team_capabilities.perception.buddy_strategy import enriched_context

            hub_result = hub.evaluate_extended_turn(
                slot_wid,
                slot=slot,
                self_obs=obs,
                peer_obs=peer_obs,
                role=role,
                household=hh,
                camp_anchor=camp_anchor,
                portal=portal,
                camp_fixtures=camp_fixtures,
                peer_disconnected=(peer_obs is None),
                manual_command=manual_cmd,
                extra_context=enriched_context(row),
                chatter_enabled=False,
            )
            live_guards = _compute_live_crisis_guards(
                slot,
                obs,
                alive_obs,
                camp_anchor=camp_anchor,
            )
            enriched_hub = dict(hub_result) if isinstance(hub_result, dict) else {}
            enriched_hub["live_guards"] = live_guards

            prompt_block = compact_prompt_block(enriched_hub)
            spectator_line = (
                format_spectator_log(
                    slot,
                    names.get(slot),
                    enriched_hub,
                    world_id=slot_wid,
                    dedup=False,
                )
                or ""
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            results[slot] = {
                "hub": enriched_hub,
                "prompt_block": prompt_block,
                "spectator_line": spectator_line,
                "live_guards": live_guards,
                "elapsed_ms": elapsed_ms,
            }
        except Exception:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            results[slot] = {
                "hub": {},
                "prompt_block": {},
                "spectator_line": "",
                "live_guards": {},
                "elapsed_ms": elapsed_ms,
            }

    return results


# ---------------------------------------------------------------------------
# Controller Wiring Helpers (buddy_camp.py & controller.py)
# ---------------------------------------------------------------------------


def attach_advisor_notes(
    ctx: dict[str, Any] | None,
    result: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Attach compact ``专家顾问`` guidance onto each alive slot in ``buddy_camp.notes(ctx)``.

    Preserves all existing keys in ``result`` and never raises.
    """
    if not isinstance(ctx, Mapping) or not isinstance(result, dict):
        return {}
    try:
        evaluated = evaluate_context(ctx)
        for slot, entry in evaluated.items():
            if slot not in result or not isinstance(result[slot], dict):
                continue
            block = entry.get("prompt_block")
            if isinstance(block, dict) and block:
                result[slot]["专家顾问"] = block
        _THREAD_LOCAL.last_attach = (ctx, evaluated)
        return evaluated
    except Exception:
        return {}


def emit_spectator_lines(
    context: dict[str, Any] | None,
    names: Mapping[str, str] | None = None,
) -> list[str]:
    """Print deduplicated one-line Chinese spectator explanations for active buddies.

    Reuses the evaluation just produced by ``attach_advisor_notes(context, ...)``
    when called immediately afterward on the same context in the same thread.
    Never raises.
    """
    if not isinstance(context, Mapping):
        return []
    emitted: list[str] = []
    try:
        cached = getattr(_THREAD_LOCAL, "last_attach", None)
        _THREAD_LOCAL.last_attach = None
        if isinstance(cached, tuple) and len(cached) == 2 and cached[0] is context:
            evaluated = cached[1]
        else:
            evaluated = evaluate_context(context)

        if not evaluated:
            return []

        members = context.get("members") if isinstance(context.get("members"), Mapping) else {}
        try:
            cfg = load_config()
        except Exception:
            cfg = None
        resolved_names = _resolve_member_names(cfg, members, names)

        raw_req = context.get("request_ids")
        if isinstance(raw_req, (list, tuple)) and raw_req:
            target_slots = [s for s in raw_req if s in evaluated]
        else:
            target_slots = list(evaluated.keys())

        for slot in target_slots:
            entry = evaluated.get(slot) or {}
            hub_res = entry.get("hub")
            if not isinstance(hub_res, dict) or not hub_res:
                continue
            display_name = resolved_names.get(slot) or slot
            line = format_spectator_log(
                slot,
                display_name,
                hub_res,
                dedup=True,
                max_chars=DEFAULT_SPECTATOR_MAX_CHARS,
            )
            if not line:
                continue
            body = line
            prefix = f"[{display_name}]"
            if body.startswith(prefix):
                body = body[len(prefix) :].lstrip(" ：:")
            rendered = f"观战解读 · {display_name}: {body or line}"
            print(rendered, flush=True)
            emitted.append(rendered)
    except Exception:
        return emitted
    return emitted


# ---------------------------------------------------------------------------
# Pre-Execution Plan Safety Firewall
# ---------------------------------------------------------------------------


def _resolve_firewall_context(
    row: Any,
    *,
    hub_result: dict[str, Any] | None,
    slot: str | None,
    role: str | None,
    camp_anchor: Any,
    hazard_zones: Any,
    cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str, str, Any, Any, list[str] | None]:
    row_dict = _as_dict(row)
    obs = _as_dict(row_dict.get("observation")) if "observation" in row_dict else row_dict
    buddy = _as_dict(obs.get("buddy"))
    hub_dict = _as_dict(hub_result)
    core_dict = _as_dict(hub_dict.get("core")) if isinstance(hub_dict.get("core"), dict) else hub_dict

    resolved_slot = _clean_str(
        slot
        or row_dict.get("buddy_id")
        or row_dict.get("slot")
        or obs.get("buddy_id")
        or obs.get("slot")
        or buddy.get("slot")
        or hub_dict.get("slot")
        or core_dict.get("slot")
    ).lower()

    if not resolved_slot:
        char = _clean_str(buddy.get("character") or buddy.get("prefab") or obs.get("character")).lower()
        if char == "wendy":
            resolved_slot = "buddy1"
        elif char == "wickerbottom":
            resolved_slot = "buddy2"
        elif char == "winona":
            resolved_slot = "buddy3"
        elif char in _CARNIVORE_CHARACTERS:
            resolved_slot = "buddy4"

    explicit_role = _clean_str(role or row_dict.get("role") or hub_dict.get("role") or core_dict.get("role")).lower()
    if cfg is None:
        try:
            cfg = load_config()
        except Exception:
            cfg = None

    if explicit_role:
        resolved_role = explicit_role
    elif resolved_slot:
        resolved_role = role_of(resolved_slot, cfg)
    else:
        resolved_role = "camp_manager"

    if not resolved_slot:
        resolved_slot = {
            "forager": "buddy1",
            "camp_manager": "buddy2",
            "transplanter": "buddy3",
            "combat_scout": "buddy4",
        }.get(resolved_role, "buddy2")

    restricted_actions: list[str] | None = None
    if cfg is not None and resolved_slot:
        entry = buddy_entry(resolved_slot, cfg)
        entry_role = _clean_str(entry.get("role")).lower()
        if entry and (not explicit_role or explicit_role == entry_role):
            raw_restricted = entry.get("restricted_actions")
            if isinstance(raw_restricted, list):
                restricted_actions = list(raw_restricted)

    resolved_anchor = camp_anchor
    if resolved_anchor is None:
        places = _as_dict(obs.get("places"))
        resolved_anchor = places.get("home") or row_dict.get("camp_portal")

    resolved_hazards = hazard_zones
    if resolved_hazards is None and core_dict:
        threat_mod = _as_dict(_as_dict(core_dict.get("modules")).get("threat"))
        avoid_zones = threat_mod.get("avoid_zones")
        if avoid_zones:
            resolved_hazards = adapt_avoid_zones_for_rendezvous(avoid_zones)

    return obs, resolved_slot, resolved_role, resolved_anchor, resolved_hazards, restricted_actions


def _count_portable_lights(obs: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    buddy = _as_dict(obs.get("buddy"))
    inv = buddy.get("inventory")
    if isinstance(inv, Mapping):
        for k, v in inv.items():
            prefab = _clean_str(k).lower()
            if prefab in PORTABLE_LIGHT_ITEMS and _valid_num(v) and int(v) > 0:
                counts[prefab] = counts.get(prefab, 0) + int(v)
    elif isinstance(inv, list):
        for entry in inv:
            if isinstance(entry, Mapping):
                prefab = _clean_str(entry.get("prefab")).lower()
                qty = entry.get("count", 1)
                if prefab in PORTABLE_LIGHT_ITEMS and _valid_num(qty) and int(qty) > 0:
                    counts[prefab] = counts.get(prefab, 0) + int(qty)
    for src in (obs.get("equipment"), buddy.get("equipment"), buddy.get("equipped")):
        if isinstance(src, list):
            for entry in src:
                if isinstance(entry, Mapping) and entry.get("equipped") is True:
                    prefab = _clean_str(entry.get("prefab")).lower()
                    if prefab in PORTABLE_LIGHT_ITEMS and entry.get("usable", True) is not False:
                        counts[prefab] = counts.get(prefab, 0) + 1
        elif isinstance(src, Mapping):
            for val in src.values():
                if isinstance(val, str):
                    prefab = val.strip().lower()
                    if prefab in PORTABLE_LIGHT_ITEMS:
                        counts[prefab] = counts.get(prefab, 0) + 1
                elif isinstance(val, Mapping) and val.get("equipped", True) is not False:
                    prefab = _clean_str(val.get("prefab")).lower()
                    if prefab in PORTABLE_LIGHT_ITEMS and val.get("usable", True) is not False:
                        counts[prefab] = counts.get(prefab, 0) + 1
    return counts


def _is_dark_night(obs: dict[str, Any]) -> bool:
    world = _as_dict(obs.get("world"))
    phase = _clean_str(world.get("phase") or obs.get("phase")).lower()
    moon = _clean_str(world.get("moon_phase") or obs.get("moon_phase")).lower()
    return phase == "night" and moon not in ("full", "full_moon", "fullmoon")


def validate_plan_firewall(
    plan: dict[str, Any] | None,
    row: dict[str, Any] | None,
    *,
    hub_result: dict[str, Any] | None = None,
    slot: str | None = None,
    role: str | None = None,
    camp_anchor: Any = None,
    hazard_zones: Any = None,
    cfg: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Validate every task in ``plan['tasks']`` against next-gen primitives and hard safety rules.

    Raises ``ValueError`` with concise Chinese rejection feedback on any hard safety
    violation so ``controller.py``'s 2-attempt retry loop can immediately self-correct.
    Returns a list of non-fatal warning dicts when the plan is allowed.
    """
    if not isinstance(plan, Mapping):
        return []
    raw_tasks = plan.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        return []

    obs, resolved_slot, resolved_role, resolved_anchor, resolved_hazards, restricted_actions = (
        _resolve_firewall_context(
            row,
            hub_result=hub_result,
            slot=slot,
            role=role,
            camp_anchor=camp_anchor,
            hazard_zones=hazard_zones,
            cfg=cfg,
        )
    )

    has_buildings_list = isinstance(_as_dict(obs.get("places")).get("buildings"), list) or isinstance(
        _as_dict(obs.get("camp_work")).get("fixtures"), list
    )
    has_containers_list = isinstance(obs.get("containers"), list)
    has_farm_options = isinstance(_as_dict(obs.get("farm")).get("options"), list)

    hard_rejected: list[dict[str, Any]] = []
    warnings_out: list[dict[str, Any]] = []
    validator_batch: list[dict[str, Any]] = []

    for task in raw_tasks:
        if not isinstance(task, Mapping):
            continue
        target = task.get("target")
        action = dict(target) if isinstance(target, Mapping) else dict(task)
        action_type = _clean_str(action.get("type")).lower()
        if not action_type:
            continue

        ctrl=(row or {}).get("interaction") or {}
        actor=obs.get("buddy") or {}
        if (actor.get("prefab")=="wathgrithr" and ctrl.get("mode")=="autonomous"
                and not (ctrl.get("messages") or ctrl.get("instruction") or obs.get("is_self"))
                and action_type=="inventory" and (action.get("recipe_id") or action.get("prefab"))=="trap"):
            owned=set(actor.get("inventory") or {}) | {g.get("prefab") for g in obs.get("equipment") or [] if g.get("usable")}
            if (not {"spear_wathgrithr","wathgrithrhat"}<=owned or obs.get("enemies") or obs.get("escape")
                    or actor.get("hunger",0)<.6*(actor.get("hunger_max") or 150)
                    or actor.get("health",0)+10<=(actor.get("health_cap") or actor.get("health_max") or 200)):
                # A trap is a food option, not a reason to discard an entire
                # valid plan (including the meal that would address hunger).
                warnings_out.append(dict(action_type=action_type, rule="trap_opportunity_cost",
                                         message="评估现成肉食、装备和照明，避免陷阱消耗最后的草和树枝。"))
        # (a) Next-gen Lua/executor primitives contract & strict safety invariants
        if action_type in NEXTGEN_PRIMITIVES:
            res = validate_nextgen_action(
                action,
                obs=obs if obs else None,
                slot=resolved_slot,
                camp_anchor=resolved_anchor,
                hazard_zones=resolved_hazards,
            )
            for warn_code in res.get("warnings") or []:
                warnings_out.append(
                    {
                        "action_type": action_type,
                        "rule": f"nextgen:{warn_code}",
                        "message": str(warn_code),
                    }
                )
            if not res.get("ok"):
                hard_rejected.append(
                    {
                        "action": action,
                        "rule": f"nextgen:{res.get('reason') or 'rejected'}",
                        "reason": res.get("message") or f"下一代原语 {action_type} 未通过安全校验",
                    }
                )
            continue

        # (b) Explicit universal hard-safety redlines not gated by role
        if action_type == "drop_item":
            prefab = _clean_str(action.get("prefab") or action.get("item")).lower()
            if prefab in PROTECTED_DROP_ITEMS:
                hard_rejected.append(
                    {
                        "action": action,
                        "rule": "protected_item_drop_blocked",
                        "reason": f"严禁丢弃核心绑定物品 ({prefab})，防止角色机制永久受损",
                    }
                )
                continue
            if prefab in PORTABLE_LIGHT_ITEMS and _is_dark_night(obs):
                lights = _count_portable_lights(obs)
                drop_qty = int(action.get("count", 1)) if _valid_num(action.get("count")) else 1
                total_lights = sum(lights.values())
                if total_lights > 0 and (total_lights - drop_qty) <= 0:
                    hard_rejected.append(
                        {
                            "action": action,
                            "rule": "night_last_light_protected",
                            "reason": f"黑夜保护拦截：严禁丢弃身上最后一个可用便携光源 ({prefab})",
                        }
                    )
                    continue

        if action_type == "refuel":
            fuel_prefab = _clean_str(action.get("fuel_prefab") or action.get("prefab")).lower()
            if fuel_prefab.startswith("trinket_") or (fuel_prefab and is_forbidden_fuel(fuel_prefab)):
                hard_rejected.append(
                    {
                        "action": action,
                        "rule": RULE_REFUEL_SAFETY,
                        "reason": f"燃料安全拦截：严禁燃烧高价值或禁燃物品 ({fuel_prefab})",
                    }
                )
                continue

        validator_batch.append(action)

    # (c) Core action safety firewall (buddy_action_validator)
    if validator_batch:
        report = validate_and_sanitize_plan(
            validator_batch,
            slot=resolved_slot,
            obs=obs,
            role=resolved_role,
            restricted_actions=restricted_actions,
            camp_anchor=resolved_anchor,
            hazard_zones=resolved_hazards,
        )
        for warn_msg in report.get("warnings") or []:
            warnings_out.append(
                {
                    "action_type": "plan",
                    "rule": "validator_warning",
                    "message": str(warn_msg),
                }
            )
        for rej in report.get("rejected") or []:
            rule = _clean_str(rej.get("rule"))
            # Avoid false positives on minimal mock observations missing entity tables.
            if rule in (RULE_HALLUCINATED_CONTAINER, RULE_UNVERIFIED_CONTAINER) and not has_containers_list:
                warnings_out.append(
                    {
                        "action_type": _clean_str(_as_dict(rej.get("action")).get("type"), default="storage"),
                        "rule": rule,
                        "message": _clean_str(rej.get("reason")),
                    }
                )
                continue
            if rule == RULE_HALLUCINATED_BUILDING and not has_buildings_list:
                warnings_out.append(
                    {
                        "action_type": _clean_str(_as_dict(rej.get("action")).get("type"), default="building"),
                        "rule": rule,
                        "message": _clean_str(rej.get("reason")),
                    }
                )
                continue
            if rule == RULE_HALLUCINATED_PLOT and not has_farm_options:
                warnings_out.append(
                    {
                        "action_type": "farm_plot",
                        "rule": rule,
                        "message": _clean_str(rej.get("reason")),
                    }
                )
                continue
            hard_rejected.append(rej)

    if hard_rejected:
        feedback = format_rejection_feedback(
            {
                "rejected": hard_rejected,
                "warnings": [w["message"] for w in warnings_out if w.get("message")],
            }
        )
        raise ValueError(feedback or "动作计划未通过安全防火墙校验，请修正后重试。")

    return warnings_out


__all__ = [
    "DEFAULT_PROMPT_MAX_CHARS",
    "DEFAULT_SPECTATOR_MAX_CHARS",
    "attach_advisor_notes",
    "compact_prompt_block",
    "emit_spectator_lines",
    "evaluate_context",
    "format_spectator_log",
    "get_hub",
    "reset_all",
    "reset_world",
    "validate_plan_firewall",
]
