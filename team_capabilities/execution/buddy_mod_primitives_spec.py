"""Contract specification and strict safety validator for DST-Buddy's 7 next-gen Lua/executor primitives.

Pure, deterministic, zero-I/O, zero-network, zero-mutation module codifying the
exact Python schemas, whitelists, and authentic Don't Starve Together safety
invariants for the 7 next-generation primitives identified in
``Boss机制刷取与火药炸龙蝇调研.md`` and camp survival extensions:

1. ``use_inventory_item``:
   - Whitelisted consumables/tools/books and Wigfrid's carried battle songs (``SAFE_USE_ITEMS``).
   - Wickerbottom books require ``wickerbottom``, post-read sanity ``> 25%``,
     and ``book_tentacles`` is strictly blocked within ``< 40.0`` units of
     ``camp_anchor``.
   - Requires the item to be carried in ``obs["buddy"]["inventory"]`` when
     ``obs`` is provided.
2. ``ignite_ground_item``:
   - Ultra-strict whitelist (``SAFE_IGNITE_PREFABS``): ONLY ``gunpowder`` and
     ``slurtleslime`` (never trees/structures/chests/grass/flammable items).
   - Strictly requires distance ``>= 36.0`` units from ``camp_anchor``
     (``reason="too_close_to_camp"``) and a working carried/equipped ignition
     source (``torch`` or ``lighter``).
3. ``drop_item_stack``:
   - Extends ``drop_item`` with ``prefab``, ``count`` (``1..40``) or
     ``whole_stack: bool``.
   - Permanently blocks dropping ``abigail_flower`` or the last working portable
     light at night.
4. ``deploy_structure_item``:
   - Whitelisted deployables (``SAFE_DEPLOY_ITEMS``: stone/wood/hay walls,
     ``trap_teeth``, transplanted tufts/bushes, tree seeds).
   - Requires finite ``(x, z)`` coordinates; strictly rejects ``trap_teeth``
     within ``< 18.0`` units of ``camp_anchor`` (Fire Hound safety) and active
     ``hazard_zones``.
5. ``give_entity``:
   - Whitelisted target prefabs (``SAFE_GIVE_TARGETS``): ``birdcage``,
     ``antlion``, ``pigman``, ``bunnyman``.
   - Enforces authentic DST safety rules: rejects raw ``monstermeat`` to
     ``birdcage``, rejects ``pigman`` on Full Moon (``moon_phase == "full"``),
     rejects non-chilled (``> 5.0°C``) ``heatrock`` to ``antlion``, and rejects
     ``bunnyman`` when carrying/equipping any meat, egg, meat dish, or
     ``hambat``.
6. ``kite_to_landmark``:
   - Requires ``target_landmark`` in ``{"forest", "hound_arena", "pond",
     "lava_arena"}`` and finite ``(x, z)`` destination.
   - Hard-rejects kiting any Boss/Hound toward ``camp_anchor``
     (``distance(dest, camp_anchor) < 36.0`` -> ``reason="never_kite_toward_camp"``).
7. ``sleep_in_tent``:
   - Whitelisted camp sleep structures (``SAFE_SLEEP_STRUCTURES``): ``tent``
     (dusk/night) and ``siestahut`` (day), defaulting to ``tent``.
   - Blocks insomniac characters (``wickerbottom`` -> ``insomniac_cannot_sleep``),
     phase mismatches (``tent_requires_dusk_or_night`` /
     ``siestahut_requires_day``), low hunger (``hunger / hunger_max <= 0.45`` ->
     ``hunger_too_low_to_sleep``), and active threats (``targeting_buddy=True``
     or hostile ``distance <= 10.0`` -> ``threat_nearby_cannot_sleep``).
"""
from __future__ import annotations

from copy import deepcopy
import math
from typing import Any

# ---------------------------------------------------------------------------
# Public Constants, Whitelists & Authentic DST Thresholds
# ---------------------------------------------------------------------------

NEXTGEN_PRIMITIVES: frozenset[str] = frozenset({
    "use_inventory_item",
    "ignite_ground_item",
    "drop_item_stack",
    "deploy_structure_item",
    "give_entity",
    "kite_to_landmark",
    "sleep_in_tent",
})

# 1. use_inventory_item
WATHGRITHR_INSTANT_SONGS = frozenset({
    "battlesong_instant_taunt",
    "battlesong_instant_panic",
    "battlesong_instant_revive",
})
WATHGRITHR_BATTLESONGS = frozenset({
    "battlesong_durability",
    "battlesong_healthgain",
    "battlesong_sanitygain",
    "battlesong_sanityaura",
    "battlesong_fireresistance",
    "battlesong_lunaraligned",
    "battlesong_shadowaligned",
    *WATHGRITHR_INSTANT_SONGS,
})
WATHGRITHR_SONG_SKILL_REQ = {
    "battlesong_lunaraligned": "wathgrithr_allegiance_lunar",
    "battlesong_shadowaligned": "wathgrithr_allegiance_shadow",
    "battlesong_instant_revive": "wathgrithr_songs_revivewarrior",
}
SAFE_USE_ITEMS: frozenset[str] = frozenset({
    *WATHGRITHR_BATTLESONGS,
    "panflute",
    "book_sleep",
    "book_horticulture",
    "book_horticulture_upgraded",
    "book_silviculture",
    "book_tentacles",
    "book_birds",
    "sewing_kit",
    "lifeinjector",
    "healingsalve",
    "bandage",
})

WICKER_BOOK_SANITY_COST: dict[str, int] = {
    "book_sleep": 33,
    "book_horticulture": 33,
    "book_horticulture_upgraded": 33,
    "book_silviculture": 33,
    "book_tentacles": 50,
    "book_birds": 50,
}

WINTER_INEFFECTIVE_BOOKS: frozenset[str] = frozenset({
    "book_horticulture",
    "book_horticulture_upgraded",
    "book_silviculture",
})

BOOK_SANITY_FLOOR_RATIO: float = 0.25
BOOK_TENTACLES_MIN_CAMP_DISTANCE: float = 40.0
WICKER_SANITY_MAX_DEFAULT: float = 250.0

# 2. ignite_ground_item
SAFE_IGNITE_PREFABS: frozenset[str] = frozenset({
    "gunpowder",
    "slurtleslime",
})

IGNITE_MIN_CAMP_DISTANCE: float = 36.0
IGNITE_LIGHT_SOURCES: frozenset[str] = frozenset({"torch", "lighter"})
IGNITE_STRUCTURE_CLEARANCE: float = 6.0

_SENSITIVE_CAMP_STRUCTURES: frozenset[str] = frozenset({
    "firepit",
    "coldfirepit",
    "cookpot",
    "portablecookpot",
    "icebox",
    "saltbox",
    "treasurechest",
    "dragonflychest",
    "researchlab",
    "researchlab2",
    "researchlab3",
    "researchlab4",
    "bookstation",
    "sisturn",
    "tent",
    "siestahut",
    "siestaleanhut",
    "meatrack",
    "birdcage",
    "firesuppressor",
})

# 3. drop_item_stack
DROP_STACK_MIN_COUNT: int = 1
DROP_STACK_MAX_COUNT: int = 40
PROTECTED_DROP_ITEMS: frozenset[str] = frozenset({"abigail_flower"})
PORTABLE_LIGHT_ITEMS: frozenset[str] = frozenset({
    "torch",
    "lighter",
    "lantern",
    "minerhat",
    "molehat",
    "yellowstaff",
})

# 4. deploy_structure_item
SAFE_DEPLOY_ITEMS: frozenset[str] = frozenset({
    "wall_stone_item",
    "wall_wood_item",
    "wall_hay_item",
    "trap",
    "trap_teeth",
    "dug_grass",
    "dug_sapling",
    "dug_berrybush",
    "dug_berrybush2",
    "dug_berrybush_juicy",
    "pinecone",
    "acorn",
    "twiggy_nut",
})

TRAP_TEETH_MIN_CAMP_DISTANCE: float = 18.0
DEFAULT_HAZARD_RADIUS: float = 8.0

# 5. give_entity
SAFE_GIVE_TARGETS: frozenset[str] = frozenset({
    "birdcage",
    "antlion",
    "pigman",
    "bunnyman",
})

ANTLION_CHILLED_HEATROCK_MAX_TEMP: float = 5.0
BIRDCAGE_REFUSED_ITEMS: frozenset[str] = frozenset({"monstermeat"})

# Authentic DST items accepted by a caged bird (meats/fish/cooked eggs -> bird_egg;
# crops -> crop seeds). Raw monstermeat is explicitly excluded.
BIRDCAGE_ALLOWED_ITEMS: frozenset[str] = frozenset({
    "cookedmonstermeat",
    "monstermeat_dried",
    "meat",
    "cookedmeat",
    "meat_dried",
    "smallmeat",
    "cookedsmallmeat",
    "smallmeat_dried",
    "drumstick",
    "drumstick_cooked",
    "froglegs",
    "froglegs_cooked",
    "fish",
    "fish_cooked",
    "pondfish",
    "pondfish_cooked",
    "fishmeat",
    "fishmeat_cooked",
    "fishmeat_small",
    "fishmeat_small_cooked",
    "eel",
    "eel_cooked",
    "batwing",
    "batwing_cooked",
    "bird_egg_cooked",
    "tallbirdegg_cooked",
    "barnacle",
    "barnacle_cooked",
    "plantmeat",
    "plantmeat_cooked",
    "leafymeat",
    "leafymeat_cooked",
    "carrot",
    "corn",
    "pumpkin",
    "eggplant",
    "durian",
    "pomegranate",
    "dragonfruit",
    "watermelon",
    "asparagus",
    "tomato",
    "potato",
    "garlic",
    "onion",
    "pepper",
    "berries",
    "berries_juicy",
    "cactus_meat",
    "kelp",
    "fig",
    "banana",
    "cave_banana",
    "rock_avocado_fruit_ripe",
})

