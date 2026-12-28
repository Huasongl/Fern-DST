"""Pure, deterministic, recursive DST crafting BOM expander and net-deficit calculator.

Zero-I/O, zero-network, zero-mutation module for DST-Buddy.
Expands multi-level Don't Starve Together crafting recipes into:
- Topologically ordered intermediate refine & target crafting steps.
- Exact net raw material deficits after applying already-owned intermediate
  refines, emergency survival reserves (default: cutgrass:5, twigs:2, log:2),
  and optional peer surplus pooling.
- Tech-tier gating (Science Machine / Alchemy Engine) and batch planning
  across multiple targets without double-counting shared inventory.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import heapq
import math
import re
from typing import Any

_KEY_RE = re.compile(r"[a-z0-9_]{1,64}")

# Matches buddy_household.KEEP and production_rules.EMERGENCY_RESERVE.
DEFAULT_EMERGENCY_RESERVE: dict[str, int] = {
    "cutgrass": 5,
    "twigs": 2,
    "log": 2,
}

TECH_STRUCTURES: dict[int, str | None] = {
    0: None,
    1: "researchlab",
    2: "researchlab2",
}

REFINES: frozenset[str] = frozenset(
    {
        "rope",
        "boards",
        "cutstone",
        "papyrus",
        "transistor",
    }
)

RECIPE_ALIASES: dict[str, str] = {
    "siestahut": "siestaleanhut",
}

# Authentic Don't Starve Together crafting recipe table (vanilla recipes.lua).
# Tech tiers: 0 = hand-craft (TECH.NONE), 1 = Science Machine (researchlab),
# 2 = Alchemy Engine (researchlab2).
RECIPES_BOM: dict[str, dict[str, Any]] = {
    # --- Refines ---
    "rope": {
        "ingredients": {"cutgrass": 3},
        "tech": 1,
        "output_count": 1,
        "is_refine": True,
        "category": "refine",
        "label_zh": "草绳",
    },
    "boards": {
        "ingredients": {"log": 4},
        "tech": 1,
        "output_count": 1,
        "is_refine": True,
        "category": "refine",
        "label_zh": "木板",
    },
    "cutstone": {
        "ingredients": {"rocks": 3},
        "tech": 1,
        "output_count": 1,
        "is_refine": True,
        "category": "refine",
        "label_zh": "石砖",
    },
    "papyrus": {
        "ingredients": {"reeds": 4},
        "tech": 1,
        "output_count": 1,
        "is_refine": True,
        "category": "refine",
        "label_zh": "莎草纸",
    },
    "transistor": {
        "ingredients": {"goldnugget": 2, "cutstone": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": True,
        "category": "refine",
        "label_zh": "电子元件",
    },
    # --- Tools, Light & Weapons ---
    "torch": {
        "ingredients": {"cutgrass": 2, "twigs": 2},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "light",
        "label_zh": "火把",
    },
    "axe": {
        "ingredients": {"twigs": 1, "flint": 1},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "tool",
        "label_zh": "斧头",
    },
    "pickaxe": {
        "ingredients": {"twigs": 2, "flint": 2},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "tool",
        "label_zh": "鹤嘴锄",
    },
    "shovel": {
        "ingredients": {"twigs": 2, "flint": 2},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "tool",
        "label_zh": "铲子",
    },
    "hammer": {
        "ingredients": {"rocks": 3, "twigs": 3, "cutgrass": 6},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "tool",
        "label_zh": "锤子",
    },
    "spear": {
        "ingredients": {"twigs": 2, "rope": 1, "flint": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "weapon",
        "label_zh": "长矛",
    },
    "lantern": {
        "ingredients": {"lightbulb": 2, "twigs": 3, "rope": 2},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "light",
        "label_zh": "提灯",
    },
    # --- Structures ---
    "campfire": {
        "ingredients": {"cutgrass": 3, "log": 2},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "营火",
    },
    "firepit": {
        "ingredients": {"log": 2, "rocks": 12},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "石头火坑",
    },
    "researchlab": {
        "ingredients": {"goldnugget": 1, "log": 4, "rocks": 4},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "科学机器",
    },
    "researchlab2": {
        "ingredients": {"boards": 4, "cutstone": 2, "transistor": 2},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "炼金引擎",
    },
    "cookpot": {
        "ingredients": {"cutstone": 3, "charcoal": 6, "twigs": 6},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "烹饪锅",
    },
    "icebox": {
        "ingredients": {"goldnugget": 2, "gears": 1, "cutstone": 1},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "冰箱",
    },
    "treasurechest": {
        "ingredients": {"boards": 3},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "木箱",
    },
    "meatrack": {
        "ingredients": {"twigs": 3, "charcoal": 2, "rope": 3},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "晾肉架",
    },
    "lightning_rod": {
        "ingredients": {"goldnugget": 4, "cutstone": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "避雷针",
    },
    "firesuppressor": {
        "ingredients": {"gears": 2, "ice": 15, "transistor": 2},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "雪球发射器",
    },
    "coldfirepit": {
        "ingredients": {"nitre": 2, "cutstone": 4, "transistor": 2},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "吸热火坑",
    },
    "tent": {
        "ingredients": {"silk": 6, "twigs": 4, "rope": 3},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "帐篷",
    },
    "siestaleanhut": {
        "ingredients": {"silk": 2, "boards": 4, "rope": 3},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "遮阳棚",
    },
    "birdcage": {
        "ingredients": {"papyrus": 2, "goldnugget": 6, "seeds": 2},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "structure",
        "label_zh": "鸟笼",
    },
    # --- Farming ---
    "farm_plow_item": {
        "ingredients": {"boards": 2, "rope": 2, "flint": 3},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "farm",
        "label_zh": "园艺耕作机",
    },
    "farm_hoe": {
        "ingredients": {"twigs": 2, "flint": 2},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "farm",
        "label_zh": "园艺锄",
    },
    "wateringcan": {
        "ingredients": {"boards": 2, "rope": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "farm",
        "label_zh": "空浇水壶",
    },
    # --- Seasonal, Combat, Storage & Healing Gear ---
    "heatrock": {
        "ingredients": {"rocks": 10, "pickaxe": 1, "flint": 3},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "暖石",
    },
    "winterhat": {
        "ingredients": {"beefalowool": 4, "silk": 4},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "冬帽",
    },
    "earmuffshat": {
        "ingredients": {"rabbit": 2, "twigs": 1},
        "tech": 0,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "兔耳罩",
    },
    "beef_bell": {
        "ingredients": {"goldnugget": 3, "flint": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "牛铃",
    },
    "beefalohat": {
        "ingredients": {"beefalowool": 8, "horn": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "牛帽",
    },
    "footballhat": {
        "ingredients": {"pigskin": 1, "rope": 1},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "猪皮头盔",
    },
    "armorwood": {
        "ingredients": {"log": 8, "rope": 2},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "木甲",
    },
    "umbrella": {
        "ingredients": {"twigs": 6, "pigskin": 1, "silk": 2},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "雨伞",
    },
    "backpack": {
        "ingredients": {"cutgrass": 4, "twigs": 4},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "gear",
        "label_zh": "背包",
    },
    "healingsalve": {
        "ingredients": {"ash": 2, "rocks": 1, "spidergland": 1},
        "tech": 1,
        "output_count": 1,
        "is_refine": False,
        "category": "healing",
        "label_zh": "治疗药膏",
    },
    "lifeinjector": {
        "ingredients": {"spoiled_food": 8, "nitre": 2, "stinger": 1},
        "tech": 2,
        "output_count": 1,
        "is_refine": False,
        "category": "healing",
        "label_zh": "强心针",
    },
}

ITEM_LABELS_ZH: dict[str, str] = {
    **{k: v["label_zh"] for k, v in RECIPES_BOM.items()},
    "cutgrass": "草",
    "twigs": "树枝",
    "log": "原木",
    "rocks": "岩石",
    "flint": "燧石",
    "goldnugget": "金块",
    "reeds": "芦苇",
    "charcoal": "木炭",
    "gears": "齿轮",
    "ice": "冰",
    "nitre": "硝石",
    "silk": "蜘蛛丝",
    "seeds": "种子",
    "beefalowool": "牛毛",
    "rabbit": "兔子",
    "horn": "牛角",
    "pigskin": "猪皮",
    "lightbulb": "荧光果",
    "ash": "灰烬",
    "spidergland": "蜘蛛腺",
    "spoiled_food": "腐烂物",
    "stinger": "蜂刺",
}


def _norm_key(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = value.strip().lower()
    return cleaned if _KEY_RE.fullmatch(cleaned) else ""


def _resolve_recipe_id(value: Any) -> str:
    key = _norm_key(value)
    return RECIPE_ALIASES.get(key, key)


def _pos_int(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def _nonneg_int(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def _clean_counts(raw: Any) -> Counter[str]:
    if not isinstance(raw, Mapping):
        return Counter()
    out: Counter[str] = Counter()
    for k, v in raw.items():
        key = _norm_key(k)
        qty = _pos_int(v)
        if key and qty > 0:
            out[key] += qty
    return out


def _clean_reserve(reserve: Any) -> dict[str, int]:
    if reserve is None:
        return dict(DEFAULT_EMERGENCY_RESERVE)
    if isinstance(reserve, Mapping):
        return dict(_clean_counts(reserve))
    return dict(DEFAULT_EMERGENCY_RESERVE)


def _apply_reserve(stock: Counter[str], reserve: Mapping[str, int]) -> Counter[str]:
    avail: Counter[str] = Counter()
    for k, qty in stock.items():
        rem = qty - reserve.get(k, 0)
        if rem > 0:
            avail[k] = rem
    return avail


def _missing_tech_structure(tech_required: int, available_tech: int) -> str | None:
    if available_tech >= tech_required:
        return None
    if tech_required <= 1:
        return TECH_STRUCTURES[1]
    return TECH_STRUCTURES[2]


def _try_craft_solo(
    recipe_id: str,
    batches: int,
    own_avail: Counter[str],
    visiting: frozenset[str],
) -> tuple[bool, Counter[str], Counter[str]]:
    """Simulate crafting ``batches`` of ``recipe_id`` purely from ``own_avail``."""
    if batches <= 0:
        return True, Counter(own_avail), Counter()
    spec = RECIPES_BOM.get(recipe_id)
    if spec is None or recipe_id in visiting:
        return False, Counter(own_avail), Counter()

    sim_own = Counter(own_avail)
    sim_crafts: Counter[str] = Counter({recipe_id: batches})
    next_visiting = visiting | {recipe_id}

    def _consume_solo(item: str, qty: int, active_visiting: frozenset[str]) -> bool:
        take = min(qty, sim_own[item])
        if take > 0:
            sim_own[item] -= take
            if sim_own[item] <= 0:
                del sim_own[item]
        rem = qty - take
        if rem <= 0:
            return True
        sub_spec = RECIPES_BOM.get(item)
        if sub_spec is None or item in active_visiting:
            return False
        out_cnt = max(1, _pos_int(sub_spec.get("output_count")) or 1)
        sub_batches = math.ceil(rem / out_cnt)
        sim_crafts[item] += sub_batches
        sub_vis = active_visiting | {item}
        for sub_ing, sub_qty in sorted(sub_spec["ingredients"].items()):
            if not _consume_solo(sub_ing, sub_qty * sub_batches, sub_vis):
                return False
        return True

    for ing, ing_qty in sorted(spec["ingredients"].items()):
        if not _consume_solo(ing, ing_qty * batches, next_visiting):
            return False, Counter(own_avail), Counter()
    return True, sim_own, sim_crafts


def _max_solo_batches(
    recipe_id: str,
    max_batches: int,
    own_avail: Counter[str],
    visiting: frozenset[str],
) -> tuple[int, Counter[str], Counter[str]]:
    """Binary-search max batches in ``[0, max_batches]`` craftable purely from ``own_avail``."""
    if max_batches <= 0:
        return 0, Counter(own_avail), Counter()
    ok_one, _, _ = _try_craft_solo(recipe_id, 1, own_avail, visiting)
    if not ok_one:
        return 0, Counter(own_avail), Counter()

    lo, hi = 1, max_batches
    best_own = Counter(own_avail)
    best_crafts: Counter[str] = Counter()
    best_k = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        ok, cand_own, cand_crafts = _try_craft_solo(recipe_id, mid, own_avail, visiting)
        if ok:
            best_k = mid
            best_own = cand_own
            best_crafts = cand_crafts
            lo = mid + 1
        else:
            hi = mid - 1
    return best_k, best_own, best_crafts


def _toposort_craft_steps(
    craft_counts: Counter[str],
    *,
    final_targets: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Return deterministic topologically ordered crafting steps (prereqs before dependents)."""
    nodes = {r for r, c in craft_counts.items() if c > 0 and r in RECIPES_BOM}
    if not nodes:
        return []

    final_set = {r for r in final_targets if r in nodes}
    dependents: dict[str, set[str]] = {n: set() for n in nodes}
    in_degree: dict[str, int] = {n: 0 for n in nodes}

    for node in nodes:
        for ing in RECIPES_BOM[node]["ingredients"]:
            if ing in nodes and ing != node:
                dependents[ing].add(node)
                in_degree[node] += 1

    # Order ready nodes by: non-final refines first, lower tech first, then recipe id.
    def _priority(rid: str) -> tuple[int, int, int, str]:
        spec = RECIPES_BOM[rid]
        is_final = 1 if rid in final_set else 0
        is_non_refine = 0 if spec.get("is_refine") else 1
        return (is_final, is_non_refine, int(spec["tech"]), rid)

    heap: list[tuple[int, int, int, str]] = [
        _priority(n) for n, deg in in_degree.items() if deg == 0
    ]
    heapq.heapify(heap)

    ordered: list[dict[str, Any]] = []
    while heap:
        _, _, _, rid = heapq.heappop(heap)
        ordered.append(
            {
                "recipe": rid,
                "count": int(craft_counts[rid]),
                "tech": int(RECIPES_BOM[rid]["tech"]),
            }
        )
        for dep in dependents[rid]:
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                heapq.heappush(heap, _priority(dep))

    # Defensive fallback if a cyclic custom graph were ever injected.
    if len(ordered) < len(nodes):
        emitted = {step["recipe"] for step in ordered}
        for rid in sorted(nodes - emitted, key=_priority):
            ordered.append(
                {
                    "recipe": rid,
                    "count": int(craft_counts[rid]),
                    "tech": int(RECIPES_BOM[rid]["tech"]),
                }
            )
    return ordered


