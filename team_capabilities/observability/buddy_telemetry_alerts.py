"""Dual-model SLA monitoring, per-slot circuit breaker, and fallback advisor.

Pure + in-memory sliding-window circuit breaker + strictly read-only JSONL SLA
auditor for DST-Buddy (`agy` + `codex` or any configured planning backend).

Design guarantees:
- Per-slot isolation: opening the circuit for `buddy1` NEVER blocks `buddy2`.
- Thread-safe sliding window and state transitions (`closed` -> `open` -> `half_open`).
- Strictly read-only log analysis over `model_calls.jsonl` (tolerates missing,
  empty, or corrupt JSONL lines without ever writing to disk).
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

try:
    from team_capabilities.observability.model_metrics import DEFAULT_LOG
except ImportError:  # pragma: no cover - fallback when imported standalone
    import os

    _HERE = PROJECT_ROOT
    _DEFAULT_RUNTIME = Path(
        os.environ.get("DST_BUDDY_HOME")
        or (Path(os.environ.get("LOCALAPPDATA", str(_HERE))) / "Fern-DST-Team")
    )
    DEFAULT_LOG = _DEFAULT_RUNTIME / "decision_history" / "model_calls.jsonl"


# ---------------------------------------------------------------------------
# Constants & SLA Defaults
# ---------------------------------------------------------------------------
DEFAULT_CONSECUTIVE_FAIL_THRESHOLD = 3
DEFAULT_TIMEOUT_RATE_WARN = 0.25
DEFAULT_TIMEOUT_RATE_CRIT = 0.40
DEFAULT_P95_LATENCY_WARN_MS = 25000.0
DEFAULT_P95_LATENCY_CRIT_MS = 45000.0
DEFAULT_COOLDOWN_S = 120.0
DEFAULT_WINDOW_SIZE = 20
DEFAULT_RESUME_RATE_WARN = 0.50
DEFAULT_MIN_RESUME_SAMPLES = 3

AUTH_OR_QUOTA_ERROR_KEYWORDS = (
    "quota",
    "rate_limit",
    "429",
    "auth",
    "unauthorized",
    "401",
    "403",
    "expired",
    "billing",
)

TIMEOUT_ERROR_KEYWORDS = (
    "timeout",
    "timed_out",
    "timed out",
    "deadline",
    "504",
)

DEFAULT_FALLBACK_BACKENDS: dict[str, str] = {
    "agy": "codex",
    "codex": "agy",
}

_SEVERITY_RANK = {"ok": 0, "warn": 1, "critical": 2}


# ---------------------------------------------------------------------------
# Pure Helpers
# ---------------------------------------------------------------------------
def _sanitize_latency(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return round(max(0.0, float(value)), 1)
    return 0.0


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil(pct * len(sorted_vals))) - 1))
    return round(sorted_vals[idx], 1)


def _max_severity(*levels: str) -> str:
    best = "ok"
    best_rank = 0
    for lvl in levels:
        r = _SEVERITY_RANK.get(lvl, 0)
        if r > best_rank:
            best = lvl
            best_rank = r
    return best


def is_auth_or_quota_error(error_type: str | None) -> bool:
    """Return True if `error_type` indicates an auth, billing, quota, or 429 error."""
    if not error_type:
        return False
    lowered = str(error_type).strip().lower()
    if not lowered:
        return False
    return any(kw in lowered for kw in AUTH_OR_QUOTA_ERROR_KEYWORDS)


def is_timeout_error(error_type: str | None, *, timed_out: bool = False) -> bool:
    """Return True if the call timed out explicitly or via error_type classification."""
    if timed_out:
        return True
    if not error_type:
        return False
    lowered = str(error_type).strip().lower()
    if not lowered:
        return False
    return any(kw in lowered for kw in TIMEOUT_ERROR_KEYWORDS)


def _resolve_fallback(
    backend: str | None,
    fallback_backends: dict[str, str],
) -> str | None:
    if not backend:
        return None
    fb = fallback_backends.get(str(backend).strip().lower())
    if fb and fb != str(backend).strip().lower():
        return fb
    return None


# ---------------------------------------------------------------------------
# Per-Slot Circuit Breaker (Thread-Safe, In-Memory Sliding Window)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _CallSample:
    ts: float
    backend: str
    model: str | None
    ok: bool
    latency_ms: float
    error_type: str | None
    timed_out: bool
    auth_or_quota: bool
    fallback_used: bool


@dataclass
class _SlotState:
    window: deque[_CallSample]
    state: str = "closed"  # "closed" | "open" | "half_open"
    consecutive_failures: int = 0
    total_calls: int = 0
    open_count: int = 0
    opened_at: float | None = None
    open_until: float | None = None
    open_reason: str | None = None
    probe_in_flight: bool = False
    last_backend: str | None = None
    last_model: str | None = None
    last_error_type: str | None = None
    last_fallback_used: bool = False
    last_call_ts: float | None = None


class BackendCircuitBreaker:
    """Thread-safe per-slot sliding-window circuit breaker & fallback advisor.

    Each slot (`buddy1`, `buddy2`, etc.) maintains an isolated sliding window
    and state machine:
      - `"closed"` -> `"open"` when consecutive failures reach
        `consecutive_fail_threshold` OR immediately upon an auth/quota error.
      - `"open"` -> `"half_open"` once `cooldown_s` elapses, permitting a
        single probe call (`recommended_mode="probe"`).
      - `"half_open"` -> `"closed"` on probe success, or back to `"open"` on
        probe failure.
    """

    def __init__(
        self,
        *,
        window_size: int = DEFAULT_WINDOW_SIZE,
        consecutive_fail_threshold: int = DEFAULT_CONSECUTIVE_FAIL_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        timeout_rate_warn: float = DEFAULT_TIMEOUT_RATE_WARN,
        timeout_rate_crit: float = DEFAULT_TIMEOUT_RATE_CRIT,
        p95_warn_ms: float = DEFAULT_P95_LATENCY_WARN_MS,
        p95_crit_ms: float = DEFAULT_P95_LATENCY_CRIT_MS,
        fallback_backends: dict[str, str] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if window_size < 1:
            raise ValueError("window_size must be >= 1")
        if consecutive_fail_threshold < 1:
            raise ValueError("consecutive_fail_threshold must be >= 1")
        if cooldown_s < 0:
            raise ValueError("cooldown_s must be >= 0")

        self.window_size = int(window_size)
        self.consecutive_fail_threshold = int(consecutive_fail_threshold)
        self.cooldown_s = float(cooldown_s)
        self.timeout_rate_warn = float(timeout_rate_warn)
        self.timeout_rate_crit = float(timeout_rate_crit)
        self.p95_warn_ms = float(p95_warn_ms)
        self.p95_crit_ms = float(p95_crit_ms)
        if fallback_backends is None:
            self._fallback_backends = dict(DEFAULT_FALLBACK_BACKENDS)
        else:
            self._fallback_backends = {
                str(k).strip().lower(): str(v).strip().lower()
                for k, v in fallback_backends.items()
                if k and v
            }
        self._clock: Callable[[], float] = clock or time.monotonic
        self._lock = threading.RLock()
        self._slots: dict[str, _SlotState] = {}

    def _now(self, now: float | None) -> float:
        return float(self._clock()) if now is None else float(now)

    def _get_or_create(self, slot: str) -> _SlotState:
        key = str(slot)
        st = self._slots.get(key)
        if st is None:
            st = _SlotState(window=deque(maxlen=self.window_size))
            self._slots[key] = st
        return st

    def _effective_state(self, st: _SlotState, ts: float) -> tuple[str, float]:
        """Compute effective state & retry_in_s at `ts` without mutating state."""
        if st.state == "open":
            if st.open_until is not None and ts < st.open_until:
                return "open", round(max(0.0, st.open_until - ts), 3)
            return "half_open", 0.0
        if st.state == "half_open":
            return "half_open", 0.0
        return "closed", 0.0

    def _advance_state_if_cooled(self, st: _SlotState, ts: float) -> None:
        """Transition `open` -> `half_open` if cooldown has elapsed."""
        if st.state == "open" and (st.open_until is None or ts >= st.open_until):
            st.state = "half_open"
            st.probe_in_flight = False

    def _degraded_mode(self, st: _SlotState) -> tuple[str, str | None]:
        fb = _resolve_fallback(st.last_backend, self._fallback_backends)
        if fb and not st.last_fallback_used:
            return "switch_fallback_backend", fb
        return "local_emergency_only", fb

    def _build_health(self, slot: str, st: _SlotState, ts: float) -> dict[str, Any]:
        eff_state, retry_in_s = self._effective_state(st, ts)
        samples = list(st.window)
        n = len(samples)
        ok_n = sum(1 for s in samples if s.ok)
        fail_n = n - ok_n
        to_n = sum(1 for s in samples if s.timed_out)
        fb_n = sum(1 for s in samples if s.fallback_used)
        auth_n = sum(1 for s in samples if (not s.ok and s.auth_or_quota))
        lats = sorted(s.latency_ms for s in samples)

        fail_rate = round(fail_n / n, 4) if n else 0.0
        to_rate = round(to_n / n, 4) if n else 0.0
        avg_ms = round(sum(lats) / n, 1) if n else 0.0
        p50_ms = _percentile(lats, 0.50)
        p95_ms = _percentile(lats, 0.95)

        fallback_backend = _resolve_fallback(st.last_backend, self._fallback_backends)
        if eff_state == "closed":
            recommended_mode = "normal"
            allowed = True
        elif eff_state == "half_open":
            if st.probe_in_flight:
                recommended_mode, _ = self._degraded_mode(st)
                allowed = False
            else:
                recommended_mode = "probe"
                allowed = True
        else:
            recommended_mode, _ = self._degraded_mode(st)
            allowed = False

        severity = "ok"
        if (
            eff_state == "open"
            or (st.last_error_type and is_auth_or_quota_error(st.last_error_type) and st.consecutive_failures > 0)
            or (n > 0 and to_rate >= self.timeout_rate_crit)
            or (n > 0 and p95_ms >= self.p95_crit_ms)
        ):
            severity = "critical"
        elif (
            eff_state == "half_open"
            or st.consecutive_failures > 0
            or (n > 0 and to_rate >= self.timeout_rate_warn)
            or (n > 0 and p95_ms >= self.p95_warn_ms)
        ):
            severity = "warn"

        return {
            "slot": str(slot),
            "state": eff_state,
            "allowed": allowed,
            "retry_in_s": retry_in_s,
            "recommended_mode": recommended_mode,
            "severity": severity,
            "backend": st.last_backend,
            "model": st.last_model,
            "fallback_backend": fallback_backend,
            "window_size": self.window_size,
            "window_calls": n,
            "total_calls": st.total_calls,
            "window_ok": ok_n,
            "window_failed": fail_n,
            "window_timeouts": to_n,
            "window_auth_or_quota_errors": auth_n,
            "fallback_used_calls": fb_n,
            "failure_rate": fail_rate,
            "timeout_rate": to_rate,
            "avg_ms": avg_ms,
            "p50_ms": p50_ms,
            "p95_ms": p95_ms,
            "consecutive_failures": st.consecutive_failures,
            "open_count": st.open_count,
            "open_reason": st.open_reason,
            "last_error_type": st.last_error_type,
            "probe_in_flight": st.probe_in_flight if eff_state == "half_open" else False,
        }

    def record_call(
        self,
        slot: str,
        *,
        backend: str,
        model: str | None = None,
        ok: bool = True,
        latency_ms: float = 0.0,
        error_type: str | None = None,
        timed_out: bool = False,
        fallback_used: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Record a call outcome for `slot` and update its circuit-breaker state."""
        ts = self._now(now)
        key = str(slot)
        clean_backend = str(backend or "unknown")
        clean_model = str(model) if model else None
        clean_error = str(error_type)[:128] if error_type else None
        is_ok = bool(ok)
        is_to = is_timeout_error(clean_error, timed_out=bool(timed_out))
        is_auth_quota = (not is_ok) and is_auth_or_quota_error(clean_error)
        lat = _sanitize_latency(latency_ms)

        with self._lock:
            st = self._get_or_create(key)
            self._advance_state_if_cooled(st, ts)
            prev_state = st.state

            sample = _CallSample(
                ts=ts,
                backend=clean_backend,
                model=clean_model,
                ok=is_ok,
                latency_ms=lat,
                error_type=clean_error,
                timed_out=is_to,
                auth_or_quota=is_auth_quota,
                fallback_used=bool(fallback_used),
            )
            st.window.append(sample)
            st.total_calls += 1
            st.last_backend = clean_backend
            st.last_model = clean_model
            st.last_fallback_used = bool(fallback_used)
            st.last_call_ts = ts

            if is_ok:
                st.consecutive_failures = 0
                st.last_error_type = None
                if st.state in ("half_open", "open"):
                    st.state = "closed"
                    st.opened_at = None
                    st.open_until = None
                    st.open_reason = None
                    st.probe_in_flight = False
            else:
                st.consecutive_failures += 1
                st.last_error_type = clean_error or ("timeout" if is_to else "unknown_error")

                if st.state == "half_open":
                    # Probe failed -> re-open circuit immediately
                    st.state = "open"
                    st.opened_at = ts
                    st.open_until = ts + self.cooldown_s
                    st.open_count += 1
                    st.open_reason = "auth_or_quota" if is_auth_quota else "probe_failed"
                    st.probe_in_flight = False
                elif is_auth_quota:
                    # Immediate open on auth/quota error
                    st.state = "open"
                    st.opened_at = ts
                    st.open_until = ts + self.cooldown_s
                    st.open_count += 1
                    st.open_reason = "auth_or_quota"
                    st.probe_in_flight = False
                elif st.consecutive_failures >= self.consecutive_fail_threshold:
                    if st.state != "open":
                        st.open_count += 1
                    st.state = "open"
                    st.opened_at = ts
                    st.open_until = ts + self.cooldown_s
                    st.open_reason = "consecutive_failures"
                    st.probe_in_flight = False

            health = self._build_health(key, st, ts)
            health["previous_state"] = prev_state
            health["transitioned"] = prev_state != health["state"]
            return health

    def can_call(self, slot: str, *, now: float | None = None) -> dict[str, Any]:
        """Check whether `slot` is allowed to invoke its primary backend right now.

        Returns a dict containing at least:
        `allowed`, `state`, `retry_in_s`, `recommended_mode`, `fallback_backend`, `reason`.
        When transitioning from `open` -> `half_open`, claims the single probe permit.
        """
        ts = self._now(now)
        key = str(slot)

        with self._lock:
            st = self._slots.get(key)
            if st is None:
                return {
                    "slot": key,
                    "allowed": True,
                    "state": "closed",
                    "retry_in_s": 0.0,
                    "recommended_mode": "normal",
                    "fallback_backend": None,
                    "reason": "healthy",
                }

            self._advance_state_if_cooled(st, ts)

            if st.state == "closed":
                return {
                    "slot": key,
                    "allowed": True,
                    "state": "closed",
                    "retry_in_s": 0.0,
                    "recommended_mode": "normal",
                    "fallback_backend": _resolve_fallback(st.last_backend, self._fallback_backends),
                    "reason": "healthy",
                }

            if st.state == "half_open":
                if not st.probe_in_flight:
                    st.probe_in_flight = True
                    return {
                        "slot": key,
                        "allowed": True,
                        "state": "half_open",
                        "retry_in_s": 0.0,
                        "recommended_mode": "probe",
                        "fallback_backend": _resolve_fallback(st.last_backend, self._fallback_backends),
                        "reason": "cooldown_elapsed_probe",
                    }
                mode, fb = self._degraded_mode(st)
                return {
                    "slot": key,
                    "allowed": False,
                    "state": "half_open",
                    "retry_in_s": 0.0,
                    "recommended_mode": mode,
                    "fallback_backend": fb,
                    "reason": "probe_in_flight",
                }

            # state == "open"
            retry_in_s = round(max(0.0, (st.open_until or ts) - ts), 3)
            mode, fb = self._degraded_mode(st)
            return {
                "slot": key,
                "allowed": False,
                "state": "open",
                "retry_in_s": retry_in_s,
                "recommended_mode": mode,
                "fallback_backend": fb,
                "reason": st.open_reason or "circuit_open",
            }

    def slot_health(self, slot: str, *, now: float | None = None) -> dict[str, Any]:
        """Inspect current SLA & breaker health for `slot` without consuming probe permits."""
        ts = self._now(now)
        key = str(slot)
        with self._lock:
            st = self._slots.get(key)
            if st is None:
                empty = _SlotState(window=deque(maxlen=self.window_size))
                return self._build_health(key, empty, ts)
            return self._build_health(key, st, ts)

    def all_slots_health(self, *, now: float | None = None) -> dict[str, dict[str, Any]]:
        """Return health snapshots for all tracked slots."""
        ts = self._now(now)
        with self._lock:
            return {k: self._build_health(k, st, ts) for k, st in sorted(self._slots.items())}

    def reset(self, slot: str | None = None) -> None:
        """Reset breaker state for a single slot or all slots."""
        with self._lock:
            if slot is None:
                self._slots.clear()
            else:
                self._slots.pop(str(slot), None)