# Strict Bunnyman meat/egg/hambat ban (aligned with buddy_cave_expedition.py)
BUNNYMAN_HOSTILE_ITEMS: frozenset[str] = frozenset({
    "meat",
    "smallmeat",
    "monstermeat",
    "cookedmeat",
    "cookedmonstermeat",
    "cookedsmallmeat",
    "drumstick",
    "drumstick_cooked",
    "froglegs",
    "froglegs_cooked",
    "fish",
    "fish_cooked",
    "pondfish",
    "pondfish_cooked",
    "fishmeat",
    "fishmeat_cooked",
    "fishmeat_small",
    "fishmeat_small_cooked",
    "bird_egg",
    "bird_egg_cooked",
    "tallbirdegg",
    "tallbirdegg_cooked",
    "meatballs",
    "perogies",
    "pierogi",
    "honeyham",
    "honeynuggets",
    "bonestew",
    "baconeggs",
    "jerky",
    "meat_dried",
    "smallmeat_dried",
    "monstermeat_dried",
    "hambat",
    "batwing",
    "batwing_cooked",
    "eel",
    "eel_cooked",
    "fishsticks",
    "fishtacos",
    "surfnturf",
    "kabobs",
    "turkeydinner",
    "unagi",
    "monsterlasagna",
    "frogglebunwich",
    "plantmeat",
    "plantmeat_cooked",
    "leafymeat",
    "leafymeat_cooked",
    "barnacle",
    "barnacle_cooked",
    "trunk_summer",
    "trunk_winter",
    "trunk_cooked",
    "spoiled_fish",
    "spoiled_fish_small",
    "wobster_sheller_land",
    "wobster_moonglass_land",
})

# 6. kite_to_landmark
VALID_KITE_LANDMARKS: frozenset[str] = frozenset({
    "forest",
    "hound_arena",
    "pond",
    "lava_arena",
})

KITE_MIN_CAMP_DISTANCE: float = 36.0
KITE_LOW_HEALTH_WARN_RATIO: float = 0.25

# 7. sleep_in_tent
SAFE_SLEEP_STRUCTURES: frozenset[str] = frozenset({
    "tent",
    "siestahut",
})
SLEEP_MIN_HUNGER_FLOOR: float = 0.45
SLEEP_MIN_HUNGER_RATIO_MIN: float = 0.15
SLEEP_MIN_HUNGER_RATIO_MAX: float = 0.80
SLEEP_MAX_DURATION_MIN: float = 2.0
SLEEP_MAX_DURATION_MAX: float = 300.0
SLEEP_THREAT_RADIUS: float = 10.0


# ---------------------------------------------------------------------------
# Contract Registry (PRIMITIVE_SPECS)
# ---------------------------------------------------------------------------

