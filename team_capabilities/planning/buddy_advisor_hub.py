"""Unified survival advisor orchestration facade & priority conflict arbiter for DST-Buddy.

Orchestrates all 9 standalone pure advisor modules into one conflict-free,
world-isolated, thread-safe, budget-capped facade ready for drop-in wiring:
- ``buddy_threat`` (ThreatTracker, format_threat_brief)
- ``buddy_sanity_health`` (evaluate_medical_and_sanity, format_medical_brief)
- ``buddy_winter`` (evaluate_winter_plan, format_winter_brief)
- ``buddy_spring_summer`` (evaluate_warm_seasons, format_warm_season_brief)
- ``buddy_sanitation`` (evaluate_sanitation, format_sanitation_brief)
- ``buddy_rendezvous`` (plan_rendezvous, format_rendezvous_brief)
- ``buddy_harvest`` (evaluate_harvest_cycle, format_harvest_brief)
- ``buddy_chatter`` (ChatterGate)
- ``buddy_prompt_budget`` (pack_prompt_sections, SlotDeltaTracker, TIER_*)

Design guarantees:
- Zero file I/O, zero network/model calls, zero input mutation.
- Thread-safe with atomic world-switch isolation across ThreatTracker,
  ChatterGate, and SlotDeltaTracker.
- Automatically pipes active threat avoid_zones into rendezvous planning so
  handoffs never route through active hostile zones.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import math
import os
import sys
import threading
from typing import Any

_ROOT_DIR = str(PROJECT_ROOT)
_FERN_PY = os.path.join(_ROOT_DIR, "Fern-DST", "python")
for _p in (_ROOT_DIR, _FERN_PY):
    if _p not in sys.path:
        sys.path.append(_p)

from team_capabilities.voice.buddy_chatter import ChatterGate
from team_capabilities.survival.buddy_harvest import evaluate_harvest_cycle, format_harvest_brief
from team_capabilities.planning.buddy_prompt_budget import (
    SlotDeltaTracker,
    TIER_CRITICAL,
    TIER_HIGH,
    TIER_LOW,
    TIER_MEDIUM,
    pack_prompt_sections,
)
from team_capabilities.execution.buddy_rendezvous import (
    DEFAULT_HAZARD_RADIUS,
    format_rendezvous_brief,
    plan_rendezvous,
)
from team_capabilities.survival.buddy_sanity_health import evaluate_medical_and_sanity, format_medical_brief
from team_capabilities.survival.buddy_sanitation import evaluate_sanitation, format_sanitation_brief
from team_capabilities.survival.buddy_spring_summer import evaluate_warm_seasons, format_warm_season_brief
from team_capabilities.perception.buddy_threat import AREA as THREAT_AREA, ThreatTracker, format_threat_brief
from team_capabilities.survival.buddy_winter import evaluate_winter_plan, format_winter_brief

DEFAULT_MAX_BRIEF_CHARS: int = 1800
THREAT_RADIUS_EVADE_NOW: int = 8
THREAT_RADIUS_THRASH_COOLDOWN: int = 16

_WINTER_MODULE_SEASONS: frozenset[str] = frozenset({"autumn", "winter", "spring"})
_WARM_MODULE_SEASONS: frozenset[str] = frozenset({"spring", "summer"})


def _valid_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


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


def _infer_peer_slot(slot: str, peer_obs: dict[str, Any] | None) -> str:
    peer = _as_dict(peer_obs)
    direct = _clean_str(peer.get("slot"))
    if direct:
        return direct
    nested = _clean_str(_as_dict(peer.get("buddy")).get("slot"))
    if nested:
        return nested
    if slot == "buddy1":
        return "buddy2"
    if slot == "buddy2":
        return "buddy1"
    return "peer"


def _extract_season(
    self_obs: dict[str, Any],
    peer_obs: dict[str, Any] | None,
) -> str | None:
    for obs in (self_obs, _as_dict(peer_obs)):
        world = _as_dict(obs.get("world"))
        raw = world.get("season")
        if isinstance(raw, str) and raw.strip():
            return raw.strip().lower()
    return None


def _extract_character_and_name(obs: dict[str, Any] | None) -> tuple[str, str | None]:
    buddy = _as_dict(_as_dict(obs).get("buddy"))
    char = _clean_str(buddy.get("prefab") or buddy.get("character"), default="default").lower()
    name = _clean_str(buddy.get("name")) or None
    return char, name


def adapt_avoid_zones_for_rendezvous(
    avoid_zones: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None,
    *,
    area_size: int = THREAT_AREA,
) -> list[dict[str, Any]]:
    """Convert ``ThreatTracker`` avoid_zones into ``plan_rendezvous`` hazard_zones.

    ``ThreatTracker`` serializes zones with ``center: [cx, cz]`` aligned to an
    ``area_size`` grid cell, whereas ``plan_rendezvous`` expects ``x``, ``z``,
    and ``radius``. Uses the cell circumradius (``area_size / 2 * sqrt(2)``)
    so every coordinate inside a flagged grid cell is protected.
    """
    if not isinstance(avoid_zones, (list, tuple)):
        return []

    cell_radius = (
        round(float(area_size) * 0.5 * math.sqrt(2.0), 2)
        if _valid_num(area_size) and float(area_size) > 0
        else DEFAULT_HAZARD_RADIUS
    )
    default_radius = max(float(DEFAULT_HAZARD_RADIUS), cell_radius)

    adapted: list[dict[str, Any]] = []
    for zone in avoid_zones:
        if not isinstance(zone, dict):
            continue

        x: float | None = None
        z: float | None = None

        if _valid_num(zone.get("x")) and _valid_num(zone.get("z")):
            x = float(zone["x"])
            z = float(zone["z"])
        elif isinstance(zone.get("position"), dict):
            pos = zone["position"]
            if _valid_num(pos.get("x")) and _valid_num(pos.get("z")):
                x = float(pos["x"])
                z = float(pos["z"])
        elif isinstance(zone.get("center"), (list, tuple)) and len(zone["center"]) == 2:
            cx, cz = zone["center"][0], zone["center"][1]
            if _valid_num(cx) and _valid_num(cz):
                x = float(cx)
                z = float(cz)

        if x is None or z is None:
            continue

        raw_r = zone.get("radius", zone.get("r"))
        radius = float(raw_r) if _valid_num(raw_r) and float(raw_r) > 0 else default_radius

        entry: dict[str, Any] = {
            "x": x,
            "z": z,
            "radius": radius,
        }
        if "area" in zone:
            entry["area"] = list(zone["area"]) if isinstance(zone["area"], (list, tuple)) else zone["area"]
        if isinstance(zone.get("reason"), str):
            entry["reason"] = zone["reason"]
        if isinstance(zone.get("expires_in_s"), (int, float)):
            entry["expires_in_s"] = zone["expires_in_s"]
        adapted.append(entry)

    return adapted


def compute_effective_forage_radius(
    *,
    winter: dict[str, Any] | None = None,
    warm: dict[str, Any] | None = None,
    threat: dict[str, Any] | None = None,
) -> int | None:
    """Compute strict minimum forage radius across active season & threat limits.

    Returns ``None`` when unconstrained.
    """
    candidates: list[int] = []

    if isinstance(winter, dict):
        w_lim = winter.get("forage_radius_limit")
        if _valid_num(w_lim) and float(w_lim) > 0:
            candidates.append(int(round(float(w_lim))))

    if isinstance(warm, dict) and warm.get("active") is not False:
        warm_lim = warm.get("forage_radius_limit")
        if _valid_num(warm_lim) and float(warm_lim) > 0:
            candidates.append(int(round(float(warm_lim))))
        summer_status = _as_dict(warm.get("summer_status"))
        if summer_status.get("active"):
            ss_lim = summer_status.get("forage_radius_limit")
            if _valid_num(ss_lim) and float(ss_lim) > 0:
                candidates.append(int(round(float(ss_lim))))
            tw_lim = _as_dict(summer_status.get("travel_window")).get("active_radius_limit")
            if (
                warm.get("phase") in ("summer_survival", "late_summer_autumn_prep")
                and _valid_num(tw_lim)
                and float(tw_lim) > 0
            ):
                candidates.append(int(round(float(tw_lim))))

    if isinstance(threat, dict):
        status = _clean_str(threat.get("status")).lower()
        if status == "evade_now":
            candidates.append(THREAT_RADIUS_EVADE_NOW)
        elif status == "thrash_cooldown":
            candidates.append(THREAT_RADIUS_THRASH_COOLDOWN)

    return min(candidates) if candidates else None


class AdvisorHub:
    """Thread-safe, world-isolated unified facade over all 9 DST-Buddy advisors."""

    def __init__(
        self,
        *,
        threat_tracker: ThreatTracker | None = None,
        chatter_gate: ChatterGate | None = None,
        delta_tracker: SlotDeltaTracker | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._world_id: str | None = None
        self.threat: ThreatTracker = threat_tracker if threat_tracker is not None else ThreatTracker()
        self.chatter: ChatterGate = chatter_gate if chatter_gate is not None else ChatterGate()
        self.delta: SlotDeltaTracker = delta_tracker if delta_tracker is not None else SlotDeltaTracker()

    @property
    def current_world_id(self) -> str | None:
        with self._lock:
            return self._world_id

    def reset(self, world_id: str | None = None) -> None:
        """Explicitly reset ThreatTracker, ChatterGate, and SlotDeltaTracker."""
        with self._lock:
            norm = _normalize_world_id(world_id) if world_id is not None else None
            self._world_id = norm
            self.threat.reset(norm)
            self.chatter.reset(norm)
            self.delta.invalidate_all()

    def _sync_world_locked(self, world_id: Any) -> tuple[str, bool, str | None]:
        norm = _normalize_world_id(world_id)
        prev = self._world_id
        if prev is not None and norm != prev:
            self.threat.reset(norm)
            self.chatter.reset(norm)
            self.delta.invalidate_all()
            self._world_id = norm
            return norm, True, prev
        self._world_id = norm
        return norm, False, None

    def record_interrupt(
        self,
        world_id: str,
        slot: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Record an action interrupt in ``ThreatTracker`` with world isolation."""
        with self._lock:
            norm_world, _, _ = self._sync_world_locked(world_id)
            return self.threat.record_interrupt(norm_world, slot, **kwargs)

    def evaluate_turn(
        self,
        world_id: str,
        *,
        slot: str,
        self_obs: dict[str, Any] | None,
        peer_obs: dict[str, Any] | None = None,
        role: str = "camp_manager",
        household: dict[str, Any] | None = None,
        camp_anchor: dict[str, Any] | None = None,
        portal: dict[str, Any] | None = None,
        camp_fixtures: Any = None,
        needed_items: dict[str, int] | None = None,
        daily_burn_per_buddy: float | None = None,
        observed_burn_samples: list[float] | tuple[float, ...] | None = None,
        peer_disconnected: bool = False,
        interrupted_task: Any = None,
        manual_command: str | None = None,
        max_brief_chars: int = DEFAULT_MAX_BRIEF_CHARS,
        chatter_enabled: bool = True,
        now: float | None = None,
        milestone: str | None = None,
        harvested_crops: Any = None,
        recent_events: Any = None,
    ) -> dict[str, Any]:
        """Evaluate one turn across all active advisor modules and arbitrate conflicts."""
        safe_self = _as_dict(self_obs)
        safe_peer = peer_obs if isinstance(peer_obs, dict) else None
        slot_str = _clean_str(slot, default="unknown")
        role_str = _clean_str(role, default="camp_manager").lower()
        peer_slot = _infer_peer_slot(slot_str, safe_peer)
        season = _extract_season(safe_self, safe_peer)
        clean_manual = _clean_str(manual_command) or None

        with self._lock:
            norm_world, world_switched, prev_world = self._sync_world_locked(world_id)

            # 1. Threat & anti-thrash recovery (highest-priority live safety tracker).
            threat = self.threat.evaluate_threat_recovery(
                norm_world,
                slot_str,
                safe_self,
                safe_peer,
                interrupted_task=interrupted_task,
                now=now,
            )

            # 2. Character-aware medical & sanity crisis recovery.
            medical = evaluate_medical_and_sanity(
                safe_self,
                safe_peer,
                household=household,
                camp_fixtures=camp_fixtures,
                season=season,
            )

            # 3. Season planners (autumn/winter/spring -> winter; spring/summer -> warm).
            if role_str == "forager" and safe_peer is not None and not peer_disconnected:
                season_mgr_obs, season_peer_obs = safe_peer, safe_self
                season_mgr_slot, season_peer_slot = peer_slot, slot_str
            else:
                season_mgr_obs, season_peer_obs = safe_self, (None if peer_disconnected else safe_peer)
                season_mgr_slot, season_peer_slot = slot_str, peer_slot

            winter: dict[str, Any] | None = None
            if season in _WINTER_MODULE_SEASONS:
                winter = evaluate_winter_plan(
                    season_mgr_obs,
                    season_peer_obs,
                    household=household,
                    daily_burn_per_buddy=daily_burn_per_buddy,
                    observed_burn_samples=observed_burn_samples,
                    peer_disconnected=peer_disconnected,
                    manager_slot=season_mgr_slot,
                    peer_slot=season_peer_slot,
                )

            warm: dict[str, Any] | None = None
            if season in _WARM_MODULE_SEASONS:
                warm = evaluate_warm_seasons(
                    season_mgr_obs,
                    season_peer_obs,
                    household=household,
                    camp_fixtures=camp_fixtures,
                    manager_slot=season_mgr_slot,
                    peer_slot=season_peer_slot,
                )

            # 4. Inventory sanitation, craft-bloat guard, and spoilage triage.
            nearby_firepit = bool(_as_dict(safe_self.get("buddy")).get("near_fire"))
            sanitation = evaluate_sanitation(
                safe_self,
                household=household,
                camp_fixtures=camp_fixtures,
                nearby_firepit=nearby_firepit,
            )

            # 5. Rendezvous & handoff (automatically receives adapted threat avoid_zones).
            hazard_zones = adapt_avoid_zones_for_rendezvous(
                threat.get("avoid_zones"),
                area_size=self.threat.area_size,
            )
            if role_str == "forager":
                forager_obs, manager_obs = safe_self, safe_peer
                forager_slot, manager_slot = slot_str, peer_slot
            else:
                forager_obs, manager_obs = safe_peer, safe_self
                forager_slot, manager_slot = peer_slot, slot_str

            rendezvous = plan_rendezvous(
                forager_obs,
                manager_obs,
                household=household,
                camp_anchor=camp_anchor,
                portal=portal,
                needed_items=needed_items,
                hazard_zones=hazard_zones,
                peer_disconnected=peer_disconnected,
                forager_slot=forager_slot,
                manager_slot=manager_slot,
            )

            # 6. Harvest-to-cook-to-replant cycle (active for camp_manager or observed farm).
            has_farm_data = isinstance(safe_self.get("farm"), dict) and bool(safe_self.get("farm"))
            harvest: dict[str, Any] | None = None
            if role_str == "camp_manager" or has_farm_data:
                harvest = evaluate_harvest_cycle(
                    safe_self,
                    safe_peer,
                    household=household,
                    harvested_crops=harvested_crops,
                    recent_events=recent_events,
                )

            # 7. Global conflict arbitration (directives).
            threat_status = _clean_str(threat.get("status"), default="clear")
            winter_thermal_critical = bool(
                winter is not None
                and _as_dict(winter.get("thermal_status")).get("needs_immediate_warmup")
            )
            winter_seed_emergency = bool(
                winter is not None
                and _as_dict(winter.get("seed_policy")).get("any_emergency_seed_allowed")
            )
            warm_active = bool(warm is not None and warm.get("active"))
            warm_summer = _as_dict(warm.get("summer_status")) if warm_active else {}
            warm_summer_overheat = bool(warm_summer.get("any_overheating"))
            warm_wildfire_critical = bool(
                _as_dict(warm_summer.get("wildfire_alert")).get("smoldering_detected")
            )
            warm_thermal_critical = warm_summer_overheat or warm_wildfire_critical

            emergency_reasons: list[str] = []
            if threat_status == "evade_now":
                emergency_reasons.append("threat_evade_now")
            if medical.get("pause_risky_work"):
                emergency_reasons.append("medical_pause_risky_work")
            if rendezvous.get("mode") == "emergency_rescue":
                emergency_reasons.append(
                    f"rendezvous_{rendezvous.get('emergency_type') or 'emergency_rescue'}"
                )
            if winter_thermal_critical:
                emergency_reasons.append("winter_thermal_critical")
            if warm_summer_overheat:
                emergency_reasons.append("summer_overheating")
            if warm_wildfire_critical:
                emergency_reasons.append("summer_wildfire")

            emergency_mode = bool(emergency_reasons)
            harvest_paused = bool(harvest is not None and harvest.get("stage") == "paused_for_safety")
            suppress_production = bool(
                emergency_mode
                or threat_status in ("evade_now", "thrash_cooldown", "post_escape_recheck")
                or harvest_paused
            )

            suppressed_modules: list[str] = []
            if suppress_production:
                if harvest is not None and harvest.get("stage") != "inactive":
                    suppressed_modules.append("harvest")
                if rendezvous.get("mode") == "material_handoff" and (
                    emergency_mode or threat_status in ("evade_now", "thrash_cooldown")
                ):
                    suppressed_modules.append("rendezvous")

            effective_forage_radius_limit = compute_effective_forage_radius(
                winter=winter,
                warm=warm,
                threat=threat,
            )

            blocked_crafts = dict(sanitation.get("blocked_crafts") or {})

            # Chatter gating: strictly safe & non-emergency & clear threat only.
            chatter_payload: dict[str, Any] | None = None
            if chatter_enabled:
                if (not emergency_mode) and threat_status == "clear":
                    char, speaker_name = _extract_character_and_name(safe_self)
                    _, peer_name = _extract_character_and_name(safe_peer)
                    if isinstance(milestone, str) and milestone.strip():
                        chatter_payload = self.chatter.propose_milestone(
                            norm_world,
                            slot_str,
                            milestone.strip(),
                            safe_self,
                            peer_obs=safe_peer,
                            character=char,
                            name=speaker_name,
                            peer_name=peer_name,
                            household=household,
                            now=now,
                        )
                    else:
                        chatter_payload = self.chatter.propose_casual(
                            norm_world,
                            slot_str,
                            safe_self,
                            peer_obs=safe_peer,
                            character=char,
                            name=speaker_name,
                            peer_name=peer_name,
                            household=household,
                            now=now,
                        )
                else:
                    suppressed_modules.append("chatter")

            active_season_modules: list[str] = []
            if winter is not None:
                active_season_modules.append("winter")
            if warm_active:
                active_season_modules.append("warm")

            directives: dict[str, Any] = {
                "emergency_mode": emergency_mode,
                "emergency_reasons": emergency_reasons,
                "suppress_production": suppress_production,
                "suppressed_modules": suppressed_modules,
                "effective_forage_radius_limit": effective_forage_radius_limit,
                "blocked_crafts": blocked_crafts,
                "chatter_payload": chatter_payload,
                "active_season_modules": active_season_modules,
                "manual_command": clean_manual,
            }

            # 8. Budgeted prompt packing + observation delta tracking.
            sections = _build_tiered_sections(
                manual_command=clean_manual,
                threat=threat,
                medical=medical,
                winter=winter,
                winter_critical=(winter_thermal_critical or winter_seed_emergency),
                warm=warm if warm_active else None,
                warm_critical=warm_thermal_critical,
                sanitation=sanitation,
                rendezvous=rendezvous,
                harvest=harvest,
                suppress_production=suppress_production,
                suppressed_modules=suppressed_modules,
                chatter_payload=chatter_payload,
            )
            packed_brief = pack_prompt_sections(
                sections,
                max_chars=max_brief_chars,
            )
            packed_brief["section_tiers"] = {sec["name"]: sec["tier"] for sec in sections}

            obs_delta = self.delta.next_obs_payload(norm_world, slot_str, safe_self)
            if world_switched:
                obs_delta["world_changed"] = True
                obs_delta["prev_world_id"] = prev_world

            return {
                "world_id": norm_world,
                "slot": slot_str,
                "role": role_str,
                "season": season,
                "directives": directives,
                "modules": {
                    "threat": threat,
                    "medical": medical,
                    "winter": winter,
                    "warm": warm,
                    "sanitation": sanitation,
                    "rendezvous": rendezvous,
                    "harvest": harvest,
                },
                "obs_delta": obs_delta,
                "packed_brief": packed_brief,
                "chatter_payload": chatter_payload,
            }


