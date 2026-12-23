"""Human-readable Chinese decision explainer & live spectator feed for DST-Buddy.

Pure, deterministic, zero-I/O, zero-network, zero-mutation module that turns
structured ``AdvisorHub.evaluate_turn(...)`` or
``ExtendedAdvisorHub.evaluate_extended_turn(...)`` outputs into concise,
natural, jargon-free Chinese explanations so spectating players immediately
understand WHY ``肥鱼`` / ``小克`` acted, paused, retreated, or switched tasks.

Core API:
- ``explain_turn(hub_result, *, slot=None, buddy_name=None, max_chars=120) -> dict``
- ``explain_team_snapshot(team_results, *, names=None, max_chars=120) -> dict``
- ``format_player_feed(explanation) -> str``
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

DEFAULT_MAX_CHARS: int = 120

VALID_CATEGORIES: tuple[str, ...] = (
    "manual",
    "charlie_darkness",
    "threat_evade",
    "boss_lure",
    "emergency_rescue",
    "medical_sanity",
    "thermal_crisis",
    "respawn_recovery",
    "harvest_farm",
    "rendezvous",
    "sanitation",
    "normal_routine",
)

VALID_SEVERITIES: tuple[str, ...] = ("critical", "warn", "info")

DEFAULT_SLOT_NAMES: dict[str, str] = {
    "buddy1": "肥鱼",
    "buddy2": "小克",
}

_SEVERITY_RANK: dict[str, int] = {
    "info": 0,
    "warn": 1,
    "critical": 2,
}

_SEASON_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
}

_ROLE_ZH: dict[str, str] = {
    "camp_manager": "营地管家",
    "forager": "外出采集",
}

_DIRECTION_ZH: dict[str, str] = {
    "north": "北",
    "south": "南",
    "east": "东",
    "west": "西",
    "northeast": "东北",
    "northwest": "西北",
    "southeast": "东南",
    "southwest": "西南",
}

_CHARACTER_ZH: dict[str, str] = {
    "wickerbottom": "薇克巴顿",
    "wendy": "温蒂",
    "wilson": "威尔逊",
}

_SUPPRESSED_MODULE_ZH: dict[str, str] = {
    "harvest": "农活",
    "rendezvous": "物资交接",
    "chatter": "闲聊",
}

_MEETING_KIND_ZH: dict[str, str] = {
    "camp_anchor": "营地",
    "camp": "营地",
    "portal": "出生门",
    "receiver": "队友位置",
    "midpoint": "安全中点",
    "safe_offset": "安全偏移点",
    "manager": "营地管家附近",
    "forager": "外勤队友附近",
}

_PREFAB_ZH: dict[str, str] = {
    # Enemies & bosses
    "spider": "蜘蛛",
    "spider_warrior": "蜘蛛战士",
    "spider_hider": "洞穴蜘蛛",
    "spider_spitter": "喷吐蜘蛛",
    "spiderden": "蜘蛛巢",
    "spiderden_2": "二级蜘蛛巢",
    "spiderden_3": "三级蜘蛛巢",
    "spiderqueen": "蜘蛛女王",
    "hound": "猎犬",
    "firehound": "火猎犬",
    "icehound": "冰猎犬",
    "houndmound": "猎犬丘",
    "tallbird": "高脚鸟",
    "tallbirdnest": "高脚鸟巢",
    "leif": "树精守卫",
    "leif_sparse": "树精守卫",
    "merm": "鱼人",
    "mermguard": "鱼人守卫",
    "mermhouse": "鱼人房",
    "walrus": "海象",
    "walrus_camp": "海象营地",
    "tentacle": "触手",
    "bee": "蜜蜂",
    "killerbee": "杀人蜂",
    "beehive": "蜂巢",
    "wasphive": "杀人蜂巢",
    "frog": "青蛙",
    "pigman": "猪人",
    "pigguard": "猪人守卫",
    "pighouse": "猪屋",
    "bishop": "发条主教",
    "knight": "发条骑士",
    "rook": "发条战车",
    "deerclops": "巨鹿",
    "bearger": "熊獾",
    "moose": "麋鹿鹅",
    "goose": "麋鹿鹅",
    "dragonfly": "龙蝇",
    "antlion": "蚁狮",
    "klaus": "克劳斯",
    # Light & fixtures
    "torch": "火把",
    "lantern": "提灯",
    "minerhat": "矿工帽",
    "firepit": "石头火坑",
    "campfire": "营火",
    "coldfirepit": "冷火坑",
    "coldfire": "冷营火",
    "endothermic_firepit": "冷火坑",
    "firesuppressor": "雪球发射器",
    "lightning_rod": "避雷针",
    "tent": "帐篷",
    "siestaleanhut": "午休棚",
    "cookpot": "烹饪锅",
    "icebox": "冰箱",
    "treasurechest": "储物箱",
    "meatrack": "晾肉架",
    "researchlab": "科学机器",
    "researchlab2": "炼金引擎",
    # Thermal & rain & combat gear
    "heatrock": "暖石",
    "winterhat": "冬帽",
    "beefalohat": "牛帽",
    "earmuffshat": "兔耳罩",
    "umbrella": "雨伞",
    "eyebrella": "眼球伞",
    "strawhat": "草帽",
    "rainhat": "雨帽",
    "raincoat": "雨衣",
    "icehat": "冰帽",
    "floralshirt": "花衬衫",
    "footballhat": "橄榄球头盔",
    "armorwood": "木甲",
    "armormarble": "大理石甲",
    "spear": "长矛",
    "hambat": "火腿棒",
    "tentaclespike": "触手尖刺",
    "tophat": "高礼帽",
    "garland": "花环",
    "flowerhat": "花环",
    "walrushat": "海象帽",
    # Medical & foods
    "bandage": "蜂蜜药膏",
    "healingsalve": "治疗药膏",
    "lifeinjector": "强心针",
    "pierogi": "饺子",
    "perogies": "饺子",
    "meatballs": "肉丸",
    "dragonpie": "火龙果派",
    "fishsticks": "鱼排",
    "trailmix": "什锦干果",
    "honeyham": "蜜汁火腿",
    "surfnturf": "海鲜牛排",
    "icecream": "冰淇淋",
    "watermelonicle": "西瓜冰",
    "jerky": "大肉干",
    "meat_dried": "大肉干",
    "smallmeat_dried": "小肉干",
    "cactus_meat_cooked": "烤仙人掌",
    "green_cap_cooked": "烤绿蘑菇",
    "cooked_green_cap": "烤绿蘑菇",
    "cookedgreen_cap": "烤绿蘑菇",
    "blue_cap_cooked": "烤蓝蘑菇",
    "blue_cap": "蓝蘑菇",
    "taffy": "太妃糖",
    "pumpkincookie": "南瓜饼",
    "butterflywings": "蝴蝶翅膀",
    "honey": "蜂蜜",
    "berries": "浆果",
    "berries_cooked": "烤浆果",
    "carrot": "胡萝卜",
    "carrot_cooked": "烤胡萝卜",
    "potato": "土豆",
    "potato_cooked": "烤土豆",
    "tomato": "番茄",
    "tomato_cooked": "烤番茄",
    "corn": "玉米",
    "pumpkin": "南瓜",
    "eggplant": "茄子",
    "watermelon": "西瓜",
    "dragonfruit": "火龙果",
    "meat": "大肉",
    "smallmeat": "小肉",
    "drumstick": "鸡腿",
    "froglegs": "蛙腿",
    "spoiled_food": "腐烂物",
    "rot": "腐烂物",
    # Tools & resources & seeds
    "axe": "斧头",
    "goldenaxe": "黄金斧头",
    "pickaxe": "鹤嘴锄",
    "goldenpickaxe": "黄金鹤嘴锄",
    "shovel": "铲子",
    "farm_hoe": "园艺锄",
    "wateringcan": "浇水壶",
    "cutgrass": "草",
    "twigs": "树枝",
    "log": "木头",
    "flint": "燧石",
    "rocks": "岩石",
    "goldnugget": "金块",
    "nitre": "硝石",
    "ice": "冰块",
    "gears": "齿轮",
    "petals": "花瓣",
    "charcoal": "木炭",
    "seeds": "普通种子",
    "carrot_seeds": "胡萝卜种子",
    "potato_seeds": "土豆种子",
    "tomato_seeds": "番茄种子",
    "corn_seeds": "玉米种子",
    "pumpkin_seeds": "南瓜种子",
    "dragonfruit_seeds": "火龙果种子",
    "watermelon_seeds": "西瓜种子",
}

_DEFER_REASON_ZH: dict[str, str] = {
    "hazard_zone": "阵亡点仍在危险冷却区内",
    "active_enemy": "阵亡点附近仍有敌对生物",
    "night_darkness": "当前天黑且缺少足够照明",
    "winter_without_warm_gear": "冬季缺少保暖装备",
    "summer_without_cool_gear": "夏季缺少防暑装备",
    "low_vitals": "自身生命或饱食状态偏低",
    "local_danger": "周围仍有威胁尚未解除",
}

_HARVEST_BLOCKED_ZH: dict[str, str] = {
    "winter_frozen_water_and_no_viable_seeds": "冬季水源结冰且缺少耐寒种子",
    "no_available_cookpot": "营地暂无空闲烹饪锅",
    "cookpot_busy": "烹饪锅正在使用中",
    "cookpot_unverified": "烹饪锅状态尚未核实",
    "season_transition_seed_guard": "临近换季，暂存不跨季种子避免浪费",
    "no_viable_seasonal_seeds": "当前缺少适合本季种植的种子",
    "seed_reserve_floor_reached": "已触及留种保护底线，保留下茬种源",
    "farm_cycle_stalled": "农田条件暂未就绪，等待补齐工具或种源",
}

_SECRET_RE = re.compile(
    r"(?:"
    r"sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{6,}"
    r"|gh[pousr]_[A-Za-z0-9_]{6,}"
    r"|github_pat_[A-Za-z0-9_]{8,}"
    r"|AIza[0-9A-Za-z_-]{8,}"
    r"|AKIA[0-9A-Z]{10,}"
    r"|xox[baprs]-[A-Za-z0-9-]{8,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{6,}"
    r"|(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret[_-]?key|client[_-]?secret|token|secret|password|passwd)\s*[:=]\s*['\"]?[^\s'\",;)}\]]+['\"]?"
    r")",
    re.IGNORECASE,
)

_TRACEBACK_RE = re.compile(
    r"(?:"
    r"Traceback\s*\(most recent call last\):[\s\S]*"
    r"|File\s+[\"'][^\"']+[\"']\s*,\s*line\s+\d+[^\n]*"
    r"|\b(?:ValueError|TypeError|KeyError|RuntimeError|AttributeError|IndexError|ZeroDivisionError|ImportError|OSError|AssertionError|Exception)\s*:[^\n]*"
    r")",
    re.IGNORECASE,
)

_JSON_BLOB_RE = re.compile(
    r"\{[^{}]*[\"'][A-Za-z0-9_]+[\"']\s*:[^{}]*\}|\[[^\[\]]*[\"'][A-Za-z0-9_]+[\"']\s*:[^\[\]]*\]"
)

_SNAKE_CODE_RE = re.compile(r"\b[a-z]+(?:_[a-z0-9]+){1,}\b")


# ---------------------------------------------------------------------------
# Pure Defensive Helpers (zero mutation)
# ---------------------------------------------------------------------------


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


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


def _sanitize_text(text: Any, *, strip_snake_jargon: bool = False) -> str:
    """Scrub secrets, tracebacks, raw JSON blobs, and noisy whitespace."""
    if not isinstance(text, str):
        return ""
    cleaned = _TRACEBACK_RE.sub("", text)
    cleaned = _SECRET_RE.sub("", cleaned)
    cleaned = _JSON_BLOB_RE.sub("", cleaned)
    if strip_snake_jargon:
        cleaned = _SNAKE_CODE_RE.sub("", cleaned)
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([，。；：、！？）】])", r"\1", cleaned)
    cleaned = re.sub(r"([（【])\s+", r"\1", cleaned)
    cleaned = cleaned.strip(" \t\r\n,;:")
    return cleaned


def _resolve_max_chars(max_chars: Any) -> int:
    if type(max_chars) is int and max_chars > 0:
        return max_chars
    if type(max_chars) is float and math.isfinite(max_chars) and max_chars >= 1.0:
        return int(max_chars)
    return DEFAULT_MAX_CHARS


def _truncate_zh(text: str, limit: int) -> str:
    """Truncate text cleanly so ``len(result) <= limit``."""
    safe_limit = _resolve_max_chars(limit)
    cleaned = _sanitize_text(text)
    if len(cleaned) <= safe_limit:
        return cleaned
    if safe_limit == 1:
        return cleaned[:1]
    cut = cleaned[: safe_limit - 1].rstrip(" ，。；：、（）()【】[]-—")
    if not cut:
        cut = cleaned[: safe_limit - 1]
    return cut + "…"


def _item_zh(prefab: Any, *, fallback: str = "物资") -> str:
    raw = _clean_str(prefab).lower()
    if not raw:
        return fallback
    if raw in _PREFAB_ZH:
        return _PREFAB_ZH[raw]
    if raw.endswith("_seeds"):
        crop = raw[: -len("_seeds")]
        crop_zh = _PREFAB_ZH.get(crop)
        if crop_zh:
            return f"{crop_zh}种子"
        return "作物种子"
    if raw.endswith("_cooked"):
        base = raw[: -len("_cooked")]
        base_zh = _PREFAB_ZH.get(base)
        if base_zh:
            return f"烤{base_zh}"
    for key, label in _PREFAB_ZH.items():
        if raw.startswith(key + "_"):
            return label
    return fallback


def _enemy_zh(prefab: Any) -> str:
    return _item_zh(prefab, fallback="敌对生物")


def _join_zh(items: list[str], sep: str = "、", last_sep: str = "与") -> str:
    clean = [x for x in items if x]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]}{last_sep}{clean[1]}"
    return f"{sep.join(clean[:-1])}{last_sep}{clean[-1]}"


def _dir_zh(direction: Any) -> str:
    key = _clean_str(direction).lower()
    return _DIRECTION_ZH.get(key, "")


def _pct_text(ratio: Any) -> str:
    if _valid_num(ratio):
        pct = max(0, min(100, int(round(float(ratio) * 100.0))))
        return f"{pct}%"
    return ""


def _resolve_slot_name(
    slot: str,
    explicit_name: Any = None,
    *,
    names_map: Mapping[str, str] | None = None,
    medical: dict[str, Any] | None = None,
    chatter_payload: dict[str, Any] | None = None,
) -> str:
    if isinstance(explicit_name, str):
        safe = _sanitize_text(explicit_name)
        if safe:
            return safe
    if isinstance(names_map, Mapping):
        mapped = names_map.get(slot)
        if isinstance(mapped, str):
            safe = _sanitize_text(mapped)
            if safe:
                return safe
    if slot in DEFAULT_SLOT_NAMES:
        return DEFAULT_SLOT_NAMES[slot]
    speaker = _sanitize_text(_as_dict(chatter_payload).get("speaker"))
    if speaker:
        return speaker
    char_key = _clean_str(_as_dict(medical).get("character")).lower()
    if char_key in _CHARACTER_ZH:
        return _CHARACTER_ZH[char_key]
    return "伙伴"


def _peer_name_for_slot(slot: str, names_map: Mapping[str, str] | None = None) -> str:
    if slot in DEFAULT_SLOT_NAMES:
        if isinstance(names_map, Mapping):
            mapped = _sanitize_text(names_map.get(slot))
            if mapped:
                return mapped
        return DEFAULT_SLOT_NAMES[slot]
    if isinstance(names_map, Mapping):
        mapped = _sanitize_text(names_map.get(slot))
        if mapped:
            return mapped
    return "队友"


def _unwrap_hub_result(hub_result: Any) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Return ``(core_dict, plugins_dict, is_extended)`` without mutating input."""
    if not isinstance(hub_result, dict):
        return {}, {}, False

    raw_core = hub_result.get("core")
    if isinstance(raw_core, dict) and (
        "modules" in raw_core or "directives" in raw_core or "plugins" in hub_result
    ):
        plugins = _as_dict(hub_result.get("plugins"))
        return raw_core, plugins, True

    return hub_result, _as_dict(hub_result.get("plugins")), False