def _expand_into_pools(
    target_recipe: str,
    count: int,
    own_avail: Counter[str],
    peer_avail: Counter[str],
    *,
    available_tech: int,
    allow_peer_pool: bool,
) -> dict[str, Any]:
    """Core single-target expansion operating on caller-owned working pools."""
    resolved = _resolve_recipe_id(target_recipe)
    raw_label = resolved or (target_recipe.strip() if isinstance(target_recipe, str) else "")

    if resolved not in RECIPES_BOM:
        return {
            "known": False,
            "target_recipe": raw_label,
            "count": _pos_int(count),
            "tech_required": 0,
            "tech_satisfied": False,
            "missing_tech_structure": None,
            "craft_steps": [],
            "raw_deficits": {},
            "peer_contributions": {},
            "craftable_now": False,
            "craftable_with_peer": False,
        }

    spec = RECIPES_BOM[resolved]
    clean_count = _pos_int(count)
    if clean_count <= 0:
        tech_req = int(spec["tech"])
        tech_ok = available_tech >= tech_req
        return {
            "known": True,
            "target_recipe": resolved,
            "count": 0,
            "tech_required": tech_req,
            "tech_satisfied": tech_ok,
            "missing_tech_structure": _missing_tech_structure(tech_req, available_tech),
            "craft_steps": [],
            "raw_deficits": {},
            "peer_contributions": {},
            "craftable_now": False,
            "craftable_with_peer": False,
        }

    craft_counts: Counter[str] = Counter()
    raw_deficits: Counter[str] = Counter()
    peer_contributions: Counter[str] = Counter()

    def _satisfy_ingredient(item: str, qty: int, visiting: frozenset[str]) -> None:
        if qty <= 0:
            return
        # 1) Consume already-owned units from own available pool first.
        take_own = min(qty, own_avail[item])
        if take_own > 0:
            own_avail[item] -= take_own
            if own_avail[item] <= 0:
                del own_avail[item]
        rem = qty - take_own
        if rem <= 0:
            return

        # 2) If expandable recipe, prefer self-crafting from own_avail before asking peer.
        sub_spec = RECIPES_BOM.get(item)
        if sub_spec is not None and item not in visiting:
            out_cnt = max(1, _pos_int(sub_spec.get("output_count")) or 1)
            batches_needed = math.ceil(rem / out_cnt)
            solo_k, new_own, solo_crafts = _max_solo_batches(
                item, batches_needed, own_avail, visiting
            )
            if solo_k > 0:
                own_avail.clear()
                own_avail.update(new_own)
                craft_counts.update(solo_crafts)
                rem = max(0, rem - solo_k * out_cnt)
            if rem <= 0:
                return

            # 3) If peer carries finished intermediate units, request them before crafting.
            if allow_peer_pool:
                take_peer = min(rem, peer_avail[item])
                if take_peer > 0:
                    peer_avail[item] -= take_peer
                    if peer_avail[item] <= 0:
                        del peer_avail[item]
                    peer_contributions[item] += take_peer
                    rem -= take_peer
            if rem <= 0:
                return

            # 4) Expand remaining needed batches using remaining own + peer raw pools.
            rem_batches = math.ceil(rem / out_cnt)
            craft_counts[item] += rem_batches
            next_visiting = visiting | {item}
            for sub_ing, sub_qty in sorted(sub_spec["ingredients"].items()):
                _satisfy_ingredient(sub_ing, sub_qty * rem_batches, next_visiting)
            return

        # 5) Base material: try peer pool (if allowed), else record net raw deficit.
        if allow_peer_pool:
            take_peer = min(rem, peer_avail[item])
            if take_peer > 0:
                peer_avail[item] -= take_peer
                if peer_avail[item] <= 0:
                    del peer_avail[item]
                peer_contributions[item] += take_peer
                rem -= take_peer
        if rem > 0:
            raw_deficits[item] += rem

    target_out = max(1, _pos_int(spec.get("output_count")) or 1)
    target_batches = math.ceil(clean_count / target_out)
    craft_counts[resolved] += target_batches
    root_visiting = frozenset({resolved})
    for ing, ing_qty in sorted(spec["ingredients"].items()):
        _satisfy_ingredient(ing, ing_qty * target_batches, root_visiting)

    craft_steps = _toposort_craft_steps(craft_counts, final_targets=(resolved,))
    tech_required = max((step["tech"] for step in craft_steps), default=int(spec["tech"]))
    tech_satisfied = available_tech >= tech_required
    missing_tech = _missing_tech_structure(tech_required, available_tech)

    clean_deficits = {k: int(v) for k, v in sorted(raw_deficits.items()) if v > 0}
    clean_peer = {k: int(v) for k, v in sorted(peer_contributions.items()) if v > 0}

    craftable_now = bool(tech_satisfied and not clean_deficits and not clean_peer)
    craftable_with_peer = bool(tech_satisfied and not clean_deficits)

    return {
        "known": True,
        "target_recipe": resolved,
        "count": clean_count,
        "tech_required": tech_required,
        "tech_satisfied": tech_satisfied,
        "missing_tech_structure": missing_tech,
        "craft_steps": craft_steps,
        "raw_deficits": clean_deficits,
        "peer_contributions": clean_peer,
        "craftable_now": craftable_now,
        "craftable_with_peer": craftable_with_peer,
    }


