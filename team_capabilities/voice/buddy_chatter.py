"""Pure-logic persona registry and low-frequency safe chatter gate for DST-Buddy.

Designed for P2 (experience & observability):
- Allows low-frequency milestone/casual chatter ONLY when both observed buddies
  are safe and household tasks are healthy.
- Zero I/O, zero network calls, zero input mutation, zero secret leakage.
- Thread-safe and non-blocking: voice/UI dispatch failures never raise or stall
  gameplay execution.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
import threading
import time
from typing import Any, Callable

MAX_TEXT_LEN = 48
HOSTILE_SAFE_DISTANCE = 12.0

SUPPORTED_MILESTONES: tuple[str, ...] = (
    "first_meal",
    "science_machine",
    "first_cookpot",
    "first_harvest",
    "first_replant",
    "winter_ready",
    "winter_survived",
)
_SUPPORTED_MILESTONE_SET = frozenset(SUPPORTED_MILESTONES)

_FIRE_PREFABS = frozenset({"firepit", "campfire", "endothermic_firepit", "chiminea"})

_SECRET_RE = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{8,}"
    r"|gh[pousr]_[A-Za-z0-9]{8,}"
    r"|AIza[0-9A-Za-z_-]{10,}"
    r"|Bearer\s+\S+"
    r"|(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password)\s*[:=]\s*\S+"
    r")",
    re.IGNORECASE,
)

PERSONAS: dict[str, dict[str, Any]] = {
    "wendy": {
        "key": "wendy",
        "character": "wendy",
        "name": "温蒂",
        "role": "forager",
        "tone": "沉静温和、略带诗意、克制简短",
        "style": "细腻观察周围风物与物资动向，说话轻缓而笃定",
        "traits": ("沉静", "敏锐", "温和"),
        "milestones": {
            "first_meal": "第一口热饭总算落地，风也没那么冷了。",
            "science_machine": "科学机器立起来了，营地开始有家的轮廓。",
            "first_cookpot": "第一口锅支好了，以后远行也有热汤等我们。",
            "first_harvest": "地里第一批收成到手，草木没有辜负耐心。",
            "first_replant": "种苗重新扎进土里，下一轮收成有了着落。",
            "winter_ready": "棉衣和薪火都备齐了，这个冬天能稳稳度过。",
            "winter_survived": "寒冬过去了，风里的霜气终于慢慢散开。",
        },
        "casual": {
            "autumn_calm": (
                "秋日晴朗，沿路草木安静，适合多采些存货。",
                "日光很稳，林边风轻，我顺路把外圈再巡一遍。",
                "今天没什么风浪，趁天色正好慢慢囤些物资。",
            ),
            "farm_thriving": (
                "营地边新叶长势不错，照这节奏口粮很稳。",
                "作物一片青绿，看着就比荒野安心许多。",
                "地里收成稳步见长，外出搜寻也更踏实了。",
            ),
            "winter_firepit": (
                "火堆暖意刚好，外头虽冷，守着火光挺安心。",
                "雪气渐重，靠近营火歇口气再出门更稳妥。",
                "柴火烧得挺匀，这阵寒风暂时冻不着我们。",
            ),
            "general": (
                "四周安静无事，趁着安稳多攒些日用材料。",
                "今天状态不错，按部就班推进就好。",
                "一路平安顺手，等会儿把收获带回营地。",
            ),
        },
        "peer_line": "{peer}那边看起来挺稳，我继续把外围理顺。",
    },
    "wickerbottom": {
        "key": "wickerbottom",
        "character": "wickerbottom",
        "name": "薇克巴顿",
        "role": "camp_manager",
        "tone": "严谨条理、学者口吻、务实简练",
        "style": "关注营地秩序、补给效率与周期规划，言辞清晰克制",
        "traits": ("严谨", "博学", "有条理"),
        "milestones": {
            "first_meal": "首份热食已就绪，基础补给线算正式跑通。",
            "science_machine": "科学机器落成，接下来可按序解锁核心配方。",
            "first_cookpot": "第一口烹饪锅已投用，食材转化效率大增。",
            "first_harvest": "首批农作物顺利采收，周期规划符合预期。",
            "first_replant": "已完成补种与移栽，后续产能可持续衔接。",
            "winter_ready": "保暖、燃料与口粮均已达标，入冬准备就绪。",
            "winter_survived": "顺利度过冬季考验，春季整备可以提上日程。",
        },
        "casual": {
            "autumn_calm": (
                "秋季气候平稳，正是扩充储备和整理营地的好时机。",
                "白昼充裕、损耗可控，按清单稳步囤料最划算。",
                "眼下秩序井然，趁晴好天气把基础库存再垫厚些。",
            ),
            "farm_thriving": (
                "农田长势符合预期，及时采收留种即可稳产。",
                "作物区运转良好，口粮缺口已明显收窄。",
                "田间状态稳定，照当前节拍就能维持富余补给。",
            ),
            "winter_firepit": (
                "火坑温控稳定，保持燃料余量就能安心过冬。",
                "炉火正旺，低温阶段优先守住体温与热食节奏。",
                "营火热量充足，外勤前后记得及时回炉回温。",
            ),
            "general": (
                "当前各指标正常，按既定分工稳步推进即可。",
                "营地物资流转顺畅，继续保持现有节奏。",
                "各项工序运行平稳，暂无额外风险点。",
            ),
        },
        "peer_line": "{peer}配合得很顺畅，这边营地进度也都在正轨。",
    },
    "wilson": {
        "key": "wilson",
        "character": "wilson",
        "name": "威尔逊",
        "role": "general",
        "tone": "好奇明快、务实乐观、干练简短",
        "style": "带一点科学家式的干劲与实干乐观，鼓励节奏但不啰嗦",
        "traits": ("好奇", "务实", "乐观"),
        "milestones": {
            "first_meal": "第一顿像样的热饭出锅，科学配比果然管用！",
            "science_machine": "科学机器建成了，真正的发明时间现在开始！",
            "first_cookpot": "烹饪锅到位，告别生啃浆果的好日子来啦！",
            "first_harvest": "第一波收成到手，看来我们的农业实验大成功！",
            "first_replant": "补种完毕，可持续食物循环正式运转起来！",
            "winter_ready": "过冬装备和柴火都齐了，冬天放马过来吧！",
            "winter_survived": "熬过寒冬啦，科学和耐心果然能战胜严寒！",
        },
        "casual": {
            "autumn_calm": (
                "秋高气爽状态满分，抓紧时间多囤点好料！",
                "阳光正好没麻烦，正是安心搞建设的好日子。",
                "天气稳得像实验室标准条件，效率超高！",
            ),
            "farm_thriving": (
                "农田长得真精神，这波丰收稳稳的！",
                "作物一片长势喜人，厨房很快就不愁原料了。",
                "地里成果肉眼可见，这趟投入太值了！",
            ),
            "winter_firepit": (
                "围着火堆暖洋洋的，外面的风雪拿我们没办法。",
                "火光正旺，烤暖和了再继续干活最靠谱！",
                "这炉火温度刚刚好，冬天也能稳住节奏。",
            ),
            "general": (
                "一切运转顺畅，继续按计划推进准没错！",
                "状态满格、节奏稳健，今天干劲十足！",
                "周边风平浪静，顺手把储备再充实一点。",
            ),
        },
        "peer_line": "有{peer}搭档效率翻倍，咱们配合得真顺！",
    },
    "default": {
        "key": "default",
        "character": "default",
        "name": "伙伴",
        "role": "companion",
        "tone": "友好自然、稳重平和、简洁清晰",
        "style": "适合任意自定义角色的中性可靠同行风格",
        "traits": ("友好", "稳重", "默契"),
        "milestones": {
            "first_meal": "第一顿热饭做好了，大家都能稳住状态。",
            "science_machine": "科学机器立好了，营地发展迈出关键一步。",
            "first_cookpot": "第一口烹饪锅建好了，以后吃喝更省心。",
            "first_harvest": "第一批作物顺利收获，补给越来越稳了。",
            "first_replant": "已经重新种好，下一茬收成可以放心等了。",
            "winter_ready": "过冬物资和火源都备齐了，稳稳迎冬。",
            "winter_survived": "顺利熬过寒冬了，接下来节奏会轻松很多。",
        },
        "casual": {
            "autumn_calm": (
                "秋日天气平稳，趁着安全多攒点日常物资。",
                "现在一切安稳，按节奏慢慢推进挺好的。",
                "风平浪静的好天气，继续稳步囤点存货。",
            ),
            "farm_thriving": (
                "营地作物长势很好，口粮越来越有保障了。",
                "地里绿意满满，照这势头很快就能丰收。",
                "农田照料得很顺利，后续补给很踏实。",
            ),
            "winter_firepit": (
                "火堆暖和得很，冬天守着火源心里踏实。",
                "外面天冷，在火边烤暖再忙更稳妥。",
                "炉火稳稳燃着，这阵严寒完全扛得住。",
            ),
            "general": (
                "四周安全顺畅，继续按当前计划推进。",
                "大家状态都挺稳，慢慢来不着急。",
                "今天进展顺利，有空顺手多补些库存。",
            ),
        },
        "peer_line": "和{peer}一起配合很顺利，节奏很稳。",
    },
}


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _pos_num(value: Any) -> float:
    return float(value) if _is_num(value) and value > 0 else 0.0


def _sanitize_name(value: Any, *, max_len: int = 16) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = _SECRET_RE.sub("", value)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned or None


def _sanitize_text(text: str, *, max_len: int = MAX_TEXT_LEN) -> str:
    cleaned = _SECRET_RE.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= max_len:
        return cleaned
    if max_len <= 1:
        return cleaned[:max_len]
    return cleaned[: max_len - 1].rstrip("，,、；; ") + "…"


def _escape_active(obs: dict[str, Any]) -> bool:
    esc = obs.get("escape")
    if isinstance(esc, dict):
        if "active" in esc:
            return bool(esc.get("active"))
        status = str(esc.get("status") or "").strip().lower()
        if status in {"inactive", "none", "idle", "done"}:
            return False
        return bool(esc)
    return bool(esc)


def _has_nearby_enemy(obs: dict[str, Any]) -> bool:
    enemies = obs.get("enemies")
    if not isinstance(enemies, (list, tuple)):
        return False
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("targeting_buddy"):
            return True
        if enemy.get("hostile"):
            dist = enemy.get("distance")
            if not _is_num(dist) or float(dist) < HOSTILE_SAFE_DISTANCE:
                return True
    return False


def _check_single_obs(obs: Any) -> tuple[bool, str]:
    if not isinstance(obs, dict) or not obs:
        return False, "missing_observation"

    buddy = obs.get("buddy") if isinstance(obs.get("buddy"), dict) else {}
    world = obs.get("world") if isinstance(obs.get("world"), dict) else {}

    if buddy.get("dead"):
        return False, "dead"
    if buddy.get("freezing"):
        return False, "freezing"
    if buddy.get("overheating"):
        return False, "overheating"
    if _escape_active(obs):
        return False, "escape"
    if _has_nearby_enemy(obs):
        return False, "enemy_nearby"

    phase = str(world.get("phase") or "").strip().lower()
    if phase == "night":
        return False, "night"
    if buddy.get("in_light") is False:
        return False, "darkness"

    for vital, min_pct in (("health", 60), ("hunger", 55), ("sanity", 45)):
        val = buddy.get(vital)
        if val is None:
            continue
        if not _is_num(val):
            return False, f"low_{vital}"
        mx = buddy.get(f"{vital}_max")
        if _is_num(mx) and mx > 0:
            if float(val) * 100.0 < float(min_pct) * float(mx):
                return False, f"low_{vital}"
        else:
            if float(val) < float(min_pct):
                return False, f"low_{vital}"

    return True, "safe"


def _resolve_speaker_slot(obs: dict[str, Any], slot: str | None) -> str | None:
    if isinstance(slot, str) and slot.strip():
        return slot.strip()
    for candidate in (obs.get("slot"), obs.get("buddy_slot"), (obs.get("buddy") or {}).get("slot") if isinstance(obs.get("buddy"), dict) else None):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def can_chatter(
    obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    *,
    household: dict[str, Any] | None = None,
    paused: bool = False,
    slot: str | None = None,
) -> tuple[bool, str]:
    """Return ``(True, "safe")`` iff all safety and task-health gates pass."""
    if paused:
        return False, "paused"

    ok, reason = _check_single_obs(obs)
    if not ok:
        return False, reason

    if peer_obs is not None:
        peer_ok, peer_reason = _check_single_obs(peer_obs)
        if not peer_ok:
            return False, f"peer_{peer_reason}"

    if isinstance(household, dict):
        alerts = household.get("alerts")
        if isinstance(alerts, dict):
            if any(bool(v) for v in alerts.values()):
                return False, "household_alert"
        elif alerts:
            return False, "household_alert"

        blocked = household.get("blocked")
        if isinstance(blocked, dict):
            speaker_slot = _resolve_speaker_slot(obs, slot) if isinstance(obs, dict) else slot
            if speaker_slot:
                if bool(blocked.get(speaker_slot)):
                    return False, "household_blocked"
            elif any(bool(v) for v in blocked.values()):
                return False, "household_blocked"
        elif blocked:
            return False, "household_blocked"

    return True, "safe"


def get_persona(
    character: str | None,
    *,
    name: str | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    """Resolve a fresh persona profile copy for ``character``, with safe fallback."""
    norm = str(character or "").strip().lower()
    key = norm if norm in PERSONAS else "default"
    profile = deepcopy(PERSONAS[key])
    profile["key"] = key
    profile["character"] = norm or "default"

    clean_name = _sanitize_name(name)
    if clean_name:
        profile["name"] = clean_name

    if isinstance(role, str) and role.strip():
        profile["role"] = role.strip()

    return profile


def _collect_prefabs(obs: dict[str, Any] | None, household: dict[str, Any] | None) -> set[str]:
    prefabs: set[str] = set()
    if isinstance(obs, dict):
        places = obs.get("places")
        if isinstance(places, dict):
            for b in places.get("buildings") or ():
                if isinstance(b, dict) and isinstance(b.get("prefab"), str):
                    prefabs.add(b["prefab"].strip().lower())
                elif isinstance(b, str):
                    prefabs.add(b.strip().lower())
        camp_work = obs.get("camp_work")
        if isinstance(camp_work, dict):
            for f in camp_work.get("fixtures") or ():
                if isinstance(f, dict) and isinstance(f.get("prefab"), str):
                    prefabs.add(f["prefab"].strip().lower())
                elif isinstance(f, str):
                    prefabs.add(f.strip().lower())
        for list_key in ("structures", "nearby_structures", "buildings"):
            for item in obs.get(list_key) or ():
                if isinstance(item, dict) and isinstance(item.get("prefab"), str):
                    prefabs.add(item["prefab"].strip().lower())
                elif isinstance(item, str):
                    prefabs.add(item.strip().lower())

    if isinstance(household, dict):
        for b in household.get("buildings") or ():
            if isinstance(b, str):
                prefabs.add(b.strip().lower())
    return prefabs


def _has_thriving_farm(obs: dict[str, Any] | None) -> bool:
    if not isinstance(obs, dict):
        return False
    farm = obs.get("farm")
    if not isinstance(farm, dict):
        return False
    if farm.get("thriving") is True:
        return True
    for key in ("plants", "crops", "harvestable", "ready", "mature"):
        if _pos_num(farm.get(key)) >= 1:
            return True
    return False


def _detect_casual_context(
    obs: dict[str, Any],
    peer_obs: dict[str, Any] | None = None,
    household: dict[str, Any] | None = None,
) -> str:
    world = obs.get("world") if isinstance(obs.get("world"), dict) else {}
    buddy = obs.get("buddy") if isinstance(obs.get("buddy"), dict) else {}
    season = str(world.get("season") or "").strip().lower()
    phase = str(world.get("phase") or "").strip().lower()

    prefabs = _collect_prefabs(obs, household) | _collect_prefabs(peer_obs, None)
    near_fire = bool(buddy.get("near_fire") or buddy.get("warming") or (prefabs & _FIRE_PREFABS))

    if season == "winter" and near_fire:
        return "winter_firepit"
    if _has_thriving_farm(obs) or _has_thriving_farm(peer_obs):
        return "farm_thriving"
    if season == "autumn" and phase in {"day", "dusk", ""}:
        return "autumn_calm"
    return "general"


class ChatterGate:
    """Thread-safe, world-isolated, low-frequency chatter gate."""

    def __init__(
        self,
        *,
        cooldown_s: float = 150.0,
        milestone_cooldown_s: float = 30.0,
        dedup_window_s: float = 300.0,
        enabled: bool = True,
        world_id: str | None = None,
    ) -> None:
        self.world_id: str | None = world_id
        self.cooldown_s: float = float(cooldown_s)
        self.milestone_cooldown_s: float = float(milestone_cooldown_s)
        self.dedup_window_s: float = float(dedup_window_s)
        self.enabled: bool = bool(enabled)
        self.announced_milestones: set[str] = set()
        self._lock = threading.Lock()
        self._last_casual_at: float | None = None
        self._last_milestone_at: float | None = None
        self._recent_messages: list[tuple[float, str]] = []
        self._casual_cursor: int = 0

    def _clear_state_locked(self, world_id: str | None) -> None:
        self.world_id = world_id
        self.announced_milestones.clear()
        self._last_casual_at = None
        self._last_milestone_at = None
        self._recent_messages.clear()
        self._casual_cursor = 0

    def _sync_world_locked(self, world_id: str) -> None:
        if self.world_id is None:
            self.world_id = world_id
        elif self.world_id != world_id:
            self._clear_state_locked(world_id)

    def _prune_recent_locked(self, ts: float) -> None:
        window = self.dedup_window_s
        self._recent_messages = [
            (recorded_at, msg)
            for recorded_at, msg in self._recent_messages
            if (ts - recorded_at) < window
        ]

    def reset(self, world_id: str | None = None) -> None:
        """Clear all cooldowns, history, and announced milestones."""
        with self._lock:
            self._clear_state_locked(world_id)

    def propose_milestone(
        self,
        world_id: str,
        slot: str,
        milestone: str,
        obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        *,
        character: str = "default",
        name: str | None = None,
        peer_name: str | None = None,
        household: dict[str, Any] | None = None,
        paused: bool = False,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if not isinstance(world_id, str) or not world_id.strip():
            return None
        if not isinstance(slot, str) or not slot.strip():
            return None
        if not isinstance(milestone, str) or milestone not in _SUPPORTED_MILESTONE_SET:
            return None

        world_key = world_id.strip()
        slot_key = slot.strip()
        ts = time.monotonic() if now is None else float(now)

        with self._lock:
            if not self.enabled:
                return None
            self._sync_world_locked(world_key)

            if milestone in self.announced_milestones:
                return None

            safe, _ = can_chatter(
                obs,
                peer_obs=peer_obs,
                household=household,
                paused=paused,
                slot=slot_key,
            )
            if not safe:
                return None

            if (
                self._last_milestone_at is not None
                and (ts - self._last_milestone_at) < self.milestone_cooldown_s
            ):
                return None

            persona = get_persona(character, name=name)
            raw_line = persona["milestones"].get(milestone)
            if not raw_line:
                return None
            text = _sanitize_text(raw_line, max_len=MAX_TEXT_LEN)
            if not text:
                return None

            self._prune_recent_locked(ts)
            self.announced_milestones.add(milestone)
            self._last_milestone_at = ts
            self._recent_messages.append((ts, text))

            speaker = _sanitize_name(name) or slot_key
            return {
                "slot": slot_key,
                "speaker": speaker,
                "kind": "milestone",
                "milestone": milestone,
                "text": text,
                "world_id": world_key,
            }

    def propose_casual(
        self,
        world_id: str,
        slot: str,
        obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        *,
        character: str = "default",
        name: str | None = None,
        peer_name: str | None = None,
        household: dict[str, Any] | None = None,
        paused: bool = False,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if not isinstance(world_id, str) or not world_id.strip():
            return None
        if not isinstance(slot, str) or not slot.strip():
            return None

        world_key = world_id.strip()
        slot_key = slot.strip()
        ts = time.monotonic() if now is None else float(now)

        with self._lock:
            if not self.enabled:
                return None
            self._sync_world_locked(world_key)

            safe, _ = can_chatter(
                obs,
                peer_obs=peer_obs,
                household=household,
                paused=paused,
                slot=slot_key,
            )
            if not safe:
                return None

            if (
                self._last_casual_at is not None
                and (ts - self._last_casual_at) < self.cooldown_s
            ):
                return None

            self._prune_recent_locked(ts)
            recent_texts = {msg for _, msg in self._recent_messages}

            assert isinstance(obs, dict)
            context = _detect_casual_context(obs, peer_obs=peer_obs, household=household)
            persona = get_persona(character, name=name)
            base_lines = list(persona["casual"].get(context) or persona["casual"]["general"])

            clean_peer = _sanitize_name(peer_name, max_len=10)
            peer_template = persona.get("peer_line")
            if clean_peer and isinstance(peer_template, str):
                base_lines.append(peer_template.format(peer=clean_peer))

            candidates = [_sanitize_text(line, max_len=MAX_TEXT_LEN) for line in base_lines]
            candidates = [line for line in candidates if line]
            if not candidates:
                return None

            chosen: str | None = None
            n = len(candidates)
            start = self._casual_cursor % n
            for offset in range(n):
                cand = candidates[(start + offset) % n]
                if cand not in recent_texts:
                    chosen = cand
                    self._casual_cursor = (start + offset + 1) % n
                    break

            if chosen is None:
                return None

            self._last_casual_at = ts
            self._recent_messages.append((ts, chosen))

            speaker = _sanitize_name(name) or slot_key
            return {
                "slot": slot_key,
                "speaker": speaker,
                "kind": "casual",
                "context": context,
                "text": chosen,
                "world_id": world_key,
            }

    def dispatch_nonblocking(
        self,
        payload: dict[str, Any] | None,
        sender: Callable[[dict[str, Any]], Any] | None = None,
    ) -> bool:
        """Invoke optional voice/UI sender safely without ever raising."""
        if not self.enabled or payload is None or sender is None or not callable(sender):
            return False
        outbound = dict(payload) if isinstance(payload, dict) else payload
        try:
            result = sender(outbound)
        except Exception:
            return False
        return True if result is None else bool(result)


__all__ = [
    "MAX_TEXT_LEN",
    "HOSTILE_SAFE_DISTANCE",
    "SUPPORTED_MILESTONES",
    "PERSONAS",
    "can_chatter",
    "get_persona",
    "ChatterGate",
]
