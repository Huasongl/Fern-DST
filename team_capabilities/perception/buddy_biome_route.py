"""Pure, deterministic, zero-I/O scarce-resource biome route & hazard planner for DST-Buddy.

Zero file I/O, zero network/model calls, zero side effects, zero mutation of inputs.

Encodes Don't Starve Together biome gathering knowledge, seasonal/lunar safety
guards, character/gear role fit (``wendy``/``forager`` vs ``wickerbottom``), and
landmark + hazard-zone filtering:

- ``reeds`` (``swamp``): daytime hit-and-run only, never linger, tentacles /
  merms / mosquitos, recommend armor, fast forager (``wendy``).
- ``goldnugget`` / ``nitre`` / ``rocks`` (``rocky_mosaic``): requires pickaxe
  or goldenpickaxe, avoid tallbirds and spider dens.
- ``beefalowool`` / ``poop`` (``savanna``): ``razor`` at night only when
  beefalo are sleeping for wool; Spring Beefalo Mating Heat Guard
  (``beefalo_in_heat=True`` in spring, hostile unless wearing ``beefalohat``).
- ``pigskin`` (``pigvillage``): Full Moon Guard (blocks/warns on
  ``moon_phase == "full"`` or DST full-moon days because of Werepigs).
- ``silk`` / ``spidergland`` (``spider_forest``): prefers ``wendy`` (Abigail
  swarm clear) on Tier 1 dens; blocks solo against ``spiderqueen`` / Tier 3
  dens without armor + weapon.
- ``walrus_tusk`` / ``walrushat`` (``walrus_camp``): winter only, requires
  armor + weapon + daytime.
- ``cactus_meat`` / ``cactus_flower`` (``desert``): requires head or body armor
  (``footballhat`` / ``armorwood`` / ``armormarble``) to mitigate ``-6 HP``
  cactus prickle damage; ``cactus_flower`` is summer only.
- ``ice`` (``glacier_rocky``): winter / early-spring high priority, requires
  pickaxe; unavailable in summer when glaciers melt.
- ``charcoal`` (``burnt_forest``): safe passive harvest from already-burnt
  trees; explicitly reminds NEVER to burn live forests.
"""
from __future__ import annotations

import math
from typing import Any

AREA_SIZE: int = 32
DEFAULT_HAZARD_RADIUS: float = 12.0
LOW_HEALTH_RATIO: float = 0.40

FULL_MOON_DAYS: frozenset[int] = frozenset({11, 31, 51, 71, 91})

PICKAXE_PREFABS: tuple[str, ...] = (
    "pickaxe",
    "goldenpickaxe",
    "multitool_axe_pickaxe",
    "opulentpickaxe",
)
RAZOR_PREFABS: tuple[str, ...] = ("razor",)
AXE_PREFABS: tuple[str, ...] = (
    "axe",
    "goldenaxe",
    "lucy",
    "multitool_axe_pickaxe",
)
ARMOR_PREFABS: tuple[str, ...] = (
    "footballhat",
    "armorwood",
    "armormarble",
    "wathgrithrhat",
    "ruinshat",
    "armordragonfly",
    "armorruins",
    "armorgrass",
    "beehat",
    "armor_sanity",
    "woodcarvedhat",
)
CACTUS_ARMOR_PREFABS: tuple[str, ...] = (
    "footballhat",
    "armorwood",
    "armormarble",
    "wathgrithrhat",
    "ruinshat",
    "armordragonfly",
    "armorruins",
    "armorgrass",
    "beehat",
    "armor_sanity",
)
WEAPON_PREFABS: tuple[str, ...] = (
    "hambat",
    "darksword",
    "tentaclespike",
    "batbat",
    "spear_wathgrithr",
    "spear",
    "glasscutter",
    "ruins_bat",
    "trident",
    "whip",
    "morningstar",
    "boomerang",
    "blowdart_pipe",
    "blowdart_fire",
    "blowdart_yellow",
    "nightsword",
)
LIGHT_PREFABS: tuple[str, ...] = (
    "lantern",
    "minerhat",
    "torch",
    "molehat",
    "yellowamulet",
    "lighter",
    "pumpkin_lantern",
)
BEEFALOHAT_PREFABS: tuple[str, ...] = ("beefalohat",)
WINTER_WARMTH_PREFABS: tuple[str, ...] = (
    "thermalstone",
    "heatrock",
    "beefalohat",
    "winterhat",
    "walrushat",
    "trunkvest_winter",
    "beargervest",
    "sweatervest",
    "catcoonhat",
    "earmuffshat",
)
SUMMER_COOLING_PREFABS: tuple[str, ...] = (
    "eyebrellahat",
    "icehat",
    "thermalstone",
    "heatrock",
    "strawhat",
    "umbrella",
    "hawaiianshirt",
    "watermelonhat",
    "reflectivevest",
)

ITEM_ALIASES: dict[str, str] = {
    "cutreeds": "reeds",
    "reed": "reeds",
    "gold": "goldnugget",
    "gold_boulders": "goldnugget",
    "rock": "rocks",
    "wool": "beefalowool",
    "beefalo_wool": "beefalowool",
    "manure": "poop",
    "pig_skin": "pigskin",
    "spider_gland": "spidergland",
    "walrustusk": "walrus_tusk",
    "tam_o_shanter": "walrushat",
    "tamoshanter": "walrushat",
    "cactus": "cactus_meat",
    "cactusmeat": "cactus_meat",
    "cactusflower": "cactus_flower",
    "glacier": "ice",
}

