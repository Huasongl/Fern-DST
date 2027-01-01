"""Pure P0-C harvest-to-cook-to-replant advisor for DST-Buddy.

Read-only, deterministic, zero-I/O, zero-network, zero-mutation.
Evaluates the seasonal farming loop from natural harvest through cooking
self-grown produce, seed banking / reserve protection, and nutrient-balanced
replanting, while honoring household availability and survival safety pauses.
"""
from __future__ import annotations

from collections import Counter
import math
from typing import Any, Iterable

from team_capabilities.food.buddy_fields import CROPS, NEXT, SEASONS, SEEDS, SOURCES, balance, field_plan, safe_weed, stock as seed_stock

# Crop produce sets (never includes seeds).
CROP_PRODUCE: frozenset[str] = frozenset(CROPS.keys())
FRUIT_CROPS: frozenset[str] = frozenset({"dragonfruit", "pomegranate", "watermelon", "durian"})
SAFE_CROP_PRODUCE: frozenset[str] = CROP_PRODUCE - {"durian"}
VEGGIE_CROPS: frozenset[str] = SAFE_CROP_PRODUCE - FRUIT_CROPS
COOKED_CROP_PRODUCE: frozenset[str] = frozenset(f"{k}_cooked" for k in SAFE_CROP_PRODUCE)
COOKED_VEGGIE_CROPS: frozenset[str] = frozenset(f"{k}_cooked" for k in VEGGIE_CROPS)
COOKED_FRUIT_CROPS: frozenset[str] = frozenset(f"{k}_cooked" for k in (FRUIT_CROPS - {"durian"}))

SEED_PREFABS: frozenset[str] = frozenset(SEEDS.keys()) | {"seeds_cooked"}
MONSTER_PREFABS: frozenset[str] = frozenset(
    {"monstermeat", "cookedmonstermeat", "monstermeat_dried", "durian", "durian_cooked"}
)

SAFE_MEAT_PREFABS: tuple[str, ...] = (
    "smallmeat",
    "meat",
    "drumstick",
    "froglegs",
    "fish",
    "eel",
    "cookedsmallmeat",
    "cookedmeat",
    "drumstick_cooked",
    "froglegs_cooked",
    "fish_cooked",
    "meat_dried",
    "smallmeat_dried",
)
MONSTER_MEAT_PREFABS: tuple[str, ...] = ("monstermeat", "cookedmonstermeat", "monstermeat_dried")
ALL_MEAT_PREFABS: frozenset[str] = frozenset(SAFE_MEAT_PREFABS) | frozenset(MONSTER_MEAT_PREFABS)

EGG_PREFABS: tuple[str, ...] = ("bird_egg", "bird_egg_cooked", "tallbirdegg", "tallbirdegg_cooked")
WILD_VEGGIE_PREFABS: tuple[str, ...] = (
    "red_cap",
    "green_cap",
    "blue_cap",
    "red_cap_cooked",
    "green_cap_cooked",
    "blue_cap_cooked",
    "cactus_meat",
    "cactus_meat_cooked",
    "kelp",
    "kelp_cooked",
    "lichen",
)
WILD_FRUIT_FILLERS: tuple[str, ...] = (
    "berries",
    "berries_cooked",
    "berries_juicy",
    "berries_juicy_cooked",
    "cave_banana",
    "cave_banana_cooked",
    "fig",
    "fig_cooked",
)
NEUTRAL_FILLERS: tuple[str, ...] = ("ice",)
LIGHT_EQUIPMENT_PREFABS: frozenset[str] = frozenset({"torch", "lantern", "minerhat", "lighter", "pumpkin_lantern"})
NUTRIENT_LABELS: tuple[str, str, str] = ("催长", "堆肥", "粪肥")
NUTRIENT_KEYS: tuple[str, str, str] = ("growth", "compost", "manure")

STAGE_LABELS: dict[str, str] = {
    "paused_for_safety": "安全暂停",
    "inactive": "未启用",
    "wait_growth": "照料待熟",
    "harvest_ready": "采收就绪",
    "cook_harvest": "自种下锅",
    "seed_save": "留种入箱",
    "replant_next": "复种下茬",
    "blocked": "受阻待解",
}

_CONFIRMED_STATUSES: frozenset[str] = frozenset({"done", "completed", "ok", "success", "succeeded", "confirmed"})
_UNCONFIRMED_STATUSES: frozenset[str] = frozenset(
    {
        "failed",
        "error",
        "cancelled",
        "canceled",
        "blocked",
        "expired",
        "interrupted",
        "pending",
        "in_progress",
        "maintaining",
        "ready",
        "rejected",
        "started",
        "scheduled",
    }
)


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _pos_int(value: Any) -> int:
    if type(value) is int and value > 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 1:
        return int(value)
    return 0


def _is_seed_prefab(name: Any) -> bool:
    if not isinstance(name, str) or not name:
        return False
    return name in SEED_PREFABS or name.endswith("_seeds")


def _base_crop_name(name: str) -> str | None:
    if name in SAFE_CROP_PRODUCE:
        return name
    if name.endswith("_cooked"):
        stem = name[:-7]
        if stem in SAFE_CROP_PRODUCE:
            return stem
    return None


def _is_crop_produce(name: Any) -> bool:
    return isinstance(name, str) and not _is_seed_prefab(name) and _base_crop_name(name) is not None


def _is_veggie_prefab(name: str) -> bool:
    return name in VEGGIE_CROPS or name in COOKED_VEGGIE_CROPS or name in WILD_VEGGIE_PREFABS


def _clean_inventory(inventory: dict[str, Any] | None) -> Counter[str]:
    if not isinstance(inventory, dict):
        return Counter()
    out: Counter[str] = Counter()
    for k, v in inventory.items():
        if isinstance(k, str) and k:
            qty = _pos_int(v)
            if qty > 0:
                out[k] += qty
    return out


def _resolve_household_member(
    manager_obs: dict[str, Any],
    household: dict[str, Any] | None,
) -> tuple[str | None, dict[str, Any] | None]:
    if not isinstance(household, dict):
        return None, None
    members = household.get("members")
    if not isinstance(members, dict) or not members:
        return None, None
    explicit_slot = manager_obs.get("slot")
    if isinstance(explicit_slot, str) and isinstance(members.get(explicit_slot), dict):
        return explicit_slot, members[explicit_slot]
    buddy = manager_obs.get("buddy") if isinstance(manager_obs.get("buddy"), dict) else {}
    guid = buddy.get("guid")
    if guid is not None:
        for slot, row in members.items():
            if isinstance(row, dict) and row.get("guid") == guid:
                return slot, row
    if isinstance(members.get("buddy2"), dict):
        return "buddy2", members["buddy2"]
    if len(members) == 1:
        only_slot = next(iter(members))
        row = members[only_slot]
        if isinstance(row, dict):
            return only_slot, row
    return None, None


def _effective_cooking_inventory(
    manager_obs: dict[str, Any],
    household: dict[str, Any] | None,
) -> Counter[str]:
    buddy = manager_obs.get("buddy") if isinstance(manager_obs.get("buddy"), dict) else {}
    inv = _clean_inventory(buddy.get("inventory"))
    _, member = _resolve_household_member(manager_obs, household)
    if not member:
        return inv
    if member.get("verified") is False:
        return Counter()
    if isinstance(member.get("available"), dict):
        avail = _clean_inventory(member.get("available"))
        return inv & avail
    return inv


