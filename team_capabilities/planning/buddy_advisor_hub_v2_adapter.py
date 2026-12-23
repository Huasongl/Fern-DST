"""Pluggable advisor registry and extended orchestration adapter for DST-Buddy.

Wraps ``AdvisorHub`` (from ``buddy_advisor_hub.py``) without modifying it, adding:
- ``AdvisorPlugin`` & ``AdvisorRegistry``: hot-pluggable registration, per-plugin
  enable/disable flags, deterministic execution order, strict exception isolation,
  and per-plugin ``time.perf_counter()`` latency telemetry with slow-plugin alerts.
- Built-in safe adapters for all Wave 3 & Wave 4 specialist modules:
  ``night_safety``, ``boss_hound``, ``equipment_planner``, ``fuel_manager``,
  ``wicker_books``, ``storage_policy``, ``transplant_planner``, ``recipes_planner``,
  ``respawn_recovery``, ``explore_memory``, ``placement_guard``, ``biome_route``,
  ``crafting_tree``, and ``action_validator``.
- ``ExtendedAdvisorHub``: runs core ``AdvisorHub.evaluate_turn(...)`` first,
  propagates world switches to stateful plugins, executes enabled plugins with
  core directives & ``world_id``, and merges core + plugin briefs through
  ``buddy_prompt_budget.pack_prompt_sections`` while preserving Tier 0 safety
  alerts and manual commands verbatim.

Design guarantees:
- Zero file I/O, zero network/model calls, zero input mutation.
- Thread-safe registry & hub operations.
- Zero-exception plugin isolation: a crashing plugin never breaks core hub or
  sibling plugins.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import math
import os
import sys
import threading
import time
from typing import Any

_ROOT_DIR = str(PROJECT_ROOT)
_FERN_PY = os.path.join(_ROOT_DIR, "Fern-DST", "python")
for _p in (_ROOT_DIR, _FERN_PY):
    if _p not in sys.path:
        sys.path.append(_p)

from team_capabilities.planning.buddy_advisor_hub import (  # noqa: E402
    AdvisorHub,
    adapt_avoid_zones_for_rendezvous,
)
from team_capabilities.planning.buddy_prompt_budget import (  # noqa: E402
    TIER_CRITICAL,
    TIER_HIGH,
    TIER_LOW,
    TIER_MEDIUM,
    pack_prompt_sections,
)

DEFAULT_EXTENDED_MAX_BRIEF_CHARS: int = 2200
DEFAULT_TIMEOUT_WARN_MS: float = 2.0

CORE_BUILTIN_PLUGINS: tuple[str, ...] = (
    "night_safety",
    "boss_hound",
    "equipment_planner",
    "fuel_manager",
    "wicker_books",
    "storage_policy",
    "transplant_planner",
    "recipes_planner",
)

OPTIONAL_BUILTIN_PLUGINS: tuple[str, ...] = (
    "respawn_recovery",
    "explore_memory",
    "placement_guard",
    "biome_route",
    "crafting_tree",
    "action_validator",
)

ALL_BUILTIN_PLUGINS: tuple[str, ...] = CORE_BUILTIN_PLUGINS + OPTIONAL_BUILTIN_PLUGINS

_TIER_ALIASES: dict[str, int] = {
    "0": TIER_CRITICAL,
    "critical": TIER_CRITICAL,
    "1": TIER_HIGH,
    "high": TIER_HIGH,
    "2": TIER_MEDIUM,
    "medium": TIER_MEDIUM,
    "3": TIER_LOW,
    "low": TIER_LOW,
}

_HUB_EVALUATE_KWARGS: frozenset[str] = frozenset(
    {
        "role",
        "household",
        "camp_anchor",
        "portal",
        "camp_fixtures",
        "needed_items",
        "daily_burn_per_buddy",
        "observed_burn_samples",
        "peer_disconnected",
        "interrupted_task",
        "manual_command",
        "chatter_enabled",
        "now",
        "milestone",
        "harvested_crops",
        "recent_events",
    }
)


# ---------------------------------------------------------------------------
# Pure Defensive Helpers (zero mutation)
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clean_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _normalize_world_id(world_id: Any) -> str:
    if isinstance(world_id, str):
        return world_id.strip()
    if type(world_id) is int:
        return str(world_id)
    return ""


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _normalize_tier(raw_tier: Any, fallback: int = TIER_MEDIUM) -> int:
    if isinstance(raw_tier, bool):
        return fallback
    if isinstance(raw_tier, int):
        if raw_tier <= TIER_CRITICAL:
            return TIER_CRITICAL
        if raw_tier >= TIER_LOW:
            return TIER_LOW
        return raw_tier
    if isinstance(raw_tier, str):
        key = raw_tier.strip().lower()
        if key in _TIER_ALIASES:
            return _TIER_ALIASES[key]
    return fallback


def _extract_inventory_raw(obs: dict[str, Any] | None) -> Any:
    if not isinstance(obs, dict):
        return {}
    buddy = _as_dict(obs.get("buddy"))
    if "inventory" in buddy and buddy["inventory"] is not None:
        return buddy["inventory"]
    return obs.get("inventory") or {}


def _extract_inventory_counts(obs: dict[str, Any] | None) -> dict[str, int]:
    raw = _extract_inventory_raw(obs)
    counts: dict[str, int] = {}
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            if isinstance(k, str) and k.strip() and _valid_num(v) and int(v) > 0:
                key = k.strip()
                counts[key] = counts.get(key, 0) + int(v)
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            prefab = item.get("prefab") or item.get("name") or item.get("item")
            if not isinstance(prefab, str) or not prefab.strip():
                continue
            qty = item.get("count", 1)
            if _valid_num(qty) and int(qty) > 0:
                key = prefab.strip()
                counts[key] = counts.get(key, 0) + int(qty)
    return counts


def _extract_buddy_pos(obs: dict[str, Any] | None) -> Any:
    if not isinstance(obs, dict):
        return None
    buddy = _as_dict(obs.get("buddy"))
    for candidate in (
        buddy.get("position"),
        buddy.get("pos"),
        obs.get("position"),
        obs.get("pos"),
    ):
        if candidate is not None:
            return candidate
    return None


def _extract_character(obs: dict[str, Any] | None) -> str | None:
    if not isinstance(obs, dict):
        return None
    buddy = _as_dict(obs.get("buddy"))
    raw = buddy.get("prefab") or buddy.get("character") or obs.get("character")
    cleaned = _clean_str(raw).lower()
    return cleaned or None


def _infer_meal_goal(self_obs: dict[str, Any], extra: dict[str, Any]) -> str:
    explicit = _clean_str(extra.get("meal_goal") or extra.get("recipe_goal")).lower()
    if explicit:
        return explicit
    buddy = _as_dict(self_obs.get("buddy"))
    health = buddy.get("health")
    health_max = buddy.get("health_max")
    if _valid_num(health):
        h_pct = (float(health) / float(health_max) * 100.0) if (_valid_num(health_max) and float(health_max) > 0) else float(health)
        if h_pct <= 50.0:
            return "health"
    sanity = buddy.get("sanity")
    sanity_max = buddy.get("sanity_max")
    if _valid_num(sanity):
        s_pct = (float(sanity) / float(sanity_max) * 100.0) if (_valid_num(sanity_max) and float(sanity_max) > 0) else float(sanity)
        if s_pct <= 40.0:
            return "sanity"
    return "hunger"


def _infer_farm_plant_count(self_obs: dict[str, Any], extra: dict[str, Any]) -> int:
    explicit = extra.get("farm_plants")
    if _valid_num(explicit) and int(explicit) >= 0:
        return int(explicit)
    farm = _as_dict(self_obs.get("farm"))
    plants = farm.get("plants") or farm.get("crops")
    if isinstance(plants, list):
        return len(plants)
    if _valid_num(farm.get("plant_count")) and int(farm["plant_count"]) >= 0:
        return int(farm["plant_count"])
    return 0


def _normalize_plugin_output(
    raw: Any,
    *,
    default_tier: int,
) -> tuple[Any, int, str, bool]:
    """Normalize a plugin callback return value into ``(result, tier, brief, required)``.

    Supported plugin return shapes:
    1. ``dict`` envelope with ``"result"`` key (and optional ``"brief"``/``"brief_text"``/
       ``"text"``, ``"tier"``, ``"required"``, ``"skip_brief"``).
    2. Plain ``dict`` (stored directly as ``result``; optional ``"brief"``/``"brief_text"``
       and ``"tier"`` extracted if present).
    3. 3-tuple ``(result, tier, brief_text)`` or 2-tuple ``(result, brief_text)``.
    4. Plain ``str`` (treated as brief text with ``{"brief": text}`` as result).
    5. ``None`` or arbitrary structured object (stored as result, empty brief).
    """
    tier = _normalize_tier(default_tier, TIER_MEDIUM)
    required = False
    brief = ""

    if raw is None:
        return None, tier, "", False

    if isinstance(raw, str):
        text = raw.strip()
        return {"brief": text}, tier, text, tier == TIER_CRITICAL

    if isinstance(raw, tuple):
        if len(raw) == 3:
            res_obj, raw_tier, raw_brief = raw
            tier = _normalize_tier(raw_tier, tier)
            brief = raw_brief.strip() if isinstance(raw_brief, str) else ""
            return res_obj, tier, brief, tier == TIER_CRITICAL
        if len(raw) == 2:
            res_obj, raw_brief = raw
            brief = raw_brief.strip() if isinstance(raw_brief, str) else ""
            return res_obj, tier, brief, tier == TIER_CRITICAL
        return raw, tier, "", False

    if isinstance(raw, dict):
        if "tier" in raw:
            tier = _normalize_tier(raw.get("tier"), tier)
        required = bool(raw.get("required", False)) or (tier == TIER_CRITICAL)
        skip_brief = bool(raw.get("skip_brief", False))
        if not skip_brief:
            for key in ("brief", "brief_text", "text"):
                val = raw.get(key)
                if isinstance(val, str) and val.strip():
                    brief = val.strip()
                    break
        result_payload = raw["result"] if "result" in raw else raw
        return result_payload, tier, brief, required

    return raw, tier, "", False


# ---------------------------------------------------------------------------
# Plugin Descriptor & Hot-Pluggable Registry
# ---------------------------------------------------------------------------


@dataclass
class AdvisorPlugin:
    """Declarative descriptor for a single pluggable advisor specialist."""

    name: str
    fn: Callable[[dict[str, Any]], Any]
    default_tier: int = TIER_MEDIUM
    enabled: bool = True
    timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS
    description: str = ""
    on_reset: Callable[[str | None], None] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Plugin name must be a non-empty string")
        self.name = self.name.strip()
        if not callable(self.fn):
            raise TypeError(f"Plugin '{self.name}' fn must be callable")
        self.default_tier = _normalize_tier(self.default_tier, TIER_MEDIUM)
        self.enabled = bool(self.enabled)
        if not _valid_num(self.timeout_warn_ms) or float(self.timeout_warn_ms) < 0.0:
            self.timeout_warn_ms = DEFAULT_TIMEOUT_WARN_MS
        else:
            self.timeout_warn_ms = float(self.timeout_warn_ms)
        self.description = str(self.description or "")
        if self.on_reset is not None and not callable(self.on_reset):
            raise TypeError(f"Plugin '{self.name}' on_reset must be callable or None")

    def to_metadata(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "default_tier": self.default_tier,
            "timeout_warn_ms": self.timeout_warn_ms,
            "description": self.description,
            "stateful": self.on_reset is not None,
        }


class AdvisorRegistry:
    """Thread-safe, deterministic, exception-isolated advisor plugin registry."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._plugins: dict[str, AdvisorPlugin] = {}

    def register(
        self,
        plugin_or_name: AdvisorPlugin | str,
        fn: Callable[[dict[str, Any]], Any] | None = None,
        default_tier: int = TIER_MEDIUM,
        enabled: bool = True,
        timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS,
        *,
        description: str = "",
        on_reset: Callable[[str | None], None] | None = None,
        replace: bool = True,
    ) -> AdvisorPlugin:
        """Register a named plugin or an ``AdvisorPlugin`` descriptor."""
        if isinstance(plugin_or_name, AdvisorPlugin):
            plugin = plugin_or_name
        else:
            if fn is None:
                raise TypeError("register(name, fn, ...) requires a callable fn")
            plugin = AdvisorPlugin(
                name=plugin_or_name,
                fn=fn,
                default_tier=default_tier,
                enabled=enabled,
                timeout_warn_ms=timeout_warn_ms,
                description=description,
                on_reset=on_reset,
            )

        with self._lock:
            if (not replace) and (plugin.name in self._plugins):
                raise ValueError(f"Plugin '{plugin.name}' is already registered")
            self._plugins[plugin.name] = plugin
            return plugin

    def unregister(self, name: str) -> bool:
        key = _clean_str(name)
        if not key:
            return False
        with self._lock:
            return self._plugins.pop(key, None) is not None

    def get(self, name: str) -> AdvisorPlugin | None:
        key = _clean_str(name)
        if not key:
            return None
        with self._lock:
            return self._plugins.get(key)

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.has(name)

    def __len__(self) -> int:
        with self._lock:
            return len(self._plugins)

    def enable(self, name: str) -> bool:
        key = _clean_str(name)
        if not key:
            return False
        with self._lock:
            plugin = self._plugins.get(key)
            if plugin is None:
                return False
            plugin.enabled = True
            return True

    def disable(self, name: str) -> bool:
        key = _clean_str(name)
        if not key:
            return False
        with self._lock:
            plugin = self._plugins.get(key)
            if plugin is None:
                return False
            plugin.enabled = False
            return True

    def is_enabled(self, name: str) -> bool:
        plugin = self.get(name)
        return bool(plugin.enabled) if plugin is not None else False

    def set_enabled_map(self, enabled_map: Mapping[str, bool] | None) -> dict[str, bool]:
        """Batch-update enabled flags for registered plugins in ``enabled_map``."""
        with self._lock:
            if isinstance(enabled_map, Mapping):
                for raw_name, flag in enabled_map.items():
                    key = _clean_str(raw_name)
                    if key in self._plugins:
                        self._plugins[key].enabled = bool(flag)
            return {name: plugin.enabled for name, plugin in self._plugins.items()}

    def list_plugins(self) -> list[dict[str, Any]]:
        """Return plugin metadata in deterministic registration order."""
        with self._lock:
            return [plugin.to_metadata() for plugin in self._plugins.values()]

    def plugin_names(self, *, only_enabled: bool = False) -> list[str]:
        with self._lock:
            if only_enabled:
                return [name for name, p in self._plugins.items() if p.enabled]
            return list(self._plugins.keys())

    def reset_stateful(self, world_id: str | None = None) -> dict[str, str]:
        """Invoke ``on_reset(world_id)`` on all stateful plugins with exception isolation."""
        with self._lock:
            snapshot = list(self._plugins.values())
        reset_errors: dict[str, str] = {}
        for plugin in snapshot:
            if plugin.on_reset is None:
                continue
            try:
                plugin.on_reset(world_id)
            except Exception as exc:  # pragma: no cover - defensive isolation
                reset_errors[plugin.name] = f"{type(exc).__name__}: {exc}"
        return reset_errors

    def run_plugins(
        self,
        context: dict[str, Any],
        *,
        enabled_override: Mapping[str, bool] | Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Run all enabled plugins in deterministic registration order.

        Guarantees:
        - Each plugin runs inside ``try/except Exception`` so failures are isolated
          into ``errors[name]`` without affecting sibling plugins.
        - Per-plugin wall time is recorded via ``time.perf_counter()`` into
          ``timings_ms[name]``; plugins exceeding ``timeout_warn_ms`` are listed
          in ``slow_plugins``.
        - Structured results and optional ``(name, tier, brief_text)`` tuples are
          collected cleanly.
        """
        run_t0 = time.perf_counter()
        safe_ctx = context if isinstance(context, dict) else {}

        override_map: dict[str, bool] | None = None
        override_set: set[str] | None = None
        if isinstance(enabled_override, Mapping):
            override_map = {
                _clean_str(k): bool(v)
                for k, v in enabled_override.items()
                if _clean_str(k)
            }
        elif enabled_override is not None and not isinstance(enabled_override, (str, bytes)):
            override_set = {_clean_str(x) for x in enabled_override if _clean_str(x)}

        with self._lock:
            snapshot: list[tuple[AdvisorPlugin, bool]] = []
            for name, plugin in self._plugins.items():
                if override_map is not None:
                    active = override_map.get(name, plugin.enabled)
                elif override_set is not None:
                    active = name in override_set
                else:
                    active = plugin.enabled
                snapshot.append((plugin, active))

        results: dict[str, Any] = {}
        briefs: list[tuple[str, int, str]] = []
        brief_required: dict[str, bool] = {}
        errors: dict[str, str] = {}
        timings_ms: dict[str, float] = {}
        slow_plugins: list[str] = []
        executed_plugins: list[str] = []
        skipped_plugins: list[str] = []

        for plugin, active in snapshot:
            if not active:
                skipped_plugins.append(plugin.name)
                continue

            executed_plugins.append(plugin.name)
            t0 = time.perf_counter()
            try:
                raw_out = plugin.fn(safe_ctx)
            except Exception as exc:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
                timings_ms[plugin.name] = elapsed_ms
                if elapsed_ms > plugin.timeout_warn_ms:
                    slow_plugins.append(plugin.name)
                errors[plugin.name] = f"{type(exc).__name__}: {exc}"
                continue

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
            timings_ms[plugin.name] = elapsed_ms
            if elapsed_ms > plugin.timeout_warn_ms:
                slow_plugins.append(plugin.name)

            res_payload, eff_tier, brief_text, is_req = _normalize_plugin_output(
                raw_out,
                default_tier=plugin.default_tier,
            )
            results[plugin.name] = res_payload
            if brief_text:
                briefs.append((plugin.name, eff_tier, brief_text))
                brief_required[plugin.name] = is_req

        total_ms = round((time.perf_counter() - run_t0) * 1000.0, 4)
        return {
            "results": results,
            "briefs": briefs,
            "brief_required": brief_required,
            "errors": errors,
            "timings_ms": timings_ms,
            "slow_plugins": slow_plugins,
            "executed_plugins": executed_plugins,
            "skipped_plugins": skipped_plugins,
            "total_ms": total_ms,
        }


# ---------------------------------------------------------------------------
# Built-in Specialist Plugin Factories (Wave 3 & Wave 4)
# ---------------------------------------------------------------------------


def _make_night_safety_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.survival.buddy_night_safety import evaluate_night_safety, format_night_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        plan = evaluate_night_safety(
            ctx.get("self_obs"),
            ctx.get("peer_obs"),
            camp_anchor=ctx.get("camp_anchor"),
            camp_fixtures=ctx.get("camp_fixtures"),
            is_cave=bool(extra.get("is_cave", False)),
        )
        risk = _clean_str(plan.get("risk_level"), default="safe").lower()
        charlie = bool(plan.get("charlie_imminent"))
        if charlie or risk == "critical":
            tier = TIER_CRITICAL
            required = True
        elif risk == "urgent" or bool(plan.get("must_return_to_firepit")):
            tier = TIER_HIGH
            required = False
        elif risk == "caution":
            tier = TIER_MEDIUM
            required = False
        else:
            tier = TIER_LOW
            required = False
        return {
            "result": plan,
            "tier": tier,
            "required": required,
            "brief": format_night_brief(plan),
        }

    return AdvisorPlugin(
        name="night_safety",
        fn=_run,
        default_tier=TIER_HIGH,
        enabled=True,
        description="Night/cave Charlie darkness guard, light budget & dusk return countdown.",
    )


def _make_boss_hound_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_boss_hound import evaluate_periodic_events, format_boss_hound_brief
    except Exception:
        return None

    _CRIT_STATES = frozenset({"boss_active", "boss_warning", "hound_active", "hound_warning"})

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        plan = evaluate_periodic_events(
            ctx.get("self_obs"),
            ctx.get("peer_obs"),
            camp_anchor=ctx.get("camp_anchor"),
            warnings=extra.get("warnings"),
            camp_fixtures=ctx.get("camp_fixtures"),
        )
        state = _clean_str(plan.get("event_state"), default="calm").lower()
        must_leave = bool(plan.get("must_leave_camp"))
        fire_risk = bool(plan.get("fire_risk"))
        if must_leave or fire_risk or state in _CRIT_STATES:
            tier = TIER_CRITICAL
            required = True
        elif state != "calm":
            tier = TIER_HIGH
            required = False
        else:
            tier = TIER_LOW
            required = False
        return {
            "result": plan,
            "tier": tier,
            "required": required,
            "brief": format_boss_hound_brief(plan),
        }

    return AdvisorPlugin(
        name="boss_hound",
        fn=_run,
        default_tier=TIER_HIGH,
        enabled=True,
        description="Hound waves, seasonal bosses, lure-away directives, fire risk & full moon.",
    )


def _make_equipment_planner_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.planning.buddy_equipment_planner import evaluate_equipment, format_equipment_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        self_obs = _as_dict(ctx.get("self_obs"))
        extra = _as_dict(ctx.get("extra_context"))
        threat_mod = _as_dict(_as_dict(ctx.get("core_modules")).get("threat"))
        threat_status = _clean_str(threat_mod.get("status"), default="clear").lower()
        threat_active = (threat_status != "clear") or bool(extra.get("threat_active", False))
        nearby_firepit = bool(
            _as_dict(self_obs.get("buddy")).get("near_fire")
            or extra.get("nearby_firepit", False)
        )
        plan = evaluate_equipment(
            self_obs,
            season=ctx.get("season"),
            threat_active=threat_active,
            working_task=extra.get("working_task"),
            nearby_firepit=nearby_firepit,
            moisture=extra.get("moisture"),
            temperature=extra.get("temperature"),
        )
        has_swaps = bool(plan.get("swap_actions"))
        has_warn = bool(plan.get("unequip_warnings") or plan.get("backpack_drop_warning"))
        has_dur = bool(plan.get("durability_warnings"))
        if has_swaps or has_warn:
            tier = TIER_HIGH
        elif has_dur:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW
        return {
            "result": plan,
            "tier": tier,
            "brief": format_equipment_brief(plan),
        }

    return AdvisorPlugin(
        name="equipment_planner",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Slot equipment planning, combat armor swaps, night light lock & durability alerts.",
    )


def _make_fuel_manager_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.camp.buddy_fuel_manager import evaluate_refueling, format_fuel_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        plan = evaluate_refueling(
            ctx.get("self_obs"),
            ctx.get("camp_fixtures"),
            household=ctx.get("household"),
            slot=ctx.get("slot"),
            season=ctx.get("season"),
        )
        urgency = _clean_str(plan.get("urgency"), default="ok").lower()
        if urgency == "critical":
            tier = TIER_CRITICAL
            required = True
        elif urgency == "high":
            tier = TIER_HIGH
            required = False
        elif plan.get("refuel_actions") or plan.get("equipment_refuels") or plan.get("fuel_gaps"):
            tier = TIER_MEDIUM
            required = False
        else:
            tier = TIER_LOW
            required = False
        return {
            "result": plan,
            "tier": tier,
            "required": required,
            "brief": format_fuel_brief(plan),
        }

    return AdvisorPlugin(
        name="fuel_manager",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Camp firepit/endo fire & lantern/minerhat refueling planner.",
    )


def _make_wicker_books_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.combat.buddy_wicker_books import evaluate_character_abilities, format_ability_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        self_obs = _as_dict(ctx.get("self_obs"))
        extra = _as_dict(ctx.get("extra_context"))
        farm_plants = _infer_farm_plant_count(self_obs, extra)
        plan = evaluate_character_abilities(
            self_obs,
            ctx.get("peer_obs"),
            camp_anchor=ctx.get("camp_anchor"),
            camp_fixtures=ctx.get("camp_fixtures"),
            farm_plants=farm_plants,
            season=ctx.get("season"),
        )
        has_actions = bool(plan.get("recommended_actions") or plan.get("warnings"))
        tier = TIER_MEDIUM if has_actions else TIER_LOW
        return {
            "result": plan,
            "tier": tier,
            "brief": format_ability_brief(plan),
        }

    return AdvisorPlugin(
        name="wicker_books",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Wickerbottom magic books & Wendy/Abigail character synergy planner.",
    )


def _make_storage_policy_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.camp.buddy_storage_policy import format_storage_brief, plan_storage_operations
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        plan = plan_storage_operations(
            ctx.get("self_obs"),
            needed_items=ctx.get("needed_items"),
            seed_bin_guid=extra.get("seed_bin_guid"),
            role=ctx.get("role") or "camp_manager",
            household=ctx.get("household"),
            slot=ctx.get("slot"),
        )
        has_ops = bool(plan.get("withdraw_actions") or plan.get("deposit_actions"))
        directives = _as_dict(ctx.get("directives"))
        if directives.get("suppress_production"):
            tier = TIER_LOW
        elif has_ops:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW
        return {
            "result": plan,
            "tier": tier,
            "brief": format_storage_brief(plan),
        }

    return AdvisorPlugin(
        name="storage_policy",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Domain-pure chest/icebox/seed-bin withdraw & deposit policy.",
    )


def _make_transplant_planner_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_transplant_planner import (
            evaluate_transplant_plan,
            format_transplant_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        plan = evaluate_transplant_plan(
            ctx.get("self_obs"),
            ctx.get("peer_obs"),
            camp_anchor=ctx.get("camp_anchor"),
            camp_fixtures=ctx.get("camp_fixtures"),
            planted_counts=extra.get("planted_counts"),
            unfertilized_counts=extra.get("unfertilized_counts"),
            hazard_zones=ctx.get("hazard_zones"),
        )
        directives = _as_dict(ctx.get("directives"))
        has_actions = bool(plan.get("recommended_actions"))
        if directives.get("suppress_production"):
            tier = TIER_LOW
        elif has_actions:
            tier = TIER_MEDIUM
        else:
            tier = TIER_LOW
        return {
            "result": plan,
            "tier": tier,
            "brief": format_transplant_brief(plan),
        }

    return AdvisorPlugin(
        name="transplant_planner",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Camp berry/grass/sapling transplant, fertilization & placement planner.",
    )


def _make_recipes_planner_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.food.buddy_recipes_planner import choose_best_meal, format_recipe_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        self_obs = _as_dict(ctx.get("self_obs"))
        extra = _as_dict(ctx.get("extra_context"))
        inv = extra.get("recipe_inventory")
        if inv is None:
            inv = _extract_inventory_raw(self_obs)
        goal = _infer_meal_goal(self_obs, extra)
        character = _extract_character(self_obs)
        meal = choose_best_meal(
            inv,
            goal=goal,
            character=character,
            exclude_prefabs=extra.get("exclude_prefabs"),
            building_id=extra.get("crockpot_building_id"),
            prefer_prefabs=extra.get("prefer_prefabs"),
            target_dish=extra.get("target_dish"),
            only_camp_work_safe=bool(extra.get("only_camp_work_safe", False)),
        )
        if meal is None:
            return {
                "result": {"cookable": False, "goal": goal, "meal": None},
                "tier": TIER_LOW,
                "brief": "",
            }
        directives = _as_dict(ctx.get("directives"))
        tier = TIER_LOW if directives.get("suppress_production") else TIER_MEDIUM
        return {
            "result": meal,
            "tier": tier,
            "brief": format_recipe_brief(meal),
        }

    return AdvisorPlugin(
        name="recipes_planner",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Deterministic crockpot meal planner with monster-meat & character guards.",
    )


def _make_respawn_recovery_plugin(
    tracker: Any = None,
) -> AdvisorPlugin | None:
    try:
        from team_capabilities.survival.buddy_respawn_recovery import RespawnRecoveryTracker, format_recovery_brief
    except Exception:
        return None

    state_tracker = tracker if tracker is not None else RespawnRecoveryTracker()

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        result = state_tracker.update(
            ctx.get("world_id") or "",
            ctx.get("slot") or "unknown",
            ctx.get("self_obs"),
            ctx.get("peer_obs"),
            camp_anchor=ctx.get("camp_anchor"),
            hazard_zones=ctx.get("hazard_zones"),
            now=ctx.get("now"),
        )
        stage = _clean_str(result.get("stage"), default="alive_normal").lower()
        if stage in ("dead_waiting_revive", "post_revive_stabilize"):
            return {
                "result": result,
                "tier": TIER_CRITICAL,
                "required": True,
                "brief": format_recovery_brief(result),
            }
        if stage in ("corpse_run_ready", "corpse_run_deferred"):
            return {
                "result": result,
                "tier": TIER_HIGH,
                "brief": format_recovery_brief(result),
            }
        return {
            "result": result,
            "tier": TIER_LOW,
            "brief": "",
        }

    return AdvisorPlugin(
        name="respawn_recovery",
        fn=_run,
        default_tier=TIER_HIGH,
        enabled=True,
        description="Death, ghost revive, post-revive stabilization & corpse-run state tracker.",
        on_reset=lambda wid: state_tracker.reset(wid),
    )


def _make_explore_memory_plugin(
    memory: Any = None,
) -> AdvisorPlugin | None:
    try:
        from team_capabilities.perception.buddy_explore_memory import ExploreMemory, format_explore_brief
    except Exception:
        return None

    mem = memory if memory is not None else ExploreMemory()

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        pos = _extract_buddy_pos(ctx.get("self_obs"))
        if pos is None:
            return {"result": {"active": False}, "tier": TIER_LOW, "brief": ""}

        world_id = ctx.get("world_id") or ""
        slot = ctx.get("slot") or "unknown"
        now = ctx.get("now")
        extra = _as_dict(ctx.get("extra_context"))
        mem.record_visit(world_id, slot, pos, now=now)

        landmarks = extra.get("explore_landmarks")
        if isinstance(landmarks, list):
            for lm in landmarks:
                if isinstance(lm, Mapping) and lm.get("category") and lm.get("position") is not None:
                    mem.record_landmark(
                        world_id,
                        lm["category"],
                        lm["position"],
                        count=lm.get("count", 1),
                        reported_by=lm.get("reported_by") or slot,
                        now=now,
                    )

        directives = _as_dict(ctx.get("directives"))
        max_radius = directives.get("effective_forage_radius_limit")
        if not (_valid_num(max_radius) and float(max_radius) > 0):
            max_radius = extra.get("explore_max_radius")

        kwargs: dict[str, Any] = {
            "target_resource": extra.get("target_resource"),
            "hazard_zones": ctx.get("hazard_zones"),
            "camp_anchor": ctx.get("camp_anchor"),
            "now": now,
        }
        if _valid_num(max_radius) and float(max_radius) > 0:
            kwargs["max_radius"] = float(max_radius)

        advice = mem.suggest_next_explore_direction(world_id, slot, pos, **kwargs)
        role = _clean_str(ctx.get("role")).lower()
        tier = (
            TIER_MEDIUM
            if (role == "forager" and not directives.get("suppress_production"))
            else TIER_LOW
        )
        return {
            "result": advice,
            "tier": tier,
            "brief": format_explore_brief(advice),
        }

    return AdvisorPlugin(
        name="explore_memory",
        fn=_run,
        default_tier=TIER_LOW,
        enabled=True,
        description="Per-world visited grid memory, landmark recall & anti-oscillation frontier exploration.",
        on_reset=lambda wid: mem.reset(wid),
    )


def _make_placement_guard_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.execution.buddy_placement_guard import evaluate_camp_layout, format_layout_brief
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        anchor = ctx.get("camp_anchor")
        structures = extra.get("existing_structures")
        if structures is None:
            structures = ctx.get("camp_fixtures")
        if anchor is None or not structures:
            return {"result": {"active": False}, "tier": TIER_LOW, "brief": ""}
        report = evaluate_camp_layout(anchor, structures, season=ctx.get("season"))
        has_risk = bool(report.get("recommendations") or report.get("violations"))
        tier = TIER_HIGH if has_risk else TIER_LOW
        return {
            "result": report,
            "tier": tier,
            "brief": format_layout_brief(report),
        }

    return AdvisorPlugin(
        name="placement_guard",
        fn=_run,
        default_tier=TIER_LOW,
        enabled=True,
        description="Camp layout zoning, spacing, lightning-rod & fire-suppressor coverage auditor.",
    )


def _make_biome_route_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.perception.buddy_biome_route import format_biome_brief, plan_biome_expedition
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        target_item = extra.get("target_biome_item") or extra.get("target_resource")
        if not isinstance(target_item, str) or not target_item.strip():
            return {"result": {"active": False}, "tier": TIER_LOW, "brief": ""}
        plan = plan_biome_expedition(
            target_item.strip(),
            ctx.get("self_obs"),
            ctx.get("peer_obs"),
            season=ctx.get("season"),
            explore_landmarks=extra.get("explore_landmarks"),
            hazard_zones=ctx.get("hazard_zones"),
        )
        directives = _as_dict(ctx.get("directives"))
        tier = TIER_LOW if directives.get("suppress_production") else TIER_MEDIUM
        return {
            "result": plan,
            "tier": tier,
            "brief": format_biome_brief(plan),
        }

    return AdvisorPlugin(
        name="biome_route",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Biome expedition readiness & seasonal hazard planner (swamp/desert/savanna/spider).",
    )


def _make_crafting_tree_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.planning.buddy_crafting_tree import (
            batch_bom_deficits,
            expand_recipe_bom,
            format_bom_brief,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        craft_targets = extra.get("craft_targets")
        target_recipe = extra.get("target_recipe")
        if not craft_targets and not target_recipe:
            return {"result": {"active": False}, "tier": TIER_LOW, "brief": ""}

        inv = _extract_inventory_counts(ctx.get("self_obs"))
        peer_inv = _extract_inventory_counts(ctx.get("peer_obs")) if ctx.get("peer_obs") else None
        available_tech = int(extra.get("available_tech", 0)) if _valid_num(extra.get("available_tech")) else 0
        reserve = extra.get("craft_reserve")

        if craft_targets:
            bom = batch_bom_deficits(
                craft_targets,
                inv,
                peer_inventory=peer_inv,
                available_tech=available_tech,
                reserve=reserve,
            )
        else:
            count = int(extra.get("target_recipe_count", 1)) if _valid_num(extra.get("target_recipe_count")) else 1
            bom = expand_recipe_bom(
                target_recipe,
                inv,
                count=max(1, count),
                peer_inventory=peer_inv,
                available_tech=available_tech,
                reserve=reserve,
            )
        return {
            "result": bom,
            "tier": TIER_MEDIUM,
            "brief": format_bom_brief(bom),
        }

    return AdvisorPlugin(
        name="crafting_tree",
        fn=_run,
        default_tier=TIER_MEDIUM,
        enabled=True,
        description="Recursive crafting BOM dependency tree & raw material deficit planner.",
    )


def _make_action_validator_plugin() -> AdvisorPlugin | None:
    try:
        from team_capabilities.execution.buddy_action_validator import (
            format_rejection_feedback,
            validate_and_sanitize_plan,
        )
    except Exception:
        return None

    def _run(ctx: dict[str, Any]) -> dict[str, Any]:
        extra = _as_dict(ctx.get("extra_context"))
        raw_actions = extra.get("raw_actions")
        if raw_actions is None:
            raw_actions = extra.get("proposed_actions")
        if raw_actions is None:
            return {"result": {"active": False}, "tier": TIER_LOW, "brief": ""}

        report = validate_and_sanitize_plan(
            raw_actions,
            slot=ctx.get("slot") or "unknown",
            obs=ctx.get("self_obs"),
            role=ctx.get("role") or "camp_manager",
            restricted_actions=extra.get("restricted_actions"),
            camp_anchor=ctx.get("camp_anchor"),
            hazard_zones=ctx.get("hazard_zones"),
        )
        feedback = format_rejection_feedback(report)
        tier = TIER_HIGH if feedback else TIER_LOW
        return {
            "result": report,
            "tier": tier,
            "brief": feedback,
        }

    return AdvisorPlugin(
        name="action_validator",
        fn=_run,
        default_tier=TIER_HIGH,
        enabled=True,
        description="Pre-execution LLM action plan validator & safety sanitizer.",
    )


def build_default_registry(
    *,
    include_optional: bool = True,
    timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS,
    explore_memory: Any = None,
    respawn_tracker: Any = None,
) -> AdvisorRegistry:
    """Create an ``AdvisorRegistry`` pre-loaded with safe built-in specialist adapters.

    Always registers the 8 primary Wave 3/4 adapters (``night_safety``,
    ``boss_hound``, ``equipment_planner``, ``fuel_manager``, ``wicker_books``,
    ``storage_policy``, ``transplant_planner``, ``recipes_planner``). When
    ``include_optional=True`` (default), also registers the 6 contextual/stateful
    adapters (``respawn_recovery``, ``explore_memory``, ``placement_guard``,
    ``biome_route``, ``crafting_tree``, ``action_validator``).
    """
    registry = AdvisorRegistry()
    factories: list[Callable[[], AdvisorPlugin | None]] = [
        _make_night_safety_plugin,
        _make_boss_hound_plugin,
        _make_equipment_planner_plugin,
        _make_fuel_manager_plugin,
        _make_wicker_books_plugin,
        _make_storage_policy_plugin,
        _make_transplant_planner_plugin,
        _make_recipes_planner_plugin,
    ]
    if include_optional:
        factories.extend(
            [
                lambda: _make_respawn_recovery_plugin(respawn_tracker),
                lambda: _make_explore_memory_plugin(explore_memory),
                _make_placement_guard_plugin,
                _make_biome_route_plugin,
                _make_crafting_tree_plugin,
                _make_action_validator_plugin,
            ]
        )

    for factory in factories:
        plugin = factory()
        if plugin is None:
            continue
        plugin.timeout_warn_ms = (
            float(timeout_warn_ms)
            if _valid_num(timeout_warn_ms) and float(timeout_warn_ms) >= 0.0
            else DEFAULT_TIMEOUT_WARN_MS
        )
        registry.register(plugin)

    return registry


# ---------------------------------------------------------------------------
# Prompt Section Merging (Core + Plugins through buddy_prompt_budget)
# ---------------------------------------------------------------------------


def _extract_core_sections(core: dict[str, Any]) -> list[dict[str, Any]]:
    """Decompose core ``AdvisorHub`` packed_brief back into tiered sections cleanly."""
    packed = _as_dict(core.get("packed_brief"))
    prompt = packed.get("prompt")
    if not isinstance(prompt, str) or not prompt:
        return []

    kept_names = packed.get("kept_sections")
    section_tiers = _as_dict(packed.get("section_tiers"))
    manual_cmd = _clean_str(_as_dict(core.get("directives")).get("manual_command"))

    if isinstance(kept_names, list) and kept_names:
        parts = prompt.split("\n\n")
        if len(parts) == len(kept_names):
            sections: list[dict[str, Any]] = []
            for sec_name, sec_text in zip(kept_names, parts):
                name_str = str(sec_name)
                tier = _normalize_tier(section_tiers.get(name_str), TIER_MEDIUM)
                sections.append(
                    {
                        "name": name_str,
                        "tier": tier,
                        "required": (name_str == "manual_command" or tier == TIER_CRITICAL),
                        "text": sec_text,
                    }
                )
            return sections

    # Fallback when a section (e.g. multi-paragraph manual_command) contained "\n\n".
    sections = []
    remainder = prompt
    if manual_cmd:
        manual_header = f"【玩家手动指令·最高优先】{manual_cmd}"
        if remainder.startswith(manual_header):
            sections.append(
                {
                    "name": "manual_command",
                    "tier": TIER_CRITICAL,
                    "required": True,
                    "text": manual_header,
                }
            )
            remainder = remainder[len(manual_header) :].lstrip("\n")
    if remainder:
        other_crit = any(
            k != "manual_command" and _normalize_tier(v, TIER_MEDIUM) == TIER_CRITICAL
            for k, v in section_tiers.items()
        )
        sections.append(
            {
                "name": "core_brief",
                "tier": TIER_CRITICAL if other_crit else TIER_HIGH,
                "required": other_crit,
                "text": remainder,
            }
        )
    return sections


def _merge_core_and_plugin_briefs(
    core: dict[str, Any],
    plugin_briefs: list[tuple[str, int, str]],
    brief_required: Mapping[str, bool],
    *,
    max_brief_chars: int,
) -> dict[str, Any]:
    """Merge core sections + plugin briefs via ``pack_prompt_sections``."""
    core_sections = _extract_core_sections(core)
    used_names = {sec["name"] for sec in core_sections}

    core_manual: list[dict[str, Any]] = []
    core_critical: list[dict[str, Any]] = []
    core_non_critical: list[dict[str, Any]] = []
    for sec in core_sections:
        if sec["name"] == "manual_command":
            core_manual.append(sec)
        elif sec["tier"] == TIER_CRITICAL or sec.get("required"):
            core_critical.append(sec)
        else:
            core_non_critical.append(sec)

    plugin_critical: list[dict[str, Any]] = []
    plugin_non_critical: list[dict[str, Any]] = []
    for raw_name, raw_tier, brief_text in plugin_briefs:
        if not isinstance(brief_text, str) or not brief_text.strip():
            continue
        sec_name = f"plugin:{raw_name}" if raw_name in used_names else raw_name
        used_names.add(sec_name)
        tier = _normalize_tier(raw_tier, TIER_MEDIUM)
        req = bool(brief_required.get(raw_name, False)) or (tier == TIER_CRITICAL)
        entry = {
            "name": sec_name,
            "tier": tier,
            "required": req,
            "text": brief_text.strip(),
        }
        if tier == TIER_CRITICAL or req:
            plugin_critical.append(entry)
        else:
            plugin_non_critical.append(entry)

    # Order non-critical plugin sections by tier (1 -> 2 -> 3), preserving registration order.
    plugin_non_critical.sort(key=lambda s: s["tier"])

    ordered_sections = (
        core_manual
        + core_critical
        + plugin_critical
        + core_non_critical
        + plugin_non_critical
    )
    merged = pack_prompt_sections(ordered_sections, max_chars=max_brief_chars)
    merged["section_tiers"] = {sec["name"]: sec["tier"] for sec in ordered_sections}
    return merged


# ---------------------------------------------------------------------------
# ExtendedAdvisorHub Facade
# ---------------------------------------------------------------------------


class ExtendedAdvisorHub:
    """Thread-safe extended advisor facade wrapping ``AdvisorHub`` + ``AdvisorRegistry``."""

    def __init__(
        self,
        *,
        hub: AdvisorHub | None = None,
        registry: AdvisorRegistry | None = None,
        include_optional: bool = True,
        timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS,
    ) -> None:
        self._lock = threading.RLock()
        self.hub: AdvisorHub = hub if hub is not None else AdvisorHub()
        self.registry: AdvisorRegistry = (
            registry
            if registry is not None
            else build_default_registry(
                include_optional=include_optional,
                timeout_warn_ms=timeout_warn_ms,
            )
        )
        self._world_id: str | None = self.hub.current_world_id

    @property
    def current_world_id(self) -> str | None:
        with self._lock:
            return self._world_id

    def reset(self, world_id: str | None = None) -> None:
        """Reset core ``AdvisorHub`` and all stateful registered plugins."""
        with self._lock:
            norm = _normalize_world_id(world_id) if world_id is not None else None
            self._world_id = norm
            self.hub.reset(norm)
            self.registry.reset_stateful(norm)

    def record_interrupt(
        self,
        world_id: str,
        slot: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Forward interrupt recording to core hub with world-switch sync."""
        with self._lock:
            norm_world = _normalize_world_id(world_id)
            if self._world_id is not None and norm_world != self._world_id:
                self.registry.reset_stateful(norm_world)
            self._world_id = norm_world
            return self.hub.record_interrupt(norm_world, slot, **kwargs)

    # Convenience registry delegation methods
    def register_plugin(
        self,
        plugin_or_name: AdvisorPlugin | str,
        fn: Callable[[dict[str, Any]], Any] | None = None,
        default_tier: int = TIER_MEDIUM,
        enabled: bool = True,
        timeout_warn_ms: float = DEFAULT_TIMEOUT_WARN_MS,
        *,
        description: str = "",
        on_reset: Callable[[str | None], None] | None = None,
        replace: bool = True,
    ) -> AdvisorPlugin:
        return self.registry.register(
            plugin_or_name,
            fn,
            default_tier=default_tier,
            enabled=enabled,
            timeout_warn_ms=timeout_warn_ms,
            description=description,
            on_reset=on_reset,
            replace=replace,
        )

    def enable_plugin(self, name: str) -> bool:
        return self.registry.enable(name)

    def disable_plugin(self, name: str) -> bool:
        return self.registry.disable(name)

    def set_enabled_map(self, enabled_map: Mapping[str, bool] | None) -> dict[str, bool]:
        return self.registry.set_enabled_map(enabled_map)

    def list_plugins(self) -> list[dict[str, Any]]:
        return self.registry.list_plugins()

    def evaluate_extended_turn(
        self,
        world_id: str,
        *,
        slot: str,
        self_obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        max_brief_chars: int = DEFAULT_EXTENDED_MAX_BRIEF_CHARS,
        extra_context: dict[str, Any] | None = None,
        enabled_override: Mapping[str, bool] | Iterable[str] | None = None,
        **hub_kwargs: Any,
    ) -> dict[str, Any]:
        """Run core ``AdvisorHub.evaluate_turn`` then all enabled specialist plugins.

        Merges core ``packed_brief`` and plugin briefs through
        ``buddy_prompt_budget.pack_prompt_sections(max_chars=max_brief_chars)``
        while preserving Tier 0 safety alerts and player manual commands.
        """
        total_t0 = time.perf_counter()
        safe_extra = dict(extra_context) if isinstance(extra_context, Mapping) else {}
        filtered_hub_kwargs = {
            k: v for k, v in hub_kwargs.items() if k in _HUB_EVALUATE_KWARGS
        }

        with self._lock:
            norm_world = _normalize_world_id(world_id)
            prior_world = self._world_id
            world_switched = (prior_world is not None) and (norm_world != prior_world)
            prev_world: str | None = prior_world if world_switched else None
            if world_switched:
                self.registry.reset_stateful(norm_world)
            self._world_id = norm_world

            # 1. Core AdvisorHub evaluation FIRST.
            core_t0 = time.perf_counter()
            core = self.hub.evaluate_turn(
                norm_world,
                slot=slot,
                self_obs=self_obs,
                peer_obs=peer_obs,
                max_brief_chars=max_brief_chars,
                **filtered_hub_kwargs,
            )
            core_ms = round((time.perf_counter() - core_t0) * 1000.0, 4)

            if not world_switched and bool(_as_dict(core.get("obs_delta")).get("world_changed")):
                world_switched = True
                prev_world = _as_dict(core.get("obs_delta")).get("prev_world_id")
                self.registry.reset_stateful(norm_world)

            # 2. Build read-only plugin context with core directives & world_id.
            threat_mod = _as_dict(_as_dict(core.get("modules")).get("threat"))
            hazard_zones = adapt_avoid_zones_for_rendezvous(
                threat_mod.get("avoid_zones"),
                area_size=self.hub.threat.area_size,
            )
            directives = _as_dict(core.get("directives"))
            context: dict[str, Any] = {
                "world_id": core["world_id"],
                "world_switched": world_switched,
                "prev_world_id": prev_world,
                "slot": core["slot"],
                "role": core["role"],
                "season": core["season"],
                "self_obs": self_obs if isinstance(self_obs, dict) else {},
                "peer_obs": peer_obs if isinstance(peer_obs, dict) else None,
                "core": core,
                "directives": directives,
                "core_modules": _as_dict(core.get("modules")),
                "household": filtered_hub_kwargs.get("household"),
                "camp_anchor": filtered_hub_kwargs.get("camp_anchor"),
                "portal": filtered_hub_kwargs.get("portal"),
                "camp_fixtures": filtered_hub_kwargs.get("camp_fixtures"),
                "needed_items": filtered_hub_kwargs.get("needed_items"),
                "peer_disconnected": bool(filtered_hub_kwargs.get("peer_disconnected", False)),
                "manual_command": directives.get("manual_command"),
                "now": filtered_hub_kwargs.get("now"),
                "hazard_zones": hazard_zones,
                "extra_context": safe_extra,
            }

            # 3. Execute enabled plugins with exception isolation & timing telemetry.
            plugin_run = self.registry.run_plugins(
                context,
                enabled_override=enabled_override,
            )

            # 4. Merge core packed_brief + plugin briefs through prompt budget packer.
            merged_brief = _merge_core_and_plugin_briefs(
                core,
                plugin_run["briefs"],
                plugin_run["brief_required"],
                max_brief_chars=max_brief_chars,
            )

            timings_ms: dict[str, float] = {"core": core_ms}
            timings_ms.update(plugin_run["timings_ms"])
            total_ms = round((time.perf_counter() - total_t0) * 1000.0, 4)

            return {
                "world_id": core["world_id"],
                "slot": core["slot"],
                "role": core["role"],
                "season": core["season"],
                "world_switched": world_switched,
                "core": core,
                "plugins": plugin_run["results"],
                "plugin_briefs": plugin_run["briefs"],
                "plugin_errors": plugin_run["errors"],
                "timings_ms": timings_ms,
                "slow_plugins": plugin_run["slow_plugins"],
                "executed_plugins": plugin_run["executed_plugins"],
                "skipped_plugins": plugin_run["skipped_plugins"],
                "total_ms": total_ms,
                "merged_brief": merged_brief,
            }


__all__ = [
    "ALL_BUILTIN_PLUGINS",
    "AdvisorPlugin",
    "AdvisorRegistry",
    "CORE_BUILTIN_PLUGINS",
    "DEFAULT_EXTENDED_MAX_BRIEF_CHARS",
    "DEFAULT_TIMEOUT_WARN_MS",
    "ExtendedAdvisorHub",
    "OPTIONAL_BUILTIN_PLUGINS",
    "build_default_registry",
]