# ---------------------------------------------------------------------------
# Signal Extraction & Suppressed Summary
# ---------------------------------------------------------------------------


def _build_suppressed_summary(
    *,
    category: str,
    directives: dict[str, Any],
    modules: dict[str, Any],
    plugins: dict[str, Any],
) -> str:
    suppressed_raw = [
        _clean_str(m).lower()
        for m in _as_list(directives.get("suppressed_modules"))
        if _clean_str(m)
    ]
    suppress_production = bool(directives.get("suppress_production"))
    medical = _as_dict(modules.get("medical"))
    sanitation = _as_dict(modules.get("sanitation"))
    respawn = _as_dict(plugins.get("respawn_recovery"))
    night = _as_dict(plugins.get("night_safety"))
    boss = _as_dict(plugins.get("boss_hound"))

    labels: list[str] = []
    for mod in suppressed_raw:
        zh = _SUPPRESSED_MODULE_ZH.get(mod)
        if zh and zh not in labels:
            labels.append(zh)

    respawn_stage = _clean_str(respawn.get("stage")).lower()
    if category == "respawn_recovery" and respawn_stage == "dead_waiting_revive":
        return "已暂停移动与生产，等待复活"

    if category == "respawn_recovery" and respawn_stage == "post_revive_stabilize":
        return "已暂缓捡包与生产，先稳住生存状态"

    if category == "charlie_darkness" and (
        bool(night.get("charlie_imminent"))
        or _clean_str(night.get("risk_level")).lower() == "critical"
    ):
        if labels:
            return f"已暂停{_join_zh(labels)}，优先恢复照明防查理"
        return "已暂停常规作业，优先恢复照明防查理"

    if category == "boss_lure" and bool(boss.get("must_leave_camp")):
        if labels:
            return f"已暂停{_join_zh(labels)}，先将威胁引离营地"
        return "已暂停营地常规作业，先将威胁引离营地"

    if labels:
        if suppress_production and "农活" not in labels and "物资交接" not in labels:
            labels.insert(0, "常规生产")
        return f"已暂停{_join_zh(labels)}"

    if suppress_production:
        return "已暂停常规生产作业"

    if bool(medical.get("pause_risky_work")):
        return "已暂停高危外出与战斗作业"

    blocked_crafts = _as_dict(sanitation.get("blocked_crafts"))
    if category == "sanitation" and blocked_crafts:
        return "已拦截重复制作冗余工具或火把"

    return ""