def _sanitation_is_urgent(sanitation: dict[str, Any]) -> bool:
    if sanitation.get("inventory_pressure") in ("tight", "full"):
        return True
    if sanitation.get("bloat_items"):
        return True
    spoilage = _as_dict(sanitation.get("spoilage"))
    if spoilage.get("eat_or_cook_now"):
        return True
    return False


def _build_tiered_sections(
    *,
    manual_command: str | None,
    threat: dict[str, Any],
    medical: dict[str, Any],
    winter: dict[str, Any] | None,
    winter_critical: bool,
    warm: dict[str, Any] | None,
    warm_critical: bool,
    sanitation: dict[str, Any],
    rendezvous: dict[str, Any],
    harvest: dict[str, Any] | None,
    suppress_production: bool,
    suppressed_modules: list[str],
    chatter_payload: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    threat_status = _clean_str(threat.get("status"), default="clear")
    medical_critical = bool(medical.get("pause_risky_work"))
    rendezvous_emergency = rendezvous.get("mode") == "emergency_rescue"
    sanitation_urgent = _sanitation_is_urgent(sanitation)

    # --- Tier 0: CRITICAL (never dropped or truncated) ---
    if manual_command:
        sections.append(
            {
                "name": "manual_command",
                "tier": TIER_CRITICAL,
                "required": True,
                "text": f"【玩家手动指令·最高优先】{manual_command}",
            }
        )

    if threat_status != "clear":
        sections.append(
            {
                "name": "threat",
                "tier": TIER_CRITICAL,
                "text": format_threat_brief(threat),
            }
        )

    if medical_critical:
        sections.append(
            {
                "name": "medical",
                "tier": TIER_CRITICAL,
                "text": format_medical_brief(medical),
            }
        )

    if rendezvous_emergency:
        sections.append(
            {
                "name": "rendezvous",
                "tier": TIER_CRITICAL,
                "text": format_rendezvous_brief(rendezvous),
            }
        )

    if winter is not None and winter_critical:
        sections.append(
            {
                "name": "winter",
                "tier": TIER_CRITICAL,
                "text": format_winter_brief(winter),
            }
        )

    if warm is not None and warm_critical:
        sections.append(
            {
                "name": "warm_season",
                "tier": TIER_CRITICAL,
                "text": format_warm_season_brief(warm),
            }
        )

    # --- Tier 1: HIGH ---
    if (not rendezvous_emergency) and ("rendezvous" not in suppressed_modules):
        sections.append(
            {
                "name": "rendezvous",
                "tier": TIER_HIGH,
                "text": format_rendezvous_brief(rendezvous),
            }
        )

    if sanitation_urgent:
        sections.append(
            {
                "name": "sanitation",
                "tier": TIER_HIGH,
                "text": format_sanitation_brief(sanitation),
            }
        )

    if winter is not None and not winter_critical:
        sections.append(
            {
                "name": "winter",
                "tier": TIER_HIGH,
                "text": format_winter_brief(winter),
            }
        )

    if warm is not None and not warm_critical:
        sections.append(
            {
                "name": "warm_season",
                "tier": TIER_HIGH,
                "text": format_warm_season_brief(warm),
            }
        )

    # --- Tier 2: MEDIUM ---
    if (
        harvest is not None
        and harvest.get("stage") != "inactive"
        and (not suppress_production)
        and ("harvest" not in suppressed_modules)
    ):
        sections.append(
            {
                "name": "harvest",
                "tier": TIER_MEDIUM,
                "text": format_harvest_brief(harvest),
            }
        )

    if not medical_critical:
        sections.append(
            {
                "name": "medical",
                "tier": TIER_MEDIUM,
                "text": format_medical_brief(medical),
            }
        )

    if not sanitation_urgent:
        sections.append(
            {
                "name": "sanitation",
                "tier": TIER_MEDIUM,
                "text": format_sanitation_brief(sanitation),
            }
        )

    # --- Tier 3: LOW ---
    if isinstance(chatter_payload, dict) and chatter_payload.get("text"):
        speaker = chatter_payload.get("speaker") or chatter_payload.get("slot") or "伙伴"
        sections.append(
            {
                "name": "chatter",
                "tier": TIER_LOW,
                "text": f"【可选闲聊】{speaker}：{chatter_payload['text']}",
            }
        )

    return sections


def evaluate_snapshot(
    world_id: str = "snapshot",
    *,
    slot: str,
    self_obs: dict[str, Any] | None,
    peer_obs: dict[str, Any] | None = None,
    role: str = "camp_manager",
    household: dict[str, Any] | None = None,
    camp_anchor: dict[str, Any] | None = None,
    portal: dict[str, Any] | None = None,
    camp_fixtures: Any = None,
    needed_items: dict[str, int] | None = None,
    daily_burn_per_buddy: float | None = None,
    observed_burn_samples: list[float] | tuple[float, ...] | None = None,
    peer_disconnected: bool = False,
    interrupted_task: Any = None,
    manual_command: str | None = None,
    max_brief_chars: int = DEFAULT_MAX_BRIEF_CHARS,
    chatter_enabled: bool = True,
    now: float | None = None,
    milestone: str | None = None,
    harvested_crops: Any = None,
    recent_events: Any = None,
) -> dict[str, Any]:
    """Stateless one-shot convenience wrapper around a fresh ``AdvisorHub``."""
    hub = AdvisorHub()
    return hub.evaluate_turn(
        world_id,
        slot=slot,
        self_obs=self_obs,
        peer_obs=peer_obs,
        role=role,
        household=household,
        camp_anchor=camp_anchor,
        portal=portal,
        camp_fixtures=camp_fixtures,
        needed_items=needed_items,
        daily_burn_per_buddy=daily_burn_per_buddy,
        observed_burn_samples=observed_burn_samples,
        peer_disconnected=peer_disconnected,
        interrupted_task=interrupted_task,
        manual_command=manual_command,
        max_brief_chars=max_brief_chars,
        chatter_enabled=chatter_enabled,
        now=now,
        milestone=milestone,
        harvested_crops=harvested_crops,
        recent_events=recent_events,
    )


__all__ = [
    "AdvisorHub",
    "DEFAULT_MAX_BRIEF_CHARS",
    "THREAT_RADIUS_EVADE_NOW",
    "THREAT_RADIUS_THRASH_COOLDOWN",
    "adapt_avoid_zones_for_rendezvous",
    "compute_effective_forage_radius",
    "evaluate_snapshot",
]