def expand_recipe_bom(
    target_recipe: Any,
    inventory: Any,
    *,
    count: int = 1,
    peer_inventory: Any = None,
    available_tech: int = 0,
    reserve: Mapping[str, int] | None = None,
    allow_peer_pool: bool = True,
) -> dict[str, Any]:
    """Expand ``target_recipe`` into topological craft steps and net material deficits.

    Never mutates ``inventory``, ``peer_inventory``, or ``reserve``.
    """
    eff_reserve = _clean_reserve(reserve)
    own_avail = _apply_reserve(_clean_counts(inventory), eff_reserve)
    peer_pool_on = bool(allow_peer_pool is True)
    peer_avail = (
        _apply_reserve(_clean_counts(peer_inventory), eff_reserve)
        if peer_pool_on
        else Counter()
    )
    clean_tech = _nonneg_int(available_tech)
    return _expand_into_pools(
        target_recipe,
        count,
        own_avail,
        peer_avail,
        available_tech=clean_tech,
        allow_peer_pool=peer_pool_on,
    )


def _normalize_batch_targets(targets: Any) -> list[tuple[Any, int]]:
    out: list[tuple[Any, int]] = []
    if isinstance(targets, Mapping):
        for k, v in targets.items():
            out.append((k, _pos_int(v)))
        return out
    if isinstance(targets, (list, tuple)):
        for entry in targets:
            if isinstance(entry, str):
                out.append((entry, 1))
            elif isinstance(entry, (list, tuple)) and len(entry) >= 1:
                recipe = entry[0]
                qty = entry[1] if len(entry) >= 2 else 1
                out.append((recipe, _pos_int(qty)))
            elif isinstance(entry, Mapping):
                recipe = (
                    entry.get("target_recipe")
                    or entry.get("recipe")
                    or entry.get("recipe_id")
                    or entry.get("prefab")
                )
                qty = entry.get("count", 1)
                out.append((recipe, _pos_int(qty)))
    return out