def _format_medical_action_zh(action: dict[str, Any]) -> str:
    kind = _clean_str(action.get("kind")).lower()
    prefab = action.get("prefab") or action.get("fixture")
    item_label = _item_zh(prefab, fallback="随身物品")
    if kind == "use_heal_item":
        return f"使用{item_label}回血"
    if kind == "eat_heal_food":
        return f"食用{item_label}回血"
    if kind == "eat_sanity_food":
        return f"食用{item_label}恢复理智"
    if kind == "equip_sanity_gear":
        return f"佩戴{item_label}稳定理智"
    if kind == "sleep_tent":
        return "回营地帐篷休息恢复"
    if kind == "gather_flowers_or_prototype":
        if _clean_str(prefab).lower() in ("flowerhat","garland"):
            return "用随身花瓣制作并佩戴花环"
        return "就近采花或解锁新科技恢复理智"
    return ""


def _collect_boss_reason(boss: dict[str, Any]) -> str:
    if not boss:
        return ""
    state = _clean_str(boss.get("event_state")).lower()
    active_threats = _as_dict(boss.get("active_threats"))
    bosses = [_enemy_zh(p) for p in _as_list(active_threats.get("bosses")) if _clean_str(p)]
    hounds = [_enemy_zh(p) for p in _as_list(active_threats.get("hounds")) if _clean_str(p)]
    fire_risk = bool(boss.get("fire_risk"))
    must_leave = bool(boss.get("must_leave_camp"))
    dir_zh = _dir_zh(boss.get("lure_direction"))

    if not (must_leave or fire_risk or state in ("boss_active", "boss_warning", "hound_active", "hound_warning")):
        return ""

    if bosses:
        who = _join_zh(bosses[:2])
    elif hounds:
        who = "火猎犬" if fire_risk else "猎犬群"
    elif "boss" in state:
        who = "季节巨兽"
    else:
        who = "猎犬群"

    dir_part = f"向{dir_zh}方" if dir_zh else ""
    if fire_risk:
        return f"同时存在{who}来袭与起火风险，需{dir_part}远离营地处理"
    if must_leave:
        return f"同时有{who}逼近营地，需{dir_part}引离营地避免拆家"
    return f"同时收到{who}来袭警报，需提前远离营地应对"


def _collect_thermal_context(
    winter: dict[str, Any],
    warm: dict[str, Any],
) -> dict[str, Any]:
    """Summarize active cold, heat, wildfire, or spring storm signals."""
    winter_thermal = _as_dict(winter.get("thermal_status"))
    winter_critical = bool(winter_thermal.get("needs_immediate_warmup"))
    winter_worst = _clean_str(winter_thermal.get("worst_tier")).lower()
    winter_seed_emergency = bool(
        _as_dict(winter.get("seed_policy")).get("any_emergency_seed_allowed")
    )

    warm_active = bool(warm and warm.get("active") is not False)
    summer = _as_dict(warm.get("summer_status")) if warm_active else {}
    wildfire = _as_dict(summer.get("wildfire_alert"))
    smoldering = bool(wildfire.get("smoldering_detected"))
    overheating = bool(summer.get("any_overheating"))
    heat_tier = _clean_str(summer.get("worst_heat_tier")).lower()

    spring = _as_dict(warm.get("spring_status")) if warm_active else {}
    wet_tier = _clean_str(spring.get("worst_moisture_tier")).lower()
    spring_hazards = _as_dict(spring.get("hazards"))
    spring_avoid = bool(spring_hazards.get("avoidance_required"))

    critical = bool(smoldering or overheating or winter_critical)
    warn = bool(
        (not critical)
        and (
            winter_worst == "caution"
            or winter_seed_emergency
            or heat_tier == "heat_caution"
            or wet_tier == "wet_critical"
            or spring_avoid
        )
    )
    return {
        "critical": critical,
        "warn": warn,
        "smoldering": smoldering,
        "wildfire": wildfire,
        "overheating": overheating,
        "summer": summer,
        "heat_tier": heat_tier,
        "winter_critical": winter_critical,
        "winter_worst": winter_worst,
        "winter_thermal": winter_thermal,
        "winter_seed_emergency": winter_seed_emergency,
        "spring": spring,
        "wet_tier": wet_tier,
        "spring_hazards": spring_hazards,
        "spring_avoid": spring_avoid,
    }


def _dedup_reasons(reasons: list[str], *, limit: int = 3) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in reasons:
        cleaned = _sanitize_text(raw, strip_snake_jargon=True)
        if not cleaned:
            continue
        if cleaned in seen:
            continue
        seen.add(cleaned)
        out.append(_truncate_zh(cleaned, 68))
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# Category Builders (clean, jargon-free Chinese)
# ---------------------------------------------------------------------------


def _explain_manual(
    manual_cmd: str,
    directives: dict[str, Any],
    modules: dict[str, Any],
    plugins: dict[str, Any],
) -> tuple[str, str, list[str]]:
    clean_cmd = _sanitize_text(manual_cmd)
    if clean_cmd:
        cmd_preview = _truncate_zh(clean_cmd, 42)
        headline = f"正在优先执行玩家指令：{cmd_preview}"
    else:
        headline = "正在优先执行玩家最新手动指令"

    reasons = ["玩家手动指令拥有最高优先级，已切换至指定任务"]

    night = _as_dict(plugins.get("night_safety"))
    boss = _as_dict(plugins.get("boss_hound"))
    threat = _as_dict(modules.get("threat"))
    emergency = bool(directives.get("emergency_mode"))

    if bool(night.get("charlie_imminent")) or _clean_str(night.get("risk_level")).lower() == "critical":
        reasons.append("当前处于暗夜无光高危状态，执行期间需同步注意照明")
        severity = "warn"
    elif bool(boss.get("must_leave_camp")) or _clean_str(threat.get("status")).lower() == "evade_now":
        reasons.append("附近仍有敌对威胁，执行指令时会自动保持避险警戒")
        severity = "warn"
    elif emergency:
        reasons.append("当前存在生存警报，完成后将自动回到安全恢复流程")
        severity = "warn"
    else:
        severity = "info"

    return severity, headline, reasons


def _explain_charlie_darkness(
    night: dict[str, Any],
    boss: dict[str, Any],
) -> tuple[str, str, list[str]]:
    risk = _clean_str(night.get("risk_level")).lower()
    charlie = bool(night.get("charlie_imminent"))
    is_cave = bool(night.get("is_cave"))
    env = "洞穴" if is_cave else "夜间"
    budget = _as_dict(night.get("light_budget"))
    carried_s = budget.get("carried_light_s")
    craftable = budget.get("craftable_torch_count")
    dist = night.get("distance_to_firepit")
    must_return = bool(night.get("must_return_to_firepit"))

    reasons: list[str] = []
    if charlie or risk == "critical":
        severity = "critical"
        if _valid_num(craftable) and int(craftable) > 0:
            headline = f"{env}陷入黑暗有查理袭击风险，正在紧急搓火把并点亮光源"
            reasons.append(f"{env}无有效光源，随身材料还可制作{int(craftable)}支火把保命")
        elif must_return and _valid_num(dist):
            headline = f"{env}无光且查理逼近，正在立刻冲回火坑求光保命"
            reasons.append(f"当前处于黑暗中，距最近火坑约{float(dist):.0f}米，必须先回到光圈内")
        else:
            headline = f"{env}陷入黑暗有查理袭击风险，正在立刻寻找火源保命"
            reasons.append(f"{env}缺少持续照明，查理随时可能发动攻击")
    else:
        severity = "warn"
        if must_return:
            headline = "天色将暗且随身光源吃紧，正在抓紧赶回火坑防入夜遇险"
            if _valid_num(dist):
                reasons.append(f"距营地火坑约{float(dist):.0f}米，须在彻底天黑前回到火光范围")
            else:
                reasons.append("黄昏余光不多，优先返回营地火坑避免途中陷入黑暗")
        else:
            headline = "随身照明余量不足，正在入夜前优先准备火把"
            if _valid_num(carried_s):
                reasons.append(f"当前随身照明仅剩约{int(round(float(carried_s)))}秒")

    assist = _as_dict(night.get("peer_light_assist"))
    if assist.get("available"):
        reasons.append("队友携带多余光源或材料，必要时可向队友靠拢借光")

    boss_note = _collect_boss_reason(boss)
    if boss_note:
        reasons.append(boss_note)

    return severity, headline, reasons