def _effective_seed_bag(
    raw_bag: Counter[str],
    manager_obs: dict[str, Any],
    household: dict[str, Any] | None,
) -> Counter[str]:
    _, member = _resolve_household_member(manager_obs, household)
    if not member:
        return Counter(raw_bag)
    if member.get("verified") is False:
        return Counter()
    if isinstance(member.get("available"), dict):
        allowed = _clean_inventory(member.get("available"))
        # buddy_household stores seeds in `keep` (self-retained, not peer-transferable).
        # Include kept seeds so farming works with both full Household snapshots and
        # lightweight test dicts that only populate `available`.
        if isinstance(member.get("keep"), dict):
            kept_seeds = Counter(
                {k: _pos_int(v) for k, v in member["keep"].items() if k in SEEDS and _pos_int(v) > 0}
            )
            allowed += kept_seeds
        return Counter(raw_bag) & allowed
    return Counter(raw_bag)


def _carried_prefabs(obs: dict[str, Any]) -> set[str]:
    buddy = obs.get("buddy") if isinstance(obs.get("buddy"), dict) else {}
    inv = _clean_inventory(buddy.get("inventory"))
    eq = {
        str(e.get("prefab"))
        for e in (obs.get("equipment") or [])
        if isinstance(e, dict) and e.get("prefab")
    }
    return set(inv.keys()) | eq


def _equipped_prefabs(obs: dict[str, Any]) -> set[str]:
    return {
        str(e.get("prefab"))
        for e in (obs.get("equipment") or [])
        if isinstance(e, dict) and e.get("equipped") and e.get("prefab")
    }