PRIMITIVE_SPECS: dict[str, dict[str, Any]] = {
    "use_inventory_item": {
        "name": "use_inventory_item",
        "priority": "P1",
        "summary": "使用背包中的白名单道具（吹排箫、读老奶奶书、唱女武神战歌、缝纫或治疗）。",
        "required_fields": {
            "type": "'use_inventory_item'",
            "prefab": "str in SAFE_USE_ITEMS",
        },
        "optional_fields": {
            "x": "finite float (optional cast coordinate override)",
            "z": "finite float (optional cast coordinate override)",
            "target_guid": "positive int (optional target for sewing_kit / healing)",
        },
        "whitelist": tuple(sorted(SAFE_USE_ITEMS)),
        "safety_invariants": [
            "prefab 必须属于 SAFE_USE_ITEMS 白名单。",
            "提供 obs 时，道具必须存在于 obs['buddy']['inventory'] 中（count >= 1）。",
            "战歌仅限女武神随身携带并使用，按已观测技能、激励值、常驻槽及冷却复查。",
            "读取 Wickerbottom 魔法书时，角色必须为 wickerbottom（非 Wickerbottom 角色严格拦截）。",
            "读完魔法书后理智比例必须严格大于 25%（(sanity - cost) / sanity_max > 0.25）。",
            "book_tentacles 严禁在距 camp_anchor < 40.0 格内阅读（防止触手永久封死营地）。",
        ],
        "rejection_reasons": [
            "missing_prefab",
            "not_in_use_whitelist",
            "item_not_in_inventory",
            "wathgrithr_only",
            "skill_required",
            "song_already_active",
            "inspiration_too_low",
            "song_slots_full",
            "song_on_cooldown",
            "book_requires_wickerbottom",
            "book_sanity_too_low",
            "missing_position_for_camp_check",
            "book_tentacles_too_close_to_camp",
        ],
        "lua_implementation_hints": [
            "在 jev_companion_actions.lua 的 A.start 与 jev_companion_server.lua OPS/NATIVE 白名单中注册 use_inventory_item。",
            "panflute 映射 ACTIONS.PLAY；book_* 映射 ACTIONS.READ；sewing_kit 映射 ACTIONS.SEW；healingsalve/bandage/lifeinjector 映射 ACTIONS.HEAL。",
            "同步在 companion_tasks.py 自动寻路科技台列表中补齐 bookstation 以支持造书与修书。",
        ],
    },
    "ignite_ground_item": {
        "name": "ignite_ground_item",
        "priority": "P1",
        "summary": "超严格白名单地面爆破点火原语：仅允许点燃地面火药/蜗牛黏液，树木制炭走独立的 ignite_tree 检查。",
        "required_fields": {
            "type": "'ignite_ground_item'",
            "prefab": "str in SAFE_IGNITE_PREFABS ('gunpowder' | 'slurtleslime')",
        },
        "optional_fields": {
            "x": "finite float (ground stack world X; required when camp_anchor is set and buddy pos unavailable)",
            "z": "finite float (ground stack world Z; required when camp_anchor is set and buddy pos unavailable)",
            "target_guid": "positive int (observed ground stack entity GUID)",
        },
        "whitelist": tuple(sorted(SAFE_IGNITE_PREFABS)),
        "safety_invariants": [
            "超严格白名单：仅允许 gunpowder 与 slurtleslime，树/建筑/箱子/草/易燃物一律拦截（reason='not_in_ignite_whitelist'）。",
            "强硬营地保护：引爆点距 camp_anchor 必须 >= 36.0 格（reason='too_close_to_camp'），绝不炸毁营地。",
            "周围 6.0 格内存在己方关键建筑/箱子/锅时拦截（reason='too_close_to_structure'）。",
            "必须携带或装备可用点火源（torch 或 lighter，耐久 > 0）。",
            "地面物品点火与树木制炭分开校验，不能互相借用目标。",
        ],
        "rejection_reasons": [
            "missing_prefab",
            "not_in_ignite_whitelist",
            "invalid_target_guid",
            "invalid_coordinates",
            "missing_coordinates",
            "too_close_to_camp",
            "too_close_to_structure",
            "missing_ignition_source",
        ],
        "lua_implementation_hints": [
            "在 jev_companion_actions.lua 中复用 ignite_tree 的自动切换火把点火与点火后立刻后撤 >= 7 格逻辑。",
            "Lua 侧二次校验目标实体 prefab 严格为 gunpowder 或 slurtleslime，且 6 格内无己方 structure/chest。",
            "配合 boss_cheese 状态机在连续多波火药之间强制等待 >= 10~12 秒爆炸抗性衰减。",
        ],
    },
    "drop_item_stack": {
        "name": "drop_item_stack",
        "priority": "P1",
        "summary": "支持指定数量（1..40）或整组丢弃的物品投放原语，满足睡眠窗口内一次布放 40 颗火药。",
        "required_fields": {
            "type": "'drop_item_stack'",
            "prefab": "str (non-empty prefab name)",
            "count_or_whole_stack": "count: int in 1..40 OR whole_stack: True",
        },
        "optional_fields": {
            "count": "int in 1..40",
            "whole_stack": "bool (default False)",
        },
        "whitelist": None,
        "safety_invariants": [
            "count 若提供必须为 1..40 的纯整数（排除 bool/float）；未设置 whole_stack=True 时必须提供有效 count。",
            "永久禁止丢弃 abigail_flower（reason='protected_item_drop_blocked'）。",
            "黑夜阶段（非满月）严禁丢弃身上最后一个可用便携光源（torch/lighter/lantern/minerhat/molehat/yellowstaff），防止查理秒杀。",
            "提供 obs 时，背包/装备中必须存在足够数量的对应物品。",
        ],
        "rejection_reasons": [
            "missing_prefab",
            "invalid_whole_stack",
            "missing_drop_quantity",
            "invalid_drop_count",
            "protected_item_drop_blocked",
            "item_not_in_inventory",
            "insufficient_item_count",
            "night_last_light_protected",
        ],
        "lua_implementation_hints": [
            "扩展 jev_companion_storage.lua 的 drop_item：将 inv:DropItem(item, false, ...) 改为支持 whole_stack 布尔参数与精确分叠数量。",
            "单次调用支持在 1 帧内放下整组 40 颗 gunpowder，确保排箫/催眠书窗口内完成布雷。",
        ],
    },
    "deploy_structure_item": {
        "name": "deploy_structure_item",
        "priority": "P2",
        "summary": "在精确坐标部署围墙、犬牙陷阱、移植植物与树种的定点布设原语（封龙蝇岩浆池/铺猎犬阵）。",
        "required_fields": {
            "type": "'deploy_structure_item'",
            "prefab": "str in SAFE_DEPLOY_ITEMS",
            "x": "finite float",
            "z": "finite float",
        },
        "optional_fields": {},
        "whitelist": tuple(sorted(SAFE_DEPLOY_ITEMS)),
        "safety_invariants": [
            "prefab 必须属于 SAFE_DEPLOY_ITEMS 白名单（石/木/草墙、兔洞草陷阱、犬牙陷阱、移植草/树苗/浆果丛、树种）。",
            "必须提供有限数值坐标 (x, z)（拦截缺失/NaN/Inf/非数值）。",
            "trap_teeth 严禁部署在距 camp_anchor < 18.0 格内（防炎猎犬死亡火焰烧毁营地）。",
            "禁止在活跃 hazard_zones 半径内部署建筑/陷阱。",
            "提供 obs 时，对应部署物必须存在于背包中。",
        ],
        "rejection_reasons": [
            "missing_prefab",
            "not_in_deploy_whitelist",
            "invalid_coordinates",
            "item_not_in_inventory",
            "trap_too_close_to_camp",
            "in_hazard_zone",
        ],
        "lua_implementation_hints": [
            "扩展 jev_companion_actions.lua 的 DEPLOYABLES 白名单，补入 wall_stone_item/wall_wood_item/wall_hay_item 与 trap_teeth。",
            "调用 ACTIONS.DEPLOY 指定精确 Vector3(x, 0, z)，并在 jev_companion_perception.lua 的 POI_PREFABS 中补齐 lava_pond / dragonfly_spawner / beequeenhive。",
        ],
    },
    "give_entity": {
        "name": "give_entity",
        "priority": "P2",
        "summary": "面向非玩家实体（鸟笼/蚁狮/猪人/兔人）的安全喂食/交付原语（ACTIONS.GIVE）。",
        "required_fields": {
            "type": "'give_entity'",
            "target_prefab": "str in SAFE_GIVE_TARGETS ('birdcage' | 'antlion' | 'pigman' | 'bunnyman')",
            "item": "str (prefab to give; alias 'prefab' also accepted)",
        },
        "optional_fields": {
            "target_guid": "positive int (observed entity GUID)",
            "item_temperature": "finite float °C (for antlion heatrock chill check)",
        },
        "whitelist": tuple(sorted(SAFE_GIVE_TARGETS)),
        "safety_invariants": [
            "target_prefab 必须属于 SAFE_GIVE_TARGETS 白名单（birdcage/antlion/pigman/bunnyman）。",
            "birdcage：严格拒绝生怪物肉 monstermeat（必须先烤熟为 cookedmonstermeat），且拒绝空鸟笼与非可喂食杂物。",
            "pigman：满月期间（moon_phase == 'full'）严格禁止交互/喂食（防疯猪仇恨）。",
            "antlion：给予 heatrock 时温度必须已冰镇（<= 5.0°C），温度 > 5.0°C 或未知一律拦截。",
            "bunnyman：身上背包、装备或交付物品中只要含任何肉类/蛋类/肉料理/火腿棒（BUNNYMAN_HOSTILE_ITEMS），严格禁止接近交付。",
        ],
        "rejection_reasons": [
            "missing_target_prefab",
            "not_in_give_target_whitelist",
            "missing_item",
            "invalid_target_guid",
            "item_not_in_inventory",
            "birdcage_refuses_raw_monstermeat",
            "birdcage_empty",
            "invalid_give_item_for_target",
            "pigman_full_moon_werepig",
            "antlion_heatrock_temp_unknown",
            "antlion_heatrock_not_chilled",
            "bunnyman_meat_ban",
        ],
        "lua_implementation_hints": [
            "在 jev_companion_storage.lua 新增面向非玩家目标实体的 ACTIONS.GIVE 分支（区别于 GIVETOPLAYER）。",
            "Lua 侧按 target_guid 定位目标并二次核验 target.prefab 与目标可接收状态（trader:AbleToAccept）。",
            "给蚁狮喂冰冻暖石前确认组件 temperature:GetCurrent() <= 5.0。",
        ],
    },
    "kite_to_landmark": {
        "name": "kite_to_landmark",
        "priority": "P0",
        "summary": "主动保持 Boss/猎犬仇恨并安全牵引至指定战场/地标（密林招树精、猎犬陷阱阵、池塘青蛙、熔岩战场）。",
        "required_fields": {
            "type": "'kite_to_landmark'",
            "target_landmark": "str in VALID_KITE_LANDMARKS ('forest' | 'hound_arena' | 'pond' | 'lava_arena')",
            "x": "finite float (destination world X)",
            "z": "finite float (destination world Z)",
        },
        "optional_fields": {
            "target_enemy": "str (optional boss/hound prefab being kited)",
        },
        "whitelist": tuple(sorted(VALID_KITE_LANDMARKS)),
        "safety_invariants": [
            "target_landmark 必须属于 {'forest', 'hound_arena', 'pond', 'lava_arena'}。",
            "必须提供有限数值目标坐标 (x, z)。",
            "绝对红线：严禁将任何 Boss 或猎犬引向营地——distance(dest, camp_anchor) < 36.0 一律硬拦截（reason='never_kite_toward_camp'）。",
            "血量低于 25% 时发出低血量撤离提醒（low_health_abort_kite_recommended）。",
        ],
        "rejection_reasons": [
            "missing_target_landmark",
            "invalid_target_landmark",
            "invalid_coordinates",
            "never_kite_toward_camp",
        ],
        "lua_implementation_hints": [
            "扩展 jev_companion_server.lua 现有 hound_escape 路径牵引思路：在主动拉怪期间临时抑制被动 evade 乱跑，每隔数秒微停/保持仇恨引导至目标点。",
            "路径采样全程保持与 camp_anchor 距离 >= 36.0 格；若血量跌破安全线则立刻中止拉怪并切入紧急脱离。",
        ],
    },
    "sleep_in_tent": {
        "name": "sleep_in_tent",
        "priority": "P1",
        "summary": "非失眠角色在安全时段进入帐篷（tent，黄昏/夜晚）或凉棚（siestahut，白天）防查理并回血回理智，天亮/遇险/低饱食/满状态自动醒来。",
        "required_fields": {
            "type": "'sleep_in_tent'",
        },
        "optional_fields": {
            "prefab": "str in SAFE_SLEEP_STRUCTURES ('tent' | 'siestahut', default 'tent')",
            "target_guid": "positive int (observed tent/siestahut entity GUID)",
            "min_hunger_ratio": "finite float in 0.15..0.80 (auto-wake hunger threshold)",
            "max_duration_s": "finite float in 2.0..300.0 (auto-wake sleep duration cap)",
        },
        "whitelist": tuple(sorted(SAFE_SLEEP_STRUCTURES)),
        "safety_invariants": [
            "prefab（若提供）必须属于 SAFE_SLEEP_STRUCTURES（tent / siestahut），默认 tent。",
            "失眠拦截：wickerbottom 天生失眠不能睡觉（reason='insomniac_cannot_sleep'）。",
            "时段校验：tent 仅允许在 dusk/night 使用（reason='tent_requires_dusk_or_night'），siestahut 仅允许在 day 使用（reason='siestahut_requires_day'）。",
            "饱食下限：入睡前饱食比例必须严格大于 45%（hunger / hunger_max > 0.45，reason='hunger_too_low_to_sleep'）。",
            "敌情拦截：存在 targeting_buddy=True 或距离 <= 10.0 格的敌对生物时严禁入睡（reason='threat_nearby_cannot_sleep'）。",
        ],
        "rejection_reasons": [
            "not_in_sleep_whitelist",
            "invalid_target_guid",
            "invalid_min_hunger_ratio",
            "invalid_max_duration_s",
            "insomniac_cannot_sleep",
            "tent_requires_dusk_or_night",
            "siestahut_requires_day",
            "hunger_too_low_to_sleep",
            "threat_nearby_cannot_sleep",
        ],
        "lua_implementation_hints": [
            "在 jev_companion_actions.lua / jev_companion_server.lua 注册 sleep_in_tent，映射 ACTIONS.SLEEPIN。",
            "Lua 侧二次校验非 wickerbottom、时段匹配、饱食 > 45% 与周围无敌情，并监听天亮/遇险/饱食跌破 min_hunger_ratio/到达 max_duration_s 自动唤醒。",
        ],
    },
}


# ---------------------------------------------------------------------------
# Pure Defensive Parsing Helpers (Zero-Mutation)
# ---------------------------------------------------------------------------

def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _valid_int_id(value: Any) -> bool:
    return type(value) is int and value > 0


def _clean_lower(value: Any) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def _parse_point(raw: Any) -> tuple[float, float] | None:
    """Parse finite 2D world point ``(x, z)`` from dict/tuple/list without mutating."""
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        if _valid_num(raw[0]) and _valid_num(raw[1]):
            return (float(raw[0]), float(raw[1]))
        return None
    if isinstance(raw, dict):
        if _valid_num(raw.get("x")) and _valid_num(raw.get("z")):
            return (float(raw["x"]), float(raw["z"]))
        if _valid_num(raw.get("x")) and _valid_num(raw.get("y")):
            return (float(raw["x"]), float(raw["y"]))
        for nested_key in ("dest", "destination", "pos", "position", "center", "anchor"):
            if nested_key in raw:
                pt = _parse_point(raw.get(nested_key))
                if pt is not None:
                    return pt
    return None