def _explain_boss_lure(
    boss: dict[str, Any],
) -> tuple[str, str, list[str]]:
    state = _clean_str(boss.get("event_state")).lower()
    active = _as_dict(boss.get("active_threats"))
    bosses = [_enemy_zh(p) for p in _as_list(active.get("bosses")) if _clean_str(p)]
    hounds = [_enemy_zh(p) for p in _as_list(active.get("hounds")) if _clean_str(p)]
    hound_count = active.get("hound_count")
    must_leave = bool(boss.get("must_leave_camp"))
    fire_risk = bool(boss.get("fire_risk"))
    dir_zh = _dir_zh(boss.get("lure_direction"))
    gear = _as_dict(boss.get("gear_readiness"))
    full_moon = _as_dict(boss.get("full_moon_info"))

    dir_part = f"向{dir_zh}方" if dir_zh else ""
    reasons: list[str] = []

    if state in ("boss_active", "boss_warning"):
        severity = "critical"
        who = _join_zh(bosses[:2]) if bosses else "季节巨兽"
        if must_leave:
            headline = f"{who}逼近营地，正在{dir_part}引离基地防止拆家"
            reasons.append(f"检测到{who}威胁且距离营地过近，必须拉离核心建筑区")
        else:
            headline = f"收到{who}来袭警报，正在营地外围保持距离并准备拉扯"
            reasons.append(f"发现{who}动向，避开营地设施在空旷处周旋更安全")
    elif state in ("hound_active", "hound_warning") or fire_risk:
        severity = "critical"
        cnt_txt = f"{int(hound_count)}只" if _valid_num(hound_count) and int(hound_count) > 0 else ""
        if fire_risk:
            headline = f"火猎犬来袭有纵火风险，正在{dir_part}远离营地处理"
            reasons.append("火猎犬阵亡会引燃周围建筑，严禁在基地或树林旁击杀")
        else:
            who = _join_zh(hounds[:2]) if hounds else "猎犬"
            headline = f"{cnt_txt}{who}正在来袭，正在{dir_part}撤出营地准备应对"
            reasons.append("已触发猎犬来袭警报，先拉开与营地的距离再周旋")
    elif state == "boss_window_prep":
        severity = "warn"
        expected = _enemy_zh(_as_dict(boss.get("boss_window_info")).get("expected_boss"))
        headline = f"临近{expected}刷新窗口，正在提前整备战斗装备并规划撤离路线"
        reasons.append(f"季节末期随时可能刷新{expected}，提前备战可避免营地受损")
    elif full_moon.get("is_full_moon") and full_moon.get("nearby_pig_risk"):
        severity = "warn"
        headline = "月圆之夜附近猪人可能变身疯猪，正在主动绕开猪屋"
        reasons.append("满月整夜自带照明无需怕黑，但靠近猪屋极易遭疯猪围攻")
    else:
        severity = "warn"
        headline = f"收到大型威胁警报，正在{dir_part}远离营地警戒"
        reasons.append("优先保全营地建筑与自身安全")

    rec_equip = [_item_zh(p, fallback="战斗装备") for p in _as_list(gear.get("recommended_equip")) if _clean_str(p)]
    if rec_equip:
        reasons.append(f"背包已有{_join_zh(rec_equip[:2])}，接敌前会先穿戴齐备")
    elif gear and not gear.get("combat_ready", True):
        reasons.append("当前护甲或武器未齐，以拉扯风筝脱险为主不硬拼")

    return severity, headline, reasons


def _explain_threat_evade(
    threat: dict[str, Any],
    directives: dict[str, Any],
) -> tuple[str, str, list[str]]:
    status = _clean_str(threat.get("status")).lower()
    is_thrashing = bool(threat.get("is_thrashing"))
    recent_cnt = threat.get("recent_interrupt_count")
    retreat_dir = _dir_zh(threat.get("retreat_direction"))
    avoid_zones = [z for z in _as_list(threat.get("avoid_zones")) if isinstance(z, dict)]
    vitals = _as_dict(threat.get("vitals_recheck"))
    radius_limit = directives.get("effective_forage_radius_limit")

    enemy_labels: list[str] = []
    cooldown_s: int | None = None
    for zone in avoid_zones[:2]:
        for p in _as_list(zone.get("enemy_prefabs")):
            label = _enemy_zh(p)
            if label not in enemy_labels:
                enemy_labels.append(label)
        if cooldown_s is None and _valid_num(zone.get("expires_in_s")):
            cooldown_s = max(1, int(round(float(zone["expires_in_s"]))))

    enemy_text = _join_zh(enemy_labels[:2]) if enemy_labels else "敌对生物"
    dir_part = f"向{retreat_dir}撤离" if retreat_dir else "拉开距离"
    reasons: list[str] = []

    if status == "evade_now":
        severity = "critical"
        headline = f"附近遭遇{enemy_text}威胁，正在紧急{dir_part}并避开危险区"
        reasons.append(f"周围存在逼近的{enemy_text}，优先脱险保命")
        if is_thrashing and _valid_num(recent_cnt):
            reasons.append(f"45秒内已连续遇袭中断{int(recent_cnt)}次，改走安全方向避免反复撞怪")
        elif cooldown_s is not None:
            reasons.append(f"该片区已标记为高危避让区（冷却约{cooldown_s}秒）")
    elif status == "thrash_cooldown":
        severity = "warn"
        headline = f"正在撤离并冷却高危区，改换安全方向避开{enemy_text}"
        if is_thrashing and _valid_num(recent_cnt) and int(recent_cnt) >= 2:
            reasons.append(f"45秒内在同一区域连续遇敌{int(recent_cnt)}次，暂停原方向采集防循环受击")
        else:
            reasons.append(f"当前身处{enemy_text}高危冷却区，正在绕行切换作业路线")
        if retreat_dir:
            reasons.append(f"建议先向{retreat_dir}方向撤出危险范围")
        elif cooldown_s is not None:
            reasons.append(f"高危区冷却剩余约{cooldown_s}秒，冷却结束前不折返")
    else:
        severity = "warn"
        needs: list[str] = []
        if vitals.get("needs_light"):
            needs.append("补照明")
        if vitals.get("needs_heal"):
            needs.append("回血")
            severity = "critical"
        if vitals.get("needs_warmth"):
            needs.append("回温")
        if vitals.get("needs_cooling"):
            needs.append("降温")
        if vitals.get("needs_food"):
            needs.append("进食")
        if vitals.get("needs_sanity"):
            needs.append("回理智")
        need_txt = _join_zh(needs[:3]) if needs else "稳住自身状态"
        headline = f"刚从危险中脱身，正在先{need_txt}再恢复原有工作"
        reasons.append("脱险后需先复查生命、饱食与理智，避免带伤重返高危区")

    if _valid_num(radius_limit) and len(reasons) < 3:
        reasons.append(f"当前外出活动半径已临时收紧至{int(radius_limit)}格以内")

    return severity, headline, reasons


def _explain_emergency_rescue(
    rendezvous: dict[str, Any],
    slot: str,
    names_map: Mapping[str, str] | None = None,
) -> tuple[str, str, list[str]]:
    em_type = _clean_str(rendezvous.get("emergency_type")).lower()
    mover = _clean_str(rendezvous.get("mover_slot"))
    receiver = _clean_str(rendezvous.get("receiver_slot"))
    deliverables = _as_dict(rendezvous.get("deliverables"))
    meeting = _as_dict(rendezvous.get("meeting_point"))
    mode = _clean_str(rendezvous.get("mode")).lower()

    item_parts = [
        f"{_item_zh(k)}×{int(v)}"
        for k, v in sorted(deliverables.items())
        if _valid_num(v) and int(v) > 0
    ]
    items_txt = _join_zh(item_parts[:2]) if item_parts else ("应急口粮" if em_type == "starvation" else "应急照明")
    point_zh = _MEETING_KIND_ZH.get(_clean_str(meeting.get("kind")).lower(), "安全会合点")

    mover_name = _peer_name_for_slot(mover, names_map) if mover else "队友"
    recv_name = _peer_name_for_slot(receiver, names_map) if receiver else "队友"

    if mode == "defer_hazardous_handoff":
        kind_label = "断粮急救" if em_type == "starvation" else "夜间照明急救"
        headline = f"{kind_label}主会合点处于危险区，正在改往安全点汇合"
        reasons = [
            f"原定会合点附近存在威胁，先向{point_zh}靠拢避免送援途中遇险",
            "安全区就位后会立刻完成应急交接",
        ]
        return "critical", headline, reasons

    if em_type == "starvation":
        if mover == slot:
            headline = f"{recv_name}断粮告急，正在紧急携带{items_txt}前往驰援"
            reasons = [
                f"{recv_name}饱食度已跌破危急线且随身无粮，已优先中断常规任务送粮",
                f"约定在{point_zh}完成交接，同时会为自己保留应急底粮",
            ]
        elif receiver == slot:
            headline = f"饱食度告急且随身缺粮，正在向{point_zh}靠拢等待{mover_name}送粮"
            reasons = [
                f"{mover_name}正携带{items_txt}赶来支援，先靠拢会合避免饿倒",
                "拿到口粮恢复安全饱食后再继续原本工作",
            ]
        else:
            headline = f"队内触发断粮急救，{mover_name}正携{items_txt}驰援{recv_name}"
            reasons = [f"双方已约定前往{point_zh}完成紧急口粮交接"]
    else:
        if mover == slot:
            headline = f"{recv_name}夜间缺光告急，正在紧急携带{items_txt}赶去照明支援"
            reasons = [
                f"{recv_name}处于夜间暗处风险中，优先送去备用火源",
                f"正前往{point_zh}交接并保留自身照明安全",
            ]
        elif receiver == slot:
            headline = f"夜间缺光告急，正在靠拢{point_zh}等待{mover_name}送来光源"
            reasons = [f"{mover_name}正携带{items_txt}前来驰援，避免在黑暗中遇险"]
        else:
            headline = f"队内触发夜间照明急救，{mover_name}正携{items_txt}驰援{recv_name}"
            reasons = [f"双方已约定在{point_zh}完成应急照明交接"]

    return "critical", headline, reasons


