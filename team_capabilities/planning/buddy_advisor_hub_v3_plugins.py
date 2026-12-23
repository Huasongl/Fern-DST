"""Wave 5-6 specialist advisor plugin adapters (V3) for ExtendedAdvisorHub.

Registers all 11 Wave 5-6 specialist modules onto an ``AdvisorRegistry`` or
``ExtendedAdvisorHub`` without modifying core ``AdvisorHub`` or V2 adapter:
  1. ``boss_cheese``           (``buddy_boss_cheese.py``)
  2. ``birdcage_economy``      (``buddy_birdcage_economy.py``)
  3. ``cave_expedition``       (``buddy_cave_expedition.py``)
  4. ``hound_arena``           (``buddy_hound_arena.py``)
  5. ``water_ice_manager``     (``buddy_water_ice_manager.py``)
  6. ``ruins_clockwork``       (``buddy_ruins_clockwork.py``)
  7. ``bee_honey_farm``        (``buddy_bee_honey_farm.py``)
  8. ``pig_bunnyman_ally``     (``buddy_pig_bunnyman_ally.py``)
  9. ``drying_rack_manager``   (``buddy_drying_rack_manager.py``)
 10. ``shadow_magic_prep``     (``buddy_shadow_magic_prep.py``)
 11. ``thermal_stone_manager`` (``buddy_thermal_stone_manager.py``)

Combined with the 9 core ``AdvisorHub`` modules and 14 Wave 3-4 built-in plugins,
``build_full_extended_hub()`` orchestrates all **34** DST-Buddy advisors.

Design guarantees:
- Pure, deterministic, zero file I/O, zero network/model calls, zero input mutation.
- Ultra-fast relevance guards: irrelevant specialists short-circuit and return ``{}``
  in < 0.02 ms so full 34-advisor per-tick median latency stays well under 3.0 ms.
- Graceful degradation on minimal or partial observation snapshots.
- Standardized concise Chinese ``alerts``, ``tips``, ``avoid``, and ``next_steps``
  fields compatible with ``ExtendedAdvisorHub`` tier merging and
  ``buddy_advisor_bridge.compact_prompt_block()``.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

from collections.abc import Callable, Iterable, Mapping
import math
import os
import sys
from typing import Any

_ROOT_DIR = str(PROJECT_ROOT)
_FERN_PY = os.path.join(_ROOT_DIR, "Fern-DST", "python")
for _p in (_ROOT_DIR, _FERN_PY):
    if _p not in sys.path:
        sys.path.append(_p)

from team_capabilities.planning.buddy_advisor_hub_v2_adapter import (  # noqa: E402
    DEFAULT_TIMEOUT_WARN_MS,
    AdvisorPlugin,
    AdvisorRegistry,
    ExtendedAdvisorHub,
)
from team_capabilities.planning.buddy_prompt_budget import (  # noqa: E402
    TIER_CRITICAL,
    TIER_HIGH,
    TIER_LOW,
    TIER_MEDIUM,
)

V3_PLUGIN_NAMES: tuple[str, ...] = (
    "boss_cheese",
    "birdcage_economy",
    "cave_expedition",
    "hound_arena",
    "water_ice_manager",
    "ruins_clockwork",
    "bee_honey_farm",
    "pig_bunnyman_ally",
    "drying_rack_manager",
    "shadow_magic_prep",
    "thermal_stone_manager",
)

# ---------------------------------------------------------------------------
# Fast Relevance Lookup Sets (pure immutable frozensets)
# ---------------------------------------------------------------------------

_BOSS_PREFABS: frozenset[str] = frozenset(
    {
        "dragonfly",
        "dragon_fly",
        "dfly",
        "deerclops",
        "bearger",
        "moose",
        "moosegoose",
        "moose_goose",
        "goose",
        "antlion",
        "beequeen",
        "bee_queen",
        "bq",
    }
)

_BOSS_CANONICAL_ALIASES: dict[str, str] = {
    "dragonfly": "dragonfly",
    "dragon_fly": "dragonfly",
    "dfly": "dragonfly",
    "deerclops": "deerclops",
    "bearger": "bearger",
    "moose": "moose",
    "moosegoose": "moose",
    "moose_goose": "moose",
    "goose": "moose",
    "antlion": "antlion",
    "beequeen": "beequeen",
    "bee_queen": "beequeen",
    "bq": "beequeen",
}

_BIRDCAGE_ITEMS: frozenset[str] = frozenset(
    {
        "monstermeat",
        "cookedmonstermeat",
        "monstermeat_dried",
        "bird_egg",
        "bird_egg_cooked",
        "rottenegg",
        "birdtrap",
        "crow",
        "robin",
        "robin_winter",
        "canary",
        "puffin",
    }
)

_CAVE_ENTITIES: frozenset[str] = frozenset(
    {
        "cave_entrance",
        "cave_entrance_open",
        "bunnyman",
        "rabbithouse",
        "lightbulb",
        "flower_cave",
        "slurtle",
        "snurtle",
        "ruins_statue_head",
        "ruins_statue_mage",
        "ancient_altar",
        "ancient_altar_broken",
        "thulecite",
        "manrabbit_tail",
    }
)

_CAVE_TARGETS: frozenset[str] = frozenset(
    {"lightbulb", "lightbulbs", "bunnymen", "bunnyman", "manrabbit_tail", "ruins", "thulecite"}
)

_TRAP_PREFABS: frozenset[str] = frozenset(
    {"trap_teeth", "trap_teeth_maxwell", "tooth_trap", "teeth_trap", "hound_trap"}
)

_HOUND_ENEMIES: frozenset[str] = frozenset(
    {"hound", "firehound", "icehound", "mutatedhound", "clayhound", "warg"}
)

_WATER_ICE_ITEMS: frozenset[str] = frozenset(
    {"ice", "wateringcan", "premiumwateringcan", "icehat"}
)

_CLOCKWORK_ENTITIES: frozenset[str] = frozenset(
    {
        "rook",
        "rook_nightmare",
        "knight",
        "knight_nightmare",
        "bishop",
        "bishop_nightmare",
        "chessjunk",
        "chessjunk1",
        "chessjunk2",
        "chessjunk3",
        "tumbleweed",
        "mound",
        "grave",
    }
)

_BEE_ENTITIES: frozenset[str] = frozenset({"bee", "killerbee", "beehive", "wasphive", "beebox"})

_BEE_ITEMS: frozenset[str] = frozenset({"honey", "honeycomb", "bee", "beehat", "bugnet"})

_ALLY_ENTITIES: frozenset[str] = frozenset(
    {"pigman", "pighouse", "pigguard", "werepig", "bunnyman", "rabbithouse"}
)

_DRYABLE_OR_JERKY_ITEMS: frozenset[str] = frozenset(
    {
        "meat",
        "smallmeat",
        "drumstick",
        "froglegs",
        "batwing",
        "pondfish",
        "fish",
        "fishmeat",
        "fishmeat_small",
        "monstermeat",
        "meat_dried",
        "smallmeat_dried",
        "monstermeat_dried",
        "jerky",
    }
)

_MAGIC_FIXTURES: frozenset[str] = frozenset({"researchlab4", "researchlab3"})

_MAGIC_ITEMS: frozenset[str] = frozenset(
    {
        "nightmarefuel",
        "petals_evil",
        "livinglog",
        "purplegem",
        "redgem",
        "bluegem",
        "mandrake",
        "panflute",
        "book_sleep",
        "book_tentacles",
        "darksword",
        "nightsword",
        "nightarmor",
        "armor_sanity",
        "tentaclespots",
    }
)

_MAGIC_ENTITIES: frozenset[str] = frozenset(
    {"crawlinghorror", "terrorbeak", "evil_flower", "totallynormaltree", "leif", "leif_sparse"}
)

_FULL_MOON_VALUES: frozenset[str] = frozenset({"full", "full_moon", "fullmoon", "满月"})


# ---------------------------------------------------------------------------
# Pure Defensive Helpers (zero mutation, < 0.01 ms overhead)
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return []


def _clean_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _dedup_zh(items: Iterable[str], limit: int = 3) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _obs_season(ctx: dict[str, Any]) -> str:
    s = _clean_str(ctx.get("season")).lower()
    if s in ("autumn", "winter", "spring", "summer"):
        return s
    obs = _as_dict(ctx.get("self_obs"))
    w = _as_dict(obs.get("world"))
    s2 = _clean_str(w.get("season") or obs.get("season")).lower()
    return s2 if s2 in ("autumn", "winter", "spring", "summer") else ""


def _obs_day(obs: dict[str, Any]) -> int:
    w = _as_dict(obs.get("world"))
    for cand in (w.get("day"), w.get("cycles"), obs.get("day")):
        if _valid_num(cand) and int(cand) >= 1:
            return int(cand)
    return 1


def _obs_remaining_days(obs: dict[str, Any]) -> float | None:
    w = _as_dict(obs.get("world"))
    for key in ("remaining_days_in_season", "remaining_days", "season_remaining_days"):
        val = w.get(key)
        if _valid_num(val) and float(val) >= 0.0:
            return float(val)
    val = obs.get("remaining_days_in_season")
    if _valid_num(val) and float(val) >= 0.0:
        return float(val)
    return None


def _obs_moon_phase(obs: dict[str, Any], extra: dict[str, Any]) -> str | None:
    for cand in (
        extra.get("moon_phase"),
        _as_dict(obs.get("world")).get("moon_phase"),
        obs.get("moon_phase"),
    ):
        cleaned = _clean_str(cand).lower()
        if cleaned:
            return cleaned
    return None


def _is_full_moon_signal(obs: dict[str, Any], extra: dict[str, Any]) -> bool:
    mp = _obs_moon_phase(obs, extra)
    if mp and mp in _FULL_MOON_VALUES:
        return True
    day = _obs_day(obs)
    return day >= 11 and ((day - 11) % 20 == 0)


def _obs_is_raining(obs: dict[str, Any], extra: dict[str, Any]) -> bool:
    if "is_raining" in extra:
        return bool(extra["is_raining"])
    w = _as_dict(obs.get("world"))
    for key in ("israining", "is_raining", "raining"):
        if w.get(key):
            return True
    for key in ("israining", "is_raining", "raining"):
        if obs.get(key):
            return True
    return False


def _obs_is_cave(obs: dict[str, Any], extra: dict[str, Any]) -> bool:
    if extra.get("is_cave"):
        return True
    w = _as_dict(obs.get("world"))
    if w.get("is_cave") or obs.get("is_cave"):
        return True
    shard = _clean_str(w.get("shard") or obs.get("shard")).lower()
    return shard in ("cave", "caves")


def _extract_inventory_raw(obs: dict[str, Any] | None) -> Any:
    if not isinstance(obs, dict):
        return None
    buddy = _as_dict(obs.get("buddy"))
    inv = buddy.get("inventory")
    if inv is not None:
        return inv
    return obs.get("inventory")


def _inv_has_any(obs: dict[str, Any] | None, target_prefabs: frozenset[str]) -> bool:
    raw = _extract_inventory_raw(obs)
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            if isinstance(k, str) and k.strip().lower() in target_prefabs:
                if not _valid_num(v) or float(v) > 0:
                    return True
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, Mapping):
                p = _clean_str(item.get("prefab") or item.get("name") or item.get("item")).lower()
                if p in target_prefabs:
                    qty = item.get("count", 1)
                    if not _valid_num(qty) or float(qty) > 0:
                        return True
            elif isinstance(item, str) and item.strip().lower() in target_prefabs:
                return True
    if isinstance(obs, dict):
        buddy = _as_dict(obs.get("buddy"))
        for eq_src in (buddy.get("equipment"), buddy.get("equipped"), obs.get("equipment")):
            if isinstance(eq_src, Mapping):
                for val in eq_src.values():
                    if isinstance(val, str) and val.strip().lower() in target_prefabs:
                        return True
                    if isinstance(val, Mapping):
                        p = _clean_str(val.get("prefab") or val.get("name")).lower()
                        if p in target_prefabs:
                            return True
            elif isinstance(eq_src, list):
                for entry in eq_src:
                    if isinstance(entry, Mapping):
                        p = _clean_str(entry.get("prefab") or entry.get("name")).lower()
                        if p in target_prefabs:
                            return True
    return False


def _inv_count(obs: dict[str, Any] | None, prefab: str) -> int:
    raw = _extract_inventory_raw(obs)
    total = 0
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            if isinstance(k, str) and k.strip().lower() == prefab and _valid_num(v) and int(v) > 0:
                total += int(v)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, Mapping):
                p = _clean_str(item.get("prefab") or item.get("name") or item.get("item")).lower()
                if p == prefab:
                    qty = item.get("count", 1)
                    if _valid_num(qty) and int(qty) > 0:
                        total += int(qty)
    return total


def _containers_have_any(containers: Any, target_prefabs: frozenset[str]) -> bool:
    if not isinstance(containers, (list, tuple)):
        return False
    for c in containers:
        if not isinstance(c, Mapping):
            continue
        items = c.get("items") or c.get("contents")
        if isinstance(items, Mapping):
            for k, v in items.items():
                if isinstance(k, str) and k.strip().lower() in target_prefabs:
                    if not _valid_num(v) or float(v) > 0:
                        return True
        elif isinstance(items, (list, tuple)):
            for it in items:
                if isinstance(it, Mapping):
                    p = _clean_str(it.get("prefab") or it.get("name")).lower()
                    if p in target_prefabs:
                        return True
                elif isinstance(it, str) and it.strip().lower() in target_prefabs:
                    return True
    return False


def _entries_have_any(entries: Any, target_prefabs: frozenset[str]) -> bool:
    if isinstance(entries, Mapping):
        for k in entries.keys():
            if isinstance(k, str) and k.strip().lower() in target_prefabs:
                return True
        return False
    if not isinstance(entries, (list, tuple)):
        return False
    for item in entries:
        if isinstance(item, Mapping):
            p = _clean_str(
                item.get("prefab") or item.get("name") or item.get("category") or item.get("type")
            ).lower()
            if p in target_prefabs:
                return True
        elif isinstance(item, str) and item.strip().lower() in target_prefabs:
            return True
    return False


def _obs_entities_have_any(obs: dict[str, Any] | None, target_prefabs: frozenset[str]) -> bool:
    if not isinstance(obs, dict):
        return False
    for key in ("enemies", "nearby", "entities", "nearby_entities", "resources", "landmarks"):
        if _entries_have_any(obs.get(key), target_prefabs):
            return True
    return False


def _collect_fixtures(ctx: dict[str, Any]) -> list[Any]:
    out: list[Any] = []
    seen_ids: set[int] = set()
    self_obs = _as_dict(ctx.get("self_obs"))
    sources = (
        ctx.get("camp_fixtures"),
        _as_dict(self_obs.get("camp_work")).get("fixtures"),
        _as_dict(self_obs.get("places")).get("buildings"),
    )
    for src in sources:
        if not isinstance(src, (list, tuple)):
            continue
        src_id = id(src)
        if src_id in seen_ids:
            continue
        seen_ids.add(src_id)
        out.extend(src)
    return out


def _fixtures_have_any(ctx: dict[str, Any], target_prefabs: frozenset[str]) -> bool:
    self_obs = _as_dict(ctx.get("self_obs"))
    for src in (
        ctx.get("camp_fixtures"),
        _as_dict(self_obs.get("camp_work")).get("fixtures"),
        _as_dict(self_obs.get("places")).get("buildings"),
    ):
        if _entries_have_any(src, target_prefabs):
            return True
    return False


def _wrap_plan(
    plan: dict[str, Any],
    *,
    tier: int,
    brief: str,
    alerts: list[str],
    tips: list[str],
    avoid: list[str],
    next_steps: list[str],
    required: bool = False,
) -> dict[str, Any]:
    payload = dict(plan)
    payload["active"] = True
    payload["alerts"] = _dedup_zh(alerts, limit=3)
    payload["tips"] = _dedup_zh(tips, limit=3)
    payload["avoid"] = _dedup_zh(avoid, limit=3)
    payload["next_steps"] = _dedup_zh(next_steps, limit=2)
    return {
        "result": payload,
        "tier": tier,
        "required": bool(required or tier == TIER_CRITICAL),
        "brief": brief.strip() if isinstance(brief, str) else "",
    }


# ---------------------------------------------------------------------------
# 11 Wave 5-6 Specialist Plugin Factories
# ---------------------------------------------------------------------------


def _make_boss_cheese_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_boss_cheese import (
            evaluate_boss_cheese_readiness,
            format_boss_cheese_brief,
        )
    except Exception:
        return None

    def _find_boss_in_entries(entries: Any) -> str:
        if not isinstance(entries, (list, tuple)):
            return ""
        for item in entries:
            if isinstance(item, Mapping):
                p = _clean_str(item.get("prefab") or item.get("category") or item.get("name")).lower()
            elif isinstance(item, str):
                p = item.strip().lower()
            else:
                continue
            if p in _BOSS_CANONICAL_ALIASES:
                return _BOSS_CANONICAL_ALIASES[p]
        return ""

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        explicit = _clean_str(extra.get("boss_prefab") or extra.get("target_boss")).lower()
        boss_prefab = _BOSS_CANONICAL_ALIASES.get(explicit, explicit) if explicit else ""

        boss_in_enemies = False
        if not boss_prefab:
            found = _find_boss_in_entries(self_obs.get("enemies")) or (
                _find_boss_in_entries(peer_obs.get("enemies")) if peer_obs else ""
            )
            if found:
                boss_prefab = found
                boss_in_enemies = True
        else:
            enemy_boss = _find_boss_in_entries(self_obs.get("enemies")) or (
                _find_boss_in_entries(peer_obs.get("enemies")) if peer_obs else ""
            )
            boss_in_enemies = bool(enemy_boss and enemy_boss == boss_prefab)

        if not boss_prefab:
            landmarks = extra.get("explore_landmarks") or self_obs.get("landmarks")
            lm_boss = _find_boss_in_entries(landmarks)
            if lm_boss and (
                _inv_count(self_obs, "gunpowder") >= 5
                or _inv_has_any(self_obs, frozenset({"book_tentacles", "panflute"}))
                or extra.get("boss_cheese_active")
            ):
                boss_prefab = lm_boss

        if not boss_prefab:
            has_cheese_kit = (
                _inv_count(self_obs, "gunpowder") >= 10
                or _inv_count(peer_obs, "gunpowder") >= 10
                or _inv_has_any(self_obs, frozenset({"book_tentacles"}))
            )
            if has_cheese_kit:
                season = _obs_season(ctx)
                boss_prefab = {
                    "winter": "deerclops",
                    "spring": "moose",
                    "summer": "antlion",
                }.get(season, "dragonfly")

        if not boss_prefab:
            return {}

        plan = evaluate_boss_cheese_readiness(
            boss_prefab,
            self_obs,
            peer_obs,
            strategy=_clean_str(extra.get("boss_strategy"), default="auto"),
            camp_anchor=ctx.get("camp_anchor"),
            explore_landmarks=extra.get("explore_landmarks"),
        )
        if not plan.get("valid", True):
            return {}

        label = _clean_str(plan.get("boss_label"), default=boss_prefab)
        strat = _clean_str(plan.get("strategy"))
        strat_label = _clean_str(plan.get("strategy_label"), default=strat)
        ready = bool(plan.get("ready_to_execute"))
        blocking = _as_list(plan.get("blocking_reasons"))
        missing = _as_dict(plan.get("missing_items"))
        gp_plan = _as_dict(plan.get("gunpowder_plan"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if boss_in_enemies and not ready:
            alerts.append(f"{label}现身但逃课物资未齐")
        elif blocking:
            alerts.append(f"{label}逃课条件受阻")

        tips.append(f"{label}首选{strat_label}")
        waves = _as_list(gp_plan.get("waves"))
        if waves and "gunpowder" in strat:
            if len(waves) > 1:
                tips.append(f"火药分{len(waves)}波({waves})，波间等12秒降爆抗")
            else:
                tips.append(f"需{gp_plan.get('gunpowder_needed', waves[0])}火药，留残血近战尾刀")

        if not plan.get("fireproof_rewards", True) and "gunpowder" in strat:
            avoid.append(f"严禁火药炸死{label}，留残血近战补刀防烧毁掉落")
        if strat == "bunnymen_and_abigail":
            avoid.append("兔人围杀蜂王严禁携带肉类、蛋或火腿棒")
        if strat == "wicker_tentacle_trap":
            avoid.append("触手书阵必须远离营地40格以上")

        if ready:
            next_steps.append(f"{label}逃课就绪，按{strat_label}执行")
        elif missing:
            top_miss = "、".join(f"{k}×{v}" for k, v in list(missing.items())[:3])
            next_steps.append(f"补齐{label}逃课缺口：{top_miss}")

        if boss_in_enemies:
            tier = TIER_CRITICAL if (not ready or blocking) else TIER_HIGH
        elif ready:
            tier = TIER_HIGH
        else:
            tier = TIER_MEDIUM

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_boss_cheese_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="boss_cheese",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="DST Boss cheese strategy, gunpowder wave cooldown math & readiness audit.",
    )


def _make_birdcage_economy_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_birdcage_economy import (
            evaluate_birdcage_economy,
            format_birdcage_brief,
        )
    except Exception:
        return None

    _BIRDCAGE_FIX = frozenset({"birdcage"})

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))

        has_explicit = any(
            extra.get(k) is not None
            for k in ("birdcage_goal", "target_rotteneggs", "seed_deficits", "target_crop")
        )
        if not has_explicit:
            if not _fixtures_have_any(ctx, _BIRDCAGE_FIX) and not _inv_has_any(self_obs, _BIRDCAGE_ITEMS):
                return {}

        fixtures = _collect_fixtures(ctx)
        goal = _clean_str(extra.get("birdcage_goal"), default="pierogi")
        target_rotteneggs = int(extra["target_rotteneggs"]) if _valid_num(extra.get("target_rotteneggs")) else 0

        plan = evaluate_birdcage_economy(
            self_obs,
            camp_fixtures=fixtures if fixtures else None,
            goal=goal,
            target_crop=extra.get("target_crop"),
            target_rotteneggs=target_rotteneggs,
            seed_deficits=extra.get("seed_deficits"),
        )
        if plan.get("paused"):
            return _wrap_plan(
                plan,
                tier=TIER_LOW,
                brief="",
                alerts=[],
                tips=[],
                avoid=[],
                next_steps=[],
            )

        stage = _clean_str(plan.get("stage"))
        cook_first = _as_list(plan.get("cook_first_queue"))
        feed_plan = _as_list(plan.get("feed_plan"))
        refresh_plan = _as_list(plan.get("egg_refresh_plan"))
        seed_plan = _as_list(plan.get("seed_convert_plan"))
        egg_routing = _as_dict(plan.get("egg_routing"))
        directives = _as_dict(ctx.get("directives"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if cook_first:
            avoid.append("鸟笼拒吃生怪物肉，须先在火堆烤熟再喂鸟换蛋")
            next_steps.append("先烤熟生怪物肉再喂鸟换鲜蛋")

        if plan.get("low_hunger"):
            avoid.append("饱食度偏低时勿将大肉拿去喂鸟")

        if egg_routing.get("keep_out_of_icebox"):
            tips.append("火药链目标：鲜蛋留在冰箱外自然腐烂制臭鸡蛋")
        elif refresh_plan:
            tips.append("临期熟蛋回喂鸟笼可刷新100%新鲜蛋")
        elif seed_plan:
            tips.append("富余作物可喂鸟笼定向换取专属种子")

        if stage == "capture_bird":
            next_steps.append("用捕鸟陷阱配种子捉活鸟放入空鸟笼")
        elif stage == "build_birdcage" and _inv_has_any(self_obs, _BIRDCAGE_ITEMS):
            tips.append("建鸟笼(2莎草纸+6金块+2种子)可把怪物肉转为安全鲜蛋")
        elif feed_plan and not next_steps:
            next_steps.append("将熟怪物肉或临期小肉喂鸟笼换鲜蛋")

        actionable = bool(cook_first or feed_plan or refresh_plan or seed_plan or stage == "capture_bird")
        if directives.get("suppress_production"):
            tier = TIER_LOW
        elif cook_first:
            tier = TIER_HIGH
        elif actionable:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            brief=format_birdcage_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="birdcage_economy",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Birdcage egg economy, raw monstermeat cook-first guard & rotten-egg/seed chain.",
    )


def _make_cave_expedition_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.expedition.buddy_cave_expedition import (
            evaluate_cave_readiness,
            format_cave_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        is_cave = _obs_is_cave(self_obs, extra)
        explicit_target = _clean_str(extra.get("cave_target")).lower()
        target_res = _clean_str(extra.get("target_resource")).lower()

        has_cave_signal = (
            is_cave
            or bool(explicit_target)
            or bool(extra.get("cave_expedition"))
            or target_res in _CAVE_TARGETS
            or _obs_entities_have_any(self_obs, _CAVE_ENTITIES)
            or _fixtures_have_any(ctx, _CAVE_ENTITIES)
        )
        if not has_cave_signal:
            return {}

        if explicit_target:
            target = explicit_target
        elif _obs_entities_have_any(self_obs, frozenset({"bunnyman", "rabbithouse"})) or _fixtures_have_any(
            ctx, frozenset({"rabbithouse"})
        ) or target_res == "manrabbit_tail":
            target = "bunnymen"
        elif _obs_entities_have_any(
            self_obs, frozenset({"ancient_altar", "ancient_altar_broken", "ruins_statue_head", "ruins_statue_mage"})
        ) or target_res in ("ruins", "thulecite"):
            target = "ruins"
        else:
            target = "lightbulb"

        plan = evaluate_cave_readiness(
            self_obs,
            peer_obs,
            target=target,
            season=_obs_season(ctx) or None,
        )

        meat_violations = _as_list(plan.get("meat_ban_violations"))
        ready = bool(plan.get("ready_to_enter"))
        missing = _as_list(plan.get("missing_prerequisites"))
        turnaround_s = plan.get("turnaround_light_s", 0.0)
        target_label = _clean_str(plan.get("target_label"), default=target)

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if meat_violations:
            alerts.append("兔人肉类禁令触发，立刻清空肉/蛋/火腿棒")
            avoid.append("靠近洞穴兔人严禁携带肉类、蛋、肉料理或火腿棒")
            next_steps.append("先将背包与装备中的肉/蛋/火腿棒存回营地")

        if ready:
            tips.append(f"下洞({target_label})就绪，光照余量低于{int(round(float(turnaround_s)))}秒前返程")
        else:
            if not meat_violations:
                avoid.append(f"下洞({target_label})条件未达标，暂禁盲目进洞")
            if missing and not next_steps:
                next_steps.append("补齐便携光照(>=150秒)、护甲与安全口粮后再下洞")

        if meat_violations:
            tier = TIER_CRITICAL
        elif is_cave and not ready:
            tier = TIER_HIGH
        elif ready:
            tier = TIER_MEDIUM
        else:
            tier = TIER_HIGH if target == "bunnymen" else TIER_MEDIUM

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_cave_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="cave_expedition",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Cave expedition readiness gate, Bunnyman meat-ban guard & light turnaround budget.",
    )


def _make_hound_arena_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_hound_arena import (
            evaluate_hound_trap_field,
            format_hound_arena_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        anchor = ctx.get("camp_anchor")
        if anchor is None:
            return {}

        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        explicit_traps = extra.get("existing_traps")
        has_signal = (
            bool(explicit_traps)
            or bool(extra.get("hound_arena_check"))
            or _fixtures_have_any(ctx, _TRAP_PREFABS)
            or _inv_has_any(self_obs, _TRAP_PREFABS | frozenset({"houndstooth"}))
            or (peer_obs is not None and _inv_has_any(peer_obs, _TRAP_PREFABS | frozenset({"houndstooth"})))
            or _obs_entities_have_any(self_obs, _HOUND_ENEMIES)
        )
        if not has_signal:
            return {}

        fixtures = _collect_fixtures(ctx)
        traps = explicit_traps if explicit_traps is not None else [
            f for f in fixtures
            if isinstance(f, Mapping)
            and _clean_str(f.get("prefab") or f.get("name")).lower() in _TRAP_PREFABS
        ]

        plan = evaluate_hound_trap_field(
            anchor,
            existing_traps=traps,
            inventory=_extract_inventory_raw(self_obs),
            peer_inventory=_extract_inventory_raw(peer_obs) if peer_obs else None,
            day=_obs_day(self_obs),
            season=_obs_season(ctx) or "autumn",
            existing_structures=fixtures if fixtures else None,
            hazard_zones=ctx.get("hazard_zones"),
        )

        fire_risk = bool(plan.get("fire_hound_camp_risk"))
        too_close = int(plan.get("too_close_to_camp_count") or 0)
        sprung = int(plan.get("sprung_count") or 0)
        carried = int(plan.get("carried_traps") or 0)
        craftable = int(plan.get("craftable_now") or 0)

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if fire_risk or too_close > 0:
            alerts.append("犬牙陷阱距营地过近，火猎犬死亡易烧家")
            avoid.append("严禁在距营地18格内布设犬牙陷阱，须外移至22-34格")
            next_steps.append("拆除过近犬牙陷阱并迁至安全偏置阵心")
        if sprung > 0:
            next_steps.append(f"及时重置{sprung}个已触发犬牙陷阱")
        elif carried > 0:
            next_steps.append(f"将随身{carried}个犬牙陷阱布设到外围阵心")
        elif craftable > 0:
            tips.append(f"材料充足，可制作{craftable}个犬牙陷阱补强狗阵")

        center = _as_dict(plan.get("arena_center"))
        if center and "distance_from_camp" in center:
            tips.append(
                f"狗阵目标{plan.get('deployed_count', 0)}/{plan.get('target_count', 6)}，距营{center['distance_from_camp']:.0f}格"
            )

        if fire_risk or too_close > 0:
            tier = TIER_CRITICAL
        elif sprung > 0 or carried > 0:
            tier = TIER_HIGH
        elif craftable > 0:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_hound_arena_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="hound_arena",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Camp-offset Tooth Trap arena layout, Fire Hound burn guard & supply planner.",
    )


def _make_water_ice_manager_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_water_ice_manager import (
            evaluate_ice_and_water,
            format_ice_water_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None
        season = _obs_season(ctx)

        containers = extra.get("containers")
        if containers is None:
            containers = self_obs.get("containers")

        has_signal = (
            season in ("winter", "spring", "summer")
            or bool(extra.get("water_ice_check"))
            or bool(extra.get("has_glacier_landmark"))
            or _inv_has_any(self_obs, _WATER_ICE_ITEMS)
            or (peer_obs is not None and _inv_has_any(peer_obs, _WATER_ICE_ITEMS))
            or _containers_have_any(containers, _WATER_ICE_ITEMS)
        )
        if not has_signal:
            return {}

        fixtures = _collect_fixtures(ctx)
        has_glacier = bool(
            extra.get("has_glacier_landmark")
            or _obs_entities_have_any(self_obs, frozenset({"rock_ice", "glacier"}))
            or _entries_have_any(extra.get("explore_landmarks"), frozenset({"rock_ice", "glacier"}))
        )

        plan = evaluate_ice_and_water(
            self_obs,
            peer_obs,
            camp_fixtures=fixtures if fixtures else None,
            containers=containers,
            season=season or None,
            remaining_days=_obs_remaining_days(self_obs),
            has_glacier_landmark=has_glacier,
        )

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        melt_risk = bool(plan.get("melt_risk"))
        strict_rat = bool(plan.get("strict_rationing"))
        forbid_filler = bool(plan.get("forbid_filler_ice"))
        pond_status = _clean_str(plan.get("pond_status"))
        ice_deficit = int(plan.get("ice_deficit") or 0)
        firesuppressor_built = bool(plan.get("firesuppressor_built"))

        if melt_risk:
            alerts.append("随身冰块有融化风险，速存冰箱")
            next_steps.append("尽快将随身冰块存入已核验冰箱保鲜")
        if season == "summer" and not firesuppressor_built:
            alerts.append("夏季未建雪球机，优先保15冰防自燃")
        if forbid_filler or strict_rat:
            avoid.append("夏季稀缺冰块严禁作烹饪锅廉价填充物")
        if pond_status == "frozen":
            avoid.append("冬季淡水塘结冰，勿白跑灌水壶或造新壶")

        if season == "winter" and ice_deficit > 0:
            tips.append(f"冬季备冰还差{ice_deficit}块(目标30冰：雪球机+夏降温)")
            if plan.get("has_pickaxe"):
                next_steps.append("持鹤嘴锄挖冰川补足冬季30冰储备")
            else:
                next_steps.append("先备鹤嘴锄再赴冰川采冰")

        directives = _as_dict(ctx.get("directives"))
        if melt_risk or (season == "summer" and not firesuppressor_built):
            tier = TIER_HIGH
        elif directives.get("suppress_production"):
            tier = TIER_LOW
        elif ice_deficit > 0 or strict_rat or pond_status == "frozen":
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            brief=format_ice_water_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="water_ice_manager",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Winter glacier ice mining, icebox preservation, summer rationing & frozen pond guard.",
    )


def _make_ruins_clockwork_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.expedition.buddy_ruins_clockwork import (
            evaluate_gear_plan,
            format_clockwork_brief,
        )
    except Exception:
        return None

    _CORE_GEAR_STRUCTURES = frozenset({"icebox", "firesuppressor"})

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        needed = extra.get("needed_structures")
        has_explicit = (needed is not None) or bool(extra.get("gear_check"))
        has_entity_or_gear = (
            _inv_has_any(self_obs, frozenset({"gears"}))
            or (peer_obs is not None and _inv_has_any(peer_obs, frozenset({"gears"})))
            or _obs_entities_have_any(self_obs, _CLOCKWORK_ENTITIES)
            or _entries_have_any(extra.get("explore_landmarks"), _CLOCKWORK_ENTITIES | frozenset({"desert", "graveyard"}))
        )

        fixtures = _collect_fixtures(ctx)
        built_core = {
            _clean_str(f.get("prefab") or f.get("name")).lower()
            for f in fixtures
            if isinstance(f, Mapping)
            and _clean_str(f.get("prefab") or f.get("name")).lower() in _CORE_GEAR_STRUCTURES
        }
        needs_core_gears = (
            (bool(fixtures) or ctx.get("camp_anchor") is not None)
            and len(built_core) < len(_CORE_GEAR_STRUCTURES)
            and _obs_day(self_obs) >= 4
        )

        if not (has_explicit or has_entity_or_gear or needs_core_gears):
            return {}

        kwargs: dict[str, Any] = {
            "existing_structures": fixtures if fixtures else None,
            "explore_landmarks": extra.get("explore_landmarks"),
            "season": _obs_season(ctx) or None,
        }
        if needed is not None:
            kwargs["needed_structures"] = needed

        plan = evaluate_gear_plan(self_obs, peer_obs, **kwargs)
        deficit = int(plan.get("gear_deficit") or 0)
        strategy = _clean_str(plan.get("strategy"))
        ready = bool(plan.get("ready_to_execute"))
        safety = _as_dict(plan.get("safety_checks"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if deficit <= 0:
            if not has_explicit and not has_entity_or_gear:
                return {}
            tips.append("核心建筑齿轮储备充足，可建造冰箱/雪球机")
            tier = TIER_LOW
        else:
            if strategy == "tumbleweed_desert":
                tips.append(f"尚缺{deficit}齿轮，优先派温蒂去沙漠采风滚草(零战斗)")
                avoid.append("徒手无甲严禁主动挑衅发条怪")
                next_steps.append("赴沙漠采风滚草零战斗获取齿轮")
            elif strategy == "rook_charge_cheese":
                tips.append(f"尚缺{deficit}齿轮，可穿护甲引战车冲锋撞毁发条白嫖")
                next_steps.append("穿护甲引战车撞毁周围发条怪与雕塑")
            elif strategy == "grave_digging":
                tips.append(f"尚缺{deficit}齿轮，理智充足时可铲子挖坟(每次-10理智)")
                avoid.append("理智低于45%时禁止挖坟防影怪")
                next_steps.append("保持高理智用铲子挖坟获取齿轮")
            elif strategy == "clockwork_combat":
                tips.append(f"尚缺{deficit}齿轮，护甲武器齐备可稳健击杀发条")
                next_steps.append("穿护甲走位击杀骑士或满血带补给清主教")
            else:
                alerts.append(f"缺{deficit}齿轮且当前战力不足")
                avoid.append("未备齐护甲武器与回血前严禁硬刚发条主教/战车")
                next_steps.append("先备护甲武器或改走沙漠风滚草零战斗路线")

            if safety.get("grave_dig_blocked"):
                avoid.append("理智过低已拦截挖坟，先恢复理智")

            directives = _as_dict(ctx.get("directives"))
            if directives.get("suppress_production"):
                tier = TIER_LOW
            elif not ready and _obs_entities_have_any(self_obs, _CLOCKWORK_ENTITIES):
                tier = TIER_HIGH
            else:
                tier = TIER_MEDIUM

        return _wrap_plan(
            plan,
            tier=tier,
            brief=format_clockwork_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="ruins_clockwork",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Gear deficit audit, Rook charge cheese, tumbleweed & grave-digging safety planner.",
    )


def _make_bee_honey_farm_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_bee_honey_farm import (
            evaluate_bee_farm,
            format_bee_farm_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        has_signal = (
            bool(extra.get("bee_farm_check"))
            or (extra.get("nearby_flowers") is not None)
            or _fixtures_have_any(ctx, frozenset({"beebox"}))
            or _obs_entities_have_any(self_obs, _BEE_ENTITIES)
            or _inv_has_any(self_obs, _BEE_ITEMS)
        )
        if not has_signal:
            return {}

        fixtures = _collect_fixtures(ctx)
        plan = evaluate_bee_farm(
            self_obs,
            peer_obs,
            camp_anchor=ctx.get("camp_anchor"),
            camp_fixtures=fixtures if fixtures else None,
            nearby_flowers=extra.get("nearby_flowers", 0),
            season=_obs_season(ctx) or None,
            hazard_zones=ctx.get("hazard_zones"),
        )

        too_close = int(plan.get("too_close_to_camp_count") or 0)
        spring_bees = bool(plan.get("spring_hostile_bees"))
        abigail_soothe = bool(plan.get("wendy_abigail_soothe_required"))
        ready_cnt = int(plan.get("ready_to_harvest_count") or 0)
        safe_harvest = bool(plan.get("safe_to_harvest"))
        stage = _clean_str(plan.get("stage"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if too_close > 0:
            alerts.append("蜂箱距营地过近(<24格)，春季红蜂会袭营")
            avoid.append("严禁将蜂箱建在距营地24格内，须外移至26-42格")
        if spring_bees:
            alerts.append("春季蜜蜂全红主动攻击，无蜂帽勿靠近")
            avoid.append("春季无养蜂帽严禁强行采蜜")
        if abigail_soothe:
            avoid.append("温蒂靠近自家蜂箱须将阿比盖尔切为安抚模式")

        if ready_cnt > 0 and safe_harvest:
            next_steps.append(f"安全收取{ready_cnt}座就绪蜂箱的蜂蜜")
        elif stage == "need_beehat":
            next_steps.append("先制养蜂帽(8蜘蛛丝+1草绳)再采蜜")
        elif stage == "plant_flowers":
            tips.append("蜂箱周边需补种至少6朵花以加速产蜜")

        if too_close > 0 or (spring_bees and (ready_cnt > 0 or not plan.get("has_beehat"))):
            tier = TIER_CRITICAL if (too_close > 0 and spring_bees) else TIER_HIGH
        elif ready_cnt > 0 and safe_harvest:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_bee_farm_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="bee_honey_farm",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Spring red-bee safety, beebox camp-offset placement, beehat guard & honey routing.",
    )


def _make_pig_bunnyman_ally_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_pig_bunnyman_ally import (
            evaluate_ally_hiring,
            format_ally_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        moon_phase = _obs_moon_phase(self_obs, extra)
        full_moon = _is_full_moon_signal(self_obs, extra)
        phase = _clean_str(_as_dict(self_obs.get("world")).get("phase") or self_obs.get("phase")).lower()

        has_explicit = any(
            extra.get(k) is not None for k in ("ally_goal", "nearby_allies", "ally_check")
        )
        has_allies = (
            _obs_entities_have_any(self_obs, _ALLY_ENTITIES)
            or _fixtures_have_any(ctx, frozenset({"pighouse", "rabbithouse"}))
        )
        full_moon_pig_risk = full_moon and (has_allies or phase in ("dusk", "night"))

        if not (has_explicit or has_allies or full_moon_pig_risk):
            return {}

        goal = _clean_str(extra.get("ally_goal"))
        if not goal:
            if _obs_entities_have_any(self_obs, frozenset({"bunnyman", "rabbithouse"})) or _fixtures_have_any(
                ctx, frozenset({"rabbithouse"})
            ):
                goal = "beequeen_army" if _obs_entities_have_any(self_obs, frozenset({"beequeen"})) else "combat_escort"
            else:
                goal = "chop_wood"

        is_cave = _obs_is_cave(self_obs, extra)
        plan = evaluate_ally_hiring(
            self_obs,
            goal=goal,
            season=_obs_season(ctx) or None,
            moon_phase=moon_phase,
            is_cave=is_cave,
            nearby_allies=extra.get("nearby_allies"),
        )

        blocking = _as_list(plan.get("blocking_reasons"))
        meat_violations = _as_list(plan.get("meat_ban_violations"))
        ally_type = _clean_str(plan.get("ally_type"), default="pigman")
        allowed = bool(plan.get("allowed"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        is_fm_block = any("full_moon" in str(r) for r in blocking)
        if is_fm_block:
            alerts.append("满月猪人会变疯猪，严禁雇佣靠近")
            avoid.append("满月期间严禁雇佣或停留在户外猪人附近")
            next_steps.append("远离猪村与户外猪人，待满月结束再雇佣")

        if meat_violations:
            alerts.append("携带肉/蛋/火腿棒会遭兔人围攻")
            avoid.append("雇佣或靠近兔人前须清空所有肉类、蛋和火腿棒")
            next_steps.append("先卸下并存回全部肉/蛋/火腿棒再找兔人")

        if plan.get("wendy_abigail_soothe_required"):
            avoid.append("温蒂雇佣猪人前须将阿比盖尔切为安抚模式")

        if ally_type == "pigman" and goal != "farm_werepig":
            avoid.append("单只猪人最多喂3块怪物肉(>=4块会变疯猪)")

        if allowed:
            bribe = _clean_str(plan.get("bribe_item"), default="monstermeat")
            tips.append(f"可安全用{bribe}雇佣{plan.get('recommended_count', 1)}名{'猪人' if ally_type == 'pigman' else '兔人'}")
            next_steps.append(f"喂{bribe}雇佣随从协助{plan.get('goal_label', goal)}")

        if is_fm_block or meat_violations:
            tier = TIER_CRITICAL
        elif not allowed and blocking:
            tier = TIER_HIGH if has_allies else TIER_LOW
        elif allowed:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_ally_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="pig_bunnyman_ally",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Pigman/Bunnyman hiring planner, Full Moon Werepig block & 4-monstermeat/meat-ban guards.",
    )


def _make_drying_rack_manager_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_drying_rack_manager import (
            evaluate_drying_racks,
            format_drying_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))

        has_racks = _fixtures_have_any(ctx, frozenset({"meatrack"}))
        has_meat = _inv_has_any(self_obs, _DRYABLE_OR_JERKY_ITEMS)
        has_explicit = bool(extra.get("drying_rack_check")) or (extra.get("target_racks") is not None)

        if not (has_racks or has_meat or has_explicit):
            return {}

        fixtures = _collect_fixtures(ctx)
        is_raining = _obs_is_raining(self_obs, extra)
        target_racks = int(extra["target_racks"]) if _valid_num(extra.get("target_racks")) else 4

        plan = evaluate_drying_racks(
            self_obs,
            camp_fixtures=fixtures if fixtures else None,
            season=_obs_season(ctx) or None,
            is_raining=is_raining,
            target_racks=target_racks,
        )

        rain_paused = bool(plan.get("rain_paused"))
        harvest_actions = _as_list(plan.get("harvest_actions"))
        load_actions = _as_list(plan.get("load_actions"))
        directives = _as_dict(ctx.get("directives"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if rain_paused:
            alerts.append("雨天晾晒暂停，先收已好肉干")
            avoid.append("降雨期间暂停往空晒肉架挂生肉")
        if plan.get("defer_until_cookpot"):
            avoid.append("木炭不足时优先造烹饪锅(6炭)，暂缓建晒肉架")
        if plan.get("low_hunger_meat_protected"):
            avoid.append("低饱食时保留生肉直接做饭，勿挂晾晒")
        if plan.get("monster_jerky_warning"):
            avoid.append("怪物肉干扣血理智，仅作锅内填料勿直接吃")

        if harvest_actions:
            next_steps.append(f"优先收取{len(harvest_actions)}架已晾好的肉干防腐烂")
        elif load_actions and not rain_paused:
            next_steps.append(f"将高收益生肉挂上{len(load_actions)}座空晒肉架")

        if plan.get("wickerbottom_sanity_priority"):
            tips.append("老奶奶不可睡觉，大肉干(+15理智/+20血)是核心续航")

        if rain_paused and (harvest_actions or has_racks):
            tier = TIER_HIGH
        elif harvest_actions:
            tier = TIER_MEDIUM
        elif directives.get("suppress_production"):
            tier = TIER_LOW
        elif load_actions:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            brief=format_drying_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="drying_rack_manager",
        fn=_run,
        default_tier=TIER_LOW,
        enabled=True,
        description="Drying rack cluster manager, jerky ROI ranking, rain-pause & cookpot charcoal guard.",
    )


def _make_shadow_magic_prep_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_shadow_magic_prep import (
            evaluate_magic_progression,
            format_magic_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None

        has_signal = (
            bool(extra.get("magic_prep_check"))
            or _fixtures_have_any(ctx, _MAGIC_FIXTURES)
            or _inv_has_any(self_obs, _MAGIC_ITEMS)
            or (peer_obs is not None and _inv_has_any(peer_obs, _MAGIC_ITEMS))
            or _obs_entities_have_any(self_obs, _MAGIC_ENTITIES)
        )
        if not has_signal:
            return {}

        fixtures = _collect_fixtures(ctx)
        plan = evaluate_magic_progression(
            self_obs,
            peer_obs,
            camp_fixtures=fixtures if fixtures else None,
            season=_obs_season(ctx) or None,
            moon_phase=_obs_moon_phase(self_obs, extra),
        )

        nf_plan = _as_dict(plan.get("nightmarefuel_plan"))
        evil_fl = _as_dict(nf_plan.get("passive_evil_flower"))
        shadow_farm = _as_dict(nf_plan.get("shadow_farming"))
        sanity_floor_hit = (
            evil_fl.get("allowed") is False
            and _clean_str(evil_fl.get("status")) == "sanity_too_low"
        )
        shadow_unsafe = (
            shadow_farm.get("allowed") is False
            and _clean_str(shadow_farm.get("status")) == "shadow_farming_unsafe"
        )

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if sanity_floor_hit:
            alerts.append("理智跌破35%底线，停采恶魔花防影怪")
            avoid.append("理智低于35%严禁继续采恶魔花")
        if shadow_unsafe:
            avoid.append("血量(<75%)或护甲武器/回理智未齐时严禁主动刷影怪")

        ready_kits = [
            label
            for flag, label in (
                ("panflute_ready", "排箫"),
                ("book_sleep_ready", "催眠书"),
                ("book_tentacles_ready", "触手书"),
                ("darksword_ready", "影刀"),
            )
            if plan.get(flag)
        ]
        if ready_kits:
            tips.append(f"魔法Boss套件可制：{'、'.join(ready_kits)}")

        milestone = _clean_str(plan.get("next_milestone"))
        if sanity_floor_hit:
            next_steps.append("先吃肉干/烤绿蘑菇/太妃糖恢复理智再采噩梦燃料")
        elif milestone == "build_researchlab4":
            next_steps.append("推进一级魔法灵子分解器(4活兔+4木板+高礼帽)")
        elif milestone == "build_researchlab3":
            next_steps.append("推进二级魔法暗影操控器(3活木+1紫宝石+7噩梦燃料)")

        directives = _as_dict(ctx.get("directives"))
        if sanity_floor_hit:
            tier = TIER_CRITICAL if _obs_entities_have_any(self_obs, frozenset({"crawlinghorror", "terrorbeak"})) else TIER_HIGH
        elif directives.get("suppress_production"):
            tier = TIER_LOW
        elif ready_kits or milestone in ("build_researchlab4", "build_researchlab3"):
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_magic_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="shadow_magic_prep",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Shadow Magic tech ladder, evil-flower 35% sanity floor & shadow-farming safety gate.",
    )


def _make_thermal_stone_manager_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.survival.buddy_thermal_stone_manager import (
            evaluate_thermal_stone,
            format_thermal_stone_brief,
        )
    except Exception:
        return None

    _HEATROCK_SET = frozenset({"heatrock"})

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        self_obs = _as_dict(ctx.get("self_obs"))
        peer_obs = ctx.get("peer_obs") if isinstance(ctx.get("peer_obs"), dict) else None
        season = _obs_season(ctx)
        rem_days = _obs_remaining_days(self_obs)

        containers = extra.get("containers")
        if containers is None:
            containers = self_obs.get("containers")

        prep_window = (
            season in ("autumn", "spring")
            and rem_days is not None
            and rem_days <= 5.0
        )
        has_signal = (
            season in ("winter", "summer")
            or prep_window
            or bool(extra.get("thermal_stone_check"))
            or _inv_has_any(self_obs, _HEATROCK_SET)
            or (peer_obs is not None and _inv_has_any(peer_obs, _HEATROCK_SET))
            or _containers_have_any(containers, _HEATROCK_SET)
        )
        if not has_signal:
            return {}

        fixtures = _collect_fixtures(ctx)
        plan = evaluate_thermal_stone(
            self_obs,
            peer_obs,
            camp_fixtures=fixtures if fixtures else None,
            containers=containers,
            season=season or None,
        )

        risk = _clean_str(plan.get("risk"))
        status = _clean_str(plan.get("status"))
        action = _clean_str(plan.get("recommended_action"))
        forbid_icebox = bool(plan.get("forbid_icebox_storage"))
        needs_repair = bool(plan.get("needs_repair"))
        dual_swap = bool(plan.get("dual_stone_swap_available"))
        antlion_ready = bool(plan.get("antlion_freeze_ready"))

        alerts: list[str] = []
        tips: list[str] = []
        avoid: list[str] = []
        next_steps: list[str] = []

        if risk == "freezing_stone" or status == "recharge_now":
            alerts.append("冬季暖石过冷(<15°C)，防冻伤")
            next_steps.append("立刻靠近火坑烤热暖石至>=60°C再外出")
        elif risk == "overheating_stone" or status == "rechill_now":
            alerts.append("夏季暖石过热(>=45°C)，防中暑")
            avoid.append("夏季严禁揣着发烫暖石赶路")
            next_steps.append("立刻用冰箱或冷火坑冷却暖石至<=5°C")

        if forbid_icebox:
            avoid.append("冬季严禁将暖石放进冰箱")

        if needs_repair:
            tool = _clean_str(plan.get("recommended_repair_tool"))
            if tool:
                tips.append(f"暖石耐久低于25%，尽快用{tool}修补防碎")
            else:
                tips.append("暖石耐久低于25%，尽快准备针线包修补")

        if dual_swap:
            next_steps.append("营地备石已就绪，可直接双暖石轮换")
        elif action == "craft_heatrock":
            next_steps.append("材料齐备，尽快在二本旁制作暖石")
        elif status == "missing_heatrock" and season in ("winter", "summer"):
            tips.append("冬夏缺暖石(10石头+1鹤嘴锄+3燧石，需二本)")

        if antlion_ready:
            tips.append("冰暖石(<=5°C)就绪，可用于冻住夏季蚁狮")

        if risk in ("freezing_stone", "overheating_stone") or status in ("recharge_now", "rechill_now"):
            tier = TIER_CRITICAL
        elif status == "missing_heatrock" and season in ("winter", "summer"):
            tier = TIER_HIGH
        elif needs_repair or dual_swap or antlion_ready or action in ("warm_before_leaving", "chill_before_leaving"):
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW

        return _wrap_plan(
            plan,
            tier=tier,
            required=(tier == TIER_CRITICAL),
            brief=format_thermal_stone_brief(plan),
            alerts=alerts,
            tips=tips,
            avoid=avoid,
            next_steps=next_steps,
        )

    return AdvisorPlugin(
        name="thermal_stone_manager",
        fn=_run,
        default_tier=TIER_HIGH,
        enabled=True,
        description="Thermal Stone (heatrock) seasonal charging/chilling, dual-stone swap, repair & Antlion freeze.",
    )


_V3_FACTORIES: tuple[tuple[str, Callable[[], AdvisorPlugin | None]], ...] = (
    ("boss_cheese", _make_boss_cheese_plugin),
    ("birdcage_economy", _make_birdcage_economy_plugin),
    ("cave_expedition", _make_cave_expedition_plugin),
    ("hound_arena", _make_hound_arena_plugin),
    ("water_ice_manager", _make_water_ice_manager_plugin),
    ("ruins_clockwork", _make_ruins_clockwork_plugin),
    ("bee_honey_farm", _make_bee_honey_farm_plugin),
    ("pig_bunnyman_ally", _make_pig_bunnyman_ally_plugin),
    ("drying_rack_manager", _make_drying_rack_manager_plugin),
    ("shadow_magic_prep", _make_shadow_magic_prep_plugin),
    ("thermal_stone_manager", _make_thermal_stone_manager_plugin),
)


# ---------------------------------------------------------------------------
# Public Registration & Full-Hub Factory API
# ---------------------------------------------------------------------------


def _resolve_registry(hub_or_registry: Any) -> AdvisorRegistry:
    if isinstance(hub_or_registry, AdvisorRegistry):
        return hub_or_registry
    if isinstance(hub_or_registry, ExtendedAdvisorHub):
        return hub_or_registry.registry
    reg = getattr(hub_or_registry, "registry", None)
    if isinstance(reg, AdvisorRegistry):
        return reg
    if hasattr(hub_or_registry, "register") and callable(hub_or_registry.register):
        return hub_or_registry
    raise TypeError(
        "register_v3_plugins expects an ExtendedAdvisorHub or AdvisorRegistry"
    )


def _resolve_enabled_flag(
    name: str,
    enabled: bool | Mapping[str, bool] | Iterable[str] | None,
) -> bool:
    if enabled is None:
        return True
    if isinstance(enabled, bool):
        return enabled
    if isinstance(enabled, Mapping):
        if name in enabled:
            return bool(enabled[name])
        return True
    if isinstance(enabled, (str, bytes)):
        return name == str(enabled).strip()
    return name in {_clean_str(x) for x in enabled}


def register_v3_plugins(
    hub_or_registry: ExtendedAdvisorHub | AdvisorRegistry,
    *,
    enabled: bool | Mapping[str, bool] | Iterable[str] | None = None,
    timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS,
    replace: bool = True,
) -> list[str]:
    """Register all 11 Wave 5-6 specialist advisor plugins onto a hub or registry.

    Returns the list of registered plugin names in deterministic registration order.
    Optional modules that fail to import are skipped cleanly without raising.
    """
    registry = _resolve_registry(hub_or_registry)
    eff_timeout = (
        float(timeout_warn_ms)
        if _valid_num(timeout_warn_ms) and float(timeout_warn_ms) >= 0.0
        else DEFAULT_TIMEOUT_WARN_MS
    )

    registered: list[str] = []
    for name, factory in _V3_FACTORIES:
        plugin = factory()
        if plugin is None:
            continue
        plugin.enabled = _resolve_enabled_flag(name, enabled)
        plugin.timeout_warn_ms = eff_timeout
        registry.register(plugin, replace=replace)
        registered.append(plugin.name)

    return registered


def build_full_extended_hub(**kwargs: Any) -> ExtendedAdvisorHub:
    """Build an ``ExtendedAdvisorHub`` with all 14 Wave 3-4 + 11 Wave 5-6 plugins.

    Combined with the 9 core ``AdvisorHub`` modules, this orchestrates all 34
    specialist advisors in deterministic order with exception isolation.

    Accepted optional kwargs:
    - ``hub``, ``registry``, ``include_optional`` (default True), ``timeout_warn_ms``
      (forwarded to ``ExtendedAdvisorHub``).
    - ``v3_enabled`` or ``enabled`` (forwarded to ``register_v3_plugins``).
    """
    hub_kwargs = dict(kwargs)
    v3_enabled = hub_kwargs.pop("v3_enabled", hub_kwargs.pop("enabled", None))
    timeout_warn_ms = hub_kwargs.get("timeout_warn_ms", DEFAULT_TIMEOUT_WARN_MS)

    ext_hub = ExtendedAdvisorHub(**hub_kwargs)
    register_v3_plugins(
        ext_hub,
        enabled=v3_enabled,
        timeout_warn_ms=timeout_warn_ms,
    )
    return ext_hub


__all__ = [
    "V3_PLUGIN_NAMES",
    "build_full_extended_hub",
    "register_v3_plugins",
]