def batch_bom_deficits(
    targets: Any,
    inventory: Any,
    *,
    peer_inventory: Any = None,
    available_tech: int = 0,
    reserve: Mapping[str, int] | None = None,
    allow_peer_pool: bool = True,
) -> dict[str, Any]:
    """Aggregate net raw deficits across multiple planned goals without double-counting."""
    eff_reserve = _clean_reserve(reserve)
    own_avail = _apply_reserve(_clean_counts(inventory), eff_reserve)
    peer_pool_on = bool(allow_peer_pool is True)
    peer_avail = (
        _apply_reserve(_clean_counts(peer_inventory), eff_reserve)
        if peer_pool_on
        else Counter()
    )
    clean_tech = _nonneg_int(available_tech)

    parsed_targets = _normalize_batch_targets(targets)
    target_results: list[dict[str, Any]] = []
    unknown_targets: list[str] = []
    total_crafts: Counter[str] = Counter()
    total_deficits: Counter[str] = Counter()
    total_peer: Counter[str] = Counter()
    final_targets: list[str] = []
    max_tech = 0

    for recipe_name, qty in parsed_targets:
        res = _expand_into_pools(
            recipe_name,
            qty,
            own_avail,
            peer_avail,
            available_tech=clean_tech,
            allow_peer_pool=peer_pool_on,
        )
        target_results.append(res)
        if not res["known"]:
            unknown_targets.append(res["target_recipe"])
            continue
        if res["count"] > 0:
            final_targets.append(res["target_recipe"])
        max_tech = max(max_tech, int(res["tech_required"]))
        for step in res["craft_steps"]:
            total_crafts[step["recipe"]] += int(step["count"])
        total_deficits.update(res["raw_deficits"])
        total_peer.update(res["peer_contributions"])

    merged_steps = _toposort_craft_steps(total_crafts, final_targets=final_targets)
    tech_satisfied = clean_tech >= max_tech
    missing_tech = _missing_tech_structure(max_tech, clean_tech)
    clean_deficits = {k: int(v) for k, v in sorted(total_deficits.items()) if v > 0}
    clean_peer = {k: int(v) for k, v in sorted(total_peer.items()) if v > 0}
    has_valid_work = bool(final_targets) and not unknown_targets

    return {
        "targets": target_results,
        "unknown_targets": unknown_targets,
        "tech_required": max_tech,
        "tech_satisfied": tech_satisfied,
        "missing_tech_structure": missing_tech,
        "craft_steps": merged_steps,
        "raw_deficits": clean_deficits,
        "peer_contributions": clean_peer,
        "craftable_now": bool(has_valid_work and tech_satisfied and not clean_deficits and not clean_peer),
        "craftable_with_peer": bool(has_valid_work and tech_satisfied and not clean_deficits),
        "remaining_own_inventory": {k: int(v) for k, v in sorted(own_avail.items()) if v > 0},
    }