def _explain_medical_sanity(
    medical: dict[str, Any],
) -> tuple[str, str, list[str]]:
    health_tier = _clean_str(medical.get("health_tier")).lower()
    sanity_tier = _clean_str(medical.get("sanity_tier")).lower()
    h_pct = _pct_text(medical.get("health_ratio"))
    s_pct = _pct_text(medical.get("sanity_ratio"))
    insomniac = bool(medical.get("insomniac"))
    char_key = _clean_str(medical.get("character")).lower()
    char_zh = _CHARACTER_ZH.get(char_key, "")
    actions = [a for a in _as_list(medical.get("recommended_actions")) if isinstance(a, dict)]
    peer_assist = _as_dict(medical.get("peer_assist"))
    blocked = _sanitize_text(medical.get("blocked"), strip_snake_jargon=True)

    is_critical = bool(
        medical.get("pause_risky_work")
        or health_tier == "critical"
        or sanity_tier == "shadow_danger"
    )
    severity = "critical" if is_critical else "warn"

    top_action_txt = _format_medical_action_zh(actions[0]) if actions else ""
    reasons: list[str] = []

    if health_tier == "critical" and sanity_tier == "shadow_danger":
        headline = "生命危急且理智过低，正在暂停高危工作优先自救"
        reasons.append(f"当前生命{h_pct or '偏低'}、理智{s_pct or '偏低'}，同时面临阵亡与影怪威胁")
    elif health_tier == "critical":
        if top_action_txt:
            headline = f"血量危急，正在优先{top_action_txt}保命"
        else:
            headline = "血量危急且随身缺少疗伤物，正在撤回安全营地求助"
        reasons.append(f"当前生命值仅剩{h_pct or '危险水平'}，已暂停高危作业避免倒下")
    elif sanity_tier == "shadow_danger":
        if top_action_txt:
            headline = f"理智过低有影怪风险，正在优先{top_action_txt}"
        else:
            headline = "理智过低有影怪袭击风险，正在优先恢复理智"
        reasons.append(f"当前理智仅剩{s_pct or '危险水平'}，继续作业易刷新影怪攻击")
    elif health_tier == "wounded":
        headline = f"身上有伤，正在顺手{top_action_txt or '补充血量'}保持稳健"
        reasons.append(f"当前生命值{h_pct or '偏低'}，提前补血可降低遇险风险")
    else:
        headline = f"理智偏低，正在先{top_action_txt or '调整状态恢复理智'}"
        reasons.append(f"当前理智{s_pct or '偏低'}，提前回理智可避免跌入影怪危险线")

    if insomniac and (sanity_tier in ("shadow_danger", "caution") or health_tier in ("critical", "wounded")):
        who = char_zh or "该角色"
        reasons.append(f"{who}有失眠特性不能进帐篷睡觉，改用安全食物、头饰或采花恢复")
    elif top_action_txt and top_action_txt not in headline:
        reasons.append(f"当前首选方案：{top_action_txt}")

    if peer_assist.get("needed"):
        assist_items = [
            _item_zh(_as_dict(i).get("prefab"), fallback="补给")
            for i in _as_list(peer_assist.get("items"))[:2]
            if isinstance(i, dict)
        ]
        if assist_items:
            reasons.append(f"随身补给不足，已向队友请求{_join_zh(assist_items)}支援")
        else:
            reasons.append("随身补给不足，正在等待队友医疗支援")
    elif blocked and health_tier == "critical":
        reasons.append("随身暂无安全疗伤物品，先撤回营地避险")

    return severity, headline, reasons


def _explain_thermal_crisis(
    thermal: dict[str, Any],
    directives: dict[str, Any],
) -> tuple[str, str, list[str]]:
    radius_limit = directives.get("effective_forage_radius_limit")
    reasons: list[str] = []

    if thermal["smoldering"]:
        severity = "critical"
        headline = "营地附近出现冒烟自燃火情，正在立即扑灭保护基地"
        reasons.append("夏季高温引发设施冒烟，必须第一时间使用雪球或冰块灭火")
        if _as_dict(thermal["wildfire"]).get("firesuppressor_missing"):
            reasons.append("营地尚缺雪球发射器，灭火后需保持近营地巡视")
        return severity, headline, reasons

    if thermal["overheating"]:
        severity = "critical"
        summer = thermal["summer"]
        infra = _as_dict(summer.get("cooling_infrastructure"))
        if infra.get("has_coldfirepit"):
            headline = "夏季体温过高中暑，正在停止远行返回冷火坑降温"
        else:
            headline = "夏季体温过高中暑，正在停止远行并立刻就近降温避暑"
        reasons.append("体温已达中暑危急线，强行外出会持续掉血")
        if _valid_num(radius_limit):
            reasons.append(f"外出活动半径已收紧至{int(radius_limit)}格以内，待降温后再行动")
        else:
            reasons.append("优先借助冷火坑、冰镇暖石或防暑装备将体温降回安全线")
        return severity, headline, reasons

    if thermal["winter_critical"]:
        severity = "critical"
        headline = "冬季体温过低濒临冻伤，正在立即返回火坑烤火回温"
        reasons.append("体温已跌破严寒警戒线，必须先靠近火源避免冻伤掉血")
        if _valid_num(radius_limit):
            reasons.append(f"外出半径已临时收紧至{int(radius_limit)}格，待回暖后再恢复作业")
        return severity, headline, reasons

    # Non-critical seasonal weather / thermal warnings
    severity = "warn"
    if thermal["spring_avoid"]:
        sh = thermal["spring_hazards"]
        if sh.get("frog_rain_alert"):
            headline = "春季遭遇青蛙雨威胁，正在主动绕行并退回营地安全区"
            reasons.append("野外青蛙群聚集，硬闯极易被围攻掉装备")
        else:
            headline = "春季野外发现大型季节威胁，正在绕行避战"
            reasons.append("待威胁离开视野或天气转稳后再恢复外围采集")
    elif thermal["wet_tier"] == "wet_critical":
        headline = "春季潮湿度过高，正在靠近火源烘干并补齐防雨装备"
        reasons.append("全身湿透会导致工具脱手、降温与持续掉理智")
    elif thermal["heat_tier"] == "heat_caution":
        headline = "夏季白天气温偏高，正在收缩活动范围并准备降温手段"
        reasons.append("高温时段优先近营地活动，长途采集安排在黄昏或夜间")
    elif thermal["winter_seed_emergency"]:
        headline = "冬季口粮告急触发应急策略，正在优先补粮并守住体温"
        reasons.append("仅在断粮红线启用普通种子救急，仍会严格保护留种")
    else:
        headline = "冬季气温偏低，正在控制外出距离并注意及时回火坑取暖"
        reasons.append("提前回温可防止远行途中突然冻伤")

    if _valid_num(radius_limit) and len(reasons) < 3:
        reasons.append(f"当前外出范围控制在{int(radius_limit)}格以内")

    return severity, headline, reasons


