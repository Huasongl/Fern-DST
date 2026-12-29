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
