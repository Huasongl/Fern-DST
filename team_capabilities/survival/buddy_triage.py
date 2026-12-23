"""Translate one AGY medical recommendation into an observed Fern target."""
import math

from team_capabilities.survival.buddy_sanity_health import (
    SAFE_HEAL_FOODS, SAFE_HEAL_ITEMS, SAFE_SANITY_FOODS,
    _is_food_stale_or_spoiled, _is_forbidden_prefab,
)
from common.camp_work import SAFE_MEALS
from common.game_rules import SAFE_FOOD_PREFABS


_KINDS = {
    "use_heal": ("heal", "healers", "health"),
    "eat_heal_food": ("eat", "foods", "health"),
    "eat_sanity_food": ("eat", "foods", "sanity"),
}
_FOODS = set(SAFE_FOOD_PREFABS) | SAFE_MEALS | set(SAFE_HEAL_FOODS) | set(SAFE_SANITY_FOODS)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _positive_count(value):
    return type(value) is int and value > 0


def _usable(item, op, stat):
    if not _positive_count(item.get("count", 1)) or item.get("container_guid") is not None:
        return False
    if op == "eat" and _is_food_stale_or_spoiled(item):
        return False
    for key in ("health", "sanity", "hunger"):
        delta = item.get(key + "_delta", 0 if op == "heal" and key != "health" else None)
        if not _number(delta) or delta < 0 or (key == stat and delta == 0):
            return False
    return True


def unsafe_carried(obs):
    """The fallback also selects by prefab. A bad stack makes that name ambiguous."""
    blocked = set()
    for field, op in (("foods", "eat"), ("healers", "heal")):
        for item in obs.get(field) or ():
            if not isinstance(item, dict):
                continue
            name = item.get("prefab")
            if isinstance(name, str) and not _usable(item, op, "health" if op == "heal" else None):
                blocked.add(name)
    return blocked


def triage(obs, tasks, medical) -> dict | None:
    """Preserve AGY ordering. Never infer carried effects from its default tables."""
    from team_capabilities.camp.buddy_camp import reserved

    if not isinstance(obs, dict) or not isinstance(medical, dict):
        return None
    buddy = obs.get("buddy") or {}
    if obs.get("is_self") or buddy.get("dead") or buddy.get("is_self"):
        return None
    inv = buddy.get("inventory")
    caps = obs.get("capabilities")
    if not isinstance(inv, dict) or not isinstance(caps, (list, tuple, set, frozenset)):
        return None
    character = buddy.get("prefab") or buddy.get("character")
    if character and medical.get("character") not in (None, character):
        return None
    live = [t for t in tasks or () if isinstance(t, dict)
            and t.get("status") not in ("done", "failed", "expired", "cancelled", "interrupted")]
    held = reserved(live)
    for task in live:
        target = task.get("target") or {}
        if target.get("type") in ("eat", "heal", "dry_meat"):
            held.add(target.get("prefab"))
    for advice in medical.get("recommended_actions") or ():
        if not isinstance(advice, dict) or not isinstance(advice.get("kind"), str):
            continue
        spec = _KINDS.get(advice["kind"])
        name = advice.get("prefab")
        if not spec or not isinstance(name, str) or name in held or _is_forbidden_prefab(name):
            continue
        op, source, stat = spec
        if op not in caps or name not in (SAFE_HEAL_ITEMS if op == "heal" else _FOODS):
            continue
        if not _positive_count(inv.get(name)) or not _positive_count(advice.get("count", 1)):
            continue
        now, maximum = buddy.get(stat), buddy.get(stat + "_max")
        if not (_number(now) and _number(maximum) and 0 <= now < maximum):
            continue
        # Fern consumes by prefab, not GUID. All matching stacks must be safe.
        stacks = [i for i in obs.get(source) or () if isinstance(i, dict) and i.get("prefab") == name]
        if stacks and all(_usable(i, op, stat) for i in stacks):
            return {"type": op, "prefab": name, "count": 1}
    return None