def _zh_item(prefab: str) -> str:
    label = ITEM_LABELS_ZH.get(prefab)
    return f"{label}({prefab})" if label else prefab


def _format_kv_zh(mapping: Mapping[str, Any]) -> str:
    parts = [
        f"{_zh_item(str(k))}×{int(v)}"
        for k, v in sorted(mapping.items())
        if isinstance(k, str) and type(v) is int and v > 0
    ]
    return "、".join(parts)


def format_bom_brief(result: Any) -> str:
    """Format a concise 1-3 line Chinese summary of a single or batch BOM result."""
    if not isinstance(result, Mapping):
        return "合成规划：输入数据无效。"

    # Batch result formatting
    if "targets" in result and isinstance(result.get("targets"), list):
        targets = result["targets"]
        if not targets:
            return "批量合成：暂无规划目标。"
        names = [
            f"{_zh_item(str(t.get('target_recipe', '')))}×{t.get('count', 0)}"
            for t in targets
            if isinstance(t, Mapping)
        ]
        if result.get("unknown_targets"):
            status = f"含未知配方({', '.join(str(x) for x in result['unknown_targets'])})"
        elif result.get("craftable_now"):
            status = "可直接制作"
        elif result.get("craftable_with_peer"):
            status = "向队友补料后可制作"
        elif not result.get("tech_satisfied") and result.get("raw_deficits"):
            missing = result.get("missing_tech_structure")
            status = f"缺科技({_zh_item(missing)})与原料" if missing else "缺科技与原料"
        elif not result.get("tech_satisfied"):
            missing = result.get("missing_tech_structure")
            status = f"缺科技站({_zh_item(missing)})" if missing else "缺科技站"
        else:
            status = "缺少原料"

        lines = [f"批量合成({len(targets)}项)：{'、'.join(names)}｜状态：{status}"]
        steps = result.get("craft_steps") or []
        if steps:
            step_str = " → ".join(
                f"{_zh_item(str(s['recipe']))}×{s['count']}"
                for s in steps
                if isinstance(s, Mapping) and s.get("recipe") and _pos_int(s.get("count"))
            )
            if step_str:
                lines.append(f"精炼顺序：{step_str}")
        def_str = _format_kv_zh(result.get("raw_deficits") or {})
        peer_str = _format_kv_zh(result.get("peer_contributions") or {})
        tail_parts: list[str] = []
        if def_str:
            tail_parts.append(f"净缺口：{def_str}")
        if peer_str:
            tail_parts.append(f"队友可补：{peer_str}")
        if tail_parts:
            lines.append("｜".join(tail_parts))
        return "\n".join(lines[:3])

    # Single-target result formatting
    target = str(result.get("target_recipe") or "").strip()
    if not result.get("known"):
        return f"合成规划：未知配方 {target or '(空)'}，无法展开材料树。"

    cnt = _nonneg_int(result.get("count"))
    if cnt <= 0:
        return f"合成目标：{_zh_item(target)}×0｜无需制作。"

    if result.get("craftable_now"):
        status = "可直接制作"
    elif result.get("craftable_with_peer"):
        status = "向队友补料后可制作"
    elif not result.get("tech_satisfied") and result.get("raw_deficits"):
        missing = result.get("missing_tech_structure")
        status = f"缺科技站({_zh_item(missing)})与原料" if missing else "缺科技与原料"
    elif not result.get("tech_satisfied"):
        missing = result.get("missing_tech_structure")
        status = f"缺科技站({_zh_item(missing)})" if missing else "缺科技站"
    else:
        status = "缺少原料"

    lines = [f"合成目标：{_zh_item(target)}×{cnt}｜状态：{status}"]

    steps = result.get("craft_steps") or []
    if steps:
        step_str = " → ".join(
            f"{_zh_item(str(s['recipe']))}×{s['count']}"
            for s in steps
            if isinstance(s, Mapping) and s.get("recipe") and _pos_int(s.get("count"))
        )
        if step_str:
            lines.append(f"精炼顺序：{step_str}")

    def_str = _format_kv_zh(result.get("raw_deficits") or {})
    peer_str = _format_kv_zh(result.get("peer_contributions") or {})
    tail_parts = []
    if def_str:
        tail_parts.append(f"净缺口：{def_str}")
    if peer_str:
        tail_parts.append(f"队友可补：{peer_str}")
    if tail_parts:
        lines.append("｜".join(tail_parts))

    return "\n".join(lines[:3])


__all__ = [
    "DEFAULT_EMERGENCY_RESERVE",
    "ITEM_LABELS_ZH",
    "RECIPE_ALIASES",
    "RECIPES_BOM",
    "REFINES",
    "TECH_STRUCTURES",
    "batch_bom_deficits",
    "expand_recipe_bom",
    "format_bom_brief",
]