def _has_explicit_coords(action: dict[str, Any]) -> bool:
    for key in ("x", "z", "dest", "destination", "pos", "position"):
        if key in action and action[key] is not None:
            return True
    return False


def _resolve_camp_anchor(camp_anchor: Any, obs: dict[str, Any]) -> tuple[float, float] | None:
    pt = _parse_point(camp_anchor)
    if pt is not None:
        return pt
    for key in ("camp_anchor", "camp", "base"):
        pt = _parse_point(obs.get(key))
        if pt is not None:
            return pt
    places = _as_dict(obs.get("places"))
    for key in ("camp", "camp_anchor", "base"):
        pt = _parse_point(places.get(key))
        if pt is not None:
            return pt
    return None


def _extract_buddy_pos(obs: dict[str, Any]) -> tuple[float, float] | None:
    buddy = _as_dict(obs.get("buddy"))
    pt = _parse_point(buddy)
    if pt is not None:
        return pt
    for key in ("position", "pos"):
        pt = _parse_point(obs.get(key))
        if pt is not None:
            return pt
    return None


def _is_usable_item_record(row: dict[str, Any]) -> bool:
    for key in ("durability", "fuel", "uses", "percent", "finiteuses"):
        val = row.get(key)
        if _valid_num(val) and float(val) <= 0.0:
            return False
    if row.get("depleted") is True or row.get("broken") is True:
        return False
    return True


def _parse_inventory_container(raw: Any) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Parse inventory in dict, list-of-dicts, or list-of-strings format."""
    counts: dict[str, int] = {}
    records: list[dict[str, Any]] = []

    if isinstance(raw, dict):
        for k, v in raw.items():
            prefab = _clean_lower(k)
            if not prefab:
                continue
            if _valid_num(v) and float(v) >= 1.0:
                qty = int(v)
                counts[prefab] = counts.get(prefab, 0) + qty
                records.append({"prefab": prefab, "count": qty})
            elif isinstance(v, dict):
                qty_raw = v.get("count", 1)
                qty = int(qty_raw) if _valid_num(qty_raw) and float(qty_raw) >= 1.0 else 0
                if qty > 0:
                    counts[prefab] = counts.get(prefab, 0) + qty
                    rec = dict(v)
                    rec["prefab"] = prefab
                    rec["count"] = qty
                    records.append(rec)
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, str):
                prefab = _clean_lower(entry)
                if prefab:
                    counts[prefab] = counts.get(prefab, 0) + 1
                    records.append({"prefab": prefab, "count": 1})
            elif isinstance(entry, dict):
                prefab = _clean_lower(entry.get("prefab") or entry.get("item") or entry.get("name"))
                if not prefab:
                    continue
                qty_raw = entry.get("count", 1)
                qty = int(qty_raw) if _valid_num(qty_raw) and float(qty_raw) >= 1.0 else 0
                if qty > 0:
                    counts[prefab] = counts.get(prefab, 0) + qty
                    rec = dict(entry)
                    rec["prefab"] = prefab
                    rec["count"] = qty
                    records.append(rec)

    return counts, records


def _extract_inventory(obs: dict[str, Any]) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Extract carried inventory preferring ``obs['buddy']['inventory']``."""
    buddy = _as_dict(obs.get("buddy"))
    if "inventory" in buddy:
        return _parse_inventory_container(buddy.get("inventory"))
    if "inventory" in obs:
        return _parse_inventory_container(obs.get("inventory"))
    return {}, []


