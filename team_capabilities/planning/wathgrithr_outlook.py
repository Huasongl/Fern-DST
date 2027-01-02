"""Wigfrid's personal planning facts. No dispatch, reservations or shared stock."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from math import isfinite

from team_capabilities.camp.buddy_camp import materials
from team_capabilities.combat.buddy_hunts import COOKED

WATHGRITHR_WEAPONS = (
    "spear_wathgrithr_lightning", "spear_wathgrithr", "hambat", "wathgrithr_shield", "spear",
)
WATHGRITHR_HELMS = ("wathgrithr_improvedhat", "wathgrithrhat", "footballhat")
WATHGRITHR_EXCLUSIVE_RECIPES = (
    "spear_wathgrithr", "wathgrithrhat", "wathgrithr_improvedhat", "wathgrithr_shield",
    "spear_wathgrithr_lightning", "saddle_wathgrithr", "battlesong_container",
    "battlesong_durability", "battlesong_healthgain", "battlesong_sanitygain",
    "battlesong_sanityaura", "battlesong_fireresistance", "battlesong_instant_taunt",
    "battlesong_instant_panic", "battlesong_instant_revive",
)
RABBIT_SHADOW_SANITY_RATIO = 0.40
WINTER_HUNGER = 150
RECIPES = frozenset(WATHGRITHR_EXCLUSIVE_RECIPES) | {"beefalohat", "heatrock", "icebox", "birdcage"}

RAW_MEAT = ("meat", "smallmeat", "drumstick", "froglegs", "monstermeat", "plantmeat",
            "fishmeat_small", "pondfish", "fishmeat")
FILLERS = ("berries", "berries_juicy", "carrot", "ice", "red_cap", "green_cap", "blue_cap",
           "bird_egg", "bird_egg_cooked")
# The edible snapshot supplies the actual nutritional value. Never infer it from stock.
READY = frozenset(COOKED) | {
    "cookedmonstermeat", "monstermeat_dried", "plantmeat_cooked", "fishmeat_cooked",
    "fish_cooked", "bird_egg", "bird_egg_cooked", "tallbirdegg", "tallbirdegg_cooked",
    "turkeydinner", "kabobs", "hotchili", "fishsticks", "fishtacos", "surfnturf",
    "unagi", "leafloaf", "leafymeatburger", "meatysalad", "monsterlasagna",
}
CLUES = {"tallbirdnest", "pond", "spiderden", "beefalo", "lightninggoat", "statueglommer",
         "rock2", "goldnugget", "knight", "marbletree", "reeds"}
PREY = {"tallbird", "frog", "spider", "perd", "rabbit", "knight", "hound", "beefalo", "lightninggoat"}
DROPS = {*RAW_MEAT, "horn", "beefalowool", "gears", "lightninggoathorn", "goldnugget",
         "marble", "pigskin", "silk", "tallbirdegg"}


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _fields(row, keys):
    return {k: deepcopy(row[k]) for k in keys.split() if k in row}


def _stock(obs):
    return (obs.get("buddy") or {}).get("inventory") or {}


def _gear(obs):
    """A bag count alone proves possession, never condition or readiness."""
    stock = _stock(obs)
    gear = []
    for item in obs.get("equipment") or ():
        if item.get("prefab") not in WATHGRITHR_WEAPONS + WATHGRITHR_HELMS:
            continue
        row = _fields(item, "prefab guid equipped usable damage armor_percent durability durability_percent")
        values = [row[k] for k in ("armor_percent", "durability_percent", "durability")
                  if _number(row.get(k))]
        if values and min(values) <= 0:
            row["usable"] = False
        row["耐久低"] = min(values) < .30 if values else None
        gear.append(row)
    seen = {row["prefab"] for row in gear}
    for name in WATHGRITHR_WEAPONS + WATHGRITHR_HELMS:
        if name not in seen and stock.get(name, 0) > 0:
            gear.append(dict(prefab=name, equipped=False, usable=None, 在包待核对=stock[name]))
    return gear


def gear_and_recipes(obs):
    """Price each observed recipe independently, including intermediate materials."""
    gear = _gear(obs)
    recipes = obs.get("recipes") or {}
    stock = _stock(obs)
    costs = {}
    for name, recipe in recipes.items():
        if name not in RECIPES and not name.startswith("battlesong_"):
            continue
        if not recipe or recipe.get("supported") is False or recipe.get("locked"):
            continue
        row = _fields(recipe, "ready known can_prototype buffered reason")
        if recipe.get("buffered") or recipe.get("ingredients"):
            row["还缺"] = dict(materials(recipe, recipes, stock))
        else:
            row["配方未确认"] = True
        costs[name] = row
    return {
        "武器": [g for g in gear if g["prefab"] in WATHGRITHR_WEAPONS],
        "头盔": [g for g in gear if g["prefab"] in WATHGRITHR_HELMS],
        "圆盾": [g for g in gear if g["prefab"] == "wathgrithr_shield"],
        "单件配方": costs,
    }


def _fires(obs):
    return [f for f in (obs.get("refueling") or {}).get("targets") or ()
            if f.get("prefab") in ("campfire", "firepit") and f.get("lit")
            and _number(f.get("distance")) and 0 <= f["distance"] <= 3]


def carnivore_diet_and_winter(obs, board=None):
    """Only verified meals contribute hunger. Raw meat and fillers are alternatives."""
    actor = obs.get("buddy") or {}
    stock = _stock(obs)
    listed = Counter()
    meals = []
    hunger = 0
    for food in obs.get("foods") or ():
        name, count, delta = food.get("prefab"), food.get("count"), food.get("hunger_delta")
        if type(count) is not int or count <= 0 or food.get("container_guid"):
            continue
        listed[name] += count
        if (name in READY and _number(delta) and delta > 0 and food.get("freshness") != "spoiled"
                and food.get("edible") is not False):
            meals.append(_fields(food, "prefab count freshness hunger_delta health_delta sanity_delta"))
            hunger += count * delta

    # Both views describe the same stacks. Fillers can be absent from foods.
    carried = {**listed, **stock}
    raw = {p: carried[p] for p in RAW_MEAT if carried.get(p, 0) > 0}
    fillers = {p: carried[p] for p in FILLERS if carried.get(p, 0) > 0}

    near = bool(_fires(obs))
    campfire = (obs.get("recipes") or {}).get("campfire") or {}
    buffered = bool(campfire.get("buffered"))
    missing = {} if buffered else dict(Counter(log=2, cutgrass=3) - Counter(stock))
    ready = not missing and campfire.get("supported", True) and campfire.get("ready", True)
    sanity, cap = actor.get("sanity"), actor.get("sanity_max", 120)
    ratio = sanity / cap if _number(sanity) and _number(cap) and cap > 0 else None
    return {
        "可即食": meals, "即食饱食": hunger, "生肉待加工": raw,
        "可入锅填料（蛋与即食不重复计）": fillers,
        "三单位内有亮火": near, "营火还缺": missing,
        "可建营火": buffered or ready,
        "烤肉复查": _fields(actor, "free_slots pack_free_slots"),
        "缺火待烤": bool(raw) and not near,
        "烤肉失败不阻塞采矿采集": True,
        "独立纯肉冬粮缺口": max(0, WINTER_HUNGER - hunger),
        "暗影兔预警": ratio <= RABBIT_SHADOW_SANITY_RATIO if ratio is not None else None,
    }


def _songs(rows):
    """Accept song names and per-item observations, ignoring non-song containers."""
    names = []
    for row in rows or ():
        name = row.get("prefab") if isinstance(row, dict) else row
        if (isinstance(name, str) and name.startswith("battlesong_")
                and name != "battlesong_container" and name not in names):
            names.append(name)
    return names


def stage_and_skills(obs):
    """Show observed offers and materials, without selecting a skill or assuming a cast."""
    stage = obs.get("wathgrithr_stage") or {}
    tree = obs.get("character_skills") or {}
    if tree.get("prefab", "wathgrithr") != "wathgrithr":
        tree = {}
    stock = _stock(obs)
    inspiration = stage.get("inspiration")
    maximum = stage.get("max", stage.get("inspiration_max", stage.get("max_inspiration", 100)))
    slots = stage.get("available_slots")
    if not _number(slots) and _number(inspiration) and _number(maximum) and maximum > 0:
        slots = sum(inspiration * 100 >= threshold * maximum for threshold in (17, 50, 84))
    active = _songs(stage.get("active_songs"))
    carried = _songs(stage.get("carried_songs"))
    now = stage.get("singable_now")
    if isinstance(now, dict):
        allowed = [name for name, ready in now.items() if ready is True]
    elif isinstance(now, (list, tuple)):
        allowed = _songs(now)
    else:
        allowed = _songs(row for row in stage.get("carried_songs") or ()
                         if isinstance(row, dict) and row.get("singable_now") and now is not False)
    return {
        "激励值": inspiration, "上限": maximum if stage else None, "常驻槽数": slots,
        "槽数为估算": slots is not None and not _number(stage.get("available_slots")),
        "在唱": active, "随身战歌": carried,
        "当前可唱": [p for p in carried if p in allowed and p not in active],
        "技能树": _fields(tree, "available active offer options"),
        "分支材料": {p: stock.get(p, 0) for p in ("marble", "beefalowool", "lightninggoathorn")},
    }


def _lighting(obs):
    world = obs.get("world") or {}
    phase = world.get("phase")
    left = world.get("seconds_until_next_phase")
    lit = (obs.get("buddy") or {}).get("in_light")
    hand = reserve = 0
    for item in obs.get("equipment") or ():
        if item.get("prefab") != "torch" or item.get("usable") is False:
            continue
        seconds, fuel = item.get("burn_seconds"), item.get("fuel_percent")
        if not _number(seconds):
            seconds = min(1, fuel) * 75 if _number(fuel) else 0
        if item.get("equipped"):
            hand += max(0, seconds)
        else:
            reserve += max(0, seconds)
    fires = _fires(obs)
    fire = max((f["burn_seconds"] for f in fires if _number(f.get("burn_seconds"))), default=0)
    # An already burning torch runs down alongside the fire. Spares can wait.
    coverage = max(hand, fire if lit is not False else 0) + reserve
    need = phase in ("night", "dusk") and not world.get("isfullmoon")
    deficit = max(0, left - coverage) if need and _number(left) else None
    dark = lit is False or (phase == "night" and need and lit is None and not (fires or hand))
    return {
        "相位": phase, "相位剩余秒": left, "脚下有光": lit, "缺光": dark,
        "手持秒": hand, "备用秒": reserve, "近火秒": fire, "可覆盖秒": coverage, "本相位缺秒": deficit,
    }


def _hunt_notes(notes):
    # Leave room for each supply source before repeated sightings fill the budget.
    sites = [p for p in notes if p.get("prefab") in CLUES | PREY]
    first = {}
    for p in sites:
        first.setdefault(p["prefab"], p)
    priority = [first[k] for k in ("tallbirdnest", "beefalo", "spiderden", "pond") if k in first]
    return [_fields(p, "prefab x z seen_day day resources")
            for p in (priority + [p for p in sites if p not in priority])[:10]]


def hunt_and_safety(obs, board=None):
    """Map memory can guide a revisit, never stand in for a live target or loot."""
    actor = obs.get("buddy") or {}
    world_map = (board or {}).get("world_map") or {}
    sight = obs.get("perception") or {}
    enemies = [e for e in obs.get("enemies") or () if not e.get("dead")
               and not (_number(e.get("health")) and e["health"] <= 0)]
    gear = _gear(obs)
    armed = any(g["prefab"] in WATHGRITHR_WEAPONS and g.get("usable") for g in gear)
    light = _lighting(obs)
    health, maximum = actor.get("health"), actor.get("health_max", 200)
    alerts = []
    if _number(health) and _number(maximum) and health <= maximum * .25:
        alerts.append("低血量")
    if obs.get("escape"):
        alerts.append("正在避险")
    if sight.get("hazards") or any(
        e.get("targeting_buddy") or e.get("hostile") and
        (not _number(e.get("distance")) or e["distance"] < 10) for e in enemies
    ):
        alerts.append("近敌或追击")
    if light["缺光"]:
        alerts.append("脚下缺光")
    if light["本相位缺秒"]:
        alerts.append("照明余量不足")
    if not armed:
        alerts.append("未确认可用武器")
    helms = [g for g in gear if g["prefab"] in WATHGRITHR_HELMS]
    worn = [g for g in helms if g.get("equipped")]
    if any(g.get("usable") is False or g.get("耐久低") for g in worn or helms):
        alerts.append("头盔破损或耐久低")
    return {
        "历史目击需复查": _hunt_notes(world_map.get("field_notes") or ()),
        "现场地标": [_fields(p, "prefab guid distance x z") for p in sight.get("pois") or ()
                 if p.get("prefab") in CLUES][:10],
        "可见金矿": [_fields(t, "prefab guid distance x z") for t in obs.get("work_targets") or ()
                 if t.get("work") == "MINE" and (t.get("prefab") == "rock2"
                                                 or "goldnugget" in (t.get("products") or ()))][:5],
        "可见活物": [_fields(e, "prefab guid distance x z health targeting_buddy") for e in enemies
                 if e.get("prefab") in PREY][:12],
        "地面战利品未入包": [_fields(t, "product guid distance x z can_take") for t in obs.get("nearby") or ()
                      if t.get("kind") == "pickup" and t.get("product") in DROPS][:10],
        "照明": light, "接战警示": alerts, "有可用武器": armed,
        "判断": "有武器、有光且安全时，低饱食不单独否决接战或挖金。遇险先脱离，补光再复查。",
    }


def outlook(obs, board=None, peer=None):
    """One actor's independent alternatives, even when a peer is present."""
    return {
        "装备与配方": gear_and_recipes(obs),
        "肉食与备冬": carnivore_diet_and_winter(obs, board),
        "战歌与技能": stage_and_skills(obs),
        "猎场与安全": hunt_and_safety(obs, board),
        "交接": "队友随身未交接，不计入本人配方或口粮" if peer is not None else "只计本人随身",
    }