BIOME_ROUTES: dict[str, dict[str, Any]] = {
    "reeds": {
        "biome": "swamp",
        "biome_label": "沼泽",
        "item_label": "芦苇",
        "hazards": ("tentacle", "merm", "mosquito"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day",),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("reeds", "cutreeds", "swamp"),
        "rules": (
            "仅在白天执行快采快撤（hit-and-run），严禁在沼泽内停留或挂机。",
            "持续走位规避触手(tentacle)、鱼人(merm)与蚊子(mosquito)，建议穿戴护甲。",
            "优先派遣高机动采集位（wendy / forager）快进快出。",
        ),
        "abort_conditions": (
            "触手突袭、鱼人群起追击或进入黄昏/黑夜时立即撤离沼泽",
            "血量低于40%或护甲破碎时立即终止采集返程",
        ),
    },
    "goldnugget": {
        "biome": "rocky_mosaic",
        "biome_label": "矿石混合岩区",
        "item_label": "金块",
        "hazards": ("tallbird", "spiderden"),
        "required_tools": ("pickaxe", "goldenpickaxe"),
        "tool_groups": (("pickaxe", PICKAXE_PREFABS),),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("gold_boulders", "goldnugget", "rocks", "rocky_mosaic"),
        "rules": (
            "开采金矿必须携带鹤嘴锄(pickaxe)或黄金鹤嘴锄(goldenpickaxe)。",
            "绕行高脚鸟(tallbird)巢领地与蜘蛛巢(spiderden)，避免采矿被围攻。",
        ),
        "abort_conditions": (
            "鹤嘴锄耗尽或触发高脚鸟/蜘蛛群仇恨时立即停止采矿撤退",
        ),
    },
    "nitre": {
        "biome": "rocky_mosaic",
        "biome_label": "矿石混合岩区",
        "item_label": "硝石",
        "hazards": ("tallbird", "spiderden"),
        "required_tools": ("pickaxe", "goldenpickaxe"),
        "tool_groups": (("pickaxe", PICKAXE_PREFABS),),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("rocks", "nitre", "gold_boulders", "rocky_mosaic"),
        "rules": (
            "开采硝石矿必须携带鹤嘴锄(pickaxe)或黄金鹤嘴锄(goldenpickaxe)。",
            "避开高脚鸟(tallbird)巢与蜘蛛巢(spiderden)警戒范围。",
        ),
        "abort_conditions": (
            "鹤嘴锄耗尽或被高脚鸟/蜘蛛追击时立即撤离",
        ),
    },
    "rocks": {
        "biome": "rocky_mosaic",
        "biome_label": "矿石混合岩区",
        "item_label": "石头",
        "hazards": ("tallbird", "spiderden"),
        "required_tools": ("pickaxe", "goldenpickaxe"),
        "tool_groups": (("pickaxe", PICKAXE_PREFABS),),
        "required_gear": (),
        "recommended_gear": (),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("rocks", "rocky_mosaic", "gold_boulders"),
        "rules": (
            "采矿必须携带鹤嘴锄(pickaxe)或黄金鹤嘴锄(goldenpickaxe)。",
            "避开高脚鸟(tallbird)与蜘蛛巢(spiderden)周边区域。",
        ),
        "abort_conditions": (
            "鹤嘴锄损坏或遭遇高脚鸟/蜘蛛袭击时立即撤退",
        ),
    },
    "beefalowool": {
        "biome": "savanna",
        "biome_label": "草原牛群区",
        "item_label": "牛毛",
        "hazards": ("beefalo",),
        "required_tools": ("razor",),
        "tool_groups": (("razor", RAZOR_PREFABS),),
        "required_gear": (),
        "recommended_gear": ("torch", "lantern", "minerhat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("night",),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("beefalo", "savanna", "beefalowool"),
        "rules": (
            "仅在夜晚(night)牛群熟睡时使用剃刀(razor)剃毛，务必携带便携光源防查理。",
            "严禁攻击皮弗娄牛；春季牛群发情期必须穿戴牛帽(beefalohat)否则会被主动攻击。",
        ),
        "abort_conditions": (
            "天亮牛群苏醒、便携光源告急或春季发情期未戴牛帽(beefalohat)时立即撤离",
        ),
    },
    "poop": {
        "biome": "savanna",
        "biome_label": "草原牛群区",
        "item_label": "粪便",
        "hazards": ("beefalo",),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": (),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("beefalo", "savanna", "poop"),
        "rules": (
            "在牛群外围安全捡取粪便，切勿激怒牛群。",
            "春季牛群发情期会主动攻击，必须穿戴牛帽(beefalohat)方可进入草原。",
        ),
        "abort_conditions": (
            "春季发情期未佩戴牛帽(beefalohat)或牛群发起冲锋时立即撤离草原",
        ),
    },
    "pigskin": {
        "biome": "pigvillage",
        "biome_label": "猪村",
        "item_label": "猪皮",
        "hazards": ("pigman", "werepig", "pigguard"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("pigvillage", "pigskin", "pighouse"),
        "rules": (
            "满月警戒(moon_phase=full)：满月时所有户外猪人会变身疯猪(Werepigs)，严禁进入猪村！",
            "非满月时优先安全回收猪头柱或可控获取猪皮，避免无护甲硬拼猪人。",
        ),
        "abort_conditions": (
            "满月(full moon)引发疯猪变身或遭到猪人/猪卫围攻时立即撤离猪村",
        ),
    },
    "silk": {
        "biome": "spider_forest",
        "biome_label": "蜘蛛森林",
        "item_label": "蜘蛛丝",
        "hazards": ("spider", "spider_warrior", "spiderden", "spiderqueen"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood", "spear", "hambat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day",),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("spider_forest", "spiderden", "silk", "forest"),
        "rules": (
            "优先派遣 Wendy 借助阿比盖尔(Abigail)群体清怪，在白天清理一级蜘蛛巢(Tier 1)。",
            "未同时备齐护甲与武器时，严禁单人挑战三级蜘蛛巢(Tier 3)或蜘蛛女王(spiderqueen)。",
        ),
        "abort_conditions": (
            "遭遇蜘蛛女王(spiderqueen)或三级蜘蛛巢且缺乏护甲+武器时立即撤退",
            "黄昏/黑夜蜘蛛大批出巢或血量低于40%时立即撤离",
        ),
    },
    "spidergland": {
        "biome": "spider_forest",
        "biome_label": "蜘蛛森林",
        "item_label": "蜘蛛腺",
        "hazards": ("spider", "spider_warrior", "spiderden", "spiderqueen"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": ("footballhat", "armorwood", "spear", "hambat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day",),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("spider_forest", "spiderden", "spidergland", "silk", "forest"),
        "rules": (
            "优先派遣 Wendy 借助阿比盖尔(Abigail)在白天清剿一级蜘蛛巢(Tier 1)获取蜘蛛腺。",
            "缺少护甲+武器时严禁单人招惹三级蜘蛛巢(Tier 3)或蜘蛛女王(spiderqueen)。",
        ),
        "abort_conditions": (
            "遭遇蜘蛛女王(spiderqueen)或三级蜘蛛巢且缺少护甲+武器时立即撤退",
            "黄昏/黑夜降临或血量低于40%时立即停止战斗撤离",
        ),
    },
    "walrus_tusk": {
        "biome": "walrus_camp",
        "biome_label": "海象营地",
        "item_label": "海象牙",
        "hazards": ("walrus", "little_walrus", "icehound"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": ("armor", "weapon"),
        "recommended_gear": ("thermalstone", "winterhat", "beefalohat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day",),
        "allowed_seasons": ("winter",),
        "priority_seasons": ("winter",),
        "landmark_categories": ("walrus_camp", "walrus_tusk", "walrushat"),
        "rules": (
            "仅在冬季(winter)白天出征海象营地，必须穿戴护甲并携带武器。",
            "先集火冰猎犬再追击海象爸爸，全程注意冬季保暖避免冻伤。",
        ),
        "abort_conditions": (
            "非冬季、黄昏/黑夜降临、缺少护甲/武器或体温过低即将冻伤时立即中止",
        ),
    },
    "walrushat": {
        "biome": "walrus_camp",
        "biome_label": "海象营地",
        "item_label": "海象帽",
        "hazards": ("walrus", "little_walrus", "icehound"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": ("armor", "weapon"),
        "recommended_gear": ("thermalstone", "winterhat", "beefalohat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day",),
        "allowed_seasons": ("winter",),
        "priority_seasons": ("winter",),
        "landmark_categories": ("walrus_camp", "walrushat", "walrus_tusk"),
        "rules": (
            "仅在冬季(winter)白天讨伐海象营地，必须同时备齐护甲与武器。",
            "优先清理冰猎犬并逼退海象爸爸，冬季远行同步携带保暖装备。",
        ),
        "abort_conditions": (
            "非冬季、黄昏/黑夜降临、护甲/武器不全或失温冻伤时立即撤退",
        ),
    },
    "cactus_meat": {
        "biome": "desert",
        "biome_label": "沙漠",
        "item_label": "仙人掌肉",
        "hazards": ("cactus_prickle", "hound", "buzzard", "voltgoat"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": ("armor",),
        "recommended_gear": ("footballhat", "armorwood", "armormarble"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("desert", "cactus", "cactus_meat"),
        "rules": (
            "采摘仙人掌必须穿戴头部或身体护甲(footballhat/armorwood/armormarble)，以减免 -6 HP 仙人掌扎伤。",
            "避开猎犬丘与秃鹫聚点，快速采完撤离。",
        ),
        "abort_conditions": (
            "未穿戴护甲、护甲耗尽或遭遇沙漠猎犬追击时立即停止采摘",
        ),
    },
    "cactus_flower": {
        "biome": "desert",
        "biome_label": "沙漠",
        "item_label": "仙人掌花",
        "hazards": ("cactus_prickle", "hound", "buzzard", "voltgoat"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": ("armor",),
        "recommended_gear": ("footballhat", "armorwood", "armormarble", "eyebrellahat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": ("summer",),
        "priority_seasons": ("summer",),
        "landmark_categories": ("desert", "cactus", "cactus_flower", "cactus_meat"),
        "rules": (
            "仙人掌花仅在夏季(summer)开放，采摘必须穿戴护甲(footballhat/armorwood/armormarble)减免 -6 HP 扎伤。",
            "夏季沙漠注意防暑降温（冰帽/眼球伞/低温暖石），防止过热掉血。",
        ),
        "abort_conditions": (
            "非夏季、未穿戴护甲、护甲破碎或出现过热(overheating)征兆时立即撤退",
        ),
    },
    "ice": {
        "biome": "glacier_rocky",
        "biome_label": "冰川岩区",
        "item_label": "冰块",
        "hazards": ("pengull", "tallbird", "hound"),
        "required_tools": ("pickaxe", "goldenpickaxe"),
        "tool_groups": (("pickaxe", PICKAXE_PREFABS),),
        "required_gear": (),
        "recommended_gear": ("thermalstone", "winterhat"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": ("winter", "spring", "autumn"),
        "priority_seasons": ("winter", "spring"),
        "landmark_categories": ("glacier_rocky", "glacier", "ice", "rocks"),
        "rules": (
            "冬季与早春(winter/early-spring)为高优先采冰窗口，开采迷你冰川必须携带鹤嘴锄(pickaxe)。",
            "绕开企鸥(pengull)巢领地与高脚鸟，趁夏季融化前囤足冰块。",
        ),
        "abort_conditions": (
            "夏季冰川融化、鹤嘴锄损坏或激怒企鸥群时立即停止开采撤离",
        ),
    },
    "charcoal": {
        "biome": "burnt_forest",
        "biome_label": "焦木林",
        "item_label": "木炭",
        "hazards": ("treeguard", "spiderden"),
        "required_tools": (),
        "tool_groups": (),
        "required_gear": (),
        "recommended_gear": ("axe", "goldenaxe"),
        "preferred_characters": ("wendy",),
        "preferred_roles": ("forager",),
        "allowed_phases": ("day", "dusk"),
        "allowed_seasons": None,
        "priority_seasons": (),
        "landmark_categories": ("charcoal", "burnt_forest", "forest"),
        "rules": (
            "仅从已烧焦树林安全被动采集木炭（带斧头砍伐已烧焦树可提高效率）。",
            "严禁纵火焚烧活树林（NEVER burn live forests），避免森林野火失控烧毁营地与生态资源！",
        ),
        "abort_conditions": (
            "附近出现活跃火焰/野火蔓延或树精守卫仇恨时立即撤离",
        ),
    },
}


# ---------------------------------------------------------------------------
# Pure defensive helpers (zero mutation, zero I/O)
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _pos_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)) and math.isfinite(value):
        n = int(value)
        return n if n > 0 else 0
    return 0


def _clean_str(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _clean_lower(value: Any) -> str:
    return _clean_str(value).lower()


def _normalize_target_item(target_item: Any) -> tuple[str, bool]:
    raw = _clean_lower(target_item)
    if not raw:
        return "", False
    if raw in BIOME_ROUTES:
        return raw, True
    alias = ITEM_ALIASES.get(raw)
    if alias and alias in BIOME_ROUTES:
        return alias, True
    return raw, False


def _extract_xy(obj: Any) -> tuple[float, float] | None:
    if isinstance(obj, dict):
        x = obj.get("x")
        z = obj.get("z", obj.get("y"))
        if _valid_num(x) and _valid_num(z):
            return (float(x), float(z))
        for nested_key in ("position", "pos", "center", "coords"):
            nested = obj.get(nested_key)
            if nested is not None and nested is not obj:
                res = _extract_xy(nested)
                if res is not None:
                    return res
        return None
    if isinstance(obj, (list, tuple)) and len(obj) >= 2:
        if _valid_num(obj[0]) and _valid_num(obj[1]):
            return (float(obj[0]), float(obj[1]))
    return None


def _pos_to_area(pos: tuple[float, float], area_size: int = AREA_SIZE) -> tuple[int, int]:
    return (math.floor(pos[0] / area_size), math.floor(pos[1] / area_size))


def _extract_area_pair(obj: Any) -> tuple[int, int] | None:
    if isinstance(obj, (list, tuple)) and len(obj) == 2:
        if isinstance(obj[0], int) and not isinstance(obj[0], bool) and isinstance(obj[1], int) and not isinstance(obj[1], bool):
            return (obj[0], obj[1])
    if isinstance(obj, dict):
        area = obj.get("area")
        if area is not None:
            pair = _extract_area_pair(area)
            if pair is not None:
                return pair
        ax = obj.get("area_x")
        az = obj.get("area_z")
        if isinstance(ax, int) and not isinstance(ax, bool) and isinstance(az, int) and not isinstance(az, bool):
            return (ax, az)
    return None


def _extract_world_env(
    obs: Any,
    peer_obs: Any,
    *,
    season_override: str | None,
) -> dict[str, Any]:
    obs_map = _as_dict(obs)
    peer_map = _as_dict(peer_obs)
    world_self = _as_dict(obs_map.get("world"))
    world_peer = _as_dict(peer_map.get("world"))

    # Season resolution: explicit keyword arg > obs.world > obs > peer.world > peer
    resolved_season = (
        _clean_lower(season_override)
        or _clean_lower(world_self.get("season"))
        or _clean_lower(obs_map.get("season"))
        or _clean_lower(world_peer.get("season"))
        or _clean_lower(peer_map.get("season"))
        or None
    )
    if resolved_season not in ("autumn", "winter", "spring", "summer"):
        resolved_season = None

    # Phase resolution
    raw_phase = (
        _clean_lower(world_self.get("phase"))
        or _clean_lower(obs_map.get("phase"))
        or _clean_lower(world_peer.get("phase"))
        or _clean_lower(peer_map.get("phase"))
    )
    resolved_phase = raw_phase if raw_phase in ("day", "dusk", "night") else None

    # Moon phase & day resolution (aligned with buddy_boss_hound.py)
    raw_moon = (
        _clean_lower(world_self.get("moon_phase"))
        or _clean_lower(obs_map.get("moon_phase"))
        or _clean_lower(world_peer.get("moon_phase"))
        or _clean_lower(peer_map.get("moon_phase"))
    )
    raw_day = world_self.get("day")
    if not _valid_num(raw_day):
        raw_day = obs_map.get("day")
    if not _valid_num(raw_day):
        raw_day = world_peer.get("day")
    if not _valid_num(raw_day):
        raw_day = peer_map.get("day")
    day_int = int(raw_day) if _valid_num(raw_day) and float(raw_day) >= 1 else None

    is_full_moon = False
    moon_phase: str | None = None
    if raw_moon:
        if raw_moon in ("full", "full_moon", "fullmoon"):
            is_full_moon = True
            moon_phase = "full"
        else:
            moon_phase = raw_moon
    elif day_int is not None:
        if day_int in FULL_MOON_DAYS or (day_int >= 11 and (day_int - 11) % 20 == 0):
            is_full_moon = True
            moon_phase = "full"

    return {
        "season": resolved_season,
        "phase": resolved_phase,
        "moon_phase": moon_phase,
        "day": day_int,
        "is_full_moon": is_full_moon,
    }


def _collect_buddy_items(obs_map: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return ``(all_usable_prefabs, equipped_usable_prefabs)`` for one buddy."""
    carried: set[str] = set()
    equipped: set[str] = set()
    buddy = _as_dict(obs_map.get("buddy"))

    def _entry_usable(row: dict[str, Any]) -> bool:
        if row.get("usable") is False:
            return False
        for key in ("durability", "percentused", "finiteuses", "fueled", "armor"):
            val = row.get(key)
            if _valid_num(val) and float(val) <= 0.0:
                return False
        return True

    def _scan_inventory(raw_inv: Any) -> None:
        if isinstance(raw_inv, dict):
            for k, v in raw_inv.items():
                prefab = _clean_lower(k)
                if prefab and _pos_int(v) > 0:
                    carried.add(prefab)
        elif isinstance(raw_inv, (list, tuple, set)):
            for item in raw_inv:
                if isinstance(item, str):
                    prefab = _clean_lower(item)
                    if prefab:
                        carried.add(prefab)
                elif isinstance(item, dict):
                    prefab = _clean_lower(item.get("prefab") or item.get("name"))
                    if not prefab or not _entry_usable(item):
                        continue
                    cnt = item.get("count")
                    if cnt is not None and _pos_int(cnt) <= 0:
                        continue
                    carried.add(prefab)
                    if item.get("equipped") is True:
                        equipped.add(prefab)

    _scan_inventory(buddy.get("inventory"))
    _scan_inventory(obs_map.get("inventory"))

    def _scan_equipment(raw_eq: Any) -> None:
        if isinstance(raw_eq, list):
            for entry in raw_eq:
                if not isinstance(entry, dict):
                    continue
                prefab = _clean_lower(entry.get("prefab") or entry.get("name"))
                if not prefab or not _entry_usable(entry):
                    continue
                carried.add(prefab)
                if entry.get("equipped") is True:
                    equipped.add(prefab)
        elif isinstance(raw_eq, dict):
            for _slot, val in raw_eq.items():
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab:
                        carried.add(prefab)
                        equipped.add(prefab)
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("name"))
                    if not prefab or not _entry_usable(val):
                        continue
                    carried.add(prefab)
                    if val.get("equipped") is not False:
                        equipped.add(prefab)

    _scan_equipment(obs_map.get("equipment"))
    _scan_equipment(buddy.get("equipment"))

    return carried, equipped


def _extract_health_ratio(obs_map: dict[str, Any]) -> float | None:
    buddy = _as_dict(obs_map.get("buddy"))
    for src in (buddy, obs_map):
        hp = src.get("health")
        if isinstance(hp, dict):
            cur = hp.get("current", hp.get("value"))
            mx = hp.get("max")
            if _valid_num(cur) and _valid_num(mx) and float(mx) > 0:
                return max(0.0, min(1.0, float(cur) / float(mx)))
            pct = hp.get("percent", hp.get("ratio"))
            if _valid_num(pct):
                val = float(pct)
                return max(0.0, min(1.0, val / 100.0 if val > 1.5 else val))
        elif _valid_num(hp):
            val = float(hp)
            max_hp = src.get("max_health")
            if _valid_num(max_hp) and float(max_hp) > 0:
                return max(0.0, min(1.0, val / float(max_hp)))
            if 0.0 <= val <= 1.0:
                return val
            if 1.0 < val <= 100.0:
                return val / 100.0
    return None


def _parse_buddy_profile(obs: Any, *, default_slot: str) -> dict[str, Any] | None:
    if not isinstance(obs, dict) or not obs:
        return None
    buddy = _as_dict(obs.get("buddy"))

    if (
        obs.get("disconnected") is True
        or buddy.get("disconnected") is True
        or obs.get("alive") is False
        or buddy.get("alive") is False
        or obs.get("is_ghost") is True
        or buddy.get("is_ghost") is True
    ):
        return None

    character = (
        _clean_lower(buddy.get("character"))
        or _clean_lower(buddy.get("prefab"))
        or _clean_lower(obs.get("character"))
        or _clean_lower(obs.get("prefab"))
        or None
    )
    role = (
        _clean_lower(buddy.get("role"))
        or _clean_lower(obs.get("role"))
        or None
    )
    explicit_slot = (
        _clean_str(obs.get("slot"))
        or _clean_str(buddy.get("slot"))
        or ""
    )

    # Infer canonical role if omitted when character is well-known in DST-Buddy.
    if role is None:
        if character == "wendy" or _clean_lower(explicit_slot) in ("wendy", "forager"):
            role = "forager"
        elif character == "wickerbottom" or _clean_lower(explicit_slot) in ("wickerbottom", "manager"):
            role = "manager"
    if character is None:
        slot_low = _clean_lower(explicit_slot)
        if slot_low in ("wendy", "wickerbottom", "wilson", "wolfgang", "wx78", "woodie", "wigfrid"):
            character = slot_low

    slot_label = explicit_slot or character or role or default_slot
    carried, equipped = _collect_buddy_items(obs)
    pos = _extract_xy(buddy.get("position")) or _extract_xy(obs.get("position")) or _extract_xy(buddy)
    hp_ratio = _extract_health_ratio(obs)

    return {
        "slot": slot_label,
        "character": character,
        "role": role,
        "carried": carried,
        "equipped": equipped,
        "position": pos,
        "health_ratio": hp_ratio,
        "is_self": default_slot == "self",
    }


def _detect_spider_high_tier_threat(
    obs: Any,
    peer_obs: Any,
    explore_landmarks: Any,
    hazard_zones: Any = None,
) -> tuple[bool, list[str]]:
    """Detect ``spiderqueen`` or Tier 3 spider den in observations or non-hazardous spider landmarks."""
    detected: set[str] = set()

    def _inspect_item(item: Any) -> None:
        if isinstance(item, str):
            low = _clean_lower(item)
            if "spiderqueen" in low:
                detected.add("spiderqueen")
            elif "spiderden_3" in low or "tier3" in low or "tier_3" in low:
                detected.add("spiderden_tier3")
            return
        if not isinstance(item, dict):
            return
        if item.get("dead") is True or item.get("alive") is False:
            return
        for key in ("prefab", "name", "threat", "tag", "type", "category", "kind"):
            low = _clean_lower(item.get(key))
            if not low:
                continue
            if "spiderqueen" in low:
                detected.add("spiderqueen")
            elif "spiderden_3" in low or "tier3" in low or "tier_3" in low:
                detected.add("spiderden_tier3")
            elif "spiderden" in low or "spider_den" in low or "spider_forest" in low:
                tier = item.get("tier", item.get("level", item.get("stage")))
                if _valid_num(tier) and int(tier) >= 3:
                    detected.add("spiderden_tier3")
        tier_val = item.get("spider_den_tier")
        if _valid_num(tier_val) and int(tier_val) >= 3:
            detected.add("spiderden_tier3")

    for src in (obs, peer_obs):
        src_map = _as_dict(src)
        if not src_map:
            continue
        _inspect_item(src_map)
        for key in ("nearby", "enemies", "entities", "threats", "landmarks"):
            coll = src_map.get(key)
            if isinstance(coll, (list, tuple, set)):
                for row in coll:
                    _inspect_item(row)
        world = _as_dict(src_map.get("world"))
        for key in ("entities", "threats"):
            coll = world.get(key)
            if isinstance(coll, (list, tuple, set)):
                for row in coll:
                    _inspect_item(row)

    # Only inspect non-hazardous landmarks so avoided hazard zones don't falsely block safe routes.
    circles, areas = _parse_hazards(hazard_zones)

    def _inspect_landmark(lm: Any) -> None:
        if not isinstance(lm, dict):
            return
        xy = _extract_xy(lm)
        area = _extract_area_pair(lm)
        in_hz, _ = _is_landmark_hazardous(xy, area, circles, areas)
        if not in_hz:
            _inspect_item(lm)

    if isinstance(explore_landmarks, (list, tuple, set)):
        for lm in explore_landmarks:
            _inspect_landmark(lm)
    elif isinstance(explore_landmarks, dict):
        if isinstance(explore_landmarks.get("landmarks"), (list, tuple)):
            for lm in explore_landmarks["landmarks"]:
                _inspect_landmark(lm)
        elif any(k in explore_landmarks for k in ("category", "biome", "type", "prefab", "position", "x")):
            _inspect_landmark(explore_landmarks)
        else:
            for val in explore_landmarks.values():
                if isinstance(val, (list, tuple, set)):
                    for row in val:
                        _inspect_landmark(row)
                elif isinstance(val, dict):
                    _inspect_landmark(val)

    return bool(detected), sorted(detected)


# ---------------------------------------------------------------------------
# Landmark & Hazard Zone Parsing
# ---------------------------------------------------------------------------


def _parse_hazards(hazard_zones: Any) -> tuple[list[tuple[float, float, float, str]], set[tuple[int, int]]]:
    """Normalize *hazard_zones* into ``(circle_hazards, area_hazards)``."""
    circles: list[tuple[float, float, float, str]] = []
    areas: set[tuple[int, int]] = set()
    if hazard_zones is None:
        return circles, areas

    def _add_one(item: Any) -> None:
        if isinstance(item, (list, tuple)):
            if len(item) == 3 and _valid_num(item[0]) and _valid_num(item[1]) and _valid_num(item[2]):
                r = float(item[2])
                if r > 0:
                    circles.append((float(item[0]), float(item[1]), r, "hazard"))
                return
            pair = _extract_area_pair(item)
            if pair is not None:
                areas.add(pair)
            return
        if isinstance(item, dict):
            tag = (
                _clean_str(item.get("tag"))
                or _clean_str(item.get("threat"))
                or _clean_str(item.get("reason"))
                or _clean_str(item.get("prefab"))
                or "hazard"
            )
            xy = _extract_xy(item)
            if xy is not None:
                raw_r = item.get("radius", item.get("r", DEFAULT_HAZARD_RADIUS))
                r = float(raw_r) if _valid_num(raw_r) and float(raw_r) > 0 else DEFAULT_HAZARD_RADIUS
                circles.append((xy[0], xy[1], r, tag))
            pair = _extract_area_pair(item)
            if pair is not None:
                areas.add(pair)

    if isinstance(hazard_zones, dict):
        if any(k in hazard_zones for k in ("x", "z", "position", "pos", "center", "area", "area_x")):
            _add_one(hazard_zones)
        else:
            for k, v in hazard_zones.items():
                pair = _extract_area_pair(k)
                if pair is not None and v:
                    areas.add(pair)
                elif isinstance(v, (dict, list, tuple)):
                    _add_one(v)
    elif isinstance(hazard_zones, (list, tuple, set, frozenset)):
        for entry in hazard_zones:
            _add_one(entry)

    return circles, areas


def _is_landmark_hazardous(
    pos: tuple[float, float] | None,
    area: tuple[int, int] | None,
    circles: list[tuple[float, float, float, str]],
    areas: set[tuple[int, int]],
) -> tuple[bool, str | None]:
    resolved_area = area if area is not None else (_pos_to_area(pos) if pos is not None else None)
    if resolved_area is not None and resolved_area in areas:
        return True, f"hazard_area:{resolved_area}"
    if pos is not None:
        px, pz = pos
        for hx, hz, hr, tag in circles:
            if math.hypot(px - hx, pz - hz) <= hr:
                return True, tag
    return False, None


def _normalize_landmarks(
    explore_landmarks: Any,
    accepted_categories: tuple[str, ...],
    biome: str,
    target_item: str,
) -> list[dict[str, Any]]:
    """Extract normalized landmark dicts matching *accepted_categories*."""
    if explore_landmarks is None:
        return []
    accepted = frozenset(c.lower() for c in accepted_categories) | {biome.lower(), target_item.lower()}
    results: list[dict[str, Any]] = []

    def _try_add(raw: Any, fallback_cat: str | None = None) -> None:
        if not isinstance(raw, dict):
            return
        cat = (
            _clean_lower(raw.get("category"))
            or _clean_lower(raw.get("biome"))
            or _clean_lower(raw.get("type"))
            or _clean_lower(raw.get("prefab"))
            or _clean_lower(raw.get("resource"))
            or _clean_lower(fallback_cat)
        )
        if not cat or cat not in accepted:
            return
        xy = _extract_xy(raw)
        area = _extract_area_pair(raw)
        if xy is None and area is None:
            return
        if area is None and xy is not None:
            area = _pos_to_area(xy)
        pos_dict = {"x": round(xy[0], 2), "z": round(xy[1], 2)} if xy is not None else None
        results.append(
            {
                "category": cat,
                "position": pos_dict,
                "area": area,
                "count": _pos_int(raw.get("count")) or 1,
                "depleted": bool(raw.get("depleted") is True),
                "reported_by": _clean_str(raw.get("reported_by")) or None,
                "_xy": xy,
            }
        )

    if isinstance(explore_landmarks, dict):
        # ExploreMemory snapshot dict containing "landmarks"
        if isinstance(explore_landmarks.get("landmarks"), (list, tuple)):
            for row in explore_landmarks["landmarks"]:
                _try_add(row)
        elif any(k in explore_landmarks for k in ("category", "biome", "type", "prefab", "position", "x")):
            _try_add(explore_landmarks)
        else:
            for key, val in explore_landmarks.items():
                key_cat = _clean_lower(key)
                if isinstance(val, dict):
                    _try_add(val, fallback_cat=key_cat)
                elif isinstance(val, (list, tuple)):
                    for row in val:
                        _try_add(row, fallback_cat=key_cat)
    elif isinstance(explore_landmarks, (list, tuple)):
        for row in explore_landmarks:
            _try_add(row)

    return results


def _select_landmark(
    explore_landmarks: Any,
    hazard_zones: Any,
    *,
    accepted_categories: tuple[str, ...],
    biome: str,
    target_item: str,
    origin: tuple[float, float] | None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    candidates = _normalize_landmarks(explore_landmarks, accepted_categories, biome, target_item)
    if not candidates:
        return None, []
    circles, areas = _parse_hazards(hazard_zones)

    safe_candidates: list[tuple[float, int, dict[str, Any]]] = []
    skipped: list[dict[str, Any]] = []

    for idx, lm in enumerate(candidates):
        xy = lm["_xy"]
        area = lm["area"]
        public_lm = {
            "category": lm["category"],
            "position": dict(lm["position"]) if lm["position"] is not None else None,
            "area": area,
            "count": lm["count"],
            "reported_by": lm["reported_by"],
        }
        if lm["depleted"]:
            public_lm["skip_reason"] = "depleted"
            skipped.append(public_lm)
            continue
        in_hazard, haz_tag = _is_landmark_hazardous(xy, area, circles, areas)
        if in_hazard:
            public_lm["skip_reason"] = f"hazard_zone:{haz_tag or 'hazard'}"
            skipped.append(public_lm)
            continue
        if origin is not None and xy is not None:
            dist = math.hypot(xy[0] - origin[0], xy[1] - origin[1])
            public_lm["distance"] = round(dist, 2)
        else:
            dist = float("inf")
        safe_candidates.append((dist, -lm["count"], public_lm))

    if not safe_candidates:
        return None, skipped

    safe_candidates.sort(key=lambda row: (row[0], row[1]))
    return safe_candidates[0][2], skipped


# ---------------------------------------------------------------------------
# Candidate Evaluation & Slot Selection
# ---------------------------------------------------------------------------


def _evaluate_candidate_readiness(
    profile: dict[str, Any] | None,
    *,
    route: dict[str, Any],
    biome: str,
    season: str | None,
    spider_high_tier: bool,
    landmark_xy: tuple[float, float] | None,
) -> dict[str, Any]:
    carried: set[str] = profile["carried"] if profile else set()
    equipped: set[str] = profile["equipped"] if profile else set()

    # Tools check
    missing_tools: list[str] = []
    for primary_tool, valid_prefabs in route["tool_groups"]:
        if not any(p in carried for p in valid_prefabs):
            missing_tools.append(primary_tool)

    # Required gear check (static + dynamic seasonal/threat gear)
    required_gear: list[str] = list(route["required_gear"])
    missing_gear: list[str] = []

    # Dynamic Spring Beefalo Mating Heat Guard
    beefalo_in_heat = bool(biome == "savanna" and season == "spring")
    wearing_beefalohat = any(p in equipped for p in BEEFALOHAT_PREFABS)
    has_beefalohat = any(p in carried for p in BEEFALOHAT_PREFABS)
    if beefalo_in_heat and "beefalohat" not in required_gear:
        required_gear.append("beefalohat")

    # Dynamic Spider Queen / Tier 3 Solo Guard
    if biome == "spider_forest" and spider_high_tier:
        for req in ("armor", "weapon"):
            if req not in required_gear:
                required_gear.append(req)

    # Evaluate each gear requirement
    armor_set = CACTUS_ARMOR_PREFABS if biome == "desert" else ARMOR_PREFABS
    has_armor = any(p in carried for p in armor_set)
    has_weapon = any(p in carried for p in WEAPON_PREFABS)
    has_light = any(p in carried for p in LIGHT_PREFABS)

    for req in required_gear:
        if req == "armor":
            if not has_armor:
                missing_gear.append("armor")
        elif req == "weapon":
            if not has_weapon:
                missing_gear.append("weapon")
        elif req == "beefalohat":
            if not has_beefalohat:
                missing_gear.append("beefalohat")
        else:
            if req not in carried:
                missing_gear.append(req)

    # Compute deterministic fit score for buddy selection
    score = 0.0
    if profile is not None:
        # Gear & tool readiness dominate role preference.
        if not missing_tools:
            score += 40.0
        else:
            score -= 20.0 * len(missing_tools)

        if not missing_gear:
            score += 40.0
        else:
            score -= 20.0 * len(missing_gear)

        if beefalo_in_heat and wearing_beefalohat:
            score += 12.0

        # Character / role affinity
        char = profile["character"]
        role = profile["role"]
        if char and char in route["preferred_characters"]:
            score += 18.0 if biome in ("spider_forest", "swamp") else 10.0
        if role and role in route["preferred_roles"]:
            score += 8.0
        if char == "wickerbottom" and biome in ("swamp", "spider_forest", "walrus_camp"):
            score -= 5.0

        # Helpful non-blocking gear bonuses
        if biome == "swamp" and has_armor:
            score += 6.0
        if biome == "savanna" and route["allowed_phases"] == ("night",) and has_light:
            score += 6.0
        if biome == "burnt_forest" and any(p in carried for p in AXE_PREFABS):
            score += 4.0

        # Health tie-breaker
        hp = profile["health_ratio"]
        if hp is not None:
            if hp < LOW_HEALTH_RATIO:
                score -= 10.0
            else:
                score += hp * 4.0

        # Distance tie-breaker (bounded so it never overrides gear/character fit)
        if landmark_xy is not None and profile["position"] is not None:
            dist = math.hypot(
                landmark_xy[0] - profile["position"][0],
                landmark_xy[1] - profile["position"][1],
            )
            score += max(0.0, 2.0 - dist / 200.0)

        # Deterministic tie-breaker favoring self slightly if truly identical
        if profile["is_self"]:
            score += 0.1

    return {
        "profile": profile,
        "required_gear": required_gear,
        "missing_tools": missing_tools,
        "missing_gear": missing_gear,
        "has_armor": has_armor,
        "has_weapon": has_weapon,
        "has_light": has_light,
        "beefalo_in_heat": beefalo_in_heat,
        "has_beefalohat": has_beefalohat,
        "wearing_beefalohat": wearing_beefalohat,
        "score": round(score, 3),
    }


def _build_slot_reason(
    chosen: dict[str, Any],
    *,
    biome: str,
    multi_candidate: bool,
) -> str:
    profile = chosen["profile"]
    if profile is None:
        return "无可用存活伙伴观测，采用默认路线评估"
    slot = profile["slot"]
    char = profile["character"]
    if biome == "spider_forest" and char == "wendy":
        return f"优先选派 {slot}(Wendy)：阿比盖尔擅长群清一级蜘蛛巢"
    if biome == "swamp" and (char == "wendy" or profile["role"] == "forager"):
        return f"优先选派 {slot}：高机动采集位适合沼泽快采快撤"
    if multi_candidate and not chosen["missing_tools"] and not chosen["missing_gear"]:
        return f"选派 {slot}：工具与装备匹配度最高"
    if chosen["missing_tools"] or chosen["missing_gear"]:
        return f"暂定 {slot}，但仍缺少必需工具/装备"
    return f"由 {slot} 执行本次采集路线"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def plan_biome_expedition(
    target_item: Any,
    obs: Any,
    peer_obs: Any = None,
    *,
    season: str | None = None,
    explore_landmarks: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Plan a DST scarce-resource biome expedition with hazard & seasonal guards.

    Pure, deterministic, zero-I/O, and never mutates any input structure.
    """
    canonical_item, known = _normalize_target_item(target_item)
    env = _extract_world_env(obs, peer_obs, season_override=season)

    if not known:
        label = canonical_item or "<empty>"
        msg = f"未知或不合法的目标资源 '{label}'，无法匹配生态采集路线。"
        return {
            "target_item": canonical_item,
            "known_item": False,
            "feasible": False,
            "biome": None,
            "biome_label": None,
            "recommended_slot": None,
            "recommended_character": None,
            "recommended_role": None,
            "recommended_reason": msg,
            "hazards": [],
            "required_tools": [],
            "missing_tools": [],
            "required_gear": [],
            "missing_gear": [],
            "recommended_gear": [],
            "season": env["season"],
            "phase": env["phase"],
            "moon_phase": env["moon_phase"],
            "is_full_moon": env["is_full_moon"],
            "beefalo_in_heat": False,
            "wearing_beefalohat": False,
            "spider_high_tier_threat": False,
            "seasonal_priority": "unavailable",
            "seasonal_warnings": [],
            "blocking_reasons": [msg],
            "rules": [],
            "landmark_target": None,
            "skipped_landmarks": [],
            "abort_conditions": ["目标资源未注册，中止远征规划"],
            "summary_lines": [f"【生态路线·无效】{msg}"],
        }

    route = BIOME_ROUTES[canonical_item]
    biome: str = route["biome"]
    resolved_season: str | None = env["season"]
    resolved_phase: str | None = env["phase"]
    is_full_moon: bool = env["is_full_moon"]

    # Detect spiderqueen / Tier 3 den when relevant
    spider_high_tier, spider_threats = (
        _detect_spider_high_tier_threat(obs, peer_obs, explore_landmarks, hazard_zones)
        if biome == "spider_forest"
        else (False, [])
    )

    # Parse available buddy profiles
    self_profile = _parse_buddy_profile(obs, default_slot="self")
    peer_profile = _parse_buddy_profile(peer_obs, default_slot="peer")
    candidates = [p for p in (self_profile, peer_profile) if p is not None]

    # Preliminary landmark lookup (origin refined after slot selection)
    prelim_origin = self_profile["position"] if self_profile else (peer_profile["position"] if peer_profile else None)
    prelim_landmark, _ = _select_landmark(
        explore_landmarks,
        hazard_zones,
        accepted_categories=route["landmark_categories"],
        biome=biome,
        target_item=canonical_item,
        origin=prelim_origin,
    )
    prelim_xy = _extract_xy(prelim_landmark) if prelim_landmark else None

    if candidates:
        evals = [
            _evaluate_candidate_readiness(
                p,
                route=route,
                biome=biome,
                season=resolved_season,
                spider_high_tier=spider_high_tier,
                landmark_xy=prelim_xy,
            )
            for p in candidates
        ]
        evals.sort(key=lambda e: (-e["score"], e["profile"]["slot"]))
        chosen = evals[0]
    else:
        chosen = _evaluate_candidate_readiness(
            None,
            route=route,
            biome=biome,
            season=resolved_season,
            spider_high_tier=spider_high_tier,
            landmark_xy=prelim_xy,
        )

    chosen_profile = chosen["profile"]
    chosen_origin = chosen_profile["position"] if chosen_profile else prelim_origin
    landmark_target, skipped_landmarks = _select_landmark(
        explore_landmarks,
        hazard_zones,
        accepted_categories=route["landmark_categories"],
        biome=biome,
        target_item=canonical_item,
        origin=chosen_origin,
    )

    required_tools = list(route["required_tools"])
    missing_tools = list(chosen["missing_tools"])
    required_gear = list(chosen["required_gear"])
    missing_gear = list(chosen["missing_gear"])
    recommended_gear = list(route["recommended_gear"])

    seasonal_warnings: list[str] = []
    blocking_reasons: list[str] = []
    rules = list(route["rules"])
    abort_conditions = list(route["abort_conditions"])

    # 1. Seasonal gating & priority
    seasonal_priority = "normal"
    allowed_seasons = route["allowed_seasons"]
    priority_seasons = route["priority_seasons"]

    if allowed_seasons is not None:
        if resolved_season is None:
            if biome == "walrus_camp":
                msg = "海象营地仅在冬季(winter)活跃，当前季节未知，请确认冬季后再出发。"
                seasonal_warnings.append(msg)
                blocking_reasons.append(msg)
                seasonal_priority = "unavailable"
            elif canonical_item == "cactus_flower":
                msg = "仙人掌花仅在夏季(summer)开放，当前季节未知，请确认夏季后再出发。"
                seasonal_warnings.append(msg)
                blocking_reasons.append(msg)
                seasonal_priority = "unavailable"
        elif resolved_season not in allowed_seasons:
            seasonal_priority = "unavailable"
            if biome == "walrus_camp":
                msg = f"海象营地仅在冬季(winter)刷新，当前为 {resolved_season}，无法讨伐。"
            elif canonical_item == "cactus_flower":
                msg = f"仙人掌花仅在夏季(summer)绽放，当前为 {resolved_season}，无法采摘。"
            elif canonical_item == "ice":
                msg = "夏季(summer)迷你冰川已融化，无法开采冰块。"
            else:
                msg = f"当前季节 {resolved_season} 不在目标资源可用季节范围内。"
            seasonal_warnings.append(msg)
            blocking_reasons.append(msg)
        else:
            if resolved_season in priority_seasons:
                seasonal_priority = "high"
                if canonical_item == "ice":
                    seasonal_warnings.append(
                        f"当前为 {resolved_season}，处于冬季/早春高优先采冰窗口，建议趁夏季融化前囤足冰块。"
                    )
            elif canonical_item == "ice" and resolved_season == "autumn":
                seasonal_priority = "low"
                seasonal_warnings.append("秋季迷你冰川较小、产出偏低，建议优先在冬季/早春大规模采冰。")

    # 2. Spring Beefalo Mating Heat Guard (savanna)
    beefalo_in_heat = chosen["beefalo_in_heat"]
    wearing_beefalohat = chosen["wearing_beefalohat"]
    if beefalo_in_heat:
        if wearing_beefalohat:
            seasonal_warnings.append(
                "春季牛群发情期(beefalo_in_heat=True)：当前已穿戴牛帽(beefalohat)，保持穿戴且切勿攻击牛群。"
            )
        elif chosen["has_beefalohat"]:
            seasonal_warnings.append(
                "春季牛群发情期(beefalo_in_heat=True)：牛群会主动攻击！出发接近草原前务必先穿戴背包中的牛帽(beefalohat)。"
            )
        else:
            msg = "春季牛群发情期(beefalo_in_heat=True)：未持有牛帽(beefalohat)，接近牛群会被主动攻击，禁止进入草原！"
            seasonal_warnings.append(msg)
            blocking_reasons.append(msg)

    # 3. Full Moon Werepig Guard (pigvillage)
    if biome == "pigvillage" and is_full_moon:
        msg = "满月警戒(moon_phase=full)：猪村猪人会变身疯猪(Werepigs)主动围攻，严禁此刻前往猪村！"
        seasonal_warnings.append(msg)
        blocking_reasons.append(msg)

    # 4. Seasonal thermal hints for winter/summer outdoor expeditions
    if resolved_season == "winter" and biome in ("walrus_camp", "glacier_rocky"):
        carried = chosen_profile["carried"] if chosen_profile else set()
        if not any(p in carried for p in WINTER_WARMTH_PREFABS):
            seasonal_warnings.append("冬季远行提示：当前未检测到保暖装备（暖石/冬帽/牛帽），注意防冻伤。")
    if resolved_season == "summer" and biome == "desert":
        carried = chosen_profile["carried"] if chosen_profile else set()
        if not any(p in carried for p in SUMMER_COOLING_PREFABS):
            seasonal_warnings.append("夏季沙漠防暑提示：建议携带降温装备（眼球伞/冰帽/低温暖石）防过热。")

    # 5. Phase gating
    allowed_phases = route["allowed_phases"]
    if resolved_phase is not None and resolved_phase not in allowed_phases:
        if biome == "swamp":
            msg = f"沼泽芦苇仅允许白天(day)快采快撤，当前为 {resolved_phase}，危险过高，等待天亮再行动。"
            blocking_reasons.append(msg)
        elif canonical_item == "beefalowool":
            msg = f"剃牛毛仅限夜晚(night)牛群熟睡时进行，当前为 {resolved_phase}，请待入夜后再用剃刀。"
            blocking_reasons.append(msg)
        elif biome == "walrus_camp":
            msg = f"讨伐海象营地仅限白天(day)进行，当前为 {resolved_phase}，禁止夜间交战。"
            blocking_reasons.append(msg)
        elif biome == "spider_forest":
            msg = f"蜘蛛森林清剿应选白天(day)，当前为 {resolved_phase} 蜘蛛全数出巢，暂缓行动。"
            blocking_reasons.append(msg)

    # 6. Required tools & gear blocking checks
    if missing_tools:
        blocking_reasons.append(f"缺少必需工具：{', '.join(missing_tools)}。")

    if missing_gear:
        if biome == "desert" and "armor" in missing_gear:
            blocking_reasons.append(
                "缺少头部或身体护甲(footballhat/armorwood/armormarble)，采仙人掌会承受每次 -6 HP 扎伤，禁止无甲采集。"
            )
        elif biome == "spider_forest" and spider_high_tier:
            threat_desc = "/".join(spider_threats) if spider_threats else "spiderqueen/Tier3"
            blocking_reasons.append(
                f"检测到高危蜘蛛目标({threat_desc})且缺少必需战斗装备({', '.join(missing_gear)})，禁止单人硬闯。"
            )
        elif biome == "walrus_camp":
            blocking_reasons.append(
                f"海象营地战斗缺少必需装备：{', '.join(missing_gear)}（需护甲+武器）。"
            )
        elif biome == "savanna" and "beefalohat" in missing_gear:
            # Already added in Spring Beefalo Mating Heat Guard; avoid duplicate wording.
            pass
        else:
            blocking_reasons.append(f"缺少必需装备：{', '.join(missing_gear)}。")

    # 7. Non-blocking tactical reminders
    if biome == "swamp" and not chosen["has_armor"]:
        seasonal_warnings.append("沼泽安全建议：未检测到护甲，虽可白天快采快撤，但强烈建议装备足球头盔或木甲。")
    if canonical_item == "beefalowool" and not chosen["has_light"]:
        seasonal_warnings.append("夜间剃毛提示：未检测到便携光源(torch/lantern/minerhat)，入夜剃毛前务必备好光源防查理。")
    if biome == "spider_forest" and spider_high_tier and not missing_gear:
        seasonal_warnings.append(
            f"高危蜘蛛提示：检测到 {'/'.join(spider_threats)}，虽已具备护甲与武器，仍建议优先风筝或双人协防。"
        )
    if skipped_landmarks and landmark_target is None:
        seasonal_warnings.append(
            f"已知 {len(skipped_landmarks)} 处目标地标均位于高危区或已枯竭，已自动跳过，需另行安全探图。"
        )

    feasible = len(blocking_reasons) == 0

    recommended_slot = chosen_profile["slot"] if chosen_profile else None
    recommended_character = chosen_profile["character"] if chosen_profile else None
    recommended_role = chosen_profile["role"] if chosen_profile else None
    recommended_reason = _build_slot_reason(
        chosen,
        biome=biome,
        multi_candidate=len(candidates) > 1,
    )

    plan: dict[str, Any] = {
        "target_item": canonical_item,
        "known_item": True,
        "feasible": feasible,
        "biome": biome,
        "biome_label": route["biome_label"],
        "item_label": route["item_label"],
        "recommended_slot": recommended_slot,
        "recommended_character": recommended_character,
        "recommended_role": recommended_role,
        "recommended_reason": recommended_reason,
        "hazards": list(route["hazards"]),
        "required_tools": required_tools,
        "missing_tools": missing_tools,
        "required_gear": required_gear,
        "missing_gear": missing_gear,
        "recommended_gear": recommended_gear,
        "season": resolved_season,
        "phase": resolved_phase,
        "moon_phase": env["moon_phase"],
        "is_full_moon": is_full_moon,
        "beefalo_in_heat": beefalo_in_heat,
        "wearing_beefalohat": wearing_beefalohat,
        "spider_high_tier_threat": spider_high_tier,
        "seasonal_priority": seasonal_priority,
        "seasonal_warnings": seasonal_warnings,
        "blocking_reasons": blocking_reasons,
        "rules": rules,
        "landmark_target": landmark_target,
        "skipped_landmarks": skipped_landmarks,
        "abort_conditions": abort_conditions,
        "summary_lines": [],
    }
    plan["summary_lines"] = _build_summary_lines(plan)
    return plan


def _build_summary_lines(plan: dict[str, Any]) -> list[str]:
    if not plan.get("known_item"):
        reasons = plan.get("blocking_reasons") or ["未知目标资源，无法规划路线。"]
        return [f"【生态路线·无效】{reasons[0]}"]

    status = "可行" if plan.get("feasible") else "暂缓"
    item_label = plan.get("item_label") or plan.get("target_item") or "资源"
    biome_label = plan.get("biome_label") or plan.get("biome") or "生态区"
    slot = plan.get("recommended_slot") or "未指定"

    line1_parts = [f"【生态路线·{status}】{item_label}({biome_label})", f"推荐: {slot}"]
    lm = plan.get("landmark_target")
    if isinstance(lm, dict) and isinstance(lm.get("position"), dict):
        pos = lm["position"]
        line1_parts.append(f"地标: ({pos.get('x')}, {pos.get('z')})")
    elif plan.get("skipped_landmarks"):
        line1_parts.append("已知地标高危已跳过")
    lines: list[str] = ["｜".join(line1_parts)]

    # Line 2: primary blocking reason or key warning
    blocking = plan.get("blocking_reasons") or []
    warnings = plan.get("seasonal_warnings") or []
    if blocking:
        lines.append(f"受阻原因：{'；'.join(blocking[:2])}")
    elif warnings:
        lines.append(f"安全提示：{warnings[0]}")

    # Line 3: core tactical rule / anti-arson / abort reminder (capped at 3 lines total)
    biome = plan.get("biome")
    if biome == "burnt_forest":
        lines.append("准则：仅采已烧焦树林，严禁纵火烧活林！")
    elif biome == "swamp":
        lines.append("准则：仅白天快采快撤，远离触手/鱼人/蚊子，严禁停留。")
    elif biome == "desert":
        lines.append("准则：穿戴护甲(footballhat/armorwood/armormarble)减免-6HP扎伤。")
    elif plan.get("rules"):
        lines.append(f"准则：{plan['rules'][0]}")

    return lines[:3]


def format_biome_brief(plan: Any) -> str:
    """Format a biome expedition plan into a concise 1-3 line Chinese brief."""
    if not isinstance(plan, dict):
        return "【生态路线·无效】路线数据格式异常。"
    raw_lines = plan.get("summary_lines")
    if isinstance(raw_lines, list):
        clean_lines = [line.strip() for line in raw_lines if isinstance(line, str) and line.strip()]
        if clean_lines:
            return "\n".join(clean_lines[:3])
    return "\n".join(_build_summary_lines(plan)[:3])