def _explain_respawn_recovery(
    respawn: dict[str, Any],
    *,
    fallback_dead: bool = False,
) -> tuple[str, str, list[str]]:
    stage = _clean_str(respawn.get("stage")).lower()
    if not stage and fallback_dead:
        stage = "dead_waiting_revive"

    reasons: list[str] = []
    if stage == "dead_waiting_revive":
        severity = "critical"
        headline = "角色当前已阵亡，正在等待按世界规则复活"
        enemies = [_enemy_zh(p) for p in _as_list(respawn.get("last_death_enemies")) if _clean_str(p)]
        if enemies:
            reasons.append(f"阵亡前曾遭遇{_join_zh(enemies[:2])}，复活后将先稳住状态再考虑捡包")
        else:
            reasons.append("阵亡期间暂停一切生产与移动，复活后会自动核查随身状态")
        return severity, headline, reasons

    if stage == "post_revive_stabilize":
        severity = "critical"
        needs: list[str] = []
        if respawn.get("need_immediate_light"):
            needs.append("补照明")
        if respawn.get("need_immediate_thermal"):
            issue = _clean_str(_as_dict(respawn.get("checks")).get("thermal_issue")).lower()
            needs.append("降温" if issue == "overheating" else "回温")
        if respawn.get("need_immediate_food_or_heal"):
            needs.append("补血进食")
        need_txt = _join_zh(needs) if needs else "核查随身补给与三值"
        headline = f"刚刚复活处于裸装状态，正在先{need_txt}止损"
        reasons.append("刚复活时装备尚未取回，必须先保命稳住基础状态再决定是否捡包")
        if respawn.get("has_health_penalty"):
            reasons.append("生命上限受损，状态稳定后可用强心针恢复")
        return severity, headline, reasons

    if stage == "corpse_run_ready":
        severity = "warn"
        dir_zh = _dir_zh(respawn.get("direction"))
        dist = respawn.get("distance")
        dir_part = f"向{dir_zh}" if dir_zh else ""
        dist_part = f"（约{float(dist):.0f}米）" if _valid_num(dist) else ""
        headline = f"复活后状态已稳住，正在{dir_part}前往阵亡点取回掉落背包{dist_part}"
        reasons.append("照明、体温与周边环境均已确认安全，可安全跑尸取包")
        return severity, headline, reasons

    if stage == "corpse_run_deferred":
        severity = "warn"
        defer_key = _clean_str(respawn.get("defer_reason")).lower()
        defer_zh = _DEFER_REASON_ZH.get(defer_key, "阵亡点当前条件尚不安全")
        headline = f"暂缓前往阵亡点捡包：{defer_zh}"
        reasons.append(f"避免盲目冲回死亡点导致二次阵亡（{defer_zh}）")
        peer_rescue = _as_dict(respawn.get("peer_rescue"))
        if peer_rescue:
            reasons.append("已发出队友驰援信号，待安全或补齐装备后再取包")
        return severity, headline, reasons

    return "info", "已完成复活恢复并确认状态安全，正在重回日常节奏", ["基础生存状态已核实正常"]


def _explain_rendezvous(
    rendezvous: dict[str, Any],
    slot: str,
    names_map: Mapping[str, str] | None = None,
) -> tuple[str, str, list[str]]:
    mode = _clean_str(rendezvous.get("mode")).lower()
    mover = _clean_str(rendezvous.get("mover_slot"))
    receiver = _clean_str(rendezvous.get("receiver_slot"))
    deliverables = _as_dict(rendezvous.get("deliverables"))
    meeting = _as_dict(rendezvous.get("meeting_point"))

    point_zh = _MEETING_KIND_ZH.get(_clean_str(meeting.get("kind")).lower(), "会合点")
    mover_name = _peer_name_for_slot(mover, names_map) if mover else "队友"
    recv_name = _peer_name_for_slot(receiver, names_map) if receiver else "队友"
    item_parts = [
        f"{_item_zh(k)}×{int(v)}"
        for k, v in sorted(deliverables.items())
        if _valid_num(v) and int(v) > 0
    ]
    items_txt = _join_zh(item_parts[:2]) if item_parts else "一批物资"

    if mode == "defer_hazardous_handoff":
        headline = "主会合点位于危险区内，已暂缓物资交接"
        reasons = [
            f"原交接点附近存在高危威胁，已改选{point_zh}待危险解除后再交接"
        ]
        return "warn", headline, reasons

    if mode == "material_handoff":
        if mover == slot:
            headline = f"正在携{items_txt}返回{point_zh}交接给{recv_name}"
            reasons = [f"采集物资已攒够批量，统一带回{point_zh}提高双人协作效率"]
        elif receiver == slot:
            headline = f"正在{point_zh}等待{mover_name}送回{items_txt}"
            reasons = [f"双方已约定在{point_zh}完成物资交接并及时入库"]
        else:
            headline = f"正在安排双人在{point_zh}交接{items_txt}"
            reasons = ["按家庭分工同步营地急需物资"]
        return "info", headline, reasons

    return "info", "暂无交接任务", []


def _explain_harvest_farm(harvest: dict[str, Any]) -> tuple[str, str, list[str]]:
    stage = _clean_str(harvest.get("stage")).lower()
    cook_plan = _as_dict(harvest.get("cook_plan"))
    seed_plan = _as_dict(harvest.get("seed_plan"))
    care = _as_dict(harvest.get("care"))
    reason_key = _clean_str(harvest.get("reason")).lower()
    reasons: list[str] = []

    if stage in ("harvest_ready", "harvest_now"):
        headline = "农田作物已成熟，正在优先采收口粮与种子"
        reasons.append("及时采收可避免作物过熟腐坏，并衔接下一轮做饭与复种")
        return "info", headline, reasons

    if stage == "cook_harvest":
        dish = _item_zh(cook_plan.get("recipe_hint"), fallback="热菜")
        ings = [_item_zh(p) for p in _as_list(cook_plan.get("ingredients"))[:3] if _clean_str(p)]
        headline = f"已采收自种作物，正在下锅烹制{dish}"
        if ings:
            reasons.append(f"使用随身自种食材（{_join_zh(ings)}）转化为高性价比热食")
        else:
            reasons.append("优先将新鲜采收作物做成热食提升团队饱食保障")
        return "info", headline, reasons

    if stage in ("seed_save", "save_seeds"):
        headline = "正在整理农田种子，将余种安全存入种子箱"
        reasons.append("把多余或跨季种子妥善入箱，腾出背包空间并防止流失")
        return "info", headline, reasons

    if stage in ("replant_next", "replant"):
        recs = _as_list(seed_plan.get("recommended_sow"))
        top_seed = _item_zh(_as_dict(recs[0]).get("seed"), fallback="当季种子") if recs else "当季种子"
        headline = f"田地已有空坑，正在补种{top_seed}衔接下一轮收成"
        if seed_plan.get("total_viable") is not None and seed_plan.get("reserve_floor") is not None:
            reasons.append(
                f"当前当季可用种子{int(seed_plan['total_viable'])}粒（留种底线{int(seed_plan['reserve_floor'])}粒），可放心补种"
            )
        else:
            reasons.append("优先挑选肥力均衡且适应本季的种子，维持农田持续稳产")
        return "info", headline, reasons

    if stage == "blocked":
        detail = _HARVEST_BLOCKED_ZH.get(reason_key, "当前种源或农田条件暂未就绪")
        headline = f"农活暂时受阻：{detail}"
        reasons.append("待补齐当季种子、空锅或合适季节条件后会自动恢复耕作")
        return "warn", headline, reasons

    # wait_growth with active care action
    care_bits: list[str] = []
    if care.get("untended"):
        care_bits.append("与作物对话照料")
    if care.get("dry") and not care.get("water_blocked"):
        care_bits.append("补水")
    if care.get("weeds_or_rot"):
        care_bits.append("清理杂草")
    care_txt = _join_zh(care_bits[:2]) if care_bits else "照料作物"
    headline = f"农田作物正在生长中，正在顺手{care_txt}"
    reasons.append("保持作物健康与水分充足，有助于稳定产出更多种子与食材")
    return "info", headline, reasons


def _explain_sanitation(sanitation: dict[str, Any]) -> tuple[str, str, list[str]]:
    pressure = _clean_str(sanitation.get("inventory_pressure")).lower()
    bloat = [b for b in _as_list(sanitation.get("bloat_items")) if isinstance(b, dict)]
    spoilage = _as_dict(sanitation.get("spoilage"))
    eat_now = [x for x in _as_list(spoilage.get("eat_or_cook_now")) if isinstance(x, dict)]
    cleanup = [a for a in _as_list(sanitation.get("cleanup_actions")) if isinstance(a, dict)]
    reasons: list[str] = []

    if eat_now:
        items = [_item_zh(x.get("prefab"), fallback="食材") for x in eat_now[:2]]
        headline = f"随身{_join_zh(items)}即将变质，正在优先吃掉或下锅避免浪费"
        reasons.append("优先消化低新鲜度食材，保住团队口粮产出")
        severity = "warn"
    elif pressure == "full":
        headline = "背包已经装满，正在优先整理清包并把多余物资存箱"
        reasons.append("背包无剩余空位，继续采集容易漏掉关键物品")
        severity = "warn"
    elif bloat:
        items = [_item_zh(x.get("prefab"), fallback="工具") for x in bloat[:2]]
        headline = f"身上{_join_zh(items)}数量冗余，正在整理背包并停止重复制作"
        reasons.append("已拦截多余工具和火把的重复制作，避免白白占格")
        severity = "info"
    elif pressure == "tight":
        headline = "背包空位紧张，正在顺手把盈余物资放回储物箱"
        free_slots = sanitation.get("free_slots")
        if _valid_num(free_slots):
            reasons.append(f"当前仅剩{int(free_slots)}个空位，提前整理方便后续搜集")
        else:
            reasons.append("提前整理背包空间，避免外出时满包卡顿")
        severity = "info"
    else:
        headline = "正在整理背包并把多余物资归置到营地储物箱"
        severity = "info"

    if cleanup:
        dep_items = [_item_zh(a.get("prefab")) for a in cleanup[:2] if _clean_str(a.get("prefab"))]
        if dep_items:
            reasons.append(f"准备安全存入{_join_zh(dep_items)}，同时保留随身应急底线")

    return severity, headline, reasons