def _check_safety_pause(
    manager_obs: dict[str, Any],
    household: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    obs = manager_obs if isinstance(manager_obs, dict) else {}
    buddy = obs.get("buddy") if isinstance(obs.get("buddy"), dict) else {}
    world = obs.get("world") if isinstance(obs.get("world"), dict) else {}
    reasons: list[str] = []
    details: list[str] = []

    if buddy.get("dead"):
        reasons.append("buddy_dead")
        details.append("伙伴已阵亡，等待按世界规则复活")

    enemies = obs.get("enemies") or []
    danger = bool(obs.get("escape")) or any(
        isinstance(e, dict)
        and (
            e.get("targeting_buddy")
            or (e.get("hostile") and (not _num(e.get("distance")) or e["distance"] < 10))
        )
        for e in enemies
    )
    if danger:
        reasons.append("danger_or_escape")
        details.append("存在敌对威胁或处于逃生状态，先脱险再复查农田")

    if buddy.get("freezing"):
        reasons.append("freezing")
        details.append("体温过低（失温），先靠近火源或保暖")
    if buddy.get("overheating"):
        reasons.append("overheating")
        details.append("体温过高（过热），先降温再继续农务")

    phase = world.get("phase")
    in_light = buddy.get("in_light")
    equipped = _equipped_prefabs(obs)
    if phase == "night" and (in_light is False or (in_light is None and not (equipped & LIGHT_EQUIPMENT_PREFABS))):
        reasons.append("night_no_light")
        details.append("夜晚缺乏照明，先恢复照明保命")

    hunger, hunger_max = buddy.get("hunger"), buddy.get("hunger_max")
    if _num(hunger) and _num(hunger_max) and hunger_max > 0 and (hunger / hunger_max) <= 0.20:
        reasons.append("critical_hunger")
        details.append("饱食度低于或等于 20%，先就近补充安全食物")

    health, health_max = buddy.get("health"), buddy.get("health_max")
    if _num(health) and _num(health_max) and health_max > 0 and (health / health_max) <= 0.20:
        reasons.append("critical_health")
        details.append("生命值危急，先回血保命")

    slot, _ = _resolve_household_member(obs, household)
    if slot and isinstance(household, dict):
        alert = (household.get("alerts") or {}).get(slot)
        if alert:
            reasons.append("household_alert")
            details.append(str(alert))

    if not reasons:
        return None
    return {
        "reason": reasons[0],
        "safety_reasons": reasons,
        "recovery": "；".join(dict.fromkeys(details)),
    }


def _find_idle_cookpot(fixtures: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    if not fixtures:
        return None
    candidates: list[dict[str, Any]] = []
    for row in fixtures:
        if not isinstance(row, dict):
            continue
        if row.get("prefab") != "cookpot":
            continue
        bid = row.get("building_id")
        if not isinstance(bid, str) or not bid:
            continue
        if row.get("contents_known") is not True:
            continue
        if row.get("phase") not in ("open", "closed", "idle"):
            continue
        if row.get("items") or row.get("product"):
            continue
        candidates.append(row)
    if not candidates:
        return None
    candidates.sort(key=lambda r: str(r["building_id"]))
    return candidates[0]


def _verified_cookpot_fixtures(manager_obs: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """Return observed cookpot fixtures and a status diagnostic if none are idle."""
    work = manager_obs.get("camp_work") if isinstance(manager_obs.get("camp_work"), dict) else {}
    if work.get("available") is False:
        return [], "no_available_cookpot"
    raw_fixtures = [f for f in (work.get("fixtures") or []) if isinstance(f, dict) and f.get("prefab") == "cookpot"]

    places = manager_obs.get("places") if isinstance(manager_obs.get("places"), dict) else {}
    buildings = [b for b in (places.get("buildings") or []) if isinstance(b, dict) and b.get("prefab") == "cookpot"]
    if buildings:
        observed_ids = {b.get("id") for b in buildings if b.get("status") == "observed" and b.get("id")}
        raw_fixtures = [f for f in raw_fixtures if f.get("building_id") in observed_ids]

    if not raw_fixtures:
        return [], "no_available_cookpot"
    idle = _find_idle_cookpot(raw_fixtures)
    if idle is None:
        return raw_fixtures, "cookpot_busy_or_unverified"
    return raw_fixtures, None


def _normalize_harvested_crops(
    harvested_crops: Iterable[str] | dict[str, Any] | None,
) -> set[str] | None:
    if harvested_crops is None:
        return None
    allowed: set[str] = set()
    items = harvested_crops.keys() if isinstance(harvested_crops, dict) else harvested_crops
    for name in items:
        if not isinstance(name, str) or _is_seed_prefab(name):
            continue
        base = _base_crop_name(name)
        if base is not None:
            allowed.add(name)
            allowed.add(base)
            allowed.add(f"{base}_cooked")
    return allowed


def _extra_safe_fillers_from_foods(foods: Iterable[dict[str, Any]] | None) -> tuple[str, ...]:
    if not foods:
        return ()
    out: list[str] = []
    for row in foods:
        if not isinstance(row, dict):
            continue
        name = row.get("prefab")
        if (
            not isinstance(name, str)
            or not name
            or _is_seed_prefab(name)
            or name in MONSTER_PREFABS
            or name in ALL_MEAT_PREFABS
            or name == "twigs"
            or name == "honey"
        ):
            continue
        hd = row.get("hunger_delta")
        hl = row.get("health_delta")
        sn = row.get("sanity_delta")
        if _num(hd) and hd > 0 and _num(hl) and hl >= 0 and _num(sn) and sn >= 0:
            if name not in out:
                out.append(name)
    return tuple(out)


def _take_from_pool(
    stock: Counter[str],
    count: int,
    priority_lists: Iterable[Iterable[str]],
    *,
    forbidden: frozenset[str] = frozenset(),
) -> list[str] | None:
    """Greedily pick `count` items from `stock` without mutating caller state."""
    rem = Counter(stock)
    picked: list[str] = []
    for group in priority_lists:
        for prefab in group:
            if _is_seed_prefab(prefab) or prefab in forbidden or prefab in MONSTER_PREFABS:
                continue
            while rem[prefab] > 0 and len(picked) < count:
                rem[prefab] -= 1
                picked.append(prefab)
            if len(picked) == count:
                return picked
    return None


def select_harvest_cook_plan(
    inventory: dict[str, Any] | None,
    fixtures: Iterable[dict[str, Any]] | None,
    *,
    harvested_crops: Iterable[str] | dict[str, Any] | None = None,
    foods: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Build a valid Crock Pot `cook_meal` candidate using verified self-grown produce.

    Guarantees:
    - Uses ONLY verified carried items in `inventory` (never unharvested crops or pot items).
    - Requires a verifiable, idle, empty `cookpot` fixture (`contents_known=True`).
    - NEVER selects seeds or >= 2 monster items.
    - Enforces Crock Pot rules: dragonpie allows twigs; pierogi, stuffedeggplant,
      meatballs, and ratatouille forbid twigs.
    """
    pot = _find_idle_cookpot(fixtures)
    if pot is None:
        return None

    stock = _clean_inventory(inventory)
    if not stock:
        return None

    # Strip all seeds immediately so they can never enter any candidate.
    for key in list(stock.keys()):
        if _is_seed_prefab(key):
            del stock[key]

    allowed_harvest = _normalize_harvested_crops(harvested_crops)
    if allowed_harvest is not None and not allowed_harvest:
        return None

    self_grown_all = sorted(
        k
        for k, v in stock.items()
        if v > 0 and _is_crop_produce(k) and (allowed_harvest is None or k in allowed_harvest)
    )
    if not self_grown_all:
        return None

    self_grown_veggies = [k for k in self_grown_all if _is_veggie_prefab(k)]
    other_veggies = sorted(
        k for k, v in stock.items() if v > 0 and _is_veggie_prefab(k) and k not in self_grown_veggies
    )
    other_safe_crop_fruits = sorted(
        k for k, v in stock.items() if v > 0 and (k in (FRUIT_CROPS - {"durian"}) or k in COOKED_FRUIT_CROPS)
    )
    extra_fillers = _extra_safe_fillers_from_foods(foods)

    def _result(product: str, recipe_hint: str, ingredients: list[str]) -> dict[str, Any]:
        used_self = sorted({item for item in ingredients if item in self_grown_all})
        return {
            "type": "cook_meal",
            "building_id": pot["building_id"],
            "product": product,
            "ingredients": sorted(ingredients),
            "recipe_hint": recipe_hint,
            "uses_self_grown": True,
            "self_grown_used": used_self,
        }

    # 1. Dragonpie: dragonfruit + 3 twigs/non-meat fillers (twigs preferred & allowed).
    dragon_item = next((k for k in ("dragonfruit", "dragonfruit_cooked") if k in self_grown_all and stock[k] > 0), None)
    if dragon_item:
        rem = Counter(stock)
        rem[dragon_item] -= 1
        fillers = _take_from_pool(
            rem,
            3,
            (("twigs",), WILD_FRUIT_FILLERS, NEUTRAL_FILLERS, self_grown_veggies, other_veggies, other_safe_crop_fruits, extra_fillers),
            forbidden=ALL_MEAT_PREFABS | MONSTER_PREFABS,
        )
        if fillers:
            return _result("dragonpie", "dragonpie", [dragon_item] + fillers)

    # 2. Pierogi (DST prefab: perogies): 1 egg + 1 meat (max 1 monster) + 1 self-grown veggie + 1 safe non-twig filler.
    egg_item = next((k for k in EGG_PREFABS if stock[k] > 0), None)
    meat_item = next((k for k in SAFE_MEAT_PREFABS + MONSTER_MEAT_PREFABS if stock[k] > 0), None)
    if egg_item and meat_item and self_grown_veggies:
        veg_item = self_grown_veggies[0]
        rem = Counter(stock)
        rem[egg_item] -= 1
        rem[meat_item] -= 1
        rem[veg_item] -= 1
        filler = _take_from_pool(
            rem,
            1,
            (WILD_FRUIT_FILLERS, NEUTRAL_FILLERS, self_grown_veggies, other_veggies, EGG_PREFABS, extra_fillers),
            forbidden=ALL_MEAT_PREFABS | MONSTER_PREFABS | frozenset({"twigs", "honey"}),
        )
        if filler:
            return _result("perogies", "pierogi", [egg_item, meat_item, veg_item] + filler)

    # 3. Stuffed Eggplant: eggplant + >=1 more veggie + 2 safe non-twig, non-meat fillers.
    eggplant_item = next((k for k in ("eggplant", "eggplant_cooked") if k in self_grown_all and stock[k] > 0), None)
    if eggplant_item:
        rem = Counter(stock)
        rem[eggplant_item] -= 1
        second_veg = _take_from_pool(
            rem,
            1,
            (self_grown_veggies, other_veggies),
            forbidden=ALL_MEAT_PREFABS | MONSTER_PREFABS | frozenset({"twigs"}),
        )
        if second_veg:
            rem[second_veg[0]] -= 1
            fillers = _take_from_pool(
                rem,
                2,
                (WILD_FRUIT_FILLERS, NEUTRAL_FILLERS, self_grown_veggies, other_veggies, other_safe_crop_fruits, extra_fillers),
                forbidden=ALL_MEAT_PREFABS | MONSTER_PREFABS | frozenset({"twigs", "dragonfruit", "dragonfruit_cooked"}),
            )
            if fillers:
                return _result("stuffedeggplant", "stuffedeggplant", [eggplant_item] + second_veg + fillers)

    # 4. Meatballs: 1 meat (max 1 monster) + 3 safe non-meat, non-twig, non-honey fillers (>=1 self-grown).
    if meat_item:
        anchor_crop = self_grown_veggies[0] if self_grown_veggies else self_grown_all[0]
        rem = Counter(stock)
        rem[meat_item] -= 1
        rem[anchor_crop] -= 1
        # Exclude bird_egg/honey/twigs/meat/monster so result is unambiguously meatballs.
        fillers = _take_from_pool(
            rem,
            2,
            (
                self_grown_veggies,
                WILD_FRUIT_FILLERS,
                NEUTRAL_FILLERS,
                other_veggies,
                other_safe_crop_fruits,
                extra_fillers,
            ),
            forbidden=ALL_MEAT_PREFABS
            | MONSTER_PREFABS
            | frozenset(EGG_PREFABS)
            | frozenset({"twigs", "honey"}),
        )
        if fillers:
            return _result("meatballs", "meatballs", [meat_item, anchor_crop] + fillers)

    # 5. Ratatouille: >=1 self-grown veggie + 3 safe non-meat, non-twig, non-monster fillers.
    if self_grown_veggies:
        veg_anchor = self_grown_veggies[0]
        rem = Counter(stock)
        rem[veg_anchor] -= 1
        forbidden_rata = ALL_MEAT_PREFABS | MONSTER_PREFABS | frozenset(
            {"twigs", "dragonfruit", "dragonfruit_cooked", "eggplant", "eggplant_cooked"}
        )
        fillers = _take_from_pool(
            rem,
            3,
            (self_grown_veggies, other_veggies, WILD_FRUIT_FILLERS, NEUTRAL_FILLERS, other_safe_crop_fruits, extra_fillers),
            forbidden=forbidden_rata,
        )
        if fillers:
            return _result("ratatouille", "ratatouille", [veg_anchor] + fillers)

    return None


def plan_seed_reserve_and_replant(
    manager_obs: dict[str, Any] | None,
    *,
    household: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute verified seed inventory, reserve protection, banking, and nutrient-balanced replanting."""
    obs = manager_obs if isinstance(manager_obs, dict) else {}
    farm = obs.get("farm") if isinstance(obs.get("farm"), dict) else {}
    world = obs.get("world") if isinstance(obs.get("world"), dict) else {}
    tile = farm.get("tile") if isinstance(farm.get("tile"), dict) else {}
    buddy = obs.get("buddy") if isinstance(obs.get("buddy"), dict) else {}

    season_name = world.get("season")
    season_code = SEASONS.get(season_name, "?")
    next_season_code = NEXT.get(season_code)
    remaining_days = world.get("remaining_days_in_season")
    season_transition = _num(remaining_days) and remaining_days <= 3

    if buddy:
        raw_bag, bank, chest = seed_stock(obs, farm)
    else:
        raw_bag, bank, chest = Counter(), Counter(), None

    bag = _effective_seed_bag(raw_bag, obs, household)
    chest_verified = chest is not None
    chest_guid = chest.get("guid") if chest_verified else None
    chest_free_slots = _pos_int(chest.get("free_slots")) if chest_verified else 0

    def is_viable(seed: str) -> bool:
        if seed == "seeds":
            return True
        crop = SEEDS.get(seed)
        if not crop or crop not in CROPS:
            return False
        return season_code == "?" or season_code in CROPS[crop][0]

    def is_next_season_safe(seed: str) -> bool:
        if not season_transition or not next_season_code:
            return True
        if seed == "seeds":
            return True
        crop = SEEDS.get(seed)
        if not crop or crop not in CROPS:
            return False
        return next_season_code in CROPS[crop][0]

    bag_viable = {k: int(v) for k, v in sorted(bag.items()) if v > 0 and is_viable(k)}
    bank_viable = {k: int(v) for k, v in sorted(bank.items()) if v > 0 and is_viable(k)}
    off_season_bag = {k: int(v) for k, v in sorted(bag.items()) if v > 0 and k != "seeds" and not is_viable(k)}

    bag_viable_total = sum(bag_viable.values())
    bank_viable_total = sum(bank_viable.values())
    total_viable = bag_viable_total + bank_viable_total

    fields_n = int(farm.get("fields", int(bool(farm.get("has_field")))))
    plants = _pos_int(farm.get("plants"))
    empty_mounds = _pos_int(farm.get("empty_mounds"))
    reserve_floor = max(4 * fields_n, 4)
    reserve_deficit = max(0, reserve_floor - total_viable)
    spare_above_reserve = max(0, total_viable - reserve_floor)
    establishing_cluster = fields_n > 0 and plants < 4 * fields_n

    if establishing_cluster:
        initial_need = max(0, 4 * fields_n - plants)
        spare_to_sow = min(total_viable, max(initial_need, spare_above_reserve))
    else:
        spare_to_sow = spare_above_reserve
    reserve_protected = (total_viable > 0) and (spare_to_sow == 0)

    # Nutrient-balanced & next-season-safe ranking using buddy_fields.balance().
    tile_nutrients = tile.get("nutrients") if isinstance(tile.get("nutrients"), list) and len(tile.get("nutrients")) == 3 else [0, 0, 0]
    tile_counts = Counter(tile.get("counts") or {})
    tile_family = Counter(tile.get("family") or {})
    water_ready = bool(tile.get("water_ready"))

    combined_viable = Counter(bag_viable) + Counter(bank_viable)

    def rank_key(seed: str) -> tuple[Any, ...]:
        if seed == "seeds":
            return (1, 1, 0, 0, 0, 0, 0, seed)
        crop = SEEDS[seed]
        seasons, draw, water = CROPS[crop]
        next_unsafe = int(bool(season_transition and next_season_code and next_season_code not in seasons))
        deficit = sum(max(0, v - tile_nutrients[i]) for i, v in enumerate(draw) if _num(tile_nutrients[i]))
        projected_balance = balance(tile_counts + Counter({crop: 1}))
        return (
            next_unsafe,
            0,
            int(tile_family[crop] >= 4),
            int(tile_family[crop] + combined_viable[seed] < 4),
            deficit,
            projected_balance,
            water if not water_ready else 0,
            seed,
        )

    ranked_all = sorted(combined_viable.keys(), key=rank_key)
    season_transition_skipped = [
        s for s in ranked_all if s != "seeds" and season_transition and not is_next_season_safe(s)
    ]
    ranked_sowable = [s for s in ranked_all if s not in season_transition_skipped]

    recommendations: list[dict[str, Any]] = []
    for seed in ranked_sowable:
        crop = SEEDS[seed]
        projected_bal = None if seed == "seeds" else balance(tile_counts + Counter({crop: 1}))
        recommendations.append(
            {
                "seed": seed,
                "crop": crop,
                "in_bag": bag_viable.get(seed, 0),
                "in_bank": bank_viable.get(seed, 0),
                "projected_balance": projected_bal,
                "next_season_safe": is_next_season_safe(seed),
            }
        )

    # Deposit candidates (only to verified seed chest with free slots).
    deposit_candidates: list[dict[str, Any]] = []
    if chest_verified and chest_free_slots > 0 and chest_guid is not None:
        # 1. Off-season seeds first.
        for seed, qty in sorted(off_season_bag.items()):
            deposit_candidates.append(
                {
                    "type": "deposit",
                    "prefab": seed,
                    "count": min(40, qty),
                    "container_guid": chest_guid,
                    "reason": "off_season_seed",
                }
            )
        # 2. Season-transition unsafe seeds if any in bag.
        for seed in season_transition_skipped:
            qty = bag.get(seed, 0)
            if qty > 0:
                deposit_candidates.append(
                    {
                        "type": "deposit",
                        "prefab": seed,
                        "count": min(40, qty),
                        "container_guid": chest_guid,
                        "reason": "season_transition_save",
                    }
                )
        # 3. Excess viable seeds above working set of 4 in bag.
        excess_working = max(0, bag_viable_total - 4)
        if excess_working > 0:
            remaining_excess = excess_working
            for seed, qty in sorted(bag_viable.items()):
                if seed in season_transition_skipped:
                    continue
                move = min(qty, remaining_excess)
                if move > 0:
                    deposit_candidates.append(
                        {
                            "type": "deposit",
                            "prefab": seed,
                            "count": min(40, move),
                            "container_guid": chest_guid,
                            "reason": "excess_working_seed",
                        }
                    )
                    remaining_excess -= move
                if remaining_excess <= 0:
                    break

    # Withdraw candidate from verified seed chest when bag has no safe viable seeds to sow.
    bag_safe_viable_total = sum(bag_viable.get(s, 0) for s in ranked_sowable)
    bank_sowable = [s for s in ranked_sowable if bank_viable.get(s, 0) > 0]
    carried = _carried_prefabs(obs)
    has_hoe = ("farm_hoe" in carried) or bool(farm.get("hoe_equipped"))
    withdraw_candidate: dict[str, Any] | None = None
    if (
        chest_verified
        and chest_guid is not None
        and bag_safe_viable_total == 0
        and bank_sowable
        and fields_n > 0
        and plants < 9 * fields_n
        and spare_to_sow > 0
        and not farm.get("plowing")
        and (empty_mounds > 0 or has_hoe)
    ):
        pick_seed = bank_sowable[0]
        withdraw_candidate = {
            "type": "withdraw",
            "prefab": pick_seed,
            "count": min(4, bank_viable[pick_seed], spare_to_sow),
            "container_guid": chest_guid,
        }

    can_sow = bool(spare_to_sow > 0 and ranked_sowable)
    return {
        "season": season_name,
        "remaining_days_in_season": remaining_days if _num(remaining_days) else None,
        "season_transition": season_transition,
        "fields": fields_n,
        "plants": plants,
        "empty_mounds": empty_mounds,
        "bag_viable": bag_viable,
        "bank_viable": bank_viable,
        "off_season_bag": off_season_bag,
        "bag_viable_total": bag_viable_total,
        "bank_viable_total": bank_viable_total,
        "total_viable": total_viable,
        "chest_verified": chest_verified,
        "chest_guid": chest_guid,
        "chest_free_slots": chest_free_slots,
        "reserve_floor": reserve_floor,
        "reserve_deficit": reserve_deficit,
        "spare_above_reserve": spare_above_reserve,
        "establishing_cluster": establishing_cluster,
        "spare_to_sow": spare_to_sow if ranked_sowable else 0,
        "reserve_protected": reserve_protected,
        "can_sow": can_sow,
        "season_transition_skipped": season_transition_skipped,
        "recommended_sow": recommendations,
        "deposit_candidates": deposit_candidates,
        "withdraw_candidate": withdraw_candidate,
    }


def _event_timestamp(ev: dict[str, Any]) -> float | None:
    for key in ("ts", "timestamp", "at", "time", "observed_at"):
        val = ev.get(key)
        if _num(val):
            return float(val)
    return None


def _event_confirmed(ev: dict[str, Any]) -> bool:
    if ev.get("ok") is False or ev.get("confirmed") is False or ev.get("success") is False:
        return False
    reason = str(ev.get("reason") or "")
    if reason == "pot_started":
        return False
    for key in ("status", "result", "outcome"):
        val = ev.get(key)
        if isinstance(val, str) and val:
            low = val.lower()
            if low in _UNCONFIRMED_STATUSES:
                return False
            if low in _CONFIRMED_STATUSES:
                return True
    if ev.get("ok") is True or ev.get("confirmed") is True or ev.get("success") is True:
        return True
    if reason.startswith("meal_harvested:"):
        return True
    return False


def _event_action_name(ev: dict[str, Any]) -> str:
    target = ev.get("target") if isinstance(ev.get("target"), dict) else {}
    for val in (ev.get("action"), ev.get("op"), ev.get("kind"), target.get("action"), target.get("type"), ev.get("type")):
        if isinstance(val, str) and val:
            if val == "farm_plot":
                plot_id = str(ev.get("plot_id") or target.get("plot_id") or "")
                if plot_id.startswith("pick_"):
                    return "farm_pick"
                if plot_id.startswith("gather_"):
                    return "farm_gather"
                if plot_id.startswith("sow_"):
                    return "farm_sow"
                if plot_id.startswith("split_"):
                    return "farm_split"
            return val
    return ""


def _event_is_strictly_after(
    ev_ts: float | None,
    ev_idx: int,
    ref_ts: float | None,
    ref_idx: int,
) -> bool:
    if ev_ts is not None and ref_ts is not None:
        return ev_ts > ref_ts
    return ev_idx > ref_idx


def verify_cycle_evidence(recent_events: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """Verify P0-C harvest -> cook -> replant chronological milestones from structured receipts."""
    raw = [ev for ev in (recent_events or ()) if isinstance(ev, dict)]
    indexed = [(idx, _event_timestamp(ev), ev) for idx, ev in enumerate(raw)]
    if indexed and all(ts is not None for _, ts, _ in indexed):
        indexed.sort(key=lambda row: (row[1], row[0]))

    first_harvest: tuple[int, float | None, dict[str, Any]] | None = None
    harvested_crops: set[str] = set()
    harvested_seeds: set[str] = set()
    pre_harvest_sow_count = 0

    # Pass 1: locate earliest confirmed natural crop harvest & collect harvested produce.
    for idx, ts, ev in indexed:
        if not _event_confirmed(ev):
            continue
        act = _event_action_name(ev)
        if act in ("farm_pick", "farm_gather", "harvest", "crop_harvest"):
            target = ev.get("target") if isinstance(ev.get("target"), dict) else {}
            candidates = []
            for key in ("product", "prefab", "crop", "item"):
                val = ev.get(key) or target.get(key)
                if isinstance(val, str) and val:
                    candidates.append(val)
            for multi_key in ("products", "items", "gained"):
                multi = ev.get(multi_key)
                if isinstance(multi, dict):
                    candidates.extend(k for k, v in multi.items() if isinstance(k, str) and _pos_int(v) > 0)
                elif isinstance(multi, (list, tuple, set)):
                    candidates.extend(k for k in multi if isinstance(k, str))

            produce_hits = [c for c in candidates if _is_crop_produce(c)]
            seed_hits = [c for c in candidates if _is_seed_prefab(c)]
            harvested_seeds.update(seed_hits)

            # A gather that only collected seeds is not a produce harvest;
            # a confirmed farm_pick with no explicit product still counts as harvest.
            is_produce_harvest = bool(produce_hits) or (act == "farm_pick" and not seed_hits)
            if is_produce_harvest:
                for p in produce_hits:
                    base = _base_crop_name(p)
                    if base:
                        harvested_crops.add(base)
                if first_harvest is None:
                    first_harvest = (idx, ts, ev)

    natural_harvest_done = first_harvest is not None
    cooked_with_harvest = False
    replanted_after_harvest = False
    cooked_meals: list[str] = []
    replanted_seeds: set[str] = set()
    cook_evidence: dict[str, Any] | None = None
    replant_evidence: dict[str, Any] | None = None

    # Pass 2: verify cook_meal and farm_sow strictly AFTER first_harvest.
    for idx, ts, ev in indexed:
        if not _event_confirmed(ev):
            continue
        act = _event_action_name(ev)
        target = ev.get("target") if isinstance(ev.get("target"), dict) else {}

        if act == "farm_sow":
            seed = ev.get("seed") or target.get("seed") or ev.get("prefab") or target.get("prefab")
            if first_harvest is None or not _event_is_strictly_after(ts, idx, first_harvest[1], first_harvest[0]):
                pre_harvest_sow_count += 1
            else:
                replanted_after_harvest = True
                if isinstance(seed, str) and seed:
                    replanted_seeds.add(seed)
                if replant_evidence is None:
                    replant_evidence = {
                        "action": "farm_sow",
                        "seed": seed,
                        "ts": ts,
                    }

        elif act in ("cook_meal", "harvest_meal"):
            op = str(ev.get("op") or ev.get("action") or "")
            if op in ("start_meal", "store_item", "open_container"):
                continue
            if first_harvest is None or not _event_is_strictly_after(ts, idx, first_harvest[1], first_harvest[0]):
                continue
            raw_ings = ev.get("ingredients") or target.get("ingredients") or []
            ings = [i for i in raw_ings if isinstance(i, str) and not _is_seed_prefab(i)]
            matched_crop = False
            for ing in ings:
                base = _base_crop_name(ing)
                if base is None:
                    continue
                if not harvested_crops or base in harvested_crops:
                    matched_crop = True
                    break
            if matched_crop:
                cooked_with_harvest = True
                meal = ev.get("product") or target.get("product") or ev.get("recipe_hint")
                reason = str(ev.get("reason") or "")
                if not meal and reason.startswith("meal_harvested:"):
                    meal = reason.split(":", 1)[1]
                if isinstance(meal, str) and meal:
                    cooked_meals.append(meal)
                if cook_evidence is None:
                    cook_evidence = {
                        "action": act,
                        "product": meal,
                        "ingredients": list(ings),
                        "ts": ts,
                    }

    harvest_evidence = None
    if first_harvest is not None:
        _, h_ts, h_ev = first_harvest
        harvest_evidence = {
            "action": _event_action_name(h_ev),
            "crops": sorted(harvested_crops),
            "ts": h_ts,
        }

    return {
        "natural_harvest_done": natural_harvest_done,
        "cooked_with_harvest": cooked_with_harvest,
        "replanted_after_harvest": replanted_after_harvest,
        "cycle_complete": bool(natural_harvest_done and cooked_with_harvest and replanted_after_harvest),
        "harvested_crops": sorted(harvested_crops),
        "harvested_seeds": sorted(harvested_seeds),
        "cooked_meals": cooked_meals,
        "replanted_seeds": sorted(replanted_seeds),
        "pre_harvest_sow_count": pre_harvest_sow_count,
        "evidence": {
            "harvest": harvest_evidence,
            "cook": cook_evidence,
            "replant": replant_evidence,
        },
    }


def _missing_nutrient_details(tile: dict[str, Any]) -> list[dict[str, Any]]:
    nutrients = tile.get("nutrients")
    demand = tile.get("demand")
    if not (isinstance(nutrients, list) and len(nutrients) == 3 and isinstance(demand, list) and len(demand) == 3):
        return []
    out: list[dict[str, Any]] = []
    for idx in range(3):
        if _num(nutrients[idx]) and _num(demand[idx]) and nutrients[idx] < demand[idx]:
            out.append(
                {
                    "key": NUTRIENT_KEYS[idx],
                    "label": NUTRIENT_LABELS[idx],
                    "deficit": demand[idx] - nutrients[idx],
                    "sources": list(SOURCES[idx]),
                }
            )
    return out


def _build_result(
    stage: str,
    *,
    recommended_action: dict[str, Any] | None = None,
    reason: str | None = None,
    recovery: str | None = None,
    warnings: list[str] | None = None,
    safety_reasons: list[str] | None = None,
    cook_plan: dict[str, Any] | None = None,
    seed_plan: dict[str, Any] | None = None,
    care: dict[str, Any] | None = None,
    evidence: dict[str, Any] | None = None,
    native_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    res = {
        "stage": stage,
        "stage_label": STAGE_LABELS.get(stage, stage),
        "recommended_action": recommended_action,
        "reason": reason,
        "recovery": recovery,
        "warnings": list(warnings or ()),
        "safety_reasons": list(safety_reasons or ()),
        "cook_plan": cook_plan,
        "seed_plan": seed_plan,
        "care": care or {},
        "evidence": evidence or verify_cycle_evidence(None),
        "native_plan": native_plan or {},
    }
    res["brief"] = format_harvest_brief(res)
    return res


def evaluate_harvest_cycle(
    manager_obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    harvested_crops: Iterable[str] | dict[str, Any] | None = None,
    recent_events: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate the P0-C harvest-to-cook-to-replant cycle from live observations."""
    obs = manager_obs if isinstance(manager_obs, dict) else {}
    peer = peer_obs if isinstance(peer_obs, dict) else {}
    evidence = verify_cycle_evidence(recent_events)

    # 1. Emergency safety pause takes absolute priority.
    pause = _check_safety_pause(obs, household=household)
    if pause is not None:
        return _build_result(
            "paused_for_safety",
            reason=pause["reason"],
            recovery=pause["recovery"],
            safety_reasons=pause["safety_reasons"],
            evidence=evidence,
        )

    farm = obs.get("farm") if isinstance(obs.get("farm"), dict) else {}
    tile = farm.get("tile") if isinstance(farm.get("tile"), dict) else {}
    world = obs.get("world") if isinstance(obs.get("world"), dict) else {}
    opts = [r for r in (farm.get("options") or []) if isinstance(r, dict)]
    fields_n = int(farm.get("fields", int(bool(farm.get("has_field")))))
    plants = _pos_int(farm.get("plants"))
    empty_mounds = _pos_int(farm.get("empty_mounds"))

    # 2. Inactive if no farm/field data observed at all.
    has_farm_data = bool(farm) and (fields_n > 0 or plants > 0 or bool(opts) or bool(tile) or bool(farm.get("plowing")))
    if not has_farm_data:
        return _build_result(
            "inactive",
            reason="no_farm_observed",
            recovery="待营地开垦并观测到有效农田数据后启动 P0-C 收成与复种循环",
            evidence=evidence,
        )

    native_plan = field_plan(obs, peer) if obs.get("buddy") else {}

    def farm_order(option):
        suggestion = native_plan.get("下一步") or {}
        if suggestion.get("type") == "farm_plot" and suggestion.get("plot_id") == option["id"]:
            return dict(suggestion)
        return {"type": "farm_plot", "plot_id": option["id"]}

    seed_plan = plan_seed_reserve_and_replant(obs, household=household)
    cook_inv = _effective_cooking_inventory(obs, household)
    fixtures, pot_issue = _verified_cookpot_fixtures(obs)

    effective_harvested: Iterable[str] | dict[str, Any] | None = harvested_crops
    if effective_harvested is None and evidence["harvested_crops"]:
        effective_harvested = evidence["harvested_crops"]

    cook_plan = select_harvest_cook_plan(
        dict(cook_inv),
        fixtures,
        harvested_crops=effective_harvested,
        foods=obs.get("foods"),
    )

    # Detect carried self-grown produce eligible for cooking (for blocked diagnosis).
    allowed_harvest = _normalize_harvested_crops(effective_harvested)
    carried_produce = sorted(
        k
        for k, v in cook_inv.items()
        if v > 0 and _is_crop_produce(k) and (allowed_harvest is None or k in allowed_harvest)
    )

    caps_raw = obs.get("capabilities")
    caps = set(caps_raw) if isinstance(caps_raw, (list, tuple, set)) else None
    can_storage = (caps is None) or ("storage" in caps)
    can_equip = (caps is None) or ("equip" in caps)
    equipped = _equipped_prefabs(obs)
    equipment = [e for e in (obs.get("equipment") or []) if isinstance(e, dict)]

    def get_opt(action: str) -> dict[str, Any] | None:
        return next((r for r in opts if r.get("action") == action and r.get("id")), None)

    warnings: list[str] = []
    if farm.get("hazardous_weed"):
        warnings.append("田内有危险杂草，绕开不硬挖")

    # 3. Harvest-ready stage (prioritize giant split -> gather -> pick).
    split_opt = get_opt("farm_split")
    gather_opt = get_opt("farm_gather")
    pick_opt = get_opt("farm_pick")
    giants = tile.get("giants") or []
    has_hammer_item = any(e.get("prefab") == "hammer" and e.get("usable", True) for e in equipment) or (
        "hammer" in _carried_prefabs(obs)
    )
    need_hammer = bool(farm.get("need_hammer") or (giants and not split_opt and not has_hammer_item))

    if giants or split_opt or gather_opt or pick_opt:
        if giants and need_hammer:
            warnings.append("存在巨大作物但缺少可用锤子，需准备并装备锤子（hammer）后敲开")
        if split_opt:
            return _build_result(
                "harvest_ready",
                recommended_action={"type": "farm_plot", "plot_id": split_opt["id"]},
                reason="giant_crop_split_ready",
                warnings=warnings,
                cook_plan=cook_plan,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        if giants and has_hammer_item and "hammer" not in equipped and can_equip and world.get("phase") == "day" and not (equipped & LIGHT_EQUIPMENT_PREFABS):
            return _build_result(
                "harvest_ready",
                recommended_action={"type": "equip", "prefab": "hammer"},
                reason="equip_hammer_for_giants",
                warnings=warnings,
                cook_plan=cook_plan,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        if gather_opt:
            return _build_result(
                "harvest_ready",
                recommended_action={"type": "farm_plot", "plot_id": gather_opt["id"]},
                reason="harvest_gather_ready",
                warnings=warnings,
                cook_plan=cook_plan,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        if pick_opt:
            return _build_result(
                "harvest_ready",
                recommended_action={"type": "farm_plot", "plot_id": pick_opt["id"]},
                reason="harvest_pick_ready",
                warnings=warnings,
                cook_plan=cook_plan,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        # Giants present, no split/gather/pick option, and hammer is missing -> blocked!
        return _build_result(
            "blocked",
            reason="missing_hammer_for_giants",
            recovery="先制作或取回锤子（hammer）并装备，再敲开巨大作物并拾取收成与种子",
            warnings=warnings,
            cook_plan=cook_plan,
            seed_plan=seed_plan,
            evidence=evidence,
            native_plan=native_plan,
        )

    # 4. Cook-harvest stage: verified self-grown produce + idle verified crockpot + valid recipe.
    if cook_plan is not None:
        return _build_result(
            "cook_harvest",
            recommended_action=cook_plan,
            reason=f"cook_self_grown:{cook_plan['recipe_hint']}",
            warnings=warnings,
            cook_plan=cook_plan,
            seed_plan=seed_plan,
            evidence=evidence,
            native_plan=native_plan,
        )

    # 5. Seed-save stage: bank off-season seeds or surplus above working set to verified seed chest.
    sow_opts = [
        r
        for r in opts
        if r.get("action") == "farm_sow"
        and r.get("id")
        and r.get("seed") in SEEDS
        and seed_plan["bag_viable"].get(r["seed"], 0) > 0
        and r["seed"] not in seed_plan["season_transition_skipped"]
    ]
    if native_plan.get("配种布局"):
        # Do not fill the reserved centre or defeat a pending care/withdrawal recommendation.
        requested = (native_plan.get("下一步") or {}).get("plot_id")
        sow_opts = [v for v in sow_opts if v["id"] == requested]
    if farm.get("grid") and not sow_opts:
        empty_mounds = 0  # Scattered mounds and unfinished grids cannot be sown.
    has_immediate_sow = bool(seed_plan["can_sow"] and (sow_opts or (empty_mounds > 0 and seed_plan["bag_viable_total"] > 0)))
    should_bank = bool(
        can_storage
        and seed_plan["chest_verified"]
        and seed_plan["chest_free_slots"] > 0
        and seed_plan["deposit_candidates"]
        and (
            bool(seed_plan["off_season_bag"])
            or bool(seed_plan["season_transition_skipped"])
            or not has_immediate_sow
            or seed_plan["bag_viable_total"] > 4 + empty_mounds
        )
    )
    if should_bank:
        dep = seed_plan["deposit_candidates"][0]
        deposit_action = {
            "type": "deposit",
            "prefab": dep["prefab"],
            "count": dep["count"],
            "container_guid": dep["container_guid"],
        }
        return _build_result(
            "seed_save",
            recommended_action=deposit_action,
            reason=dep["reason"],
            warnings=warnings,
            seed_plan=seed_plan,
            evidence=evidence,
            native_plan=native_plan,
        )

    # 6. Replant-next stage: sow/withdraw/till balanced seasonal seeds when room & spare seeds exist.
    has_room = fields_n > 0 and plants < 9 * fields_n
    needs_replant = has_room and (empty_mounds > 0 or plants < 4 * fields_n or bool(sow_opts) or bool(get_opt("farm_till")))
    if farm.get("grid") and not sow_opts and not get_opt("farm_till") and not farm.get("need_hoe"):
        needs_replant = False
    if needs_replant and seed_plan["can_sow"]:
        rank_order = {row["seed"]: idx for idx, row in enumerate(seed_plan["recommended_sow"])}
        if sow_opts:
            preferred = (native_plan.get("下一步") or {}).get("plot_id")
            best_sow = min(sow_opts, key=lambda r: (r["id"] != preferred, rank_order.get(r["seed"], 999), r["seed"]))
            return _build_result(
                "replant_next",
                recommended_action=farm_order(best_sow),
                reason=f"sow_balanced:{best_sow['seed']}",
                warnings=warnings,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        if can_storage and seed_plan["withdraw_candidate"] is not None:
            return _build_result(
                "replant_next",
                recommended_action=dict(seed_plan["withdraw_candidate"]),
                reason=f"withdraw_seed:{seed_plan['withdraw_candidate']['prefab']}",
                warnings=warnings,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        till_opt = get_opt("farm_till")
        if till_opt and seed_plan["bag_viable_total"] > 0:
            return _build_result(
                "replant_next",
                recommended_action=farm_order(till_opt),
                reason="till_for_replant",
                warnings=warnings,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        # Seeds are ready but no native sow/till option yet (e.g., need to equip hoe or approach field).
        has_hoe_eq = any(e.get("prefab") == "farm_hoe" and e.get("usable", True) for e in equipment)
        if empty_mounds == 0 and has_hoe_eq and "farm_hoe" not in equipped and can_equip and world.get("phase") == "day" and not (equipped & LIGHT_EQUIPMENT_PREFABS):
            return _build_result(
                "replant_next",
                recommended_action={"type": "equip", "prefab": "farm_hoe"},
                reason="equip_hoe_for_replant",
                warnings=warnings,
                seed_plan=seed_plan,
                evidence=evidence,
                native_plan=native_plan,
            )
        top_seed = seed_plan["recommended_sow"][0]["seed"]
        return _build_result(
            "replant_next",
            recommended_action=None,
            reason=f"replant_ready:{top_seed}",
            recovery=f"靠近农田并准备土堆后播下 {top_seed}（不虚构不存在的 plot_id）",
            warnings=warnings,
            seed_plan=seed_plan,
            evidence=evidence,
            native_plan=native_plan,
        )

    # 7. Wait-growth stage (crops growing in field; surface native tending/watering/feeding/weeding).
    care_opt = (safe_weed(opts) or get_opt("farm_water") or get_opt("farm_fill") or get_opt("farm_feed")
                or get_opt("farm_weed") or get_opt("farm_level") or get_opt("farm_tend"))
    missing_nutrients = _missing_nutrient_details(tile)
    dry_count = _pos_int(farm.get("dry"))
    untended_count = _pos_int(farm.get("untended"))
    weeds_or_rot = _pos_int(tile.get("weeds_or_rot"))
    winter_frozen_water = (
        world.get("season") == "winter"
        and (dry_count > 0 or bool(farm.get("empty_can")))
        and not get_opt("farm_water")
        and not get_opt("farm_fill")
    )
    water_unavailable = bool(farm.get("empty_can")) and not get_opt("farm_fill")
    if water_unavailable or winter_frozen_water:
        warnings.append("附近无可用淡水或冬季结冰，暂缓浇水，不反复造壶、不去海边取水")
    if seed_plan["reserve_protected"]:
        warnings.append(f"已触及留种红线（{seed_plan['reserve_floor']}粒），保留下茬种子不填满最后空位")

    care_info = {
        "untended": untended_count,
        "dry": dry_count,
        "weeds_or_rot": weeds_or_rot,
        "missing_nutrients": missing_nutrients,
        "water_blocked": bool(water_unavailable or winter_frozen_water),
        "care_action": care_opt.get("action") if care_opt else None,
    }

    # Explicit blocked check: winter frozen water + no viable seasonal seeds + no usable care action.
    if winter_frozen_water and seed_plan["total_viable"] == 0 and care_opt is None:
        return _build_result(
            "blocked",
            reason="winter_frozen_water_and_no_viable_seeds",
            recovery="冬季淡水塘结冰且无当季可用种子，等待解冻/降雨并补充耐寒或跨季种源后再复种",
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )

    # Explicit blocked check: self-grown produce ready to cook when no crop is growing and pot is missing/busy.
    if carried_produce and pot_issue and plants == 0:
        rec = (
            "先在营地建造或核实空闲烹饪锅（cookpot，contents_known=True）后再使用自种作物做饭"
            if pot_issue == "no_available_cookpot"
            else "当前烹饪锅忙碌、未核实或仍有成品未取出，待确认空锅后再下锅"
        )
        return _build_result(
            "blocked",
            reason=pot_issue,
            recovery=rec,
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )

    if plants > 0:
        if carried_produce and pot_issue and harvested_crops is not None and care_opt is None:
            # Caller explicitly signaled harvested produce ready to cook, pot is unavailable, and no active care op.
            rec = (
                "先核实营地内空闲烹饪锅（cookpot）后再下锅做菜"
                if pot_issue == "no_available_cookpot"
                else "等待烹饪锅空出并确认锅内为空后再使用自种作物做饭"
            )
            return _build_result(
                "blocked",
                reason=pot_issue,
                recovery=rec,
                warnings=warnings,
                seed_plan=seed_plan,
                care=care_info,
                evidence=evidence,
                native_plan=native_plan,
            )
        care_action = farm_order(care_opt) if care_opt else None
        reason = f"care:{care_opt['action']}" if care_opt else "crops_growing"
        return _build_result(
            "wait_growth",
            recommended_action=care_action,
            reason=reason,
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )

    # 8. Blocked fallback (plants == 0 and cannot harvest, cook, save, or replant).
    if seed_plan["season_transition"] and seed_plan["season_transition_skipped"] and not seed_plan["recommended_sow"]:
        return _build_result(
            "blocked",
            reason="season_transition_seed_guard",
            recovery="临近换季（剩余≤3天），现有种子不适应下季，先留箱避损并等待换季或补充跨季种子",
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )
    if seed_plan["total_viable"] == 0:
        return _build_result(
            "blocked",
            reason="no_viable_seasonal_seeds",
            recovery="当季可用种子已耗尽，待外勤补充掉落种子或核实种子专箱后再复种",
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )
    if seed_plan["reserve_protected"]:
        return _build_result(
            "blocked",
            reason="seed_reserve_floor_reached",
            recovery=f"种子数量已触及留种红线（{seed_plan['reserve_floor']}粒），先保护下茬种源，补充余量后再播",
            warnings=warnings,
            seed_plan=seed_plan,
            care=care_info,
            evidence=evidence,
            native_plan=native_plan,
        )
    return _build_result(
        "blocked",
        reason="farm_cycle_stalled",
        recovery="复查农田状态、工具与种子库存后继续推进 P0-C 循环",
        warnings=warnings,
        seed_plan=seed_plan,
        care=care_info,
        evidence=evidence,
        native_plan=native_plan,
    )


def format_harvest_brief(result: dict[str, Any] | None) -> str:
    """Format a compact 1-to-3-line Chinese summary safe for camp hint injection."""
    if not isinstance(result, dict) or not result.get("stage"):
        return "【收成复种】未观测到农田状态"

    stage = str(result["stage"])
    label = STAGE_LABELS.get(stage, stage)
    action = result.get("recommended_action") if isinstance(result.get("recommended_action"), dict) else None
    reason = result.get("reason")
    recovery = result.get("recovery")
    seed_plan = result.get("seed_plan") if isinstance(result.get("seed_plan"), dict) else None
    cook_plan = result.get("cook_plan") if isinstance(result.get("cook_plan"), dict) else None
    care = result.get("care") if isinstance(result.get("care"), dict) else {}
    evidence = result.get("evidence") if isinstance(result.get("evidence"), dict) else None
    warnings = [str(w) for w in (result.get("warnings") or []) if w]

    lines: list[str] = []

    # Line 1: Stage + immediate recommendation or reason.
    if stage == "paused_for_safety":
        lines.append(f"【收成复种·{label}】{recovery or reason or '先处理生存安全警报'}")
    elif stage == "cook_harvest" and cook_plan:
        ings = "+".join(cook_plan.get("ingredients") or [])
        lines.append(f"【收成复种·{label}】推荐下锅 {cook_plan.get('recipe_hint')}（{ings}）")
    elif action:
        act_type = action.get("type")
        if act_type == "farm_plot":
            lines.append(f"【收成复种·{label}】执行农田动作 {action.get('plot_id')}（{reason or '按序推进'}）")
        elif act_type in ("deposit", "withdraw"):
            verb = "存入" if act_type == "deposit" else "取出"
            lines.append(f"【收成复种·{label}】向核实种子箱{verb} {action.get('prefab')}×{action.get('count')}")
        elif act_type == "equip":
            lines.append(f"【收成复种·{label}】先装备 {action.get('prefab')}")
        else:
            lines.append(f"【收成复种·{label}】建议动作 {act_type}")
    else:
        detail = recovery or reason or "等待条件满足"
        lines.append(f"【收成复种·{label}】{detail}")

    # Line 2: Seed / care / recovery details (at most 1 line).
    line2_parts: list[str] = []
    if seed_plan:
        line2_parts.append(
            f"当季种{seed_plan.get('total_viable', 0)}/底线{seed_plan.get('reserve_floor', 4)}"
        )
        recs = seed_plan.get("recommended_sow") or []
        if recs and seed_plan.get("can_sow"):
            line2_parts.append(f"优先{recs[0]['seed']}")
        elif seed_plan.get("reserve_protected"):
            line2_parts.append("触发留种保护")
    if stage == "wait_growth" and care:
        care_bits = []
        if care.get("untended"):
            care_bits.append(f"待照料{care['untended']}")
        if care.get("dry"):
            care_bits.append(f"缺水{care['dry']}")
        if care.get("missing_nutrients"):
            labels = "/".join(m["label"] for m in care["missing_nutrients"])
            care_bits.append(f"缺肥({labels})")
        if care_bits:
            line2_parts.append("，".join(care_bits))
    if stage == "blocked" and recovery and recovery not in lines[0]:
        line2_parts.append(f"恢复：{recovery}")
    if line2_parts:
        lines.append("；".join(line2_parts))

    # Line 3: Compact milestone or top warning (never exceed 3 lines).
    line3_parts: list[str] = []
    if evidence and any(evidence.get(k) for k in ("natural_harvest_done", "cooked_with_harvest", "replanted_after_harvest")):
        h = "✓" if evidence.get("natural_harvest_done") else "✗"
        c = "✓" if evidence.get("cooked_with_harvest") else "✗"
        r = "✓" if evidence.get("replanted_after_harvest") else "✗"
        line3_parts.append(f"P0-C里程碑：采收{h} 做饭{c} 复种{r}")
    if warnings:
        line3_parts.append(f"提示：{warnings[0]}")
    if line3_parts:
        lines.append("｜".join(line3_parts))

    return "\n".join(lines[:3])
