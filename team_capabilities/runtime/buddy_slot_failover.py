"""Thread-safe, zero-I/O, zero-secret per-slot model SLA failover controller.

Built directly on ``buddy_telemetry_alerts.BackendCircuitBreaker`` so each
buddy slot (``buddy1``, ``buddy2``, ...) maintains an isolated circuit breaker
and failover state machine:

- When a slot's circuit is ``closed`` or ``half_open`` (probe permitted),
  ``select_backend`` keeps using ``primary_spec``.
- When a slot's circuit is ``open`` (e.g., quota exhausted, auth error, or
  repeated timeouts):
  - If ``fallback_spec`` is configured, switches ONLY that slot to
    ``fallback_spec`` (``using_fallback=True``) without affecting healthy
    sibling slots.
  - If no ``fallback_spec`` is configured, returns ``primary_spec`` with
    ``circuit_state="open"`` and an actionable cooldown advisory containing
    ``wait_seconds``.
- ``resolve_fallback_spec(slot, cfg)`` safely reads optional ``fallback_backend``
  from ``cfg["buddies"][slot]``, ``cfg["fallback_backend"]``, or
  ``cfg["backends"]`` without mutating ``cfg`` or failing on standard
  ``team_config.json``.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import math
import re
import threading
import time
from typing import Any, Callable, Mapping

from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, SUPPORTED_BACKENDS
from team_capabilities.observability.buddy_telemetry_alerts import (
    BackendCircuitBreaker,
    DEFAULT_CONSECUTIVE_FAIL_THRESHOLD,
    DEFAULT_COOLDOWN_S,
    DEFAULT_P95_LATENCY_CRIT_MS,
    DEFAULT_P95_LATENCY_WARN_MS,
    DEFAULT_TIMEOUT_RATE_CRIT,
    DEFAULT_TIMEOUT_RATE_WARN,
    DEFAULT_WINDOW_SIZE,
    is_auth_or_quota_error,
    is_timeout_error,
)

# Whitelisted backend spec keys aligned with buddy_config.DEFAULT_CONFIG["default_backend"].
_ALLOWED_BACKEND_KEYS: tuple[str, ...] = (
    "type",
    "model",
    "effort",
    "session_mode",
    "command",
    "dsh_url",
    "api_url",
    "api_key_env",
    "timeout",
)

_SAFE_SESSION_MODES = frozenset({"persistent", "ephemeral"})

_SECRET_RE = re.compile(
    r"(?:"
    r"sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{6,}"
    r"|gh[pousr]_[A-Za-z0-9_]{6,}"
    r"|github_pat_[A-Za-z0-9_]{8,}"
    r"|AIza[0-9A-Za-z_-]{8,}"
    r"|AKIA[0-9A-Z]{10,}"
    r"|xox[baprs]-[A-Za-z0-9-]{8,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{6,}"
    r"|(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret[_-]?key|client[_-]?secret|pairing[_-]?token|voice[_-]?secret|token|secret|password|passwd)\s*[:=]\s*['\"]?[^\s'\",;)}\]]+['\"]?"
    r")",
    re.IGNORECASE,
)

_SAFE_LABEL_RE = re.compile(r"^[a-zA-Z0-9_.:/-]{1,80}$")


def _scrub_secret_text(value: Any, *, max_len: int = 80) -> str:
    """Return a short, secret-scrubbed string suitable for telemetry labels."""
    if not isinstance(value, str):
        return ""
    cleaned = _SECRET_RE.sub("[REDACTED]", value)
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32).strip()
    return cleaned[:max_len]


def _clean_short_id(value: Any, *, default: str | None = None, max_len: int = 64) -> str | None:
    if not isinstance(value, str):
        return default
    raw = _scrub_secret_text(value, max_len=max_len)
    if not raw or "[REDACTED]" in raw:
        return default
    if _SAFE_LABEL_RE.fullmatch(raw):
        return raw
    return default


def _sanitize_latency(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return round(max(0.0, float(value)), 1)
    return 0.0


def _sanitize_spec_summary(spec: Mapping[str, Any] | None) -> tuple[str | None, str | None]:
    """Extract only safe (backend_type, model_name) metadata for health summaries."""
    if not isinstance(spec, Mapping):
        return None, None
    btype = _clean_short_id(spec.get("type"), default=None, max_len=32)
    if btype:
        btype = btype.lower()
    model = _clean_short_id(spec.get("model"), default=None, max_len=64)
    return btype, model


def _copy_spec(spec: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(spec, Mapping):
        return {}
    return deepcopy(dict(spec))


def _normalize_fallback_candidate(
    raw: Any,
    *,
    default_backend: Mapping[str, Any] | None,
    backends_map: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Resolve and validate a fallback backend spec without mutating inputs or leaking secrets."""
    resolved_obj: Any = raw
    # Allow referencing a named backend profile from cfg["backends"]
    if isinstance(resolved_obj, str):
        ref = resolved_obj.strip()
        if not ref:
            return None
        if isinstance(backends_map, Mapping):
            mapped = backends_map.get(ref)
            if mapped is None:
                mapped = backends_map.get(ref.lower())
            if isinstance(mapped, Mapping):
                resolved_obj = mapped
            elif ref.lower() in SUPPORTED_BACKENDS:
                resolved_obj = {"type": ref.lower()}
            else:
                return None
        elif ref.lower() in SUPPORTED_BACKENDS:
            resolved_obj = {"type": ref.lower()}
        else:
            return None

    if not isinstance(resolved_obj, Mapping):
        return None

    # Allow nested profile reference inside dict: {"profile": "codex_backup"}
    profile_ref = resolved_obj.get("profile") or resolved_obj.get("ref")
    merged_profile: dict[str, Any] = {}
    if isinstance(profile_ref, str) and isinstance(backends_map, Mapping):
        prof = backends_map.get(profile_ref.strip()) or backends_map.get(profile_ref.strip().lower())
        if isinstance(prof, Mapping):
            merged_profile.update(prof)

    base: dict[str, Any] = {
        k: deepcopy(DEFAULT_CONFIG["default_backend"].get(k))
        for k in _ALLOWED_BACKEND_KEYS
    }
    if isinstance(default_backend, Mapping):
        for k in _ALLOWED_BACKEND_KEYS:
            if k in default_backend:
                base[k] = deepcopy(default_backend[k])

    # Apply profile overrides then explicit dict overrides (whitelisted keys only -> zero secrets!)
    for src in (merged_profile, resolved_obj):
        for k in _ALLOWED_BACKEND_KEYS:
            if k in src:
                base[k] = deepcopy(src[k])

    raw_type = base.get("type")
    if not isinstance(raw_type, str) or not raw_type.strip():
        return None
    btype = raw_type.strip().lower()
    if btype not in SUPPORTED_BACKENDS:
        return None
    base["type"] = btype

    raw_smode = base.get("session_mode")
    smode = str(raw_smode or "persistent").strip().lower()
    if smode not in _SAFE_SESSION_MODES:
        smode = "persistent"
    base["session_mode"] = smode

    timeout = base.get("timeout")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        base["timeout"] = DEFAULT_CONFIG["default_backend"]["timeout"]

    return base