def _explain_normal_routine(
    *,
    season: str | None,
    role: str,
    modules: dict[str, Any],
    plugins: dict[str, Any],
    chatter_payload: dict[str, Any] | None,
) -> tuple[str, str, list[str]]:
    season_zh = _SEASON_ZH.get(_clean_str(season).lower(), "")
    prefix = f"{season_zh}天气平稳，" if season_zh else "当前环境安全，"

    harvest = _as_dict(modules.get("harvest"))
    harvest_stage = _clean_str(harvest.get("stage")).lower()

    if role == "forager":
        headline = f"{prefix}正在营地外围稳步采集与补给"
        reasons = ["周边无明显威胁，生命、饱食与理智状态均处于安全区间"]
    elif harvest_stage == "wait_growth":
        headline = f"{prefix}营地运转正常，农田作物正在安稳生长"
        reasons = ["当前无安全警报，正按节奏维持营地日常运转"]
    else:
        headline = f"{prefix}正在营地按计划整理补给与日常建设"
        reasons = ["周边无明显威胁，生命、饱食与理智状态均处于安全区间"]

    # Surface one helpful non-urgent specialist note if available (e.g. fuel or recipe).
    fuel = _as_dict(plugins.get("fuel_manager"))
    if fuel.get("refuel_actions") or fuel.get("equipment_refuels"):
        reasons.append("顺手留意营地火坑与照明燃料余量，保持稳定续航")
    elif isinstance(chatter_payload, dict) and _clean_str(chatter_payload.get("milestone")):
        reasons.append("刚刚达成一项阶段进展，团队节奏良好")

    return "info", headline, reasons


# ---------------------------------------------------------------------------
# Core Public API
# ---------------------------------------------------------------------------