# ---------------------------------------------------------------------------
# Read-Only Log SLA Auditor
# ---------------------------------------------------------------------------
def _compute_consecutive_failures(items: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (max_consecutive_failures, trailing_consecutive_failures)."""
    max_streak = 0
    cur_streak = 0
    for rec in items:
        if rec.get("ok"):
            cur_streak = 0
        else:
            cur_streak += 1
            if cur_streak > max_streak:
                max_streak = cur_streak
    return max_streak, cur_streak


def _audit_group(
    scope: str,
    target: str,
    items: list[dict[str, Any]],
    *,
    p95_warn_ms: float,
    p95_crit_ms: float,
    timeout_rate_warn: float,
    timeout_rate_crit: float,
    consecutive_fail_threshold: int,
    resume_rate_warn: float,
    min_resume_samples: int,
    fallback_backends: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    calls = len(items)
    ok_n = sum(1 for x in items if x.get("ok"))
    failed_n = calls - ok_n
    lats = sorted(
        _sanitize_latency(x.get("latency_ms"))
        for x in items
        if isinstance(x.get("latency_ms"), (int, float)) and not isinstance(x.get("latency_ms"), bool)
    )
    avg_ms = round(sum(lats) / len(lats), 1) if lats else 0.0
    p50_ms = _percentile(lats, 0.50)
    p95_ms = _percentile(lats, 0.95)
    max_ms = round(lats[-1], 1) if lats else 0.0

    errors: dict[str, int] = defaultdict(int)
    timeouts = 0
    auth_quota_n = 0
    auth_quota_errors: dict[str, int] = defaultdict(int)
    backends_seen: dict[str, int] = defaultdict(int)

    persistent_items: list[dict[str, Any]] = []
    resumed_items: list[dict[str, Any]] = []
    fresh_persistent_items: list[dict[str, Any]] = []

    for x in items:
        b = str(x.get("backend") or "unknown")
        backends_seen[b] += 1
        err = x.get("error_type")
        is_to = is_timeout_error(err, timed_out=bool(x.get("timed_out")))
        if not x.get("ok"):
            if err:
                errors[str(err)] += 1
            if is_to:
                timeouts += 1
            if is_auth_or_quota_error(err):
                auth_quota_n += 1
                auth_quota_errors[str(err)] += 1
        elif is_to:
            timeouts += 1

        if str(x.get("session_mode") or "persistent") == "persistent":
            persistent_items.append(x)
            if x.get("resumed"):
                resumed_items.append(x)
            else:
                fresh_persistent_items.append(x)

    failure_rate = round(failed_n / calls, 4) if calls else 0.0
    timeout_rate = round(timeouts / calls, 4) if calls else 0.0
    max_consec, trailing_consec = _compute_consecutive_failures(items)

    persistent_n = len(persistent_items)
    resumed_n = len(resumed_items)
    resume_rate = round(resumed_n / persistent_n, 4) if persistent_n else 0.0

    resumed_failed = sum(1 for x in resumed_items if not x.get("ok"))
    resumed_fail_rate = round(resumed_failed / resumed_n, 4) if resumed_n else 0.0
    resumed_lats = sorted(
        _sanitize_latency(x.get("latency_ms"))
        for x in resumed_items
        if isinstance(x.get("latency_ms"), (int, float)) and not isinstance(x.get("latency_ms"), bool)
    )
    fresh_lats = sorted(
        _sanitize_latency(x.get("latency_ms"))
        for x in fresh_persistent_items
        if isinstance(x.get("latency_ms"), (int, float)) and not isinstance(x.get("latency_ms"), bool)
    )
    resumed_p95_ms = _percentile(resumed_lats, 0.95)
    fresh_p95_ms = _percentile(fresh_lats, 0.95)
    resumed_avg_ms = round(sum(resumed_lats) / len(resumed_lats), 1) if resumed_lats else 0.0
    fresh_avg_ms = round(sum(fresh_lats) / len(fresh_lats), 1) if fresh_lats else 0.0

    primary_backend = max(backends_seen.items(), key=lambda kv: kv[1])[0] if backends_seen else None
    fallback_backend = _resolve_fallback(primary_backend, fallback_backends)
    fallback_hint = (
        f"建议临时降级切换至备用后端 `{fallback_backend}`"
        if fallback_backend
        else "建议降级为本地应急策略（`local_emergency_only`）"
    )

    alerts: list[dict[str, Any]] = []
    scope_cn = "槽位" if scope == "slot" else "模型"

    # 1. Auth / Quota errors -> critical
    if auth_quota_n > 0:
        err_list = ", ".join(sorted(auth_quota_errors.keys()))
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "auth_or_quota_error",
                "severity": "critical",
                "message": f"{scope_cn} `{target}` 出现 {auth_quota_n} 次鉴权/配额错误（{err_list}）。",
                "recommendation": (
                    f"{scope_cn} `{target}` 触发鉴权或配额限制，应立即熔断该链路并检查账号登录状态与额度（如 `codex login` 或账单限额），同时{fallback_hint}。"
                ),
                "metrics": {
                    "auth_or_quota_errors": auth_quota_n,
                    "error_types": dict(auth_quota_errors),
                },
            }
        )

    # 2. Timeout rate spikes
    if calls > 0 and timeout_rate >= timeout_rate_crit:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "timeout_rate_critical",
                "severity": "critical",
                "message": f"{scope_cn} `{target}` 超时率达 {timeout_rate * 100:.1f}%（{timeouts}/{calls}），超过严重阈值 {timeout_rate_crit * 100:.0f}%。",
                "recommendation": (
                    f"{scope_cn} `{target}` 超时严重，建议立即触发熔断保护、降低推理 effort/上下文体积并排查网络代理，{fallback_hint}。"
                ),
                "metrics": {"timeout_rate": timeout_rate, "timeouts": timeouts, "calls": calls},
            }
        )
    elif calls > 0 and timeout_rate >= timeout_rate_warn:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "timeout_rate_warn",
                "severity": "warn",
                "message": f"{scope_cn} `{target}` 超时率达 {timeout_rate * 100:.1f}%（{timeouts}/{calls}），超过预警阈值 {timeout_rate_warn * 100:.0f}%。",
                "recommendation": (
                    f"{scope_cn} `{target}` 超时偏高，建议调低推理 effort、精简状态摘要，并密切观察是否需要降级切换。"
                ),
                "metrics": {"timeout_rate": timeout_rate, "timeouts": timeouts, "calls": calls},
            }
        )

    # 3. P95 latency breaches
    if lats and p95_ms >= p95_crit_ms:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "p95_latency_critical",
                "severity": "critical",
                "message": f"{scope_cn} `{target}` P95 延迟 {p95_ms:.1f}ms，超过严重阈值 {p95_crit_ms:.0f}ms。",
                "recommendation": (
                    f"{scope_cn} `{target}` 尾部延迟过高，建议切换更低延迟模型或调低 effort，必要时重置过长会话并{fallback_hint}。"
                ),
                "metrics": {"p95_ms": p95_ms, "avg_ms": avg_ms, "p95_crit_ms": p95_crit_ms},
            }
        )
    elif lats and p95_ms >= p95_warn_ms:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "p95_latency_warn",
                "severity": "warn",
                "message": f"{scope_cn} `{target}` P95 延迟 {p95_ms:.1f}ms，超过预警阈值 {p95_warn_ms:.0f}ms。",
                "recommendation": (
                    f"{scope_cn} `{target}` 响应偏慢，建议适当降低推理强度或压缩历史上下文以维持实时决策节拍。"
                ),
                "metrics": {"p95_ms": p95_ms, "avg_ms": avg_ms, "p95_warn_ms": p95_warn_ms},
            }
        )

    # 4. Consecutive failure bursts
    if trailing_consec >= consecutive_fail_threshold:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "consecutive_failures_active",
                "severity": "critical",
                "message": f"{scope_cn} `{target}` 当前已连续失败 {trailing_consec} 次（阈值 {consecutive_fail_threshold}）。",
                "recommendation": (
                    f"{scope_cn} `{target}` 已达到连续失败熔断条件，建议立即隔离该{scope_cn}并{fallback_hint}，避免阻塞健康槽位。"
                ),
                "metrics": {
                    "trailing_consecutive_failures": trailing_consec,
                    "max_consecutive_failures": max_consec,
                    "threshold": consecutive_fail_threshold,
                },
            }
        )
    elif max_consec >= consecutive_fail_threshold:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "consecutive_failures_history",
                "severity": "warn",
                "message": f"{scope_cn} `{target}` 历史曾出现连续 {max_consec} 次失败（已部分恢复）。",
                "recommendation": (
                    f"{scope_cn} `{target}` 曾发生连续失败抖动，建议检查上游稳定性并保留熔断冷却与备用后端配置。"
                ),
                "metrics": {
                    "trailing_consecutive_failures": trailing_consec,
                    "max_consecutive_failures": max_consec,
                    "threshold": consecutive_fail_threshold,
                },
            }
        )

    # 5. Persistent-session resume degradation
    if persistent_n >= min_resume_samples and resume_rate < resume_rate_warn:
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "persistent_resume_low",
                "severity": "warn",
                "message": (
                    f"{scope_cn} `{target}` 持久会话续聊率仅 {resume_rate * 100:.1f}%（{resumed_n}/{persistent_n}），"
                    f"低于预期阈值 {resume_rate_warn * 100:.0f}%。"
                ),
                "recommendation": (
                    f"{scope_cn} `{target}` 持久会话频繁重建，建议检查会话 ID 保存与 CLI 进程退出原因，避免每轮冷启动拖慢响应。"
                ),
                "metrics": {
                    "persistent_calls": persistent_n,
                    "resumed_calls": resumed_n,
                    "resume_rate": resume_rate,
                },
            }
        )
    elif resumed_n >= min_resume_samples and (
        resumed_fail_rate >= 0.35
        or (fresh_avg_ms > 0 and resumed_avg_ms >= fresh_avg_ms * 2.0 and resumed_p95_ms >= p95_warn_ms)
    ):
        deg_sev = "critical" if resumed_fail_rate >= 0.50 else "warn"
        alerts.append(
            {
                "scope": scope,
                "target": target,
                "code": "persistent_resume_degraded",
                "severity": deg_sev,
                "message": (
                    f"{scope_cn} `{target}` 持久会话续聊退化：续聊失败率 {resumed_fail_rate * 100:.1f}%，"
                    f"续聊 P95 {resumed_p95_ms:.1f}ms（冷启动 P95 {fresh_p95_ms:.1f}ms）。"
                ),
                "recommendation": (
                    f"{scope_cn} `{target}` 续聊上下文可能膨胀或损坏，建议定期滚动新建持久会话，或在连续异常时自动重置会话。"
                ),
                "metrics": {
                    "resumed_calls": resumed_n,
                    "resumed_failed": resumed_failed,
                    "resumed_failure_rate": resumed_fail_rate,
                    "resumed_p95_ms": resumed_p95_ms,
                    "fresh_p95_ms": fresh_p95_ms,
                },
            }
        )

    group_severity = _max_severity(*(a["severity"] for a in alerts))
    if group_severity == "critical":
        recommended_mode = "switch_fallback_backend" if fallback_backend else "local_emergency_only"
    else:
        recommended_mode = "normal"

    summary = {
        "calls": calls,
        "ok": ok_n,
        "failed": failed_n,
        "failure_rate": failure_rate,
        "timeouts": timeouts,
        "timeout_rate": timeout_rate,
        "auth_or_quota_errors": auth_quota_n,
        "max_consecutive_failures": max_consec,
        "trailing_consecutive_failures": trailing_consec,
        "avg_ms": avg_ms,
        "p50_ms": p50_ms,
        "p95_ms": p95_ms,
        "max_ms": max_ms,
        "persistent_calls": persistent_n,
        "resumed_calls": resumed_n,
        "resume_rate": resume_rate,
        "resumed_failed": resumed_failed,
        "resumed_failure_rate": resumed_fail_rate,
        "resumed_p95_ms": resumed_p95_ms,
        "fresh_p95_ms": fresh_p95_ms,
        "primary_backend": primary_backend,
        "fallback_backend": fallback_backend,
        "recommended_mode": recommended_mode,
        "severity": group_severity,
        "errors": dict(errors),
    }
    return summary, alerts


def audit_metrics_log(
    path: Path | str | None = None,
    *,
    world_id: str | None = None,
    p95_warn_ms: float = DEFAULT_P95_LATENCY_WARN_MS,
    p95_crit_ms: float = DEFAULT_P95_LATENCY_CRIT_MS,
    timeout_rate_warn: float = DEFAULT_TIMEOUT_RATE_WARN,
    timeout_rate_crit: float = DEFAULT_TIMEOUT_RATE_CRIT,
    consecutive_fail_threshold: int = DEFAULT_CONSECUTIVE_FAIL_THRESHOLD,
    resume_rate_warn: float = DEFAULT_RESUME_RATE_WARN,
    min_resume_samples: int = DEFAULT_MIN_RESUME_SAMPLES,
    fallback_backends: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Audit a `model_calls.jsonl` file strictly read-only and return an SLA report."""
    target = Path(path) if path is not None else DEFAULT_LOG
    fb_map = (
        dict(DEFAULT_FALLBACK_BACKENDS)
        if fallback_backends is None
        else {str(k).strip().lower(): str(v).strip().lower() for k, v in fallback_backends.items() if k and v}
    )

    base_thresholds = {
        "p95_warn_ms": float(p95_warn_ms),
        "p95_crit_ms": float(p95_crit_ms),
        "timeout_rate_warn": float(timeout_rate_warn),
        "timeout_rate_crit": float(timeout_rate_crit),
        "consecutive_fail_threshold": int(consecutive_fail_threshold),
        "resume_rate_warn": float(resume_rate_warn),
        "min_resume_samples": int(min_resume_samples),
    }

    if not target.is_file():
        return {
            "path": str(target),
            "file_exists": False,
            "world_id": world_id,
            "total_calls": 0,
            "corrupt_lines": 0,
            "severity": "ok",
            "thresholds": base_thresholds,
            "by_slot": {},
            "by_model": {},
            "alerts": [],
            "recommendations": ["暂无模型调用日志记录，当前未检测到 SLA 异常。"],
        }

    records: list[dict[str, Any]] = []
    corrupt_lines = 0
    try:
        with target.open("r", encoding="utf-8", errors="ignore") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    corrupt_lines += 1
                    continue
                if not isinstance(obj, dict):
                    corrupt_lines += 1
                    continue
                if world_id is not None and obj.get("world_id") != world_id:
                    continue
                records.append(obj)
    except OSError:
        return {
            "path": str(target),
            "file_exists": False,
            "world_id": world_id,
            "total_calls": 0,
            "corrupt_lines": 0,
            "severity": "ok",
            "thresholds": base_thresholds,
            "by_slot": {},
            "by_model": {},
            "alerts": [],
            "recommendations": ["无法读取模型调用日志文件，请检查文件权限后重试。"],
        }

    by_slot_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_model_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        raw_slots = rec.get("slots")
        if isinstance(raw_slots, list) and raw_slots:
            slots = [str(s) for s in raw_slots]
        else:
            slots = ["unknown"]
        for s in slots:
            by_slot_raw[s].append(rec)
        mkey = f"{rec.get('backend') or 'unknown'}:{rec.get('model') or 'default'}"
        by_model_raw[mkey].append(rec)

    by_slot: dict[str, dict[str, Any]] = {}
    by_model: dict[str, dict[str, Any]] = {}
    alerts: list[dict[str, Any]] = []

    for s_key, items in sorted(by_slot_raw.items()):
        summary, group_alerts = _audit_group(
            "slot",
            s_key,
            items,
            p95_warn_ms=float(p95_warn_ms),
            p95_crit_ms=float(p95_crit_ms),
            timeout_rate_warn=float(timeout_rate_warn),
            timeout_rate_crit=float(timeout_rate_crit),
            consecutive_fail_threshold=int(consecutive_fail_threshold),
            resume_rate_warn=float(resume_rate_warn),
            min_resume_samples=int(min_resume_samples),
            fallback_backends=fb_map,
        )
        by_slot[s_key] = summary
        alerts.extend(group_alerts)

    for m_key, items in sorted(by_model_raw.items()):
        summary, group_alerts = _audit_group(
            "model",
            m_key,
            items,
            p95_warn_ms=float(p95_warn_ms),
            p95_crit_ms=float(p95_crit_ms),
            timeout_rate_warn=float(timeout_rate_warn),
            timeout_rate_crit=float(timeout_rate_crit),
            consecutive_fail_threshold=int(consecutive_fail_threshold),
            resume_rate_warn=float(resume_rate_warn),
            min_resume_samples=int(min_resume_samples),
            fallback_backends=fb_map,
        )
        by_model[m_key] = summary
        alerts.extend(group_alerts)

    # Sort alerts: critical first, then slot before model, then target
    alerts.sort(
        key=lambda a: (
            -_SEVERITY_RANK.get(a["severity"], 0),
            0 if a["scope"] == "slot" else 1,
            a["target"],
            a["code"],
        )
    )

    overall_severity = _max_severity(*(a["severity"] for a in alerts))

    recommendations: list[str] = []
    seen_rec: set[str] = set()
    for a in alerts:
        rec_text = a["recommendation"]
        if rec_text not in seen_rec:
            seen_rec.add(rec_text)
            recommendations.append(rec_text)

    # Highlight slot isolation if some slots are degraded while others remain healthy
    healthy_slots = [k for k, v in by_slot.items() if v["severity"] == "ok"]
    degraded_slots = [k for k, v in by_slot.items() if v["severity"] != "ok"]
    if healthy_slots and degraded_slots:
        iso_note = (
            f"槽位隔离提示：槽位 {', '.join(healthy_slots)} 运行健康，请仅对异常槽位 "
            f"{', '.join(degraded_slots)} 执行熔断或降级切换，勿影响健康槽位。"
        )
        if iso_note not in seen_rec:
            recommendations.append(iso_note)

    if not recommendations:
        if records:
            recommendations.append("所有槽位与模型 SLA 指标健康，保持当前双模型配置正常运行。")
        else:
            recommendations.append("未匹配到有效调用记录，当前无 SLA 告警。")

    return {
        "path": str(target),
        "file_exists": True,
        "world_id": world_id,
        "total_calls": len(records),
        "corrupt_lines": corrupt_lines,
        "severity": overall_severity,
        "thresholds": base_thresholds,
        "by_slot": by_slot,
        "by_model": by_model,
        "alerts": alerts,
        "recommendations": recommendations,
    }


# ---------------------------------------------------------------------------
# Markdown Formatting & CLI
# ---------------------------------------------------------------------------
_SEV_BADGE = {
    "ok": "OK",
    "warn": "WARN",
    "critical": "CRITICAL",
}


def format_sla_markdown(report: dict[str, Any]) -> str:
    """Format an `audit_metrics_log` report dict into concise Chinese Markdown."""
    sev = _SEV_BADGE.get(str(report.get("severity", "ok")), "OK")
    total_calls = int(report.get("total_calls", 0))
    corrupt_lines = int(report.get("corrupt_lines", 0))
    world_id = report.get("world_id")

    header = f"# 双模型 SLA 健康审计报告 [{sev}]"
    meta = [f"- 总调用数：`{total_calls}`", f"- 日志路径：`{report.get('path', '')}`"]
    if world_id is not None:
        meta.append(f"- 世界过滤：`{world_id}`")
    if corrupt_lines:
        meta.append(f"- 跳过损坏行：`{corrupt_lines}`")

    lines = [header, "", *meta, ""]

    by_slot = report.get("by_slot") or {}
    if by_slot:
        lines.extend(
            [
                "## 按槽位统计",
                "",
                "| 槽位 | 健康度 | 调用数 | 失败率 | 超时率 | P95(ms) | 续聊率 | 建议模式 |",
                "|---|---|---:|---:|---:|---:|---:|---|",
            ]
        )
        for slot, v in by_slot.items():
            lines.append(
                f"| `{slot}` | {_SEV_BADGE.get(v['severity'], 'OK')} | {v['calls']} | "
                f"{v['failure_rate'] * 100:.1f}% | {v['timeout_rate'] * 100:.1f}% | "
                f"{v['p95_ms']} | {v['resume_rate'] * 100:.1f}% | `{v['recommended_mode']}` |"
            )
        lines.append("")

    by_model = report.get("by_model") or {}
    if by_model:
        lines.extend(
            [
                "## 按模型统计",
                "",
                "| 模型 | 健康度 | 调用数 | 失败率 | 超时率 | P95(ms) | 续聊率 | 建议模式 |",
                "|---|---|---:|---:|---:|---:|---:|---|",
            ]
        )
        for model_key, v in by_model.items():
            lines.append(
                f"| `{model_key}` | {_SEV_BADGE.get(v['severity'], 'OK')} | {v['calls']} | "
                f"{v['failure_rate'] * 100:.1f}% | {v['timeout_rate'] * 100:.1f}% | "
                f"{v['p95_ms']} | {v['resume_rate'] * 100:.1f}% | `{v['recommended_mode']}` |"
            )
        lines.append("")

    alerts = report.get("alerts") or []
    lines.append("## 告警明细")
    lines.append("")
    if not alerts:
        lines.append("- 无 SLA 告警。")
    else:
        for a in alerts:
            badge = _SEV_BADGE.get(a.get("severity", "warn"), "WARN")
            lines.append(f"- **[{badge}]** `{a['scope']}:{a['target']}` ({a['code']}): {a['message']}")
    lines.append("")

    recs = report.get("recommendations") or []
    if recs:
        lines.append("## 处理建议")
        lines.append("")
        for rec in recs:
            lines.append(f"- {rec}")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--path",
        "--log",
        dest="path",
        type=Path,
        default=DEFAULT_LOG,
        help="Path to model_calls.jsonl (read-only)",
    )
    parser.add_argument("--world", dest="world", default=None, help="Filter by world_id")
    parser.add_argument("--markdown", action="store_true", help="Output Markdown SLA report")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Output JSON SLA report")
    parser.add_argument("--p95-warn-ms", type=float, default=DEFAULT_P95_LATENCY_WARN_MS)
    parser.add_argument("--p95-crit-ms", type=float, default=DEFAULT_P95_LATENCY_CRIT_MS)
    args = parser.parse_args(argv)

    report = audit_metrics_log(
        args.path,
        world_id=args.world,
        p95_warn_ms=args.p95_warn_ms,
        p95_crit_ms=args.p95_crit_ms,
    )
    if args.as_json and not args.markdown:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_sla_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