def resolve_fallback_spec(slot: str, cfg: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Safely resolve an optional fallback backend spec for ``slot`` from ``cfg``.

    Checks in priority order without mutating ``cfg`` or raising on standard
    ``team_config.json``:
    1. ``cfg["buddies"][slot]["fallback_backend"]``
    2. ``cfg["backends"][f"{slot}_fallback"]`` (or ``cfg["backends"][slot]["fallback_backend"]``)
    3. ``cfg["fallback_backend"]``
    4. ``cfg["backends"]["fallback"]``

    Returns a validated, secret-free backend spec dict or ``None`` when no valid
    fallback backend is configured.
    """
    if not isinstance(slot, str) or not slot.strip() or not isinstance(cfg, Mapping):
        return None

    slot_key = slot.strip()
    default_backend = cfg.get("default_backend") if isinstance(cfg.get("default_backend"), Mapping) else None
    backends_map = cfg.get("backends") if isinstance(cfg.get("backends"), Mapping) else None
    buddies = cfg.get("buddies") if isinstance(cfg.get("buddies"), Mapping) else None
    slot_cfg = buddies.get(slot_key) if isinstance(buddies, Mapping) and isinstance(buddies.get(slot_key), Mapping) else None

    candidates: list[Any] = []
    if slot_cfg is not None and "fallback_backend" in slot_cfg and slot_cfg.get("fallback_backend") is not None:
        candidates.append(slot_cfg.get("fallback_backend"))

    if backends_map is not None:
        slot_fb_key = f"{slot_key}_fallback"
        if slot_fb_key in backends_map and backends_map.get(slot_fb_key) is not None:
            candidates.append(backends_map.get(slot_fb_key))
        slot_be_entry = backends_map.get(slot_key)
        if isinstance(slot_be_entry, Mapping) and slot_be_entry.get("fallback_backend") is not None:
            candidates.append(slot_be_entry.get("fallback_backend"))

    if "fallback_backend" in cfg and cfg.get("fallback_backend") is not None:
        candidates.append(cfg.get("fallback_backend"))

    if backends_map is not None and "fallback" in backends_map and backends_map.get("fallback") is not None:
        candidates.append(backends_map.get("fallback"))

    for cand in candidates:
        resolved = _normalize_fallback_candidate(
            cand,
            default_backend=default_backend,
            backends_map=backends_map,
        )
        if resolved is not None:
            return resolved
    return None


@dataclass
class _SlotFailoverMeta:
    primary_backend: str | None = None
    primary_model: str | None = None
    fallback_backend: str | None = None
    fallback_model: str | None = None
    active_backend: str | None = None
    active_model: str | None = None
    last_using_fallback: bool = False
    failover_count: int = 0
    fallback_calls: int = 0
    fallback_ok: int = 0
    fallback_failed: int = 0
    fallback_last_error_type: str | None = None
    fallback_latencies: deque[float] = field(default_factory=lambda: deque(maxlen=DEFAULT_WINDOW_SIZE))


class SlotFailoverController:
    """Thread-safe, zero-I/O, zero-secret per-slot failover controller.

    Wraps ``buddy_telemetry_alerts.BackendCircuitBreaker`` to route individual
    degraded slots to their optional fallback backend while keeping healthy
    sibling slots untouched.
    """

    def __init__(
        self,
        *,
        breaker: BackendCircuitBreaker | None = None,
        window_size: int = DEFAULT_WINDOW_SIZE,
        consecutive_fail_threshold: int = DEFAULT_CONSECUTIVE_FAIL_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        timeout_rate_warn: float = DEFAULT_TIMEOUT_RATE_WARN,
        timeout_rate_crit: float = DEFAULT_TIMEOUT_RATE_CRIT,
        p95_warn_ms: float = DEFAULT_P95_LATENCY_WARN_MS,
        p95_crit_ms: float = DEFAULT_P95_LATENCY_CRIT_MS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._clock: Callable[[], float] = clock or time.monotonic
        if breaker is not None:
            self._breaker = breaker
        else:
            self._breaker = BackendCircuitBreaker(
                window_size=window_size,
                consecutive_fail_threshold=consecutive_fail_threshold,
                cooldown_s=cooldown_s,
                timeout_rate_warn=timeout_rate_warn,
                timeout_rate_crit=timeout_rate_crit,
                p95_warn_ms=p95_warn_ms,
                p95_crit_ms=p95_crit_ms,
                clock=self._clock,
            )
        self._lock = threading.RLock()
        self._meta: dict[str, _SlotFailoverMeta] = {}

    @property
    def breaker(self) -> BackendCircuitBreaker:
        return self._breaker

    @staticmethod
    def resolve_fallback_spec(slot: str, cfg: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return resolve_fallback_spec(slot, cfg)

    def _now(self, now: float | None) -> float:
        return float(self._clock()) if now is None else float(now)

    def _get_meta(self, slot: str) -> _SlotFailoverMeta:
        key = str(slot)
        meta = self._meta.get(key)
        if meta is None:
            meta = _SlotFailoverMeta(
                fallback_latencies=deque(maxlen=self._breaker.window_size),
            )
            self._meta[key] = meta
        return meta

    def select_backend(
        self,
        slot: str,
        primary_spec: Mapping[str, Any],
        *,
        fallback_spec: Mapping[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Choose primary or fallback backend spec for ``slot`` based on its circuit state.

        Returns:
            ``{"spec": dict, "using_fallback": bool, "circuit_state": str,
              "reason": str, "wait_seconds": float}``
        """
        key = str(slot)
        ts = self._now(now)
        p_copy = _copy_spec(primary_spec)
        f_copy = _copy_spec(fallback_spec) if isinstance(fallback_spec, Mapping) and fallback_spec else None

        p_type, p_model = _sanitize_spec_summary(p_copy)
        f_type, f_model = _sanitize_spec_summary(f_copy)

        with self._lock:
            meta = self._get_meta(key)
            if p_type is not None or p_model is not None:
                meta.primary_backend = p_type
                meta.primary_model = p_model
            meta.fallback_backend = f_type
            meta.fallback_model = f_model

            decision = self._breaker.can_call(key, now=ts)
            state = str(decision.get("state") or "closed")
            allowed = bool(decision.get("allowed", True))
            wait_seconds = round(max(0.0, float(decision.get("retry_in_s", 0.0))), 3)
            breaker_reason = _clean_short_id(decision.get("reason"), default="circuit_open") or "circuit_open"

            if state == "closed":
                meta.last_using_fallback = False
                meta.active_backend = p_type
                meta.active_model = p_model
                return {
                    "spec": p_copy,
                    "using_fallback": False,
                    "circuit_state": "closed",
                    "wait_seconds": 0.0,
                    "reason": "primary_healthy",
                }

            if state == "half_open" and allowed:
                meta.last_using_fallback = False
                meta.active_backend = p_type
                meta.active_model = p_model
                return {
                    "spec": p_copy,
                    "using_fallback": False,
                    "circuit_state": "half_open",
                    "wait_seconds": 0.0,
                    "reason": "half_open_probe_primary",
                }

            if state == "half_open" and not allowed:
                if f_copy is not None:
                    meta.last_using_fallback = True
                    meta.failover_count += 1
                    meta.active_backend = f_type
                    meta.active_model = f_model
                    return {
                        "spec": f_copy,
                        "using_fallback": True,
                        "circuit_state": "half_open",
                        "wait_seconds": 0.0,
                        "reason": "half_open_probe_in_flight_using_fallback",
                    }
                meta.last_using_fallback = False
                meta.active_backend = p_type
                meta.active_model = p_model
                return {
                    "spec": p_copy,
                    "using_fallback": False,
                    "circuit_state": "half_open",
                    "wait_seconds": 0.0,
                    "reason": "half_open_probe_in_flight_no_fallback",
                }

            # state == "open"
            if f_copy is not None:
                meta.last_using_fallback = True
                meta.failover_count += 1
                meta.active_backend = f_type
                meta.active_model = f_model
                return {
                    "spec": f_copy,
                    "using_fallback": True,
                    "circuit_state": "open",
                    "wait_seconds": wait_seconds,
                    "reason": (
                        f"circuit_open_failover ({breaker_reason}): switched {key} to fallback "
                        f"backend '{f_type or 'fallback'}'; primary cooldown {wait_seconds:.1f}s remaining"
                    ),
                }

            meta.last_using_fallback = False
            meta.active_backend = p_type
            meta.active_model = p_model
            return {
                "spec": p_copy,
                "using_fallback": False,
                "circuit_state": "open",
                "wait_seconds": wait_seconds,
                "reason": (
                    f"circuit_open_no_fallback ({breaker_reason}): wait {wait_seconds:.1f}s "
                    f"before retrying primary or configure fallback_backend for {key}"
                ),
            }

    def _classify_error(
        self,
        *,
        ok: bool,
        error_type: str | None,
        error_message: str,
    ) -> tuple[str | None, bool]:
        """Classify error_type/error_message without preserving secrets."""
        if ok:
            return None, False

        raw_type = str(error_type).strip() if error_type else ""
        raw_msg = str(error_message).strip() if error_message else ""
        is_auth_quota = is_auth_or_quota_error(raw_type) or is_auth_or_quota_error(raw_msg)
        is_to = is_timeout_error(raw_type) or is_timeout_error(raw_msg)

        safe_type = _clean_short_id(raw_type, default=None, max_len=64)
        if is_auth_quota:
            if safe_type and is_auth_or_quota_error(safe_type):
                return safe_type, is_to
            return "auth_or_quota", is_to
        if is_to:
            if safe_type and is_timeout_error(safe_type):
                return safe_type, True
            return "timeout", True
        if safe_type:
            return safe_type, False
        return "error", False

    def _build_slot_summary_locked(self, slot: str, ts: float) -> dict[str, Any]:
        h = self._breaker.slot_health(slot, now=ts)
        meta = self._meta.get(slot)

        state = str(h.get("state") or "closed")
        wait_seconds = round(max(0.0, float(h.get("retry_in_s", 0.0))), 3)
        window_calls = int(h.get("window_calls", 0))
        window_ok = int(h.get("window_ok", 0))
        success_rate = round(window_ok / window_calls, 4) if window_calls > 0 else 1.0

        primary_backend = (
            (meta.primary_backend if meta else None)
            or _clean_short_id(h.get("backend"), default=None, max_len=32)
        )
        primary_model = (
            (meta.primary_model if meta else None)
            or _clean_short_id(h.get("model"), default=None, max_len=64)
        )
        fallback_backend = (
            (meta.fallback_backend if meta else None)
            or _clean_short_id(h.get("fallback_backend"), default=None, max_len=32)
        )
        fallback_model = meta.fallback_model if meta else None

        using_fallback = bool(meta.last_using_fallback) if (meta and state != "closed") else False
        active_backend = (
            (meta.active_backend if meta else None)
            or (fallback_backend if using_fallback else primary_backend)
        )
        active_model = (
            (meta.active_model if meta else None)
            or (fallback_model if using_fallback else primary_model)
        )

        severity = str(h.get("severity") or "ok")
        healthy = state == "closed" and severity == "ok"

        return {
            "slot": slot,
            "circuit_state": state,
            "state": state,
            "healthy": healthy,
            "allowed": bool(h.get("allowed", True)),
            "using_fallback": using_fallback,
            "wait_seconds": wait_seconds,
            "severity": severity,
            "recommended_mode": _clean_short_id(h.get("recommended_mode"), default="normal") or "normal",
            "primary_backend": primary_backend,
            "primary_model": primary_model,
            "fallback_backend": fallback_backend,
            "fallback_model": fallback_model,
            "active_backend": active_backend,
            "active_model": active_model,
            "total_calls": int(h.get("total_calls", 0)),
            "window_calls": window_calls,
            "window_ok": window_ok,
            "window_failed": int(h.get("window_failed", 0)),
            "success_rate": success_rate,
            "failure_rate": float(h.get("failure_rate", 0.0)),
            "timeout_rate": float(h.get("timeout_rate", 0.0)),
            "avg_ms": float(h.get("avg_ms", 0.0)),
            "p50_ms": float(h.get("p50_ms", 0.0)),
            "p95_ms": float(h.get("p95_ms", 0.0)),
            "consecutive_failures": int(h.get("consecutive_failures", 0)),
            "open_count": int(h.get("open_count", 0)),
            "open_reason": _clean_short_id(h.get("open_reason"), default=None),
            "last_error_type": _clean_short_id(h.get("last_error_type"), default=None),
            "probe_in_flight": bool(h.get("probe_in_flight", False)),
            "failover_count": meta.failover_count if meta else 0,
            "fallback_calls": meta.fallback_calls if meta else 0,
            "fallback_ok": meta.fallback_ok if meta else 0,
            "fallback_failed": meta.fallback_failed if meta else 0,
            "fallback_last_error_type": meta.fallback_last_error_type if meta else None,
        }

    def record_outcome(
        self,
        slot: str,
        *,
        ok: bool,
        latency_ms: float = 0.0,
        error_type: str | None = None,
        error_message: str = "",
        backend: str | None = None,
        model: str | None = None,
        using_fallback: bool | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Record a call outcome for ``slot`` and update its circuit breaker cleanly."""
        key = str(slot)
        ts = self._now(now)
        is_ok = bool(ok)
        lat = _sanitize_latency(latency_ms)
        eff_err_type, is_to = self._classify_error(
            ok=is_ok,
            error_type=error_type,
            error_message=error_message,
        )
        safe_backend = _clean_short_id(backend, default=None, max_len=32)
        if safe_backend:
            safe_backend = safe_backend.lower()
        safe_model = _clean_short_id(model, default=None, max_len=64)

        with self._lock:
            meta = self._get_meta(key)
            current_health = self._breaker.slot_health(key, now=ts)
            current_state = str(current_health.get("state") or "closed")

            if using_fallback is not None:
                is_fallback_outcome = bool(using_fallback)
            else:
                is_fallback_outcome = bool(meta.last_using_fallback and current_state == "open")

            if is_fallback_outcome:
                meta.fallback_calls += 1
                meta.fallback_latencies.append(lat)
                if is_ok:
                    meta.fallback_ok += 1
                    meta.fallback_last_error_type = None
                else:
                    meta.fallback_failed += 1
                    meta.fallback_last_error_type = eff_err_type
                summary = self._build_slot_summary_locked(key, ts)
                summary["previous_state"] = current_state
                summary["transitioned"] = False
                summary["recorded_on"] = "fallback"
                return summary

            chosen_backend = safe_backend or meta.primary_backend or "unknown"
            chosen_model = safe_model or meta.primary_model
            if meta.primary_backend is None and chosen_backend != "unknown":
                meta.primary_backend = chosen_backend
            if meta.primary_model is None and chosen_model is not None:
                meta.primary_model = chosen_model

            res = self._breaker.record_call(
                key,
                backend=chosen_backend,
                model=chosen_model,
                ok=is_ok,
                latency_ms=lat,
                error_type=eff_err_type,
                timed_out=is_to,
                fallback_used=False,
                now=ts,
            )
            if res.get("state") == "closed":
                meta.last_using_fallback = False
                meta.active_backend = meta.primary_backend or chosen_backend
                meta.active_model = meta.primary_model or chosen_model

            summary = self._build_slot_summary_locked(key, ts)
            summary["previous_state"] = str(res.get("previous_state") or current_state)
            summary["transitioned"] = bool(res.get("transitioned", False))
            summary["recorded_on"] = "primary"
            return summary

    def slot_health_summary(self, now: float | None = None) -> dict[str, Any]:
        """Return a sanitized, zero-secret per-slot health summary."""
        ts = self._now(now)
        with self._lock:
            breaker_slots = set(self._breaker.all_slots_health(now=ts).keys())
            all_keys = sorted(breaker_slots | set(self._meta.keys()))
            slots_out: dict[str, dict[str, Any]] = {}
            degraded: list[str] = []
            for key in all_keys:
                info = self._build_slot_summary_locked(key, ts)
                slots_out[key] = info
                if not info["healthy"]:
                    degraded.append(key)
            return {
                "overall_healthy": len(degraded) == 0,
                "degraded_slots": degraded,
                "slot_count": len(slots_out),
                "slots": slots_out,
            }

    def reset(self, slot: str | None = None) -> None:
        """Reset circuit breaker and failover counters for one slot or all slots."""
        with self._lock:
            self._breaker.reset(slot)
            if slot is None:
                self._meta.clear()
            else:
                self._meta.pop(str(slot), None)