def explain_turn(
    hub_result: Any,
    *,
    slot: str | None = None,
    buddy_name: str | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Explain one ``AdvisorHub`` or ``ExtendedAdvisorHub`` turn in plain Chinese.

    Parameters
    ----------
    hub_result:
        Output dict from ``AdvisorHub.evaluate_turn(...)`` or
        ``ExtendedAdvisorHub.evaluate_extended_turn(...)``. Malformed inputs
        degrade gracefully without raising.
    slot:
        Optional slot override (e.g. ``"buddy1"`` / ``"buddy2"``).
    buddy_name:
        Optional display name override (e.g. ``"肥鱼"`` / ``"小克"``).
    max_chars:
        Maximum length of the returned ``headline`` string (default 120).

    Returns
    -------
    dict
        Pure, jargon-free explanation dict with keys:
        ``slot``, ``buddy_name``, ``category``, ``severity``, ``headline``,
        ``reasons``, ``suppressed_summary``, ``season``, ``role``,
        ``emergency_mode``, ``is_extended``.
    """
    cap = _resolve_max_chars(max_chars)
    core, plugins, is_extended = _unwrap_hub_result(hub_result)

    raw_slot = (
        _clean_str(slot)
        or _clean_str(core.get("slot"))
        or (_clean_str(hub_result.get("slot")) if isinstance(hub_result, dict) else "")
        or "unknown"
    )
    safe_slot = _sanitize_text(raw_slot) or "unknown"

    role = _clean_str(core.get("role"), default="camp_manager").lower()
    season_raw = core.get("season")
    season = _clean_str(season_raw).lower() if isinstance(season_raw, str) and season_raw.strip() else None

    directives = _as_dict(core.get("directives"))
    modules = _as_dict(core.get("modules"))
    chatter_payload = core.get("chatter_payload")
    if not isinstance(chatter_payload, dict):
        chatter_payload = directives.get("chatter_payload") if isinstance(directives.get("chatter_payload"), dict) else None

    threat = _as_dict(modules.get("threat"))
    medical = _as_dict(modules.get("medical"))
    winter = _as_dict(modules.get("winter"))
    warm = _as_dict(modules.get("warm"))
    sanitation = _as_dict(modules.get("sanitation"))
    rendezvous = _as_dict(modules.get("rendezvous"))
    harvest = _as_dict(modules.get("harvest"))

    night = _as_dict(plugins.get("night_safety"))
    boss = _as_dict(plugins.get("boss_hound"))
    respawn = _as_dict(plugins.get("respawn_recovery"))

    resolved_name = _resolve_slot_name(
        safe_slot,
        explicit_name=buddy_name,
        medical=medical,
        chatter_payload=chatter_payload,
    )

    # Extract causal flags for deterministic priority arbitration.
    manual_cmd = _clean_str(directives.get("manual_command"))

    night_risk = _clean_str(night.get("risk_level")).lower()
    charlie_critical = bool(night.get("charlie_imminent")) or night_risk == "critical"
    charlie_urgent = (not charlie_critical) and (
        night_risk == "urgent" or bool(night.get("must_return_to_firepit"))
    )

    respawn_stage = _clean_str(respawn.get("stage")).lower()
    vitals_recheck = _as_dict(threat.get("vitals_recheck"))
    core_dead = bool(
        vitals_recheck.get("is_dead")
        or _clean_str(medical.get("health_tier")).lower() == "dead"
    )
    respawn_critical = respawn_stage in ("dead_waiting_revive", "post_revive_stabilize") or core_dead
    respawn_corpse = respawn_stage in ("corpse_run_ready", "corpse_run_deferred")

    boss_state = _clean_str(boss.get("event_state")).lower()
    boss_critical = bool(
        boss.get("must_leave_camp")
        or boss.get("fire_risk")
        or boss_state in ("boss_active", "boss_warning", "hound_active", "hound_warning")
    )
    boss_warn = (not boss_critical) and (
        boss_state == "boss_window_prep"
        or (
            bool(_as_dict(boss.get("full_moon_info")).get("is_full_moon"))
            and bool(_as_dict(boss.get("full_moon_info")).get("nearby_pig_risk"))
        )
    )

    threat_status = _clean_str(threat.get("status"), default="clear").lower()
    threat_active = threat_status in ("evade_now", "thrash_cooldown", "post_escape_recheck")

    rendezvous_mode = _clean_str(rendezvous.get("mode")).lower()
    rendezvous_emergency = rendezvous_mode == "emergency_rescue" or (
        rendezvous_mode == "defer_hazardous_handoff" and bool(_clean_str(rendezvous.get("emergency_type")))
    )

    health_tier = _clean_str(medical.get("health_tier")).lower()
    sanity_tier = _clean_str(medical.get("sanity_tier")).lower()
    medical_critical = bool(
        medical.get("pause_risky_work")
        or health_tier == "critical"
        or sanity_tier == "shadow_danger"
    )
    medical_warn = (not medical_critical) and (
        health_tier == "wounded" or sanity_tier == "caution"
    )

    thermal = _collect_thermal_context(winter, warm)

    suppressed_set = {
        _clean_str(m).lower() for m in _as_list(directives.get("suppressed_modules"))
    }
    suppress_production = bool(directives.get("suppress_production"))

    rendezvous_active = (
        (rendezvous_mode == "material_handoff" and "rendezvous" not in suppressed_set)
        or rendezvous_mode == "defer_hazardous_handoff"
    )

    harvest_stage = _clean_str(harvest.get("stage")).lower()
    harvest_active = (
        bool(harvest_stage)
        and harvest_stage not in ("inactive", "paused_for_safety")
        and (not suppress_production)
        and ("harvest" not in suppressed_set)
        and (
            harvest_stage
            in (
                "harvest_ready",
                "harvest_now",
                "cook_harvest",
                "seed_save",
                "save_seeds",
                "replant_next",
                "replant",
                "blocked",
            )
            or (harvest_stage == "wait_growth" and bool(harvest.get("recommended_action")))
        )
    )

    sanitation_active = bool(
        _clean_str(sanitation.get("inventory_pressure")).lower() in ("tight", "full")
        or _as_list(sanitation.get("bloat_items"))
        or _as_list(_as_dict(sanitation.get("spoilage")).get("eat_or_cook_now"))
        or _as_list(sanitation.get("cleanup_actions"))
    )

    # Priority arbitration for the single #1 causal category.
    if manual_cmd:
        category = "manual"
        severity, headline, reasons = _explain_manual(manual_cmd, directives, modules, plugins)
    elif respawn_stage == "dead_waiting_revive" or core_dead:
        category = "respawn_recovery"
        severity, headline, reasons = _explain_respawn_recovery(respawn, fallback_dead=core_dead)
    elif charlie_critical:
        category = "charlie_darkness"
        severity, headline, reasons = _explain_charlie_darkness(night, boss)
    elif boss_critical:
        category = "boss_lure"
        severity, headline, reasons = _explain_boss_lure(boss)
    elif threat_active:
        category = "threat_evade"
        severity, headline, reasons = _explain_threat_evade(threat, directives)
    elif respawn_critical:
        category = "respawn_recovery"
        severity, headline, reasons = _explain_respawn_recovery(respawn)
    elif rendezvous_emergency:
        category = "emergency_rescue"
        severity, headline, reasons = _explain_emergency_rescue(rendezvous, safe_slot)
    elif medical_critical:
        category = "medical_sanity"
        severity, headline, reasons = _explain_medical_sanity(medical)
    elif thermal["critical"]:
        category = "thermal_crisis"
        severity, headline, reasons = _explain_thermal_crisis(thermal, directives)
    elif charlie_urgent:
        category = "charlie_darkness"
        severity, headline, reasons = _explain_charlie_darkness(night, boss)
    elif respawn_corpse:
        category = "respawn_recovery"
        severity, headline, reasons = _explain_respawn_recovery(respawn)
    elif boss_warn:
        category = "boss_lure"
        severity, headline, reasons = _explain_boss_lure(boss)
    elif thermal["warn"]:
        category = "thermal_crisis"
        severity, headline, reasons = _explain_thermal_crisis(thermal, directives)
    elif medical_warn:
        category = "medical_sanity"
        severity, headline, reasons = _explain_medical_sanity(medical)
    elif rendezvous_active:
        category = "rendezvous"
        severity, headline, reasons = _explain_rendezvous(rendezvous, safe_slot)
    elif harvest_active:
        category = "harvest_farm"
        severity, headline, reasons = _explain_harvest_farm(harvest)
    elif sanitation_active:
        category = "sanitation"
        severity, headline, reasons = _explain_sanitation(sanitation)
    else:
        category = "normal_routine"
        severity, headline, reasons = _explain_normal_routine(
            season=season,
            role=role,
            modules=modules,
            plugins=plugins,
            chatter_payload=chatter_payload,
        )

    suppressed_summary = _build_suppressed_summary(
        category=category,
        directives=directives,
        modules=modules,
        plugins=plugins,
    )

    safe_headline = _truncate_zh(_sanitize_text(headline, strip_snake_jargon=True), cap)
    if not safe_headline:
        safe_headline = _truncate_zh("当前状态平稳，正在按计划行动", cap)

    safe_reasons = _dedup_reasons(reasons, limit=3)
    safe_suppressed = _sanitize_text(suppressed_summary, strip_snake_jargon=True)

    return {
        "slot": safe_slot,
        "buddy_name": resolved_name,
        "category": category,
        "severity": severity if severity in _SEVERITY_RANK else "info",
        "headline": safe_headline,
        "reasons": safe_reasons,
        "suppressed_summary": safe_suppressed,
        "season": season,
        "role": role,
        "emergency_mode": bool(directives.get("emergency_mode")),
        "is_extended": is_extended,
    }


def format_player_feed(explanation: Any) -> str:
    """Render a concise 1–2 line Chinese broadcast string for spectating players.

    Accepts an ``explain_turn(...)`` output dict (or gracefully adapts a raw
    hub result / team snapshot / malformed input). Never mutates input.
    """
    if isinstance(explanation, dict) and isinstance(explanation.get("buddies"), dict) and isinstance(explanation.get("card_lines"), list):
        lines = [
            _sanitize_text(line, strip_snake_jargon=True)
            for line in explanation["card_lines"]
            if isinstance(line, str) and _sanitize_text(line, strip_snake_jargon=True)
        ]
        if lines:
            return "\n".join(lines[:2])

    if not isinstance(explanation, dict):
        return "[伙伴] 暂无最新决策播报"

    if "headline" not in explanation or "category" not in explanation:
        exp = explain_turn(explanation)
    else:
        exp = explanation

    name = _sanitize_text(exp.get("buddy_name"), strip_snake_jargon=True) or _resolve_slot_name(
        _clean_str(exp.get("slot"), default="unknown")
    )
    headline = _sanitize_text(exp.get("headline"), strip_snake_jargon=True) or "正在按计划推进当前任务"
    suppressed = _sanitize_text(exp.get("suppressed_summary"), strip_snake_jargon=True)

    reasons_clean = [
        _sanitize_text(r, strip_snake_jargon=True)
        for r in _as_list(exp.get("reasons"))
        if isinstance(r, str) and _sanitize_text(r, strip_snake_jargon=True)
    ]

    details: list[str] = []
    if reasons_clean:
        first_reason = reasons_clean[0]
        if first_reason not in headline and headline not in first_reason:
            details.append(_truncate_zh(first_reason, 42))
    if suppressed and suppressed not in headline and all(suppressed not in d for d in details):
        details.append(suppressed)

    if details:
        detail_str = "，".join(details)
        single = f"[{name}] {headline}：{detail_str}"
        if len(single) <= 78:
            return single
        return f"[{name}] {headline}\n原因与影响：{detail_str}"

    return f"[{name}] {headline}"


def explain_team_snapshot(
    team_results: Any,
    *,
    names: Mapping[str, str] | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Explain both buddies side-by-side into a compact spectating status card.

    Parameters
    ----------
    team_results:
        Mapping of ``slot -> hub_result`` (e.g. ``{"buddy1": ..., "buddy2": ...}``)
        or a sequence of hub results.
    names:
        Optional mapping of ``slot -> display name`` overriding default names
        (``buddy1 -> "肥鱼"``, ``buddy2 -> "小克"``).
    max_chars:
        Per-buddy headline character limit passed through to ``explain_turn``.
    """
    merged_names: dict[str, str] = dict(DEFAULT_SLOT_NAMES)
    if isinstance(names, Mapping):
        for k, v in names.items():
            key = _clean_str(k)
            val = _sanitize_text(v)
            if key and val:
                merged_names[key] = val

    entries: dict[str, Any] = {}
    if isinstance(team_results, Mapping):
        for raw_slot, raw_res in team_results.items():
            slot_key = _clean_str(raw_slot) or "unknown"
            entries[slot_key] = raw_res
    elif isinstance(team_results, (list, tuple)):
        for idx, raw_res in enumerate(team_results):
            core, _, _ = _unwrap_hub_result(raw_res)
            slot_key = _clean_str(core.get("slot")) or f"buddy{idx + 1}"
            entries[slot_key] = raw_res

    # Deterministic display order: buddy1, buddy2, then sorted extra slots.
    preferred = [s for s in ("buddy1", "buddy2") if s in entries]
    others = sorted(s for s in entries if s not in preferred)
    buddy_order = preferred + others

    buddies: dict[str, dict[str, Any]] = {}
    card_lines: list[str] = []
    alerts: list[str] = []
    overall_severity = "info"

    for slot_key in buddy_order:
        exp = explain_turn(
            entries[slot_key],
            slot=slot_key,
            buddy_name=merged_names.get(slot_key),
            max_chars=max_chars,
        )
        buddies[slot_key] = exp
        sev = exp["severity"]
        if _SEVERITY_RANK.get(sev, 0) > _SEVERITY_RANK.get(overall_severity, 0):
            overall_severity = sev

        line = format_player_feed(exp).replace("\n", "｜")
        card_lines.append(line)
        if sev in ("critical", "warn"):
            alerts.append(f"[{exp['buddy_name']}] {exp['headline']}")

    if not buddy_order:
        team_headline = "暂无队伍实时决策信息"
    else:
        crit_names = [buddies[s]["buddy_name"] for s in buddy_order if buddies[s]["severity"] == "critical"]
        warn_names = [buddies[s]["buddy_name"] for s in buddy_order if buddies[s]["severity"] == "warn"]
        calm_names = [buddies[s]["buddy_name"] for s in buddy_order if buddies[s]["severity"] == "info"]

        if crit_names and not calm_names and not warn_names:
            team_headline = f"{_join_zh(crit_names)}均处于紧急避险状态，正优先保命"
        elif crit_names:
            rest = _join_zh(warn_names + calm_names)
            team_headline = f"{_join_zh(crit_names)}正处理高危警报，{rest}同步配合运转" if rest else f"{_join_zh(crit_names)}正处理高危警报"
        elif warn_names and calm_names:
            team_headline = f"{_join_zh(warn_names)}正在谨慎调整状态，{_join_zh(calm_names)}运转平稳"
        elif warn_names:
            team_headline = f"{_join_zh(warn_names)}正在谨慎应对局部风险"
        else:
            team_headline = f"{_join_zh(calm_names)}状态平稳，正有序推进营地事务"

    card_text = "\n".join(card_lines) if card_lines else team_headline

    return {
        "overall_severity": overall_severity,
        "team_headline": _truncate_zh(team_headline, _resolve_max_chars(max_chars)),
        "buddies": buddies,
        "buddy_order": buddy_order,
        "alerts": alerts,
        "card_lines": card_lines,
        "card_text": card_text,
    }


__all__ = [
    "DEFAULT_MAX_CHARS",
    "DEFAULT_SLOT_NAMES",
    "VALID_CATEGORIES",
    "VALID_SEVERITIES",
    "explain_team_snapshot",
    "explain_turn",
    "format_player_feed",
]
