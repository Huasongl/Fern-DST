"""Shared ranking for the live kitchen and the model menu. No resource orders."""
from team_capabilities.food.buddy_recipes_planner import RECIPES, INGREDIENT_COSTS, character_can_eat
from team_capabilities.perception.buddy_household import _valid


def _gap(diner, stat):
    cap = diner.get(stat + "_max")
    if stat == "health" and _valid(diner.get("health_cap")) and diner["health_cap"] > 0:
        cap = min(cap, diner["health_cap"]) if _valid(cap) else diner["health_cap"]
    now = diner.get(stat)
    if not (_valid(cap) and cap > 0 and _valid(now)):
        return 0, False
    return max(0, cap - now), now < .70 * cap


_COOKED_CROPS = {"tomato": (12.5, 20, 0), "potato": (25, 20, 0),
                 "corn": (12.5, 3, 0), "carrot": (12.5, 3, 0)}


def food_choices(obs):
    """One serving at current vitals. Raw effects come from the actor's own edible list."""
    actor = obs.get("buddy") or {}
    stats = ("hunger", "health", "sanity")
    gaps = [_gap(actor, s)[0] if _valid(actor.get(s)) and _valid(actor.get(s + "_max"))
            else None for s in stats]

    def effective(values):
        return [round(min(v, gap) if gap is not None else v, 2) if _valid(v) else None
                for v, gap in zip(values, gaps)]

    result = {}
    comparisons = []
    for item in obs.get("foods") or ():
        name = item.get("prefab")
        if (name not in _COOKED_CROPS or item.get("container_guid")
                or not (actor.get("inventory") or {}).get(name) or not item.get("count")):
            continue
        choice = dict(食材=name, 鲜度=item.get("freshness"),
                      生吃=effective(item.get(s + "_delta") for s in stats),
                      烤熟按新鲜估算=effective(_COOKED_CROPS[name]))
        if name in ("tomato", "potato") and obs.get("can_roast_produce") is True and not obs.get("is_self"):
            choice["可指定现烤eat"] = name + "_cooked"
        comparisons.append(choice)
    if comparisons:
        result["每份饱食生命理智（已扣溢出）"] = comparisons
        result["三格内见热火"] = any(
            p.get("lit") and not p.get("is_cold") and p.get("prefab") in ("campfire", "firepit")
            and _valid(p.get("distance")) and 0 <= p["distance"] <= 3
            for p in (obs.get("refueling") or {}).get("targets") or ())
    if _gap(actor, "sanity")[1] and _gap(actor, "hunger")[1]:
        result["兼顾理智"] = ("先估空腹前能否吃到现餐。番茄和烤土豆不回理智，可另外找顺路的花或恢复餐。"
                            "缺餐时比较动用种子与就地烤食的代价，别让找蘑菇成为进食或返营的前置。")
    return result


def meal_rank(product, items, diner, need=None, missing=0):
    """Lower is better. Clamp each stat separately and preserve costly ingredients."""
    recipe = RECIPES.get(product)
    if not recipe or not recipe["safe"] or product in ("ratatouille", "taffy"):
        return None
    guard = need in ("guard", "urgent_guard", "guard_health")
    if not character_can_eat("wathgrithr" if guard else diner.get("prefab"), product):
        return None
    hunger, _ = _gap(diner, "hunger")
    health, hurt = _gap(diner, "health")
    sanity, stressed = _gap(diner, "sanity")
    # Don't send players out for speculative ingredients or spend rare seed stock casually.
    if product in ("vegstinger", "salsa", "mashedpotatoes", "potatotornado"):
        restorative = product == "mashedpotatoes" and (hurt or need == "health")
        if missing or not (restorative or stressed or need == "sanity"):
            return None
    if guard and not diner.get("hunger_max"):
        hunger = 75
    effective = (min(hunger, recipe["hunger"])
                 + min(health, recipe["health"]) * (3 if hurt or need in ("health", "guard_health") else 1)
                 + min(sanity, recipe["sanity"]) * (2 if stressed or need == "sanity" else .25))
    waste = max(0, recipe["hunger"] - hunger) * .12 + max(0, recipe["health"] - health) * .20
    cost = sum(INGREDIENT_COSTS.get(p, 5) for p in items)
    return (missing, waste + cost - effective, -items.count("monstermeat"), product, tuple(sorted(items)))