def _extract_equipped(obs: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract equipped gear records from ``obs['equipment']`` or ``obs['buddy']['equipped']``."""
    records: list[dict[str, Any]] = []
    buddy = _as_dict(obs.get("buddy"))
    sources = (
        obs.get("equipment"),
        buddy.get("equipment"),
        buddy.get("equipped"),
        obs.get("equipped"),
    )
    seen_slots: set[tuple[str, str]] = set()
    for src in sources:
        if isinstance(src, dict):
            for slot_name, val in src.items():
                slot_norm = _clean_lower(slot_name)
                if isinstance(val, str):
                    prefab = _clean_lower(val)
                    if prefab and (slot_norm, prefab) not in seen_slots:
                        seen_slots.add((slot_norm, prefab))
                        records.append({
                            "slot": slot_norm,
                            "prefab": prefab,
                            "equipped": True,
                            "count": 1,
                        })
                elif isinstance(val, dict):
                    prefab = _clean_lower(val.get("prefab") or val.get("item"))
                    if prefab and val.get("equipped", True) is not False:
                        if (slot_norm, prefab) not in seen_slots:
                            seen_slots.add((slot_norm, prefab))
                            rec = dict(val)
                            rec["slot"] = slot_norm
                            rec["prefab"] = prefab
                            rec["equipped"] = True
                            rec["count"] = 1
                            records.append(rec)
        elif isinstance(src, (list, tuple)):
            for entry in src:
                if not isinstance(entry, dict):
                    continue
                if entry.get("equipped", True) is False:
                    continue
                prefab = _clean_lower(entry.get("prefab") or entry.get("item"))
                if not prefab:
                    continue
                slot_norm = _clean_lower(entry.get("slot") or "")
                key = (slot_norm, prefab)
                if key not in seen_slots:
                    seen_slots.add(key)
                    rec = dict(entry)
                    rec["slot"] = slot_norm
                    rec["prefab"] = prefab
                    rec["equipped"] = True
                    rec["count"] = 1
                    records.append(rec)
    return records


def _extract_character(obs: dict[str, Any], slot: str) -> str | None:
    buddy = _as_dict(obs.get("buddy"))
    for candidate in (
        buddy.get("character"),
        buddy.get("prefab"),
        obs.get("character"),
        obs.get("prefab"),
    ):
        cleaned = _clean_lower(candidate)
        if cleaned:
            return cleaned
    slot_norm = _clean_lower(slot)
    if slot_norm == "buddy2":
        return "wickerbottom"
    if slot_norm == "buddy1":
        return "wendy"
    return None


def _extract_sanity(obs: dict[str, Any]) -> tuple[float, float] | None:
    """Return ``(current_sanity, sanity_max)`` if present in ``obs``."""
    buddy = _as_dict(obs.get("buddy"))
    vitals = _as_dict(_as_dict(obs.get("player")).get("vitals"))

    for source in (buddy, vitals, obs):
        san = source.get("sanity")
        san_max = source.get("sanity_max")
        if _valid_num(san) and _valid_num(san_max) and float(san_max) > 0.0:
            return (float(san), float(san_max))

        ratio = source.get("sanity_ratio")
        if not _valid_num(ratio):
            ratio = source.get("sanity_percent")
        if _valid_num(ratio):
            r = float(ratio)
            if r > 1.0:
                r = r / 100.0
            r = max(0.0, min(1.0, r))
            smax = float(san_max) if _valid_num(san_max) and float(san_max) > 0.0 else WICKER_SANITY_MAX_DEFAULT
            return (r * smax, smax)

        if _valid_num(san):
            sval = float(san)
            smax = WICKER_SANITY_MAX_DEFAULT
            return (sval, smax)

    return None


def _extract_health_ratio(obs: dict[str, Any]) -> float | None:
    buddy = _as_dict(obs.get("buddy"))
    vitals = _as_dict(_as_dict(obs.get("player")).get("vitals"))
    for source in (buddy, vitals, obs):
        hp = source.get("health")
        hp_max = source.get("health_max")
        if _valid_num(hp) and _valid_num(hp_max) and float(hp_max) > 0.0:
            return max(0.0, min(1.0, float(hp) / float(hp_max)))
        ratio = source.get("health_ratio")
        if _valid_num(ratio):
            r = float(ratio)
            if r > 1.0:
                r = r / 100.0
            return max(0.0, min(1.0, r))
    return None


def _extract_hunger_ratio(obs: dict[str, Any]) -> float | None:
    buddy = _as_dict(obs.get("buddy"))
    vitals = _as_dict(_as_dict(obs.get("player")).get("vitals"))
    for source in (buddy, vitals, obs):
        hunger = source.get("hunger")
        hunger_max = source.get("hunger_max")
        if _valid_num(hunger) and _valid_num(hunger_max) and float(hunger_max) > 0.0:
            return max(0.0, min(1.0, float(hunger) / float(hunger_max)))
        ratio = source.get("hunger_ratio")
        if _valid_num(ratio):
            r = float(ratio)
            if r > 1.0:
                r = r / 100.0
            return max(0.0, min(1.0, r))
    return None


def _has_sleep_threat(obs: dict[str, Any]) -> bool:
    enemies = obs.get("enemies")
    if not isinstance(enemies, list):
        return False
    buddy_pos = _extract_buddy_pos(obs)
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("targeting_buddy") is True:
            return True
        if enemy.get("hostile") is True:
            dist: float | None = None
            raw_dist = enemy.get("distance")
            if _valid_num(raw_dist):
                dist = float(raw_dist)
            elif buddy_pos is not None:
                ept = _parse_point(enemy)
                if ept is not None:
                    dist = math.hypot(ept[0] - buddy_pos[0], ept[1] - buddy_pos[1])
            if dist is not None and dist <= SLEEP_THREAT_RADIUS:
                return True
    return False


def _extract_world_phase_and_moon(obs: dict[str, Any]) -> tuple[str, str, str]:
    world = _as_dict(obs.get("world"))
    phase = _clean_lower(world.get("phase") or obs.get("phase"))
    moon = _clean_lower(world.get("moon_phase") or obs.get("moon_phase"))
    season = _clean_lower(world.get("season") or obs.get("season"))
    return phase, moon, season


def _parse_active_hazards(hazard_zones: Any, obs: dict[str, Any]) -> list[dict[str, Any]]:
    raw_items: list[Any] = []
    if isinstance(hazard_zones, (list, tuple)):
        raw_items.extend(hazard_zones)
    obs_hazards = obs.get("hazard_zones")
    if isinstance(obs_hazards, (list, tuple)):
        raw_items.extend(obs_hazards)

    parsed: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, dict):
            if item.get("active") is False:
                continue
            pt = _parse_point(item)
            if pt is None:
                continue
            raw_r = item.get("radius", item.get("r", DEFAULT_HAZARD_RADIUS))
            if not _valid_num(raw_r) or float(raw_r) <= 0.0:
                continue
            name = str(item.get("name") or item.get("kind") or item.get("reason") or "hazard")
            parsed.append({
                "x": pt[0],
                "z": pt[1],
                "radius": float(raw_r),
                "name": name,
            })
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            if (
                _valid_num(item[0])
                and _valid_num(item[1])
                and _valid_num(item[2])
                and float(item[2]) > 0.0
            ):
                parsed.append({
                    "x": float(item[0]),
                    "z": float(item[1]),
                    "radius": float(item[2]),
                    "name": "hazard",
                })
    return parsed


def _iter_observed_entities(obs: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in ("entities", "nearby", "nearby_entities", "ground_items"):
        raw = obs.get(key)
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict):
                    out.append(entry)
    camp_work = _as_dict(obs.get("camp_work"))
    if isinstance(camp_work.get("fixtures"), list):
        for entry in camp_work["fixtures"]:
            if isinstance(entry, dict):
                out.append(entry)
    places = _as_dict(obs.get("places"))
    if isinstance(places.get("buildings"), list):
        for entry in places["buildings"]:
            if isinstance(entry, dict):
                out.append(entry)
    return out


def _lookup_entity_by_guid(obs: dict[str, Any], guid: int) -> dict[str, Any] | None:
    for ent in _iter_observed_entities(obs):
        if ent.get("guid") == guid or ent.get("id") == guid:
            return ent
    return None


def _extract_heatrock_temperature(
    action: dict[str, Any],
    obs: dict[str, Any],
    inv_records: list[dict[str, Any]],
    equipped_records: list[dict[str, Any]],
) -> float | None:
    for key in ("item_temperature", "temperature", "heatrock_temp", "temp"):
        val = action.get(key)
        if _valid_num(val):
            return float(val)

    temps: list[float] = []
    for rec in (*inv_records, *equipped_records):
        if rec.get("prefab") == "heatrock":
            for key in ("temperature", "temp", "heatrock_temp"):
                val = rec.get(key)
                if _valid_num(val):
                    temps.append(float(val))
                    break
    if temps:
        # Use coldest carried thermal stone if multiple are carried
        return min(temps)

    buddy = _as_dict(obs.get("buddy"))
    for src in (buddy, obs):
        for key in ("heatrock_temp", "heatrock_temperature"):
            val = src.get(key)
            if _valid_num(val):
                return float(val)
    return None


def _count_working_portable_lights(
    inv_records: list[dict[str, Any]],
    equipped_records: list[dict[str, Any]],
) -> dict[str, int]:
    """Count working portable lights by prefab across inventory and equipped slots."""
    counts: dict[str, int] = {}
    for rec in (*inv_records, *equipped_records):
        prefab = rec.get("prefab")
        if prefab not in PORTABLE_LIGHT_ITEMS:
            continue
        if not _is_usable_item_record(rec):
            continue
        qty = rec.get("count", 1)
        if _valid_num(qty) and float(qty) >= 1.0:
            counts[prefab] = counts.get(prefab, 0) + int(qty)
    return counts


def _has_working_ignition_source(
    inv_records: list[dict[str, Any]],
    equipped_records: list[dict[str, Any]],
) -> bool:
    for rec in (*inv_records, *equipped_records):
        prefab = rec.get("prefab")
        if prefab in IGNITE_LIGHT_SOURCES and _is_usable_item_record(rec):
            qty = rec.get("count", 1)
            if _valid_num(qty) and float(qty) >= 1.0:
                return True
    return False


def _sanitize_action(raw_action: Any) -> dict[str, Any] | None:
    if not isinstance(raw_action, dict):
        return None
    cleaned = deepcopy(raw_action)
    for key in (
        "type",
        "prefab",
        "item",
        "target_prefab",
        "target_landmark",
        "landmark",
        "target_enemy",
        "enemy_prefab",
    ):
        val = cleaned.get(key)
        if isinstance(val, str):
            cleaned[key] = val.strip().lower()
    return cleaned


def _reject(
    primitive: str | None,
    action: Any,
    reason: str,
    message: str,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "primitive": primitive,
        "action": deepcopy(action),
        "reason": reason,
        "message": message,
        "warnings": list(warnings or []),
    }


def _accept(
    primitive: str,
    action: dict[str, Any],
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "primitive": primitive,
        "action": action,
        "reason": "",
        "message": "",
        "warnings": list(warnings or []),
    }


# ---------------------------------------------------------------------------
# Per-Primitive Validators
# ---------------------------------------------------------------------------

def _validate_use_inventory_item(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
    slot: str,
    camp_anchor: Any,
) -> dict[str, Any]:
    primitive = "use_inventory_item"
    warnings: list[str] = []

    prefab = cleaned.get("prefab")
    if not isinstance(prefab, str) or not prefab:
        return _reject(primitive, cleaned, "missing_prefab", "use_inventory_item 缺少有效 prefab 字段")

    if prefab not in SAFE_USE_ITEMS:
        return _reject(
            primitive,
            cleaned,
            "not_in_use_whitelist",
            f"道具 '{prefab}' 不在 SAFE_USE_ITEMS 白名单内，禁止使用",
        )

    if prefab in WATHGRITHR_BATTLESONGS:
        buddy = _as_dict(obs_map.get("buddy"))
        if buddy.get("prefab") != "wathgrithr":
            return _reject(primitive, cleaned, "wathgrithr_only", f"战歌 '{prefab}' 仅限女武神使用")
        inv_counts, _ = _parse_inventory_container(buddy.get("inventory"))
        if inv_counts.get(prefab, 0) < 1:
            return _reject(primitive, cleaned, "item_not_in_inventory", f"女武神未携带 '{prefab}'")

        skills = obs_map.get("character_skills")
        active = skills.get("active") if isinstance(skills, dict) else None
        req = WATHGRITHR_SONG_SKILL_REQ.get(prefab)
        if req and isinstance(active, (list, tuple)) and req not in active:
            return _reject(primitive, cleaned, "skill_required", f"战歌 '{prefab}' 需要技能 '{req}'")
        if not isinstance(active, (list, tuple)):
            active = ()

        stage = obs_map.get("wathgrithr_stage")
        if isinstance(stage, dict):
            if prefab not in WATHGRITHR_INSTANT_SONGS:
                songs = stage.get("active_songs")
                slots = stage.get("available_slots")
                if isinstance(songs, (list, tuple)):
                    if prefab in songs:
                        return _reject(primitive, cleaned, "song_already_active", f"战歌 '{prefab}' 已生效")
                    if _valid_num(slots) and len(songs) >= slots:
                        reason = "inspiration_too_low" if slots <= 0 else "song_slots_full"
                        return _reject(primitive, cleaned, reason, f"战歌 '{prefab}' 没有可用常驻槽")
            else:
                for row in stage.get("carried_songs") or ():
                    if not isinstance(row, dict) or row.get("prefab") != prefab:
                        continue
                    if row.get("cooldown_ready") is False:
                        return _reject(primitive, cleaned, "song_on_cooldown", f"战歌 '{prefab}' 正在冷却")
                    if row.get("can_sing") is False and row.get("reason"):
                        return _reject(primitive, cleaned, row["reason"], f"当前无法演唱 '{prefab}'")
                    break
                inspiration = stage.get("inspiration")
                if (_valid_num(inspiration) and inspiration < 16.66
                        and "wathgrithr_songs_instantsong_cd" not in active):
                    return _reject(primitive, cleaned, "inspiration_too_low", f"激励值不足以演唱 '{prefab}'")
        return _accept(primitive, cleaned, warnings=warnings)

    if obs_present:
        inv_counts, _ = _extract_inventory(obs_map)
        if inv_counts.get(prefab, 0) < 1:
            return _reject(
                primitive,
                cleaned,
                "item_not_in_inventory",
                f"背包 obs['buddy']['inventory'] 中未持有 '{prefab}'",
            )

    if prefab in WICKER_BOOK_SANITY_COST:
        character = _extract_character(obs_map, slot)
        if character != "wickerbottom":
            return _reject(
                primitive,
                cleaned,
                "book_requires_wickerbottom",
                f"魔法书 '{prefab}' 仅限 wickerbottom 阅读，当前角色为 '{character or 'unknown'}'",
            )

        cost = WICKER_BOOK_SANITY_COST[prefab]
        if obs_present:
            sanity_info = _extract_sanity(obs_map)
            if sanity_info is not None:
                cur_san, max_san = sanity_info
                post_san = cur_san - cost
                post_ratio = post_san / max_san
                if post_ratio <= BOOK_SANITY_FLOOR_RATIO:
                    return _reject(
                        primitive,
                        cleaned,
                        "book_sanity_too_low",
                        f"阅读 '{prefab}'（耗理智 {cost}）后理智为 {post_san:.1f}/{max_san:.1f}（{post_ratio * 100:.1f}%），必须严格 > 25%",
                    )
            else:
                warnings.append("sanity_unavailable")

        if prefab == "book_tentacles":
            anchor_pt = _resolve_camp_anchor(camp_anchor, obs_map)
            if anchor_pt is not None:
                cast_pt = _parse_point(cleaned) or _extract_buddy_pos(obs_map)
                if cast_pt is None:
                    return _reject(
                        primitive,
                        cleaned,
                        "missing_position_for_camp_check",
                        "阅读 book_tentacles 需要有效当前位置或施法坐标以校验距营地 >= 40 格",
                    )
                dist = math.hypot(cast_pt[0] - anchor_pt[0], cast_pt[1] - anchor_pt[1])
                if dist < BOOK_TENTACLES_MIN_CAMP_DISTANCE:
                    return _reject(
                        primitive,
                        cleaned,
                        "book_tentacles_too_close_to_camp",
                        f"严禁在距 camp_anchor < 40.0 格内阅读 book_tentacles（当前距离 {dist:.1f} 格）",
                    )
            else:
                warnings.append("camp_anchor_unverified")

        _, _, season = _extract_world_phase_and_moon(obs_map)
        if season == "winter" and prefab in WINTER_INEFFECTIVE_BOOKS:
            warnings.append("winter_growth_book_ineffective")

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_ignite_ground_item(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
    camp_anchor: Any,
) -> dict[str, Any]:
    primitive = "ignite_ground_item"
    warnings: list[str] = []

    prefab = cleaned.get("prefab") or cleaned.get("target_prefab")
    if not isinstance(prefab, str) or not prefab:
        return _reject(primitive, cleaned, "missing_prefab", "ignite_ground_item 缺少有效 prefab 字段")
    cleaned["prefab"] = prefab

    if prefab not in SAFE_IGNITE_PREFABS:
        return _reject(
            primitive,
            cleaned,
            "not_in_ignite_whitelist",
            f"防纵火拦截：'{prefab}' 不在 SAFE_IGNITE_PREFABS 白名单内（仅允许 gunpowder / slurtleslime）",
        )

    target_guid = cleaned.get("target_guid")
    observed_target: dict[str, Any] | None = None
    if target_guid is not None:
        if not _valid_int_id(target_guid):
            return _reject(
                primitive,
                cleaned,
                "invalid_target_guid",
                "ignite_ground_item 的 target_guid 必须为正整数",
            )
        if obs_present:
            observed_target = _lookup_entity_by_guid(obs_map, target_guid)
            if observed_target is not None:
                obs_prefab = _clean_lower(observed_target.get("prefab"))
                if obs_prefab and obs_prefab not in SAFE_IGNITE_PREFABS:
                    return _reject(
                        primitive,
                        cleaned,
                        "not_in_ignite_whitelist",
                        f"防纵火拦截：观测实体 guid={target_guid} 实际为 '{obs_prefab}'，不在点燃白名单内",
                    )

    if _has_explicit_coords(cleaned):
        explicit_pt = _parse_point(cleaned)
        if explicit_pt is None:
            return _reject(
                primitive,
                cleaned,
                "invalid_coordinates",
                "ignite_ground_item 提供的坐标 (x, z) 非有限数值",
            )
        cleaned["x"] = explicit_pt[0]
        cleaned["z"] = explicit_pt[1]
        target_pt: tuple[float, float] | None = explicit_pt
    else:
        target_pt = _parse_point(observed_target) or _extract_buddy_pos(obs_map)

    anchor_pt = _resolve_camp_anchor(camp_anchor, obs_map)
    if anchor_pt is not None:
        if target_pt is None:
            return _reject(
                primitive,
                cleaned,
                "missing_coordinates",
                "ignite_ground_item 缺少可校验距营地 >= 36.0 格的有限坐标 (x, z)",
            )
        dist = math.hypot(target_pt[0] - anchor_pt[0], target_pt[1] - anchor_pt[1])
        if dist < IGNITE_MIN_CAMP_DISTANCE:
            return _reject(
                primitive,
                cleaned,
                "too_close_to_camp",
                f"营地防爆拦截：引爆点距 camp_anchor 仅 {dist:.1f} 格（要求 >= {IGNITE_MIN_CAMP_DISTANCE:.1f} 格）",
            )
    else:
        warnings.append("camp_anchor_unverified")

    # Nearby friendly camp structure clearance check (6.0 units) when positions are observed
    if obs_present and target_pt is not None:
        for ent in _iter_observed_entities(obs_map):
            ent_prefab = _clean_lower(ent.get("prefab"))
            if ent_prefab not in _SENSITIVE_CAMP_STRUCTURES:
                continue
            ent_pt = _parse_point(ent)
            if ent_pt is None:
                continue
            sdist = math.hypot(target_pt[0] - ent_pt[0], target_pt[1] - ent_pt[1])
            if sdist < IGNITE_STRUCTURE_CLEARANCE:
                return _reject(
                    primitive,
                    cleaned,
                    "too_close_to_structure",
                    f"点火目标距己方建筑 '{ent_prefab}' 仅 {sdist:.1f} 格（要求 >= {IGNITE_STRUCTURE_CLEARANCE:.1f} 格）",
                )

    if obs_present:
        _, inv_records = _extract_inventory(obs_map)
        equipped_records = _extract_equipped(obs_map)
        if not _has_working_ignition_source(inv_records, equipped_records):
            return _reject(
                primitive,
                cleaned,
                "missing_ignition_source",
                "缺少可用的点火光源（需携带或装备耐久 > 0 的 torch 或 lighter）",
            )
    else:
        warnings.append("obs_missing_ignition_unverified")

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_drop_item_stack(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
) -> dict[str, Any]:
    primitive = "drop_item_stack"
    warnings: list[str] = []

    prefab = cleaned.get("prefab")
    if not isinstance(prefab, str) or not prefab:
        return _reject(primitive, cleaned, "missing_prefab", "drop_item_stack 缺少有效 prefab 字段")

    raw_whole = cleaned.get("whole_stack", False)
    if type(raw_whole) is not bool:
        return _reject(
            primitive,
            cleaned,
            "invalid_whole_stack",
            "drop_item_stack 的 whole_stack 必须为布尔值 (bool)",
        )
    whole_stack = raw_whole
    cleaned["whole_stack"] = whole_stack

    has_count = "count" in cleaned and cleaned["count"] is not None
    drop_count: int | None = None
    if has_count:
        raw_count = cleaned["count"]
        if type(raw_count) is not int or not (DROP_STACK_MIN_COUNT <= raw_count <= DROP_STACK_MAX_COUNT):
            return _reject(
                primitive,
                cleaned,
                "invalid_drop_count",
                f"drop_item_stack 的 count 必须为 {DROP_STACK_MIN_COUNT}..{DROP_STACK_MAX_COUNT} 之间的整数",
            )
        drop_count = raw_count
    elif not whole_stack:
        return _reject(
            primitive,
            cleaned,
            "missing_drop_quantity",
            "drop_item_stack 必须指定 count (1..40) 或 whole_stack=True",
        )

    if prefab in PROTECTED_DROP_ITEMS:
        return _reject(
            primitive,
            cleaned,
            "protected_item_drop_blocked",
            f"永久禁止丢弃关键绑定物品 '{prefab}'",
        )

    if obs_present:
        inv_counts, inv_records = _extract_inventory(obs_map)
        equipped_records = _extract_equipped(obs_map)

        equipped_same = sum(
            int(rec.get("count", 1))
            for rec in equipped_records
            if rec.get("prefab") == prefab
        )
        available = inv_counts.get(prefab, 0) + equipped_same
        if available < 1:
            return _reject(
                primitive,
                cleaned,
                "item_not_in_inventory",
                f"背包/装备中未持有 '{prefab}'，无法丢弃",
            )
        if drop_count is not None and drop_count > available:
            return _reject(
                primitive,
                cleaned,
                "insufficient_item_count",
                f"请求丢弃 {drop_count} 个 '{prefab}'，但当前仅持有 {available} 个",
            )

        # Night last working light guard
        phase, moon, _ = _extract_world_phase_and_moon(obs_map)
        is_full_moon = moon in ("full", "full_moon", "fullmoon")
        if phase == "night" and not is_full_moon and prefab in PORTABLE_LIGHT_ITEMS:
            working_lights = _count_working_portable_lights(inv_records, equipped_records)
            total_working = sum(working_lights.values())
            working_of_prefab = working_lights.get(prefab, 0)
            if working_of_prefab > 0:
                dropped_working = (
                    working_of_prefab
                    if whole_stack
                    else min(working_of_prefab, drop_count or 1)
                )
                remaining_working = total_working - dropped_working
                if remaining_working <= 0:
                    return _reject(
                        primitive,
                        cleaned,
                        "night_last_light_protected",
                        f"黑夜安全拦截：丢弃 '{prefab}' 后将无任何可用便携光源（剩余 {remaining_working}），防止查理秒杀",
                    )

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_deploy_structure_item(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
    camp_anchor: Any,
    hazard_zones: Any,
) -> dict[str, Any]:
    primitive = "deploy_structure_item"
    warnings: list[str] = []

    prefab = cleaned.get("prefab")
    if not isinstance(prefab, str) or not prefab:
        return _reject(primitive, cleaned, "missing_prefab", "deploy_structure_item 缺少有效 prefab 字段")

    if prefab not in SAFE_DEPLOY_ITEMS:
        return _reject(
            primitive,
            cleaned,
            "not_in_deploy_whitelist",
            f"部署物 '{prefab}' 不在 SAFE_DEPLOY_ITEMS 白名单内",
        )

    pt = _parse_point(cleaned)
    if pt is None:
        return _reject(
            primitive,
            cleaned,
            "invalid_coordinates",
            "deploy_structure_item 必须提供有限数值坐标 (x, z)",
        )
    cleaned["x"] = pt[0]
    cleaned["z"] = pt[1]

    if obs_present:
        inv_counts, _ = _extract_inventory(obs_map)
        if inv_counts.get(prefab, 0) < 1:
            return _reject(
                primitive,
                cleaned,
                "item_not_in_inventory",
                f"背包中未持有可部署物 '{prefab}'",
            )

    if prefab == "trap":
        holes = _as_dict(obs_map.get("camp_work")).get("rabbit_holes") or ()
        if not any(isinstance(h, dict) and not h.get("occupied") and not h.get("collapsed")
                   and _parse_point(h) == pt for h in holes):
            return _reject(primitive, cleaned, "rabbit_hole_unavailable",
                           "草陷阱需要当前观测中未占用的兔洞坐标")
    if prefab == "trap_teeth":
        anchor_pt = _resolve_camp_anchor(camp_anchor, obs_map)
        if anchor_pt is not None:
            dist = math.hypot(pt[0] - anchor_pt[0], pt[1] - anchor_pt[1])
            if dist < TRAP_TEETH_MIN_CAMP_DISTANCE:
                return _reject(
                    primitive,
                    cleaned,
                    "trap_too_close_to_camp",
                    f"炎猎犬防火拦截：trap_teeth 严禁部署在距 camp_anchor < {TRAP_TEETH_MIN_CAMP_DISTANCE:.1f} 格内（当前 {dist:.1f} 格）",
                )
        else:
            warnings.append("camp_anchor_unverified")

    hazards = _parse_active_hazards(hazard_zones, obs_map)
    for hz in hazards:
        hdist = math.hypot(pt[0] - hz["x"], pt[1] - hz["z"])
        if hdist <= hz["radius"]:
            return _reject(
                primitive,
                cleaned,
                "in_hazard_zone",
                f"禁止在活跃危险区 '{hz['name']}' 内部署 '{prefab}'（距离 {hdist:.1f} <= 半径 {hz['radius']:.1f}）",
            )

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_give_entity(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
) -> dict[str, Any]:
    primitive = "give_entity"
    warnings: list[str] = []

    target_prefab = cleaned.get("target_prefab")
    if not isinstance(target_prefab, str) or not target_prefab:
        return _reject(
            primitive,
            cleaned,
            "missing_target_prefab",
            "give_entity 缺少有效 target_prefab 字段",
        )

    if target_prefab not in SAFE_GIVE_TARGETS:
        return _reject(
            primitive,
            cleaned,
            "not_in_give_target_whitelist",
            f"交互目标 '{target_prefab}' 不在 SAFE_GIVE_TARGETS 白名单内（仅允许 birdcage/antlion/pigman/bunnyman）",
        )

    item = cleaned.get("item") or cleaned.get("prefab")
    if not isinstance(item, str) or not item:
        return _reject(primitive, cleaned, "missing_item", "give_entity 缺少有效交付物品字段 item / prefab")
    cleaned["item"] = item

    target_guid = cleaned.get("target_guid")
    observed_target: dict[str, Any] | None = None
    if target_guid is not None:
        if not _valid_int_id(target_guid):
            return _reject(
                primitive,
                cleaned,
                "invalid_target_guid",
                "give_entity 的 target_guid 必须为正整数",
            )
        if obs_present:
            observed_target = _lookup_entity_by_guid(obs_map, target_guid)

    inv_counts: dict[str, int] = {}
    inv_records: list[dict[str, Any]] = []
    equipped_records: list[dict[str, Any]] = []
    if obs_present:
        inv_counts, inv_records = _extract_inventory(obs_map)
        equipped_records = _extract_equipped(obs_map)
        if inv_counts.get(item, 0) < 1:
            return _reject(
                primitive,
                cleaned,
                "item_not_in_inventory",
                f"背包中未持有待交付物品 '{item}'",
            )

    # Target-specific authentic DST safety rules
    if target_prefab == "birdcage":
        if item in BIRDCAGE_REFUSED_ITEMS:
            return _reject(
                primitive,
                cleaned,
                "birdcage_refuses_raw_monstermeat",
                "DST 规则拦截：鸟笼拒绝生怪物肉 monstermeat，必须先烤熟为 cookedmonstermeat",
            )
        if item not in BIRDCAGE_ALLOWED_ITEMS:
            return _reject(
                primitive,
                cleaned,
                "invalid_give_item_for_target",
                f"物品 '{item}' 不是鸟笼可接收的合法肉类/鱼类/熟蛋/农作物",
            )
        if observed_target is not None and observed_target.get("has_bird") is False:
            return _reject(
                primitive,
                cleaned,
                "birdcage_empty",
                "目标鸟笼当前为空（has_bird=False），需先放入活鸟",
            )

    elif target_prefab == "pigman":
        _, moon, _ = _extract_world_phase_and_moon(obs_map)
        if moon in ("full", "full_moon", "fullmoon"):
            return _reject(
                primitive,
                cleaned,
                "pigman_full_moon_werepig",
                "满月危险拦截：满月期间猪人会变身敌对疯猪，禁止接近并喂食 pigman",
            )
        if item == "monstermeat":
            warnings.append("pigman_monstermeat_werepig_risk")

    elif target_prefab == "antlion":
        if item == "heatrock":
            temp = _extract_heatrock_temperature(cleaned, obs_map, inv_records, equipped_records)
            if temp is None:
                return _reject(
                    primitive,
                    cleaned,
                    "antlion_heatrock_temp_unknown",
                    "无法验证 heatrock 温度：给蚁狮喂食暖石前必须明确确认温度 <= 5.0°C",
                )
            if temp > ANTLION_CHILLED_HEATROCK_MAX_TEMP:
                return _reject(
                    primitive,
                    cleaned,
                    "antlion_heatrock_not_chilled",
                    f"暖石未冰镇拦截：heatrock 当前温度 {temp:.1f}°C > {ANTLION_CHILLED_HEATROCK_MAX_TEMP:.1f}°C，无法冻结蚁狮",
                )

    elif target_prefab == "bunnyman":
        hostile_found: list[str] = []
        if item in BUNNYMAN_HOSTILE_ITEMS:
            hostile_found.append(item)
        for rec in (*inv_records, *equipped_records):
            p = rec.get("prefab")
            if p in BUNNYMAN_HOSTILE_ITEMS and p not in hostile_found:
                hostile_found.append(p)
        if obs_present and isinstance(obs_map.get("foods"), list):
            for entry in obs_map["foods"]:
                if isinstance(entry, dict):
                    p = _clean_lower(entry.get("prefab"))
                    qty = entry.get("count", 1)
                    if p in BUNNYMAN_HOSTILE_ITEMS and _valid_num(qty) and float(qty) > 0:
                        if p not in hostile_found:
                            hostile_found.append(p)
        if hostile_found:
            return _reject(
                primitive,
                cleaned,
                "bunnyman_meat_ban",
                f"兔人禁肉拦截：携带/装备或尝试交付肉类/蛋类/火腿棒 {sorted(hostile_found)} 会立即触发兔人围攻",
            )

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_kite_to_landmark(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
    camp_anchor: Any,
) -> dict[str, Any]:
    primitive = "kite_to_landmark"
    warnings: list[str] = []

    landmark = cleaned.get("target_landmark") or cleaned.get("landmark")
    if not isinstance(landmark, str) or not landmark:
        return _reject(
            primitive,
            cleaned,
            "missing_target_landmark",
            "kite_to_landmark 缺少有效 target_landmark 字段",
        )
    cleaned["target_landmark"] = landmark

    if landmark not in VALID_KITE_LANDMARKS:
        return _reject(
            primitive,
            cleaned,
            "invalid_target_landmark",
            f"非法拉怪地标 '{landmark}'（仅允许 {sorted(VALID_KITE_LANDMARKS)}）",
        )

    dest_pt = _parse_point(cleaned)
    if dest_pt is None:
        return _reject(
            primitive,
            cleaned,
            "invalid_coordinates",
            "kite_to_landmark 必须提供有限数值目标坐标 (x, z)",
        )
    cleaned["x"] = dest_pt[0]
    cleaned["z"] = dest_pt[1]

    anchor_pt = _resolve_camp_anchor(camp_anchor, obs_map)
    if anchor_pt is not None:
        dist = math.hypot(dest_pt[0] - anchor_pt[0], dest_pt[1] - anchor_pt[1])
        if dist < KITE_MIN_CAMP_DISTANCE:
            return _reject(
                primitive,
                cleaned,
                "never_kite_toward_camp",
                f"绝对红线拦截：严禁将 Boss/猎犬拉向营地！目标点距 camp_anchor 仅 {dist:.1f} 格（要求 >= {KITE_MIN_CAMP_DISTANCE:.1f} 格）",
            )
    else:
        warnings.append("camp_anchor_unverified")

    if obs_present:
        hp_ratio = _extract_health_ratio(obs_map)
        if hp_ratio is not None and hp_ratio < KITE_LOW_HEALTH_WARN_RATIO:
            warnings.append("low_health_abort_kite_recommended")

    return _accept(primitive, cleaned, warnings=warnings)


def _validate_sleep_in_tent(
    cleaned: dict[str, Any],
    *,
    obs_present: bool,
    obs_map: dict[str, Any],
    slot: str,
) -> dict[str, Any]:
    primitive = "sleep_in_tent"
    warnings: list[str] = []

    if "prefab" in cleaned:
        prefab = cleaned["prefab"]
        if not isinstance(prefab, str) or prefab not in SAFE_SLEEP_STRUCTURES:
            return _reject(
                primitive,
                cleaned,
                "not_in_sleep_whitelist",
                f"睡眠设施 '{prefab}' 不在 SAFE_SLEEP_STRUCTURES 白名单内（仅允许 tent / siestahut）",
            )
    else:
        prefab = "tent"
    cleaned["prefab"] = prefab

    if "target_guid" in cleaned:
        target_guid = cleaned["target_guid"]
        if not _valid_int_id(target_guid):
            return _reject(
                primitive,
                cleaned,
                "invalid_target_guid",
                "sleep_in_tent 的 target_guid 必须为正整数",
            )
        if obs_present:
            observed_target = _lookup_entity_by_guid(obs_map, target_guid)
            if observed_target is not None:
                obs_prefab = _clean_lower(observed_target.get("prefab"))
                if obs_prefab and obs_prefab not in SAFE_SLEEP_STRUCTURES:
                    return _reject(
                        primitive,
                        cleaned,
                        "not_in_sleep_whitelist",
                        f"观测实体 guid={target_guid} 实际为 '{obs_prefab}'，不在睡眠设施白名单内",
                    )

    if "min_hunger_ratio" in cleaned:
        raw_ratio = cleaned["min_hunger_ratio"]
        if not _valid_num(raw_ratio) or not (SLEEP_MIN_HUNGER_RATIO_MIN <= float(raw_ratio) <= SLEEP_MIN_HUNGER_RATIO_MAX):
            return _reject(
                primitive,
                cleaned,
                "invalid_min_hunger_ratio",
                f"sleep_in_tent 的 min_hunger_ratio 必须为 {SLEEP_MIN_HUNGER_RATIO_MIN:.2f}..{SLEEP_MIN_HUNGER_RATIO_MAX:.2f} 之间的有限数值",
            )
        cleaned["min_hunger_ratio"] = float(raw_ratio)

    if "max_duration_s" in cleaned:
        raw_dur = cleaned["max_duration_s"]
        if not _valid_num(raw_dur) or not (SLEEP_MAX_DURATION_MIN <= float(raw_dur) <= SLEEP_MAX_DURATION_MAX):
            return _reject(
                primitive,
                cleaned,
                "invalid_max_duration_s",
                f"sleep_in_tent 的 max_duration_s 必须为 {SLEEP_MAX_DURATION_MIN:.1f}..{SLEEP_MAX_DURATION_MAX:.1f} 之间的有限数值",
            )
        cleaned["max_duration_s"] = float(raw_dur)

    character = _extract_character(obs_map, slot)
    if character == "wickerbottom":
        return _reject(
            primitive,
            cleaned,
            "insomniac_cannot_sleep",
            "DST 规则拦截：wickerbottom 天生失眠，无法使用帐篷或凉棚睡觉",
        )

    if obs_present:
        phase, _, _ = _extract_world_phase_and_moon(obs_map)
        if phase:
            if prefab == "tent" and phase not in ("dusk", "night"):
                return _reject(
                    primitive,
                    cleaned,
                    "tent_requires_dusk_or_night",
                    f"tent 仅可在黄昏或夜晚（dusk/night）使用，当前时段为 '{phase}'",
                )
            if prefab == "siestahut" and phase != "day":
                return _reject(
                    primitive,
                    cleaned,
                    "siestahut_requires_day",
                    f"siestahut 仅可在白天（day）使用，当前时段为 '{phase}'",
                )

        hunger_ratio = _extract_hunger_ratio(obs_map)
        if hunger_ratio is not None and hunger_ratio <= SLEEP_MIN_HUNGER_FLOOR:
            return _reject(
                primitive,
                cleaned,
                "hunger_too_low_to_sleep",
                f"饱食比例过低（{hunger_ratio * 100:.1f}%），必须严格 > {SLEEP_MIN_HUNGER_FLOOR * 100:.0f}% 才能入睡",
            )

        if _has_sleep_threat(obs_map):
            return _reject(
                primitive,
                cleaned,
                "threat_nearby_cannot_sleep",
                f"周围存在瞄准自身或距离 <= {SLEEP_THREAT_RADIUS:.1f} 格的敌对威胁，禁止入睡",
            )

    return _accept(primitive, cleaned, warnings=warnings)


# ---------------------------------------------------------------------------
# Public Validator Entry Point & Markdown Formatter
# ---------------------------------------------------------------------------

def validate_nextgen_action(
    action: Any,
    *,
    obs: Any = None,
    slot: str = "buddy2",
    camp_anchor: Any = None,
    hazard_zones: Any = None,
) -> dict[str, Any]:
    """Validate a single next-gen Lua/executor primitive action.

    Pure, deterministic, zero-I/O, zero-mutation.

    Returns::
        {
            "ok": bool,
            "primitive": str | None,
            "action": dict | Any,
            "reason": str,        # "" when ok=True; machine-readable code when ok=False
            "message": str,       # human-readable explanation when ok=False
            "warnings": list[str],
        }
    """
    cleaned = _sanitize_action(action)
    if cleaned is None:
        return _reject(
            None,
            action,
            "malformed_action",
            "动作格式无效：action 必须为字典对象 (dict)",
        )

    action_type = cleaned.get("type")
    if not isinstance(action_type, str) or not action_type:
        return _reject(
            None,
            cleaned,
            "missing_action_type",
            "动作缺少有效的字符串字段 type",
        )

    if action_type not in NEXTGEN_PRIMITIVES:
        return _reject(
            None,
            cleaned,
            "unknown_nextgen_primitive",
            f"未知的下一代原语 '{action_type}'（允许列表：{sorted(NEXTGEN_PRIMITIVES)}）",
        )

    obs_present = obs is not None
    obs_map = _as_dict(obs)

    if action_type == "use_inventory_item":
        return _validate_use_inventory_item(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
            slot=slot,
            camp_anchor=camp_anchor,
        )
    if action_type == "ignite_ground_item":
        return _validate_ignite_ground_item(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
            camp_anchor=camp_anchor,
        )
    if action_type == "drop_item_stack":
        return _validate_drop_item_stack(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
        )
    if action_type == "deploy_structure_item":
        return _validate_deploy_structure_item(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
            camp_anchor=camp_anchor,
            hazard_zones=hazard_zones,
        )
    if action_type == "give_entity":
        return _validate_give_entity(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
        )
    if action_type == "sleep_in_tent":
        return _validate_sleep_in_tent(
            cleaned,
            obs_present=obs_present,
            obs_map=obs_map,
            slot=slot,
        )
    return _validate_kite_to_landmark(
        cleaned,
        obs_present=obs_present,
        obs_map=obs_map,
        camp_anchor=camp_anchor,
    )


def format_primitive_spec_markdown() -> str:
    """Render ``PRIMITIVE_SPECS`` into a deterministic Markdown contract reference."""
    ordered_names = (
        "kite_to_landmark",
        "use_inventory_item",
        "ignite_ground_item",
        "drop_item_stack",
        "deploy_structure_item",
        "give_entity",
        "sleep_in_tent",
    )

    lines: list[str] = [
        "# DST-Buddy 下一代 Lua / 执行器安全原语契约规范 (7 项安全原语)",
        "",
        "基于《Boss机制刷取与火药炸龙蝇调研.md》与营地生存扩展固化 7 项下一代动作原语的字段契约、白名单边界与硬安全红线。",
        "",
        "## 概览总表",
        "",
        "| 优先级 | 原语名称 | 核心用途 | 白名单 / 目标范围 |",
        "| :---: | :--- | :--- | :--- |",
    ]

    for name in ordered_names:
        spec = PRIMITIVE_SPECS[name]
        wl = spec.get("whitelist")
        wl_str = ", ".join(f"`{x}`" for x in wl) if wl else "按数量/保护红线校验"
        lines.append(f"| **{spec['priority']}** | `{name}` | {spec['summary']} | {wl_str} |")

    lines.append("")
    lines.append("## 逐项原语契约与安全红线")
    lines.append("")

    for name in ordered_names:
        spec = PRIMITIVE_SPECS[name]
        lines.append(f"### `{name}` ({spec['priority']})")
        lines.append("")
        lines.append(f"> {spec['summary']}")
        lines.append("")
        lines.append("**必填字段**：")
        for field_name, desc in spec["required_fields"].items():
            lines.append(f"- `{field_name}`: {desc}")

        if spec["optional_fields"]:
            lines.append("")
            lines.append("**可选字段**：")
            for field_name, desc in spec["optional_fields"].items():
                lines.append(f"- `{field_name}`: {desc}")

        if spec["whitelist"]:
            lines.append("")
            lines.append(
                "**白名单**：" + ", ".join(f"`{item}`" for item in spec["whitelist"])
            )

        lines.append("")
        lines.append("**安全红线 (Safety Invariants)**：")
        for inv in spec["safety_invariants"]:
            lines.append(f"- {inv}")

        lines.append("")
        lines.append(
            "**标准拦截码 (Rejection Reasons)**："
            + ", ".join(f"`{code}`" for code in spec["rejection_reasons"])
        )

        lines.append("")
        lines.append("**Lua / 执行器实现要点**：")
        for hint in spec["lua_implementation_hints"]:
            lines.append(f"- {hint}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
