"""Strictly read-only live status inspector and local loopback HTTP dashboard for DST-Buddy (P2).

Reads local runtime telemetry (team_config.json, role_state lease files,
decision_history/decisions.sqlite3 in SQLite mode=ro, and decision_history/model_calls.jsonl)
without writing to the runtime directory, calling any models, mutating game state,
or exposing secrets/credentials.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import argparse
from copy import deepcopy
import datetime
import html
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import sys
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from team_capabilities.runtime.buddy_config import (
    DEFAULT_CONFIG,
    VALID_SLOTS,
    backend_for,
    buddy_entry,
    buddy_slots,
    config_path as default_config_path,
    is_valid_provider,
    load_config,
    role_of,
)
from team_capabilities.observability import model_metrics

try:
    from team_capabilities.observability import buddy_telemetry_alerts as _telemetry_alerts
except ImportError:  # pragma: no cover - safe fallback if module absent
    _telemetry_alerts = None

HERE = PROJECT_ROOT
DEFAULT_RUNTIME = Path(
    os.environ.get("DST_BUDDY_HOME")
    or (Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Fern-DST-Team")
)
DEFAULT_PORT = 8768
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
WORLD_HASH_RE = re.compile(r"^[0-9a-f]{16}$")
SAFE_CODE_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,80}$")

_SAFE_TARGET_KEYS = (
    "type",
    "prefab",
    "count",
    "recipe_id",
    "target_buddy_id",
    "product",
    "stop_on_products",
    "direction",
    "building_id",
    "plot_id",
    "cells",
    "radius",
    "x",
    "z",
    "allow_search",
)
_SAFE_ARG_KEYS = (
    "prefab",
    "recipe_id",
    "count",
    "product",
    "products",
    "target_buddy_id",
    "x",
    "z",
    "building_id",
    "anchor_id",
    "plot_id",
)
_DONE_STATUSES = frozenset({"done", "completed", "cancelled", "canceled"})
_EMPTY_SEARCH_FAIL_OPS = frozenset({"search", "explore", "inventory"})
_EMPTY_SEARCH_REASONS = frozenset(
    {"not_found", "frontier_exhausted", "no_safe_frontier", "no_target", "search_exhausted"}
)
_EMPTY_SEARCH_LEG_REASONS = frozenset({"search_leg_arrived", "search_leg_timeout"})
_GAIN_RESET_OPS = frozenset({"collect", "work", "eat", "farm_plot", "harvest_meal"})

_SEASON_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
}
_WARM_HAT_PREFABS: tuple[str, ...] = ("winterhat", "earmuffshat", "beefalohat")
_PRE_WINTER_SPECS: tuple[tuple[str, str, tuple[str, ...], str, int | None], ...] = (
    ("firepit", "石火坑 (firepit)", ("firepit",), "structure", 1),
    ("researchlab2", "炼金引擎 (researchlab2)", ("researchlab2",), "structure", 1),
    ("cookpot", "烹饪锅 (cookpot)", ("cookpot",), "structure", 1),
    ("heatrock", "暖石 (heatrock)", ("heatrock",), "gear", None),
    ("warm_hat", "保暖帽 (winterhat/earmuffshat/beefalohat)", _WARM_HAT_PREFABS, "wearable", None),
    ("trap_teeth", "犬牙陷阱 (trap_teeth)", ("trap_teeth",), "trap", 1),
)
_BUILD_VERIFY_OPS = frozenset({"build", "place"})
_TRAP_VERIFY_OPS = frozenset({"build", "place", "craft"})
_SECRET_SCRUB_RE = re.compile(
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


def resolve_runtime_dir(runtime_dir: Path | str | None = None) -> Path:
    """Resolve the DST-Buddy runtime directory without creating it."""
    if runtime_dir is not None:
        return Path(runtime_dir)
    env_home = os.environ.get("DST_BUDDY_HOME")
    if env_home:
        return Path(env_home)
    return Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Fern-DST-Team"


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _clean_text(value: Any, *, max_len: int = 80) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = "".join(ch for ch in value.strip() if ord(ch) >= 32)
    return cleaned[:max_len]


def _scrub_secret_text(value: Any, *, max_len: int = 160) -> str:
    if not isinstance(value, str):
        return ""
    scrubbed = _SECRET_SCRUB_RE.sub("[REDACTED]", value)
    return _clean_text(scrubbed, max_len=max_len)


def _sanitize_metrics_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Scrub any accidental secret-like substrings from model_metrics error buckets."""
    out = deepcopy(summary) if isinstance(summary, dict) else {"total_calls": 0, "by_slot": {}, "by_model": {}}
    for section_key in ("by_slot", "by_model"):
        sec = out.get(section_key)
        if not isinstance(sec, dict):
            continue
        cleaned_sec: dict[str, Any] = {}
        for k, entry in sec.items():
            clean_k = _scrub_secret_text(str(k), max_len=96) or "unknown"
            if isinstance(entry, dict):
                errs = entry.get("errors")
                if isinstance(errs, dict):
                    clean_errs: dict[str, int] = {}
                    for ek, ev in errs.items():
                        ck = _scrub_secret_text(str(ek), max_len=64) or "error"
                        if type(ev) is int:
                            clean_errs[ck] = clean_errs.get(ck, 0) + ev
                    entry["errors"] = clean_errs
            cleaned_sec[clean_k] = entry
        out[section_key] = cleaned_sec
    return out


def _extract_prefab_counts(raw: Any) -> dict[str, int] | None:
    """Safely extract whitelisted {prefab: count} from list/dict telemetry without mutating."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        out: dict[str, int] = {}
        for k, v in raw.items():
            if type(v) is int and v >= 0:
                code = _clean_code(k).lower()
                if code:
                    out[code] = out.get(code, 0) + v
            elif isinstance(v, str):
                code = _clean_code(v).lower()
                if code:
                    out[code] = out.get(code, 0) + 1
            elif isinstance(v, dict):
                code = _clean_code(v.get("prefab")).lower()
                cnt = v.get("count", 1)
                if code and type(cnt) is int and cnt > 0:
                    out[code] = out.get(code, 0) + cnt
        return out
    if isinstance(raw, list):
        out = {}
        for item in raw:
            if isinstance(item, str):
                code = _clean_code(item).lower()
                if code:
                    out[code] = out.get(code, 0) + 1
            elif isinstance(item, dict):
                code = _clean_code(item.get("prefab") or item.get("item")).lower()
                cnt = item.get("count", 1)
                if code and type(cnt) is int and cnt > 0:
                    out[code] = out.get(code, 0) + cnt
                elif code:
                    out[code] = out.get(code, 0) + 1
        return out
    return None


def _extract_world_clock(detail: dict[str, Any]) -> dict[str, Any]:
    """Extract optional day/season fields from observed_board telemetry (strictly whitelisted)."""
    world_obj = detail.get("world") if isinstance(detail.get("world"), dict) else {}
    raw_day = detail.get("day") if "day" in detail else world_obj.get("day")
    if raw_day is None and "cycles" in detail:
        raw_day = detail.get("cycles")
    elif raw_day is None and "cycles" in world_obj:
        raw_day = world_obj.get("cycles")

    day: int | None = None
    if type(raw_day) is int and raw_day >= 1:
        day = raw_day

    raw_season = detail.get("season") if "season" in detail else world_obj.get("season")
    season_code = _clean_code(raw_season).lower() if isinstance(raw_season, str) else ""
    season: str | None = season_code or None

    raw_rem = (
        detail.get("remaining_days_in_season")
        if "remaining_days_in_season" in detail
        else world_obj.get("remaining_days_in_season")
    )
    rem: int | None = raw_rem if (type(raw_rem) is int and raw_rem >= 0) else None
    return {
        "day": day,
        "season": season,
        "remaining_days_in_season": rem,
    }


def _extract_buildings_snapshot(detail: dict[str, Any]) -> tuple[dict[str, int] | None, bool]:
    """Return (buildings_counts_or_none, traps_explicitly_observed)."""
    places = detail.get("places") if isinstance(detail.get("places"), dict) else {}
    camp = detail.get("camp") if isinstance(detail.get("camp"), dict) else {}

    sources = (
        detail.get("buildings"),
        places.get("buildings"),
        detail.get("structures"),
        camp.get("buildings"),
    )
    merged: dict[str, int] | None = None
    for src in sources:
        parsed = _extract_prefab_counts(src)
        if parsed is not None:
            if merged is None:
                merged = {}
            for k, v in parsed.items():
                merged[k] = max(merged.get(k, 0), v)

    traps_parsed = _extract_prefab_counts(detail.get("traps"))
    traps_observed = traps_parsed is not None
    if traps_parsed is not None:
        if merged is None:
            merged = {}
        for k, v in traps_parsed.items():
            merged[k] = max(merged.get(k, 0), v)
    return merged, traps_observed


def _extract_equipment_snapshot(detail: dict[str, Any]) -> dict[str, int] | None:
    if "equipment" in detail:
        return _extract_prefab_counts(detail.get("equipment"))
    if "equipped" in detail:
        return _extract_prefab_counts(detail.get("equipped"))
    return None


def _extract_container_snapshot(detail: dict[str, Any]) -> dict[str, int] | None:
    for key in ("containers", "storage"):
        if key not in detail:
            continue
        raw = detail.get(key)
        if isinstance(raw, list):
            out: dict[str, int] = {}
            for entry in raw:
                if isinstance(entry, dict) and isinstance(entry.get("items"), (dict, list)):
                    sub = _extract_prefab_counts(entry.get("items"))
                    if sub:
                        for k, v in sub.items():
                            out[k] = out.get(k, 0) + v
                else:
                    sub = _extract_prefab_counts([entry])
                    if sub:
                        for k, v in sub.items():
                            out[k] = out.get(k, 0) + v
            return out
        parsed = _extract_prefab_counts(raw)
        if parsed is not None:
            return parsed
    return None


def _compute_pre_winter_readiness(
    *,
    world_clock: dict[str, Any],
    buildings_observed: bool,
    traps_observed: bool,
    latest_buildings: dict[str, int],
    containers_observed: bool,
    latest_containers: dict[str, int],
    verified_built: dict[str, int],
    buddies_acc: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compute Day 1-20 Pre-Winter Readiness purely from read-only observed telemetry.

    Never fabricates values: any item whose telemetry source is absent reports
    status ``"unknown"`` and status_label ``"未知"``.
    """
    day = world_clock.get("day")
    season = world_clock.get("season")
    rem_days = world_clock.get("remaining_days_in_season")

    day_display = f"第 {day} 天" if isinstance(day, int) else "未知"
    season_display = _SEASON_ZH.get(season, season) if isinstance(season, str) and season else "未知"
    if isinstance(day, int) or (isinstance(season, str) and season):
        day_season_display = f"{day_display} / {season_display}"
    else:
        day_season_display = "未知"

    if season == "winter":
        phase_hint = "已入冬"
    elif isinstance(day, int):
        if day <= 20:
            phase_hint = "备冬窗口 (Day 1–20)"
        else:
            phase_hint = f"第 {day} 天"
    else:
        phase_hint = "未知"

    buddy_count = max(1, len(buddies_acc))
    any_inventory_observed = any(bool(acc.get("_inv_observed")) for acc in buddies_acc.values())
    any_equipment_observed = any(bool(acc.get("_equip_observed")) for acc in buddies_acc.values())

    combined_inv: dict[str, int] = {}
    combined_equip: dict[str, int] = {}
    for acc in buddies_acc.values():
        for k, v in (acc.get("inventory") or {}).items():
            kl = k.lower()
            combined_inv[kl] = combined_inv.get(kl, 0) + int(v)
        for k, v in (acc.get("_equipment") or {}).items():
            kl = k.lower()
            combined_equip[kl] = combined_equip.get(kl, 0) + int(v)

    items_out: list[dict[str, Any]] = []
    ready_count = 0
    known_count = 0

    for key, label, prefabs, kind, fixed_target in _PRE_WINTER_SPECS:
        target = fixed_target if fixed_target is not None else buddy_count
        bldg_cnt = sum(latest_buildings.get(p, 0) for p in prefabs)
        inv_cnt = sum(combined_inv.get(p, 0) for p in prefabs)
        equip_cnt = sum(combined_equip.get(p, 0) for p in prefabs)
        cont_cnt = sum(latest_containers.get(p, 0) for p in prefabs)
        built_cnt = sum(verified_built.get(p, 0) for p in prefabs)

        count: int | None
        status: str
        status_label: str

        if kind == "structure":
            if buildings_observed:
                count = bldg_cnt + inv_cnt + cont_cnt
                status = "ready" if count >= target else "missing"
            elif (inv_cnt + cont_cnt + built_cnt) > 0:
                count = max(inv_cnt + cont_cnt, built_cnt)
                status = "ready" if count >= target else "partial"
            else:
                count = None
                status = "unknown"
        elif kind == "trap":
            if buildings_observed or traps_observed:
                count = bldg_cnt + inv_cnt + cont_cnt
                status = "ready" if count >= target else "missing"
            elif (inv_cnt + cont_cnt + built_cnt) > 0:
                count = max(inv_cnt + cont_cnt, built_cnt)
                status = "ready" if count >= target else "partial"
            else:
                count = None
                status = "unknown"
        elif kind == "gear":
            total = inv_cnt + equip_cnt + cont_cnt
            if any_inventory_observed or any_equipment_observed or containers_observed:
                count = total
                if count >= target:
                    status = "ready"
                elif count > 0:
                    status = "partial"
                else:
                    status = "missing"
            else:
                count = None
                status = "unknown"
        else:  # wearable (warm_hat)
            total = inv_cnt + equip_cnt + cont_cnt
            if total > 0:
                count = total
                status = "ready" if count >= target else "partial"
            elif any_equipment_observed:
                count = 0
                status = "missing"
            else:
                count = None
                status = "unknown"

        if status == "ready":
            status_label = "已就绪"
            ready_count += 1
            known_count += 1
        elif status == "partial":
            status_label = "部分就绪"
            known_count += 1
        elif status == "missing":
            status_label = "未就绪"
            known_count += 1
        else:
            status_label = "未知"

        items_out.append(
            {
                "key": key,
                "label": label,
                "prefabs": list(prefabs),
                "status": status,
                "status_label": status_label,
                "count": count,
                "target": target,
            }
        )

    total_items = len(items_out)
    unknown_count = total_items - known_count
    if known_count == 0:
        summary_badge = "unknown"
        summary_label = "未知（缺少世界遥测）"
    elif ready_count == total_items:
        summary_badge = "ready"
        summary_label = f"{ready_count}/{total_items} 已就绪"
    else:
        summary_badge = "in_progress"
        unk_suffix = f"（{unknown_count} 项未知）" if unknown_count > 0 else ""
        summary_label = f"{ready_count}/{total_items} 已就绪{unk_suffix}"

    return {
        "day": day,
        "day_display": day_display,
        "season": season,
        "season_display": season_display,
        "remaining_days_in_season": rem_days,
        "day_season_display": day_season_display,
        "phase_hint": phase_hint,
        "ready_count": ready_count,
        "known_count": known_count,
        "total_items": total_items,
        "summary_badge": summary_badge,
        "summary_label": summary_label,
        "items": items_out,
    }


def _sla_badge_for(severity: str) -> tuple[str, str]:
    if severity == "critical":
        return "degraded", "降级/严重"
    if severity == "warn":
        return "degraded", "降级/预警"
    return "healthy", "健康"


def _compute_model_sla(
    metrics_path: Path,
    world_id: str | None,
    metrics_summary: dict[str, Any],
) -> dict[str, Any]:
    """Compute strictly read-only, secret-free Model SLA Health Summary."""
    if _telemetry_alerts is not None and hasattr(_telemetry_alerts, "audit_metrics_log"):
        raw = _telemetry_alerts.audit_metrics_log(metrics_path, world_id=world_id)
        file_exists = bool(raw.get("file_exists", False))
        total_calls = int(raw.get("total_calls", 0))
        corrupt_lines = int(raw.get("corrupt_lines", 0))
        overall_sev = _clean_code(raw.get("severity"), default="ok")
        if overall_sev not in ("ok", "warn", "critical"):
            overall_sev = "ok"

        slots_out: dict[str, dict[str, Any]] = {}
        for slot_key, st in sorted((raw.get("by_slot") or {}).items()):
            safe_slot = _clean_code(slot_key, default="unknown")
            calls = int(st.get("calls", 0))
            ok_n = int(st.get("ok", 0))
            failed_n = int(st.get("failed", 0))
            success_rate = round(ok_n / calls, 4) if calls > 0 else 0.0
            success_rate_pct = round(success_rate * 100.0, 1) if calls > 0 else 0.0
            timeout_rate_pct = round(float(st.get("timeout_rate", 0.0)) * 100.0, 1)
            sev = _clean_code(st.get("severity"), default="ok")
            if sev not in ("ok", "warn", "critical"):
                sev = "ok"
            health, badge = _sla_badge_for(sev)
            slots_out[safe_slot] = {
                "calls": calls,
                "ok": ok_n,
                "failed": failed_n,
                "success_rate": success_rate,
                "success_rate_pct": success_rate_pct,
                "p95_ms": _clean_number(st.get("p95_ms"), digits=1) or 0.0,
                "avg_ms": _clean_number(st.get("avg_ms"), digits=1) or 0.0,
                "timeout_rate_pct": timeout_rate_pct,
                "severity": sev,
                "health": health,
                "badge": badge,
                "recommended_mode": _clean_code(st.get("recommended_mode"), default="normal"),
                "primary_backend": _clean_code(st.get("primary_backend")) or None,
                "fallback_backend": _clean_code(st.get("fallback_backend")) or None,
            }

        alerts_out: list[dict[str, Any]] = []
        for a in (raw.get("alerts") or [])[:8]:
            if not isinstance(a, dict):
                continue
            sev = _clean_code(a.get("severity"), default="warn")
            if sev not in ("ok", "warn", "critical"):
                sev = "warn"
            alerts_out.append(
                {
                    "scope": _clean_code(a.get("scope"), default="slot"),
                    "target": _scrub_secret_text(a.get("target"), max_len=64) or "unknown",
                    "code": _clean_code(a.get("code"), default="sla_alert"),
                    "severity": sev,
                    "message": _scrub_secret_text(a.get("message"), max_len=160),
                }
            )
    else:
        file_exists = metrics_path.is_file()
        total_calls = int(metrics_summary.get("total_calls", 0))
        corrupt_lines = 0
        slots_out = {}
        overall_sev = "ok"
        for slot_key, st in sorted((metrics_summary.get("by_slot") or {}).items()):
            safe_slot = _clean_code(slot_key, default="unknown")
            calls = int(st.get("calls", 0))
            ok_n = int(st.get("ok", 0))
            failed_n = int(st.get("failed", 0))
            success_rate = round(ok_n / calls, 4) if calls > 0 else 0.0
            success_rate_pct = round(success_rate * 100.0, 1) if calls > 0 else 0.0
            p95_ms = _clean_number(st.get("p95_ms"), digits=1) or 0.0
            avg_ms = _clean_number(st.get("avg_ms"), digits=1) or 0.0
            fail_rate = (failed_n / calls) if calls > 0 else 0.0
            if fail_rate >= 0.40 or p95_ms >= 45000.0:
                sev = "critical"
                overall_sev = "critical"
            elif fail_rate >= 0.25 or p95_ms >= 25000.0:
                sev = "warn"
                if overall_sev == "ok":
                    overall_sev = "warn"
            else:
                sev = "ok"
            health, badge = _sla_badge_for(sev)
            slots_out[safe_slot] = {
                "calls": calls,
                "ok": ok_n,
                "failed": failed_n,
                "success_rate": success_rate,
                "success_rate_pct": success_rate_pct,
                "p95_ms": p95_ms,
                "avg_ms": avg_ms,
                "timeout_rate_pct": 0.0,
                "severity": sev,
                "health": health,
                "badge": badge,
                "recommended_mode": "normal" if sev == "ok" else "switch_fallback_backend",
                "primary_backend": None,
                "fallback_backend": None,
            }
        alerts_out = []

    if total_calls <= 0:
        overall_health = "unknown"
        overall_badge = "未知"
        available = False
    else:
        overall_health, overall_badge = _sla_badge_for(overall_sev)
        available = True

    return {
        "available": available,
        "file_exists": file_exists,
        "total_calls": total_calls,
        "corrupt_lines": corrupt_lines,
        "severity": overall_sev,
        "overall_health": overall_health,
        "overall_badge": overall_badge,
        "by_slot": slots_out,
        "alerts": alerts_out,
    }


def _clean_code(value: Any, *, default: str = "") -> str:
    if isinstance(value, str):
        s = value.strip()
        if SAFE_CODE_RE.fullmatch(s):
            return s
    return default


def _clean_number(value: Any, *, digits: int = 1) -> int | float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return round(value, digits)
    return None


def _read_json_ro(path: Path, *, max_bytes: int = 512_000) -> tuple[dict[str, Any] | None, str | None]:
    """Read a JSON object strictly read-only. Returns (dict_or_none, error_kind)."""
    if not path.is_file():
        return None, "missing"
    try:
        if path.stat().st_size > max_bytes:
            return None, "too_large"
        raw = path.read_text(encoding="utf-8-sig")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            return None, "not_object"
        return obj, None
    except (OSError, ValueError):
        return None, "invalid"


def _open_sqlite_ro(db_path: Path) -> sqlite3.Connection:
    """Open SQLite strictly read-only using URI mode=ro and a short non-blocking timeout."""
    posix_path = db_path.resolve().as_posix()
    quoted = quote(posix_path, safe="/:")
    uri = f"file:{quoted}?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=0.5)


def _loads_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        return {}


def _safe_inventory(raw: Any) -> dict[str, int] | None:
    if raw == []:
        return {}
    if not isinstance(raw, dict):
        return None
    out: dict[str, int] = {}
    for k, v in raw.items():
        key = _clean_code(k)
        if key and type(v) is int and v >= 0:
            out[key] = v
    return out


def _safe_position(raw: Any) -> dict[str, float | int] | None:
    if not isinstance(raw, dict):
        return None
    x = _clean_number(raw.get("x"), digits=1)
    z = _clean_number(raw.get("z"), digits=1)
    if x is None or z is None:
        return None
    return {"x": x, "z": z}


def _safe_vitals(detail: dict[str, Any]) -> dict[str, Any]:
    vitals: dict[str, Any] = {}
    for key in ("health", "health_max", "hunger", "hunger_max", "sanity", "sanity_max", "temperature"):
        num = _clean_number(detail.get(key), digits=1)
        if num is not None:
            vitals[key] = num
    if isinstance(detail.get("dead"), bool):
        vitals["dead"] = detail["dead"]
    return vitals


def _safe_args(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key in _SAFE_ARG_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        if key in ("count", "x", "z"):
            num = _clean_number(val, digits=1)
            if num is not None:
                out[key] = num
        elif key == "products" and isinstance(val, list):
            items = [_clean_code(x) for x in val[:10]]
            items = [x for x in items if x]
            if items:
                out[key] = items
        elif isinstance(val, str):
            code = _clean_code(val)
            if code:
                out[key] = code
    return out


def _safe_target(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key in _SAFE_TARGET_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        if key == "allow_search" and isinstance(val, bool):
            out[key] = val
        elif key in ("count", "cells", "radius", "x", "z"):
            num = _clean_number(val, digits=1)
            if num is not None:
                out[key] = num
        elif key == "stop_on_products" and isinstance(val, list):
            items = [_clean_code(x) for x in val[:10]]
            items = [x for x in items if x]
            if items:
                out[key] = items
        elif isinstance(val, str):
            code = _clean_code(val)
            if code:
                out[key] = code
    return out


def _summarize_task(task: dict[str, Any]) -> str:
    target = task.get("target") if isinstance(task.get("target"), dict) else {}
    ttype = target.get("type") or ""
    prefab = target.get("prefab") or target.get("recipe_id") or target.get("product") or ""
    count = target.get("count")
    direction = target.get("direction") or ""
    stop_on = target.get("stop_on_products") or []
    parts: list[str] = []
    if ttype:
        parts.append(str(ttype))
    if prefab:
        parts.append(f"{prefab}×{count}" if count is not None else str(prefab))
    elif direction:
        if stop_on:
            parts.append(f"{direction} ({','.join(stop_on[:3])})")
        else:
            parts.append(str(direction))
    elif target.get("target_buddy_id"):
        parts.append(str(target["target_buddy_id"]))
    elif target.get("plot_id"):
        parts.append(str(target["plot_id"]))
    if parts:
        return ": ".join(parts) if len(parts) == 2 else " ".join(parts)
    return str(task.get("id") or "task")


def _safe_tasks(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw[-12:]:
        if not isinstance(item, dict):
            continue
        tid = _clean_text(item.get("id"), max_len=64)
        status = _clean_code(item.get("status"), default="unknown")
        target = _safe_target(item.get("target"))
        entry = {
            "id": tid,
            "status": status,
            "type": target.get("type") or "",
            "target": target,
        }
        entry["summary"] = _summarize_task(entry)
        out.append(entry)
    return out


def _safe_backend_spec(slot: str, cfg: dict[str, Any], warnings: list[str]) -> dict[str, Any]:
    try:
        spec = backend_for(slot, cfg)
    except ValueError:
        warnings.append(f"槽位 {slot} 的后端配置无效，已安全降级显示")
        raw_be = buddy_entry(slot, cfg).get("backend")
        raw_type = raw_be.get("type") if isinstance(raw_be, dict) else (raw_be if isinstance(raw_be, str) else "unknown")
        spec = {
            "type": _clean_code(raw_type, default="unknown"),
            "model": None,
            "effort": None,
            "session_mode": "persistent",
        }
    return {
        "type": _clean_code(spec.get("type"), default="unknown"),
        "model": _clean_text(spec.get("model"), max_len=64) or None,
        "effort": _clean_code(spec.get("effort")) or None,
        "session_mode": _clean_code(spec.get("session_mode"), default="persistent"),
    }


def _load_safe_roster(rt: Path, *, explicit_runtime: bool) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    """Load team_config.json safely and return (cfg, whitelisted_roster, warnings)."""
    warnings: list[str] = []
    candidate = rt / "team_config.json"
    cfg: dict[str, Any]
    if candidate.is_file():
        parsed, err = _read_json_ro(candidate)
        if parsed is None:
            warnings.append(f"team_config.json 读取失败 ({err})，已回退默认配置")
            cfg = deepcopy(DEFAULT_CONFIG)
        else:
            cfg = load_config(candidate)
    elif not explicit_runtime and default_config_path().is_file():
        cfg = load_config(default_config_path())
    else:
        warnings.append("未找到 team_config.json，已使用默认队伍配置")
        cfg = deepcopy(DEFAULT_CONFIG)

    roster: dict[str, dict[str, Any]] = {}
    for slot in buddy_slots(cfg):
        entry = buddy_entry(slot, cfg)
        roster[slot] = {
            "slot": slot,
            "name": _clean_text(entry.get("name"), max_len=48) or slot,
            "prefab": _clean_code(entry.get("prefab") or entry.get("character")),
            "role": _clean_code(role_of(slot, cfg), default="general"),
            "allow_external_handoff": bool(entry.get("allow_external_handoff", True)),
            "backend": _safe_backend_spec(slot, cfg, warnings),
        }
    return cfg, roster, warnings


def _inspect_slot_claim(
    role_state_dir: Path,
    slot: str,
    backend_spec: dict[str, Any],
    allow_external_handoff: bool,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Inspect role_state lease files strictly read-only with whitelisted output only."""
    now_ts = time.time() if now is None else now
    default_provider = backend_spec.get("type") or "unknown"
    default_claim = {
        "claimed": False,
        "mode": "default_cli",
        "provider": default_provider,
        "remaining_sec": None,
        "static": False,
    }
    if not allow_external_handoff:
        return default_claim

    box = role_state_dir if slot == "buddy1" else (role_state_dir / slot)
    lease_obj, _ = _read_json_ro(box / "lease.json")
    if isinstance(lease_obj, dict):
        provider = lease_obj.get("provider")
        until = lease_obj.get("until")
        if isinstance(provider, str) and is_valid_provider(provider) and type(until) in (int, float):
            remaining = float(until) - now_ts
            if 0 < remaining <= 600:
                return {
                    "claimed": True,
                    "mode": "external_window",
                    "provider": provider.strip().lower(),
                    "remaining_sec": round(remaining, 1),
                    "static": False,
                }

    if backend_spec.get("type") == "mailbox":
        return {
            "claimed": True,
            "mode": "mailbox",
            "provider": "mailbox",
            "remaining_sec": None,
            "static": True,
        }

    return default_claim


def _compute_inventory_deltas(snapshots: list[tuple[str | None, dict[str, int]]]) -> tuple[dict[str, int], str | None]:
    """Compare latest inventory against an earlier snapshot in the same world.

    Uses the earliest of the last 10 snapshots; if identical to latest, falls back
    to the most recent distinct snapshot. Returns ({prefab: delta}, baseline_utc)
    sorted by descending magnitude, then prefab name.
    """
    if len(snapshots) < 2:
        return {}, None
    latest_inv = snapshots[-1][1]
    window = snapshots[-10:]
    baseline_utc, baseline_inv = window[0]
    if baseline_inv == latest_inv:
        baseline_utc, baseline_inv = None, latest_inv
        for snap_utc, snap_inv in reversed(snapshots[:-1]):
            if snap_inv != latest_inv:
                baseline_utc, baseline_inv = snap_utc, snap_inv
                break
        if baseline_inv == latest_inv:
            return {}, None

    raw_deltas: list[tuple[str, int]] = []
    for key in set(latest_inv) | set(baseline_inv):
        diff = int(latest_inv.get(key, 0)) - int(baseline_inv.get(key, 0))
        if diff != 0:
            raw_deltas.append((key, diff))
    raw_deltas.sort(key=lambda item: (-abs(item[1]), item[0]))
    return {k: v for k, v in raw_deltas}, baseline_utc


def _summarize_receipt(op: str, status: str, reason: str, args: dict[str, Any]) -> str:
    item = args.get("prefab") or args.get("recipe_id") or args.get("product") or ""
    head = f"{op} {item}".strip() if item else (op or "action")
    if reason:
        return f"{head} -> {status} ({reason})"
    return f"{head} -> {status}"


def _read_role_state_fallback(role_state_dir: Path, world_id: str | None, slot: str) -> list[dict[str, Any]]:
    if not world_id or not WORLD_HASH_RE.fullmatch(world_id) or slot not in VALID_SLOTS:
        return []
    obj, _ = _read_json_ro(role_state_dir / world_id / f"{slot}.json")
    if not isinstance(obj, dict):
        return []
    recent = obj.get("recent")
    if not isinstance(recent, list):
        return []
    return [row for row in recent[-10:] if isinstance(row, dict)]


def collect_status(
    *,
    runtime_dir: Path | None = None,
    world_id: str | None = None,
    recent_limit: int = 12,
) -> dict[str, Any]:
    """Collect a strictly read-only status snapshot from local DST-Buddy runtime files."""
    explicit_runtime = runtime_dir is not None
    rt = resolve_runtime_dir(runtime_dir)
    limit = max(1, min(100, int(recent_limit) if isinstance(recent_limit, int) else 12))
    warnings: list[str] = []

    if not rt.is_dir():
        warnings.append("运行目录不存在，当前返回空只读状态")

    _, roster, cfg_warnings = _load_safe_roster(rt, explicit_runtime=explicit_runtime)
    warnings.extend(cfg_warnings)

    role_state_dir = rt / "role_state"
    history_dir = rt / "decision_history"
    db_path = history_dir / "decisions.sqlite3"
    metrics_path = history_dir / "model_calls.jsonl"

    observer_status: dict[str, Any] | None = None
    obs_obj, _ = _read_json_ro(history_dir / "status.json")
    if isinstance(obs_obj, dict):
        observer_status = {
            "updated": _clean_text(obs_obj.get("updated"), max_len=40) or None,
            "last_id": obs_obj.get("last_id") if type(obs_obj.get("last_id")) is int else None,
            "error": _clean_code(obs_obj.get("error")) or None,
        }

    available_worlds: list[dict[str, Any]] = []
    selected_world: str | None = _clean_text(world_id, max_len=64) if world_id is not None else None
    rows: list[tuple[Any, ...]] = []

    if not db_path.is_file():
        warnings.append("未找到决策历史数据库 decision_history/decisions.sqlite3")
    else:
        conn: sqlite3.Connection | None = None
        try:
            conn = _open_sqlite_ro(db_path)
            world_rows = conn.execute(
                """
                SELECT world, COUNT(*) AS cnt, MIN(utc) AS first_utc, MAX(utc) AS last_utc, MAX(id) AS last_id
                FROM events
                WHERE world IS NOT NULL AND world != ''
                GROUP BY world
                ORDER BY last_id DESC
                """
            ).fetchall()
            for w, cnt, first_u, last_u, _ in world_rows:
                w_str = _clean_text(w, max_len=64)
                if not w_str:
                    continue
                available_worlds.append(
                    {
                        "world": w_str,
                        "events": int(cnt),
                        "first_utc": _clean_text(first_u, max_len=40) or None,
                        "last_utc": _clean_text(last_u, max_len=40) or None,
                    }
                )

            real_worlds = [w["world"] for w in available_worlds if w["world"] != "unassigned"]
            if selected_world is None:
                if real_worlds:
                    selected_world = real_worlds[0]
                elif available_worlds:
                    selected_world = available_worlds[0]["world"]
            else:
                known_worlds = {w["world"] for w in available_worlds}
                if selected_world not in known_worlds:
                    warnings.append(f"数据库中暂无世界 {selected_world} 的事件记录")

            if selected_world is not None:
                rows = conn.execute(
                    """
                    SELECT id, utc, actor, kind, task, action, detail
                    FROM events
                    WHERE world = ?
                    ORDER BY id ASC
                    """,
                    (selected_world,),
                ).fetchall()
        except (sqlite3.Error, OSError) as exc:
            warnings.append(f"只读打开决策数据库失败 ({type(exc).__name__})")
            available_worlds = []
            rows = []
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    # Prepare per-buddy accumulators for all configured slots.
    buddies_acc: dict[str, dict[str, Any]] = {}

    def _ensure_buddy(slot: str) -> dict[str, Any]:
        acc = buddies_acc.get(slot)
        if acc is not None:
            return acc
        meta = roster.get(slot) or {
            "slot": slot,
            "name": slot,
            "prefab": "",
            "role": "general",
            "allow_external_handoff": True,
            "backend": {"type": "unknown", "model": None, "effort": None, "session_mode": "persistent"},
        }
        claim = _inspect_slot_claim(
            role_state_dir,
            slot,
            meta["backend"],
            meta["allow_external_handoff"],
        )
        acc = buddies_acc[slot] = {
            "slot": slot,
            "name": meta["name"],
            "prefab": meta["prefab"],
            "role": meta["role"],
            "backend": dict(meta["backend"]),
            "claim": claim,
            "last_observed_utc": None,
            "vitals": {},
            "position": None,
            "tasks": [],
            "active_goals": [],
            "inventory": {},
            "inventory_deltas": {},
            "inventory_baseline_utc": None,
            "empty_search_streak": 0,
            "max_empty_search_streak": 0,
            "receipt_counts": {"completed": 0, "failed": 0, "interrupted": 0},
            "_inv_snapshots": [],
            "_inv_observed": False,
            "_equipment": {},
            "_equip_observed": False,
            "_receipts": [],
            "_blockers": [],
        }
        return acc

    for slot in roster:
        _ensure_buddy(slot)

    queued_ops: dict[tuple[str, str], dict[str, Any]] = {}
    seen_results: set[tuple[str, str, str]] = set()
    all_receipts: list[dict[str, Any]] = []
    all_blockers: list[dict[str, Any]] = []

    world_clock: dict[str, Any] = {"day": None, "season": None, "remaining_days_in_season": None}
    buildings_observed = False
    traps_observed = False
    latest_buildings: dict[str, int] = {}
    containers_observed = False
    latest_containers: dict[str, int] = {}
    verified_built: dict[str, int] = {}

    def _apply_board(acc: dict[str, Any], utc_str: str | None, detail: dict[str, Any]) -> None:
        nonlocal buildings_observed, traps_observed, latest_buildings
        nonlocal containers_observed, latest_containers
        if utc_str:
            acc["last_observed_utc"] = utc_str
        prefab = _clean_code(detail.get("prefab"))
        if prefab:
            acc["prefab"] = prefab
        vitals = _safe_vitals(detail)
        if vitals:
            acc["vitals"] = vitals
        pos = _safe_position(detail.get("position"))
        if pos is not None:
            acc["position"] = pos
        tasks = _safe_tasks(detail.get("tasks"))
        if "tasks" in detail:
            acc["tasks"] = tasks
            acc["active_goals"] = [t["summary"] for t in tasks if t["status"] not in _DONE_STATUSES]
        inv = _safe_inventory(detail.get("inventory"))
        if inv is not None:
            acc["_inv_observed"] = True
            snaps: list[tuple[str | None, dict[str, int]]] = acc["_inv_snapshots"]
            if snaps:
                prev_inv = snaps[-1][1]
                if any(v > prev_inv.get(k, 0) for k, v in inv.items()):
                    acc["empty_search_streak"] = 0
            snaps.append((utc_str, inv))
            if len(snaps) > 40:
                del snaps[:-40]
            acc["inventory"] = inv

        equip = _extract_equipment_snapshot(detail)
        if equip is not None:
            acc["_equip_observed"] = True
            acc["_equipment"] = equip

        clk = _extract_world_clock(detail)
        if clk["day"] is not None:
            world_clock["day"] = clk["day"]
        if clk["season"] is not None:
            world_clock["season"] = clk["season"]
        if clk["remaining_days_in_season"] is not None:
            world_clock["remaining_days_in_season"] = clk["remaining_days_in_season"]

        bldgs, has_traps = _extract_buildings_snapshot(detail)
        if bldgs is not None:
            if any(k in detail for k in ("buildings", "structures")) or (
                isinstance(detail.get("places"), dict) and "buildings" in detail["places"]
            ) or (
                isinstance(detail.get("camp"), dict) and "buildings" in detail["camp"]
            ):
                buildings_observed = True
            if has_traps:
                traps_observed = True
            latest_buildings = bldgs

        cont = _extract_container_snapshot(detail)
        if cont is not None:
            containers_observed = True
            latest_containers = cont

    for row_id, raw_utc, raw_actor, raw_kind, raw_task, raw_action_id, raw_detail in rows:
        actor = _clean_code(raw_actor)
        if not actor:
            continue
        acc = _ensure_buddy(actor)
        utc_str = _clean_text(raw_utc, max_len=40) or None
        kind = _clean_code(raw_kind)
        task_id = _clean_text(raw_task, max_len=64) or None
        action_id = _clean_code(raw_action_id) or None
        detail = _loads_dict(raw_detail)

        if kind == "observed_board":
            _apply_board(acc, utc_str, detail)
            continue

        if kind == "action_queued":
            if action_id:
                queued_ops[(actor, action_id)] = {
                    "op": _clean_code(detail.get("op")),
                    "args": _safe_args(detail.get("args")),
                    "task": task_id,
                    "utc": utc_str,
                }
            continue

        if kind == "task_deferred":
            op = _clean_code(detail.get("op"))
            reason = _clean_text(detail.get("reason"), max_len=64) or "deferred"
            summary = f"{task_id or op or 'task'} 暂缓 ({reason})"
            blocker = {
                "event_id": int(row_id) if isinstance(row_id, int) else None,
                "utc": utc_str,
                "actor": actor,
                "actor_name": acc["name"],
                "kind": "task_deferred",
                "task": task_id,
                "op": op or None,
                "reason": reason,
                "summary": summary,
            }
            acc["_blockers"].append(blocker)
            all_blockers.append(blocker)
            continue

        if kind == "action_result":
            status = _clean_code(detail.get("status"), default="unknown")
            dedupe_key = (actor, action_id or str(row_id), status)
            if action_id and dedupe_key in seen_results:
                continue
            seen_results.add(dedupe_key)

            qinfo = queued_ops.get((actor, action_id), {}) if action_id else {}
            op = _clean_code(detail.get("op")) or qinfo.get("op") or "unknown"
            reason = _clean_text(detail.get("reason"), max_len=64)
            args = _safe_args(detail.get("args")) or dict(qinfo.get("args") or {})
            ok = status == "completed"
            summary = _summarize_receipt(op, status, reason, args)

            if status in acc["receipt_counts"]:
                acc["receipt_counts"][status] += 1

            if ok:
                built_item = _clean_code(args.get("prefab") or args.get("recipe_id") or args.get("product")).lower()
                if built_item:
                    if op in _BUILD_VERIFY_OPS and built_item in ("firepit", "researchlab2", "cookpot"):
                        verified_built[built_item] = verified_built.get(built_item, 0) + 1
                    elif op in _TRAP_VERIFY_OPS and built_item == "trap_teeth":
                        verified_built[built_item] = verified_built.get(built_item, 0) + 1

            receipt = {
                "event_id": int(row_id) if isinstance(row_id, int) else None,
                "utc": utc_str,
                "actor": actor,
                "actor_name": acc["name"],
                "task": task_id or qinfo.get("task"),
                "action_id": action_id,
                "op": op,
                "status": status,
                "ok": ok,
                "reason": reason,
                "args": args,
                "summary": summary,
            }
            acc["_receipts"].append(receipt)
            all_receipts.append(receipt)

            # Empty-search streak tracking
            if op in _EMPTY_SEARCH_FAIL_OPS and status == "failed":
                if op == "search" or reason in _EMPTY_SEARCH_REASONS or not reason or op in ("explore", "inventory"):
                    acc["empty_search_streak"] += 1
                    acc["max_empty_search_streak"] = max(
                        acc["max_empty_search_streak"], acc["empty_search_streak"]
                    )
            elif op == "search" and status == "completed" and reason in _EMPTY_SEARCH_LEG_REASONS:
                acc["empty_search_streak"] += 1
                acc["max_empty_search_streak"] = max(
                    acc["max_empty_search_streak"], acc["empty_search_streak"]
                )
            elif (op == "search" and status == "completed" and reason == "resource_found") or (
                op in _GAIN_RESET_OPS and status == "completed"
            ):
                acc["empty_search_streak"] = 0

            if status == "failed":
                blocker = {
                    "event_id": receipt["event_id"],
                    "utc": utc_str,
                    "actor": actor,
                    "actor_name": acc["name"],
                    "kind": "action_failed",
                    "task": receipt["task"],
                    "op": op,
                    "reason": reason or "failed",
                    "summary": summary,
                }
                acc["_blockers"].append(blocker)
                all_blockers.append(blocker)

    # Read-only fallback to role_state/<world>/<slot>.json if DB had no observed_board for a slot.
    if selected_world and WORLD_HASH_RE.fullmatch(selected_world):
        for slot, acc in buddies_acc.items():
            if not acc["_inv_snapshots"] and not acc["vitals"]:
                fallback_rows = _read_role_state_fallback(role_state_dir, selected_world, slot)
                for fb in fallback_rows:
                    _apply_board(acc, None, fb)

    # Finalize buddy structures and compute inventory deltas + empty-search streak alerts.
    clean_buddies: dict[str, dict[str, Any]] = {}
    per_buddy_limit = min(limit, 6)
    for slot in sorted(buddies_acc.keys()):
        acc = buddies_acc[slot]
        deltas, baseline_utc = _compute_inventory_deltas(acc["_inv_snapshots"])
        acc["inventory_deltas"] = deltas
        acc["inventory_baseline_utc"] = baseline_utc

        if acc["empty_search_streak"] >= 3:
            streak_blocker = {
                "event_id": None,
                "utc": acc["last_observed_utc"],
                "actor": slot,
                "actor_name": acc["name"],
                "kind": "empty_search_streak",
                "task": None,
                "op": "search",
                "reason": f"consecutive_empty_search:{acc['empty_search_streak']}",
                "summary": f"{acc['name']} 连续空搜/无收获 {acc['empty_search_streak']} 次",
            }
            acc["_blockers"].append(streak_blocker)
            all_blockers.append(streak_blocker)

        clean_buddies[slot] = {
            "slot": acc["slot"],
            "name": acc["name"],
            "prefab": acc["prefab"],
            "role": acc["role"],
            "backend": acc["backend"],
            "claim": acc["claim"],
            "last_observed_utc": acc["last_observed_utc"],
            "vitals": acc["vitals"],
            "position": acc["position"],
            "tasks": acc["tasks"],
            "active_goals": acc["active_goals"],
            "inventory": acc["inventory"],
            "inventory_deltas": acc["inventory_deltas"],
            "inventory_baseline_utc": acc["inventory_baseline_utc"],
            "empty_search_streak": acc["empty_search_streak"],
            "max_empty_search_streak": acc["max_empty_search_streak"],
            "receipt_counts": acc["receipt_counts"],
            "recent_receipts": list(reversed(acc["_receipts"][-per_buddy_limit:])),
            "blockers": list(reversed(acc["_blockers"][-per_buddy_limit:])),
        }

    if not metrics_path.is_file():
        warnings.append("未找到模型调用统计日志 decision_history/model_calls.jsonl")
    metrics_summary = _sanitize_metrics_summary(model_metrics.summarize(path=metrics_path, world_id=selected_world))
    pre_winter_readiness = _compute_pre_winter_readiness(
        world_clock=world_clock,
        buildings_observed=buildings_observed,
        traps_observed=traps_observed,
        latest_buildings=latest_buildings,
        containers_observed=containers_observed,
        latest_containers=latest_containers,
        verified_built=verified_built,
        buddies_acc=buddies_acc,
    )
    model_sla = _compute_model_sla(metrics_path, selected_world, metrics_summary)

    return {
        "generated_utc": _utc_now_iso(),
        "readonly": True,
        "runtime_dir": str(rt),
        "world_id": selected_world,
        "available_worlds": available_worlds,
        "observer_status": observer_status,
        "pre_winter_readiness": pre_winter_readiness,
        "buddies": clean_buddies,
        "recent_receipts": list(reversed(all_receipts[-limit:])),
        "blockers": list(reversed(all_blockers[-limit:])),
        "model_metrics": metrics_summary,
        "model_sla": model_sla,
        "warnings": warnings,
    }


def _fmt_vital(v: dict[str, Any], cur: str, mx: str) -> str:
    c = v.get(cur)
    m = v.get(mx)
    if c is None and m is None:
        return "-"
    if m is None:
        return str(c)
    return f"{c}/{m}"


def _fmt_claim(buddy: dict[str, Any]) -> str:
    be = buddy.get("backend") or {}
    cl = buddy.get("claim") or {}
    be_type = be.get("type") or "unknown"
    be_model = be.get("model") or "default"
    be_mode = be.get("session_mode") or "persistent"
    if cl.get("claimed"):
        prov = cl.get("provider") or "external"
        if cl.get("mode") == "external_window":
            rem = cl.get("remaining_sec")
            rem_s = f" {rem}s" if rem is not None else ""
            return f"外接接管:{prov}{rem_s} (默认:{be_type}/{be_model})"
        return f"邮箱接管:{prov}"
    return f"默认CLI:{be_type}/{be_model} ({be_mode})"


def _fmt_deltas(deltas: dict[str, int]) -> str:
    if not deltas:
        return "无变化"
    parts = [f"{'+' if v > 0 else ''}{v} {k}" for k, v in deltas.items()]
    return ", ".join(parts[:12])


def render_markdown(status: dict[str, Any]) -> str:
    """Render a concise Chinese Markdown overview of the read-only status snapshot."""
    world_label = status.get("world_id") or "未检测到世界"
    worlds_list = ", ".join(
        f"`{w['world']}`({w['events']})" for w in (status.get("available_worlds") or [])[:6]
    ) or "无"
    lines = [
        f"# DST-Buddy 只读实时状态面板 · 世界 `{world_label}`",
        "",
        f"- **生成时间 (UTC)**：{status.get('generated_utc') or '-'}",
        f"- **运行目录**：`{status.get('runtime_dir') or '-'}`（严格只读，停用不影响执行）",
        f"- **可用世界**：{worlds_list}",
    ]

    warnings = status.get("warnings") or []
    if warnings:
        lines.append(f"- **提示**：{'；'.join(str(w) for w in warnings)}")

    pwr = status.get("pre_winter_readiness")
    if isinstance(pwr, dict):
        lines.extend(
            [
                "",
                f"## 备冬就绪概览 (Day 1–20) · {pwr.get('summary_label') or '未知'}",
                "",
                f"- **当前游戏日 / 季节**：{pwr.get('day_season_display') or '未知'}（阶段：{pwr.get('phase_hint') or '未知'}）",
                "",
                "| 备冬项目 | 状态 | 观测数量 / 目标 |",
                "|---|---|---:|",
            ]
        )
        for item in pwr.get("items") or []:
            cnt = item.get("count")
            tgt = item.get("target")
            cnt_s = f"{cnt}/{tgt}" if isinstance(cnt, int) else "未知"
            lines.append(
                f"| {item.get('label') or item.get('key') or '-'} | "
                f"{item.get('status_label') or '未知'} | {cnt_s} |"
            )

    lines.extend(
        [
            "",
            "## 伙伴状态与当前目标",
            "",
            "| 槽位 | 名称 (角色) | 后端 / 归属 | 血 / 饱 / 理 | 体温 / 位置 | 当前目标 | 连续空搜 |",
            "|---|---|---|---|---|---|---:|",
        ]
    )
    buddies = status.get("buddies") or {}
    if not buddies:
        lines.append("| - | 无伙伴数据 | - | - | - | - | 0 |")
    else:
        for slot, b in buddies.items():
            v = b.get("vitals") or {}
            dead_tag = " [阵亡]" if v.get("dead") is True else ""
            vitals_s = (
                f"{_fmt_vital(v, 'health', 'health_max')} / "
                f"{_fmt_vital(v, 'hunger', 'hunger_max')} / "
                f"{_fmt_vital(v, 'sanity', 'sanity_max')}{dead_tag}"
            )
            temp = v.get("temperature")
            pos = b.get("position")
            pos_s = f"({pos['x']}, {pos['z']})" if isinstance(pos, dict) else "-"
            env_s = f"{temp}°C / {pos_s}" if temp is not None else pos_s
            goals = b.get("active_goals") or []
            if goals:
                goals_s = "；".join(goals[:3])
            elif b.get("tasks"):
                goals_s = f"已完成: {b['tasks'][-1].get('summary', '-')}"
            else:
                goals_s = "空闲/待命"
            streak = f"{b.get('empty_search_streak', 0)} (峰值 {b.get('max_empty_search_streak', 0)})"
            role_label = f"{b.get('name', slot)} ({b.get('prefab') or b.get('role') or '-'})"
            lines.append(
                f"| `{slot}` | {role_label} | {_fmt_claim(b)} | {vitals_s} | {env_s} | {goals_s} | {streak} |"
            )

    lines.extend(["", "## 库存变化与当前背包", ""])
    for slot, b in buddies.items():
        inv = b.get("inventory") or {}
        inv_s = ", ".join(f"{k}×{v}" for k, v in sorted(inv.items())) if inv else "空或暂无观测"
        delta_s = _fmt_deltas(b.get("inventory_deltas") or {})
        lines.append(f"- **{b.get('name', slot)} (`{slot}`)**：变化 `{delta_s}` ｜ 当前背包：{inv_s}")

    lines.extend(["", "## 卡点与暂缓项", ""])
    blockers = status.get("blockers") or []
    if not blockers:
        lines.append("- 当前无失败或暂缓卡点。")
    else:
        for blk in blockers:
            lines.append(
                f"- `{blk.get('utc') or '-'}` · **{blk.get('actor_name') or blk.get('actor')}** "
                f"[`{blk.get('kind')}`]：{blk.get('summary') or blk.get('reason') or '-'}"
            )

    lines.extend(["", "## 最近已核实回执", ""])
    receipts = status.get("recent_receipts") or []
    if not receipts:
        lines.append("- 暂无回执记录。")
    else:
        lines.extend(["| UTC | 伙伴 | 动作 | 状态 | 原因 / 摘要 |", "|---|---|---|---|---|"])
        for rec in receipts:
            badge = "成功" if rec.get("ok") else str(rec.get("status") or "失败")
            lines.append(
                f"| {rec.get('utc') or '-'} | {rec.get('actor_name') or rec.get('actor')} (`{rec.get('actor')}`) | "
                f"`{rec.get('op') or '-'}` | {badge} | {rec.get('summary') or '-'} |"
            )

    mm = status.get("model_metrics") or {}
    lines.extend(
        [
            "",
            f"## 模型调用统计（总计 {mm.get('total_calls', 0)} 次）",
            "",
        ]
    )
    by_slot = mm.get("by_slot") or {}
    by_model = mm.get("by_model") or {}
    if not by_slot and not by_model:
        lines.append("- 暂无模型调用统计。")
    else:
        lines.extend(
            [
                "| 维度 | 调用数 | 成功 | 失败 | 续聊 | 平均(ms) | P95(ms) | 上报Token(次) |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for label, sec in (("槽位", by_slot), ("模型", by_model)):
            for key, stats in sec.items():
                lines.append(
                    f"| {label}: `{key}` | {stats.get('calls', 0)} | {stats.get('ok', 0)} | "
                    f"{stats.get('failed', 0)} | {stats.get('resumed', 0)} | "
                    f"{stats.get('avg_ms', 0.0)} | {stats.get('p95_ms', 0.0)} | "
                    f"{stats.get('tokens_reported_calls', 0)} |"
                )

    sla = status.get("model_sla")
    if isinstance(sla, dict):
        lines.extend(
            [
                "",
                f"## 模型 SLA 健康摘要 · [{sla.get('overall_badge') or '未知'}]",
                "",
            ]
        )
        sla_slots = sla.get("by_slot") or {}
        if not sla_slots:
            lines.append("- 暂无模型调用日志，SLA 状态：未知。")
        else:
            lines.extend(
                [
                    "| 槽位 | 健康状态 | 成功率 | P95(ms) | 调用数 | 建议模式 |",
                    "|---|---|---:|---:|---:|---|",
                ]
            )
            for s_key, st in sla_slots.items():
                lines.append(
                    f"| `{s_key}` | {st.get('badge') or '未知'} | "
                    f"{st.get('success_rate_pct', 0.0):.1f}% | {st.get('p95_ms', 0.0)} | "
                    f"{st.get('calls', 0)} | `{st.get('recommended_mode') or 'normal'}` |"
                )
        sla_alerts = sla.get("alerts") or []
        if sla_alerts:
            lines.append("")
            for al in sla_alerts[:5]:
                lines.append(
                    f"- **[{str(al.get('severity') or 'warn').upper()}]** "
                    f"`{al.get('scope')}:{al.get('target')}`：{al.get('message') or '-'}"
                )

    return "\n".join(lines).rstrip() + "\n"


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _pct(cur: Any, mx: Any) -> int:
    if isinstance(cur, (int, float)) and isinstance(mx, (int, float)) and mx > 0:
        return max(0, min(100, int(round((cur / mx) * 100))))
    return 0


def _render_buddy_card_html(slot: str, b: dict[str, Any]) -> str:
    v = b.get("vitals") or {}
    hp_pct = _pct(v.get("health"), v.get("health_max"))
    hu_pct = _pct(v.get("hunger"), v.get("hunger_max"))
    sa_pct = _pct(v.get("sanity"), v.get("sanity_max"))
    cl = b.get("claim") or {}
    claim_cls = "badge-claim" if cl.get("claimed") else "badge-cli"
    dead_badge = '<span class="badge badge-danger">已阵亡</span>' if v.get("dead") is True else ""

    goals = b.get("active_goals") or []
    if goals:
        goals_html = "".join(f"<li>{_esc(g)}</li>" for g in goals[:5])
    elif b.get("tasks"):
        last_t = b["tasks"][-1]
        goals_html = f'<li class="muted">近期完成: {_esc(last_t.get("summary"))}</li>'
    else:
        goals_html = '<li class="muted">空闲 / 暂无活跃目标</li>'

    deltas = b.get("inventory_deltas") or {}
    if deltas:
        delta_pills = "".join(
            f'<span class="pill {"pill-pos" if d > 0 else "pill-neg"}">'
            f'{"+" if d > 0 else ""}{_esc(d)} {_esc(k)}</span>'
            for k, d in list(deltas.items())[:12]
        )
    else:
        delta_pills = '<span class="muted">无变化</span>'

    inv = b.get("inventory") or {}
    if inv:
        inv_pills = "".join(
            f'<span class="pill pill-inv">{_esc(k)} ×{_esc(cnt)}</span>'
            for k, cnt in sorted(inv.items())
        )
    else:
        inv_pills = '<span class="muted">空 / 暂无观测</span>'

    pos = b.get("position")
    pos_str = f"({pos['x']}, {pos['z']})" if isinstance(pos, dict) else "-"
    temp_str = f"{v['temperature']}°C" if v.get("temperature") is not None else "-"
    streak = b.get("empty_search_streak", 0)
    max_streak = b.get("max_empty_search_streak", 0)

    return f"""
    <section class="card buddy-card">
      <div class="card-head">
        <div>
          <h3>{_esc(b.get('name') or slot)} <span class="mono muted">({_esc(slot)})</span> {dead_badge}</h3>
          <div class="sub">{_esc(b.get('prefab') or '-')} · {_esc(b.get('role') or '-')}</div>
        </div>
        <span class="badge {claim_cls}">{_esc(_fmt_claim(b))}</span>
      </div>
      <div class="vitals">
        <div class="vital-row"><span>生命</span><div class="bar"><div class="fill fill-hp" style="width:{hp_pct}%"></div></div><span class="mono">{_esc(_fmt_vital(v, 'health', 'health_max'))}</span></div>
        <div class="vital-row"><span>饱食</span><div class="bar"><div class="fill fill-hu" style="width:{hu_pct}%"></div></div><span class="mono">{_esc(_fmt_vital(v, 'hunger', 'hunger_max'))}</span></div>
        <div class="vital-row"><span>理智</span><div class="bar"><div class="fill fill-sa" style="width:{sa_pct}%"></div></div><span class="mono">{_esc(_fmt_vital(v, 'sanity', 'sanity_max'))}</span></div>
      </div>
      <div class="meta-line">
        <span>体温: <strong>{_esc(temp_str)}</strong></span>
        <span>坐标: <strong class="mono">{_esc(pos_str)}</strong></span>
        <span>连续空搜: <strong>{_esc(streak)}</strong> (峰值 {_esc(max_streak)})</span>
      </div>
      <div class="section-block">
        <div class="label">当前目标</div>
        <ul class="goals-list">{goals_html}</ul>
      </div>
      <div class="section-block">
        <div class="label">库存变化</div>
        <div class="pill-wrap">{delta_pills}</div>
      </div>
      <div class="section-block">
        <div class="label">当前背包</div>
        <div class="pill-wrap">{inv_pills}</div>
      </div>
    </section>"""


def render_html(status: dict[str, Any]) -> str:
    """Render a self-contained, zero-CDN, XSS-safe dark-mode HTML dashboard."""
    world_id = status.get("world_id") or ""
    worlds = status.get("available_worlds") or []
    warnings = status.get("warnings") or []
    buddies = status.get("buddies") or {}
    blockers = status.get("blockers") or []
    receipts = status.get("recent_receipts") or []
    mm = status.get("model_metrics") or {}
    pwr = status.get("pre_winter_readiness") if isinstance(status.get("pre_winter_readiness"), dict) else {}
    sla = status.get("model_sla") if isinstance(status.get("model_sla"), dict) else {}

    pwr_items = pwr.get("items") or []
    pwr_day_season = pwr.get("day_season_display") or "未知"
    pwr_phase = pwr.get("phase_hint") or "未知"
    pwr_summary_label = pwr.get("summary_label") or "未知"
    pwr_summary_cls = (
        "badge-ok"
        if pwr.get("summary_badge") == "ready"
        else ("badge-warn" if pwr.get("summary_badge") == "in_progress" else "badge-cli")
    )
    if pwr_items:
        pwr_pills_list: list[str] = []
        for item in pwr_items:
            st = item.get("status") or "unknown"
            cls = (
                "badge-ok"
                if st == "ready"
                else ("badge-warn" if st == "partial" else ("badge-danger" if st == "missing" else "badge-cli"))
            )
            cnt = item.get("count")
            tgt = item.get("target")
            cnt_s = f"{cnt}/{tgt}" if isinstance(cnt, int) else "未知"
            pwr_pills_list.append(
                f'<tr><td>{_esc(item.get("label") or item.get("key") or "-")}</td>'
                f'<td><span class="badge {cls}">{_esc(item.get("status_label") or "未知")}</span></td>'
                f'<td class="num">{_esc(cnt_s)}</td></tr>'
            )
        pwr_rows = "".join(pwr_pills_list)
    else:
        pwr_rows = '<tr><td colspan="3" class="muted">暂无世界备冬遥测（未知）。</td></tr>'

    sla_overall_badge = sla.get("overall_badge") or "未知"
    sla_overall_cls = (
        "badge-ok"
        if sla.get("overall_health") == "healthy"
        else ("badge-danger" if sla.get("severity") == "critical" else ("badge-warn" if sla.get("overall_health") == "degraded" else "badge-cli"))
    )
    sla_by_slot = sla.get("by_slot") or {}
    if sla_by_slot:
        sla_rows_list: list[str] = []
        for s_key, st in sla_by_slot.items():
            s_cls = (
                "badge-ok"
                if st.get("health") == "healthy"
                else ("badge-danger" if st.get("severity") == "critical" else "badge-warn")
            )
            rate_val = st.get("success_rate_pct", 0.0)
            rate_s = f"{float(rate_val):.1f}%" if isinstance(rate_val, (int, float)) else "-"
            sla_rows_list.append(
                f'<tr><td class="mono">{_esc(s_key)}</td>'
                f'<td><span class="badge {s_cls}">{_esc(st.get("badge") or "未知")}</span></td>'
                f'<td class="num">{_esc(rate_s)}</td>'
                f'<td class="num">{_esc(st.get("p95_ms", 0.0))}</td>'
                f'<td class="num">{_esc(st.get("calls", 0))}</td>'
                f'<td class="mono muted">{_esc(st.get("recommended_mode") or "normal")}</td></tr>'
            )
        sla_rows = "".join(sla_rows_list)
    else:
        sla_rows = '<tr><td colspan="6" class="muted">暂无模型调用日志，SLA 健康状态：未知。</td></tr>'

    world_options = ['<option value="">自动选择最新世界</option>']
    for w in worlds:
        wid = str(w.get("world") or "")
        sel = " selected" if wid == world_id else ""
        world_options.append(f'<option value="{_esc(wid)}"{sel}>{_esc(wid)} ({_esc(w.get("events", 0))})</option>')

    warnings_html = ""
    if warnings:
        items = "".join(f"<li>{_esc(w)}</li>" for w in warnings)
        warnings_html = f'<div id="warnings-box" class="warnings"><strong>提示：</strong><ul>{items}</ul></div>'
    else:
        warnings_html = '<div id="warnings-box" class="warnings hidden"></div>'

    buddies_html = "".join(_render_buddy_card_html(slot, b) for slot, b in buddies.items())
    if not buddies_html:
        buddies_html = '<section class="card"><p class="muted">暂无伙伴观测数据。</p></section>'

    if blockers:
        blockers_html = "".join(
            f'<li class="blocker-item"><span class="mono muted">{_esc(blk.get("utc") or "-")}</span> '
            f'<span class="badge badge-warn">{_esc(blk.get("kind") or "blocker")}</span> '
            f'<strong>{_esc(blk.get("actor_name") or blk.get("actor"))}</strong>: '
            f'{_esc(blk.get("summary") or blk.get("reason") or "-")}</li>'
            for blk in blockers
        )
    else:
        blockers_html = '<li class="muted">当前无失败或暂缓卡点。</li>'

    if receipts:
        receipts_rows = "".join(
            f'<tr><td class="mono muted">{_esc(r.get("utc") or "-")}</td>'
            f'<td>{_esc(r.get("actor_name") or r.get("actor"))} <span class="mono muted">({_esc(r.get("actor"))})</span></td>'
            f'<td class="mono">{_esc(r.get("op") or "-")}</td>'
            f'<td><span class="badge {"badge-ok" if r.get("ok") else "badge-danger"}">{_esc(r.get("status") or "-")}</span></td>'
            f'<td>{_esc(r.get("summary") or "-")}</td></tr>'
            for r in receipts
        )
    else:
        receipts_rows = '<tr><td colspan="5" class="muted">暂无回执记录。</td></tr>'

    metric_rows_list: list[str] = []
    for label, section in (("槽位", mm.get("by_slot") or {}), ("模型", mm.get("by_model") or {})):
        for key, st in section.items():
            toks = st.get("tokens") or {}
            tok_str = ", ".join(f"{k}:{v}" for k, v in toks.items()) if toks else "-"
            metric_rows_list.append(
                f'<tr><td>{_esc(label)}: <span class="mono">{_esc(key)}</span></td>'
                f'<td class="num">{_esc(st.get("calls", 0))}</td>'
                f'<td class="num">{_esc(st.get("ok", 0))}</td>'
                f'<td class="num">{_esc(st.get("failed", 0))}</td>'
                f'<td class="num">{_esc(st.get("resumed", 0))}</td>'
                f'<td class="num">{_esc(st.get("avg_ms", 0.0))}</td>'
                f'<td class="num">{_esc(st.get("p95_ms", 0.0))}</td>'
                f'<td class="mono muted">{_esc(tok_str)}</td></tr>'
            )
    metrics_rows = "".join(metric_rows_list) or '<tr><td colspan="8" class="muted">暂无模型调用记录。</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DST-Buddy 只读状态面板 · {_esc(world_id or '无世界')}</title>
<style>
:root {{
  --bg: #0f141b;
  --panel: #171f2b;
  --panel-alt: #1d2736;
  --border: #2a374b;
  --text: #e6edf5;
  --muted: #8fa1b8;
  --accent: #58a6ff;
  --ok: #3fb950;
  --warn: #d29922;
  --danger: #f85149;
  --purple: #a371f7;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}}
.wrap {{ max-width: 1280px; margin: 0 auto; padding: 20px; }}
.topbar {{
  display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px;
  margin-bottom: 16px;
}}
.title-group h1 {{ margin: 0; font-size: 20px; display: flex; align-items: center; gap: 10px; }}
.sub {{ color: var(--muted); font-size: 13px; margin-top: 2px; }}
.controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
select, button {{
  background: var(--panel-alt); color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 7px 12px; font-size: 13px; cursor: pointer;
}}
button:hover {{ border-color: var(--accent); }}
.badge {{
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600;
}}
.badge-ro {{ background: rgba(88,166,255,0.16); color: var(--accent); border: 1px solid rgba(88,166,255,0.35); }}
.badge-cli {{ background: rgba(143,161,184,0.15); color: var(--text); }}
.badge-claim {{ background: rgba(163,113,247,0.18); color: #d2b4ff; border: 1px solid rgba(163,113,247,0.4); }}
.badge-ok {{ background: rgba(63,185,80,0.18); color: var(--ok); }}
.badge-warn {{ background: rgba(210,153,34,0.18); color: var(--warn); }}
.badge-danger {{ background: rgba(248,81,73,0.18); color: var(--danger); }}
.warnings {{
  background: rgba(210,153,34,0.12); border: 1px solid rgba(210,153,34,0.4); color: #f2cc60;
  border-radius: 10px; padding: 10px 14px; margin-bottom: 16px; font-size: 13px;
}}
.warnings ul {{ margin: 4px 0 0 18px; padding: 0; }}
.hidden {{ display: none; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; margin-bottom: 16px; }}
.card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 16px;
}}
.card h2 {{ margin: 0 0 12px 0; font-size: 16px; }}
.card h3 {{ margin: 0; font-size: 16px; }}
.card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }}
.vitals {{ display: grid; gap: 8px; margin-bottom: 12px; }}
.vital-row {{ display: grid; grid-template-columns: 42px 1fr 86px; align-items: center; gap: 10px; font-size: 13px; }}
.bar {{ background: #0c1016; border: 1px solid var(--border); border-radius: 999px; height: 10px; overflow: hidden; }}
.fill {{ height: 100%; border-radius: 999px; }}
.fill-hp {{ background: linear-gradient(90deg, #f85149, #3fb950); }}
.fill-hu {{ background: #d29922; }}
.fill-sa {{ background: #58a6ff; }}
.meta-line {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted); margin-bottom: 10px; }}
.section-block {{ margin-top: 10px; padding-top: 10px; border-top: 1px solid rgba(42,55,75,0.65); }}
.label {{ font-size: 12px; color: var(--muted); margin-bottom: 6px; font-weight: 600; }}
.goals-list, .blocker-list {{ margin: 0; padding-left: 18px; font-size: 13px; }}
.blocker-list {{ list-style: none; padding-left: 0; display: grid; gap: 8px; }}
.blocker-item {{ padding: 8px 10px; background: var(--panel-alt); border-radius: 8px; border: 1px solid var(--border); }}
.pill-wrap {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.pill {{ padding: 2px 8px; border-radius: 6px; font-size: 12px; font-family: ui-monospace, Consolas, monospace; }}
.pill-pos {{ background: rgba(63,185,80,0.16); color: var(--ok); }}
.pill-neg {{ background: rgba(248,81,73,0.16); color: var(--danger); }}
.pill-inv {{ background: var(--panel-alt); color: var(--text); border: 1px solid var(--border); }}
.stack {{ display: grid; gap: 16px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }}
th {{ color: var(--muted); font-weight: 600; background: var(--panel-alt); }}
.num {{ text-align: right; font-family: ui-monospace, Consolas, monospace; }}
.mono {{ font-family: ui-monospace, Consolas, monospace; }}
.muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="title-group">
      <h1>DST-Buddy 只读状态面板 <span class="badge badge-ro">只读 · Read-Only</span></h1>
      <div class="sub">世界: <span id="world-label" class="mono">{_esc(world_id or '未检测到')}</span> · 更新于 <span id="updated-utc" class="mono">{_esc(status.get('generated_utc') or '-')}</span></div>
    </div>
    <div class="controls">
      <select id="world-select" aria-label="选择世界">{''.join(world_options)}</select>
      <button id="refresh-btn" type="button">立即刷新</button>
      <span id="refresh-state" class="muted" style="font-size:12px;">每 5 秒自动刷新</span>
    </div>
  </header>

  {warnings_html}

  <div class="grid">
    <section class="card">
      <div class="card-head">
        <div>
          <h2>备冬就绪概览 (Day 1–20)</h2>
          <div class="sub">当前游戏日 / 季节: <strong id="pwr-day-season">{_esc(pwr_day_season)}</strong> · 阶段: <span id="pwr-phase">{_esc(pwr_phase)}</span></div>
        </div>
        <span id="pwr-summary-badge" class="badge {pwr_summary_cls}">{_esc(pwr_summary_label)}</span>
      </div>
      <table>
        <thead><tr><th>备冬项目</th><th>状态</th><th class="num">数量 / 目标</th></tr></thead>
        <tbody id="pwr-body">{pwr_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>模型 SLA 健康摘要</h2>
          <div class="sub">按槽位只读审计 · 成功率与 P95 延迟</div>
        </div>
        <span id="sla-overall-badge" class="badge {sla_overall_cls}">{_esc(sla_overall_badge)}</span>
      </div>
      <table>
        <thead><tr><th>槽位</th><th>健康状态</th><th class="num">成功率</th><th class="num">P95(ms)</th><th class="num">调用</th><th>建议模式</th></tr></thead>
        <tbody id="sla-body">{sla_rows}</tbody>
      </table>
    </section>
  </div>

  <div id="buddies-grid" class="grid">
    {buddies_html}
  </div>

  <div class="stack">
    <section class="card">
      <h2>卡点与暂缓项</h2>
      <ul id="blockers-list" class="blocker-list">
        {blockers_html}
      </ul>
    </section>

    <section class="card">
      <h2>最近已核实回执</h2>
      <table>
        <thead><tr><th>UTC</th><th>伙伴</th><th>动作</th><th>状态</th><th>摘要</th></tr></thead>
        <tbody id="receipts-body">{receipts_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>按模型 / 槽位调用统计 <span id="metrics-total" class="muted" style="font-size:13px;">(总计 {_esc(mm.get('total_calls', 0))} 次)</span></h2>
      <table>
        <thead><tr><th>维度</th><th class="num">调用</th><th class="num">成功</th><th class="num">失败</th><th class="num">续聊</th><th class="num">均值(ms)</th><th class="num">P95(ms)</th><th>Token</th></tr></thead>
        <tbody id="metrics-body">{metrics_rows}</tbody>
      </table>
    </section>
  </div>
</div>

<script>
(function() {{
  function el(tag, cls, text) {{
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }}
  function clear(node) {{
    while (node.firstChild) node.removeChild(node.firstChild);
  }}
  function fmtVital(v, c, m) {{
    var cv = v && v[c] !== undefined ? v[c] : null;
    var mv = v && v[m] !== undefined ? v[m] : null;
    if (cv === null && mv === null) return "-";
    return mv === null ? String(cv) : String(cv) + "/" + String(mv);
  }}
  function pct(cur, mx) {{
    if (typeof cur === "number" && typeof mx === "number" && mx > 0) {{
      return Math.max(0, Math.min(100, Math.round((cur / mx) * 100)));
    }}
    return 0;
  }}
  function fmtClaim(b) {{
    var be = b.backend || {{}};
    var cl = b.claim || {{}};
    var bt = be.type || "unknown";
    var bm = be.model || "default";
    var bs = be.session_mode || "persistent";
    if (cl.claimed) {{
      var p = cl.provider || "external";
      if (cl.mode === "external_window") {{
        var r = cl.remaining_sec !== null && cl.remaining_sec !== undefined ? " " + cl.remaining_sec + "s" : "";
        return "外接接管:" + p + r + " (默认:" + bt + "/" + bm + ")";
      }}
      return "邮箱接管:" + p;
    }}
    return "默认CLI:" + bt + "/" + bm + " (" + bs + ")";
  }}
  function buildVitalRow(label, v, c, m, fillCls) {{
    var row = el("div", "vital-row");
    row.appendChild(el("span", "", label));
    var bar = el("div", "bar");
    var fill = el("div", "fill " + fillCls);
    fill.style.width = pct(v && v[c], v && v[m]) + "%";
    bar.appendChild(fill);
    row.appendChild(bar);
    row.appendChild(el("span", "mono", fmtVital(v, c, m)));
    return row;
  }}
  function renderStatus(data) {{
    document.getElementById("world-label").textContent = data.world_id || "未检测到";
    document.getElementById("updated-utc").textContent = data.generated_utc || "-";

    var sel = document.getElementById("world-select");
    var curVal = sel.value;
    clear(sel);
    var defOpt = el("option", "", "自动选择最新世界");
    defOpt.value = "";
    sel.appendChild(defOpt);
    (data.available_worlds || []).forEach(function(w) {{
      var o = el("option", "", String(w.world) + " (" + String(w.events || 0) + ")");
      o.value = w.world;
      if ((curVal && w.world === curVal) || (!curVal && w.world === data.world_id)) o.selected = true;
      sel.appendChild(o);
    }});

    var wbox = document.getElementById("warnings-box");
    clear(wbox);
    if (data.warnings && data.warnings.length) {{
      wbox.className = "warnings";
      wbox.appendChild(el("strong", "", "提示："));
      var ul = el("ul");
      data.warnings.forEach(function(w) {{ ul.appendChild(el("li", "", w)); }});
      wbox.appendChild(ul);
    }} else {{
      wbox.className = "warnings hidden";
    }}

    var grid = document.getElementById("buddies-grid");
    clear(grid);
    var buddies = data.buddies || {{}};
    var slots = Object.keys(buddies);
    if (!slots.length) {{
      var empty = el("section", "card");
      empty.appendChild(el("p", "muted", "暂无伙伴观测数据。"));
      grid.appendChild(empty);
    }} else {{
      slots.forEach(function(slot) {{
        var b = buddies[slot];
        var card = el("section", "card buddy-card");
        var head = el("div", "card-head");
        var left = el("div");
        var h3 = el("h3", "", (b.name || slot) + " ");
        h3.appendChild(el("span", "mono muted", "(" + slot + ")"));
        if (b.vitals && b.vitals.dead === true) {{
          h3.appendChild(document.createTextNode(" "));
          h3.appendChild(el("span", "badge badge-danger", "已阵亡"));
        }}
        left.appendChild(h3);
        left.appendChild(el("div", "sub", (b.prefab || "-") + " · " + (b.role || "-")));
        head.appendChild(left);
        head.appendChild(el("span", "badge " + (b.claim && b.claim.claimed ? "badge-claim" : "badge-cli"), fmtClaim(b)));
        card.appendChild(head);

        var vit = el("div", "vitals");
        vit.appendChild(buildVitalRow("生命", b.vitals, "health", "health_max", "fill-hp"));
        vit.appendChild(buildVitalRow("饱食", b.vitals, "hunger", "hunger_max", "fill-hu"));
        vit.appendChild(buildVitalRow("理智", b.vitals, "sanity", "sanity_max", "fill-sa"));
        card.appendChild(vit);

        var meta = el("div", "meta-line");
        var tStr = (b.vitals && b.vitals.temperature !== undefined) ? String(b.vitals.temperature) + "°C" : "-";
        var pStr = b.position ? "(" + b.position.x + ", " + b.position.z + ")" : "-";
        meta.appendChild(el("span", "", "体温: " + tStr));
        meta.appendChild(el("span", "mono", "坐标: " + pStr));
        meta.appendChild(el("span", "", "连续空搜: " + String(b.empty_search_streak || 0) + " (峰值 " + String(b.max_empty_search_streak || 0) + ")"));
        card.appendChild(meta);

        var gblk = el("div", "section-block");
        gblk.appendChild(el("div", "label", "当前目标"));
        var gul = el("ul", "goals-list");
        if (b.active_goals && b.active_goals.length) {{
          b.active_goals.slice(0, 5).forEach(function(g) {{ gul.appendChild(el("li", "", g)); }});
        }} else if (b.tasks && b.tasks.length) {{
          gul.appendChild(el("li", "muted", "近期完成: " + (b.tasks[b.tasks.length - 1].summary || "-")));
        }} else {{
          gul.appendChild(el("li", "muted", "空闲 / 暂无活跃目标"));
        }}
        gblk.appendChild(gul);
        card.appendChild(gblk);

        var dblk = el("div", "section-block");
        dblk.appendChild(el("div", "label", "库存变化"));
        var dwrap = el("div", "pill-wrap");
        var dk = Object.keys(b.inventory_deltas || {{}});
        if (dk.length) {{
          dk.slice(0, 12).forEach(function(k) {{
            var d = b.inventory_deltas[k];
            dwrap.appendChild(el("span", "pill " + (d > 0 ? "pill-pos" : "pill-neg"), (d > 0 ? "+" : "") + d + " " + k));
          }});
        }} else {{
          dwrap.appendChild(el("span", "muted", "无变化"));
        }}
        dblk.appendChild(dwrap);
        card.appendChild(dblk);

        var iblk = el("div", "section-block");
        iblk.appendChild(el("div", "label", "当前背包"));
        var iwrap = el("div", "pill-wrap");
        var ik = Object.keys(b.inventory || {{}}).sort();
        if (ik.length) {{
          ik.forEach(function(k) {{
            iwrap.appendChild(el("span", "pill pill-inv", k + " ×" + b.inventory[k]));
          }});
        }} else {{
          iwrap.appendChild(el("span", "muted", "空 / 暂无观测"));
        }}
        iblk.appendChild(iwrap);
        card.appendChild(iblk);

        grid.appendChild(card);
      }});
    }}

    var blist = document.getElementById("blockers-list");
    clear(blist);
    if (data.blockers && data.blockers.length) {{
      data.blockers.forEach(function(blk) {{
        var li = el("li", "blocker-item");
        li.appendChild(el("span", "mono muted", (blk.utc || "-") + " "));
        li.appendChild(el("span", "badge badge-warn", blk.kind || "blocker"));
        li.appendChild(document.createTextNode(" "));
        li.appendChild(el("strong", "", blk.actor_name || blk.actor || "-"));
        li.appendChild(document.createTextNode(": " + (blk.summary || blk.reason || "-")));
        blist.appendChild(li);
      }});
    }} else {{
      blist.appendChild(el("li", "muted", "当前无失败或暂缓卡点。"));
    }}

    var rbody = document.getElementById("receipts-body");
    clear(rbody);
    if (data.recent_receipts && data.recent_receipts.length) {{
      data.recent_receipts.forEach(function(r) {{
        var tr = el("tr");
        tr.appendChild(el("td", "mono muted", r.utc || "-"));
        tr.appendChild(el("td", "", (r.actor_name || r.actor || "-") + " (" + (r.actor || "-") + ")"));
        tr.appendChild(el("td", "mono", r.op || "-"));
        var stTd = el("td");
        stTd.appendChild(el("span", "badge " + (r.ok ? "badge-ok" : "badge-danger"), r.status || "-"));
        tr.appendChild(stTd);
        tr.appendChild(el("td", "", r.summary || "-"));
        rbody.appendChild(tr);
      }});
    }} else {{
      var tr = el("tr");
      var td = el("td", "muted", "暂无回执记录。");
      td.colSpan = 5;
      tr.appendChild(td);
      rbody.appendChild(tr);
    }}

    var mm = data.model_metrics || {{}};
    document.getElementById("metrics-total").textContent = "(总计 " + String(mm.total_calls || 0) + " 次)";
    var mbody = document.getElementById("metrics-body");
    clear(mbody);
    var mCount = 0;
    [["槽位", mm.by_slot || {{}}], ["模型", mm.by_model || {{}}]].forEach(function(pair) {{
      var label = pair[0], sec = pair[1];
      Object.keys(sec).forEach(function(k) {{
        mCount += 1;
        var st = sec[k];
        var tr = el("tr");
        tr.appendChild(el("td", "", label + ": " + k));
        tr.appendChild(el("td", "num", st.calls || 0));
        tr.appendChild(el("td", "num", st.ok || 0));
        tr.appendChild(el("td", "num", st.failed || 0));
        tr.appendChild(el("td", "num", st.resumed || 0));
        tr.appendChild(el("td", "num", st.avg_ms || 0));
        tr.appendChild(el("td", "num", st.p95_ms || 0));
        var toks = st.tokens || {{}};
        var tkeys = Object.keys(toks);
        tr.appendChild(el("td", "mono muted", tkeys.length ? tkeys.map(function(tk) {{ return tk + ":" + toks[tk]; }}).join(", ") : "-"));
        mbody.appendChild(tr);
      }});
    }});
    if (!mCount) {{
      var tr2 = el("tr");
      var td2 = el("td", "muted", "暂无模型调用记录。");
      td2.colSpan = 8;
      tr2.appendChild(td2);
      mbody.appendChild(tr2);
    }}

    var pwr = data.pre_winter_readiness || {{}};
    document.getElementById("pwr-day-season").textContent = pwr.day_season_display || "未知";
    document.getElementById("pwr-phase").textContent = pwr.phase_hint || "未知";
    var pwrBadge = document.getElementById("pwr-summary-badge");
    pwrBadge.textContent = pwr.summary_label || "未知";
    pwrBadge.className = "badge " + (pwr.summary_badge === "ready" ? "badge-ok" : (pwr.summary_badge === "in_progress" ? "badge-warn" : "badge-cli"));
    var pbody = document.getElementById("pwr-body");
    clear(pbody);
    if (pwr.items && pwr.items.length) {{
      pwr.items.forEach(function(item) {{
        var trp = el("tr");
        trp.appendChild(el("td", "", item.label || item.key || "-"));
        var stTd = el("td");
        var stCls = item.status === "ready" ? "badge-ok" : (item.status === "partial" ? "badge-warn" : (item.status === "missing" ? "badge-danger" : "badge-cli"));
        stTd.appendChild(el("span", "badge " + stCls, item.status_label || "未知"));
        trp.appendChild(stTd);
        var cntS = (typeof item.count === "number") ? (String(item.count) + "/" + String(item.target || 1)) : "未知";
        trp.appendChild(el("td", "num", cntS));
        pbody.appendChild(trp);
      }});
    }} else {{
      var trpE = el("tr");
      var tdpE = el("td", "muted", "暂无世界备冬遥测（未知）。");
      tdpE.colSpan = 3;
      trpE.appendChild(tdpE);
      pbody.appendChild(trpE);
    }}

    var sla = data.model_sla || {{}};
    var slaBadge = document.getElementById("sla-overall-badge");
    slaBadge.textContent = sla.overall_badge || "未知";
    slaBadge.className = "badge " + (sla.overall_health === "healthy" ? "badge-ok" : (sla.severity === "critical" ? "badge-danger" : (sla.overall_health === "degraded" ? "badge-warn" : "badge-cli")));
    var sbody = document.getElementById("sla-body");
    clear(sbody);
    var sSlots = Object.keys(sla.by_slot || {{}});
    if (sSlots.length) {{
      sSlots.forEach(function(sk) {{
        var st = sla.by_slot[sk];
        var trs = el("tr");
        trs.appendChild(el("td", "mono", sk));
        var bTd = el("td");
        var bCls = st.health === "healthy" ? "badge-ok" : (st.severity === "critical" ? "badge-danger" : "badge-warn");
        bTd.appendChild(el("span", "badge " + bCls, st.badge || "未知"));
        trs.appendChild(bTd);
        var rateTxt = (typeof st.success_rate_pct === "number") ? st.success_rate_pct.toFixed(1) + "%" : "-";
        trs.appendChild(el("td", "num", rateTxt));
        trs.appendChild(el("td", "num", st.p95_ms || 0));
        trs.appendChild(el("td", "num", st.calls || 0));
        trs.appendChild(el("td", "mono muted", st.recommended_mode || "normal"));
        sbody.appendChild(trs);
      }});
    }} else {{
      var trsE = el("tr");
      var tdsE = el("td", "muted", "暂无模型调用日志，SLA 健康状态：未知。");
      tdsE.colSpan = 6;
      trsE.appendChild(tdsE);
      sbody.appendChild(trsE);
    }}
  }}

  function refreshStatus() {{
    var sel = document.getElementById("world-select");
    var q = sel && sel.value ? "?world=" + encodeURIComponent(sel.value) : "";
    var state = document.getElementById("refresh-state");
    state.textContent = "刷新中...";
    fetch("/api/status" + q, {{ cache: "no-store" }})
      .then(function(resp) {{ return resp.json(); }})
      .then(function(data) {{
        renderStatus(data);
        state.textContent = "每 5 秒自动刷新";
      }})
      .catch(function() {{
        state.textContent = "刷新失败，稍后重试";
      }});
  }}

  document.getElementById("refresh-btn").addEventListener("click", refreshStatus);
  document.getElementById("world-select").addEventListener("change", refreshStatus);
  setInterval(refreshStatus, 5000);
}})();
</script>
</body>
</html>
"""


def _normalize_loopback_host(host: str) -> str:
    raw = (host or "").strip().lower()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if raw not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing to bind read-only status dashboard to non-loopback host {host!r}; "
            f"allowed hosts: {', '.join(sorted(LOOPBACK_HOSTS))}"
        )
    return raw


class _LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class _LoopbackIPv6HTTPServer(_LoopbackHTTPServer):
    address_family = socket.AF_INET6


def create_server(
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    *,
    runtime_dir: Path | None = None,
    world_id: str | None = None,
) -> ThreadingHTTPServer:
    """Create a strictly read-only, loopback-only HTTP server for the status dashboard."""
    bind_host = _normalize_loopback_host(host)
    if not isinstance(port, int) or port < 0 or port > 65535:
        raise ValueError(f"Invalid port: {port!r}")

    server_cls = _LoopbackIPv6HTTPServer if bind_host == "::1" else _LoopbackHTTPServer
    configured_runtime = Path(runtime_dir) if runtime_dir is not None else None
    default_world = world_id

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_bytes(self, status_code: int, content_type: str, payload: bytes) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def _send_json(self, status_code: int, obj: Any) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status_code, "application/json; charset=utf-8", data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query, keep_blank_values=False)

            if path == "/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "readonly": True})
                return

            req_world = (qs.get("world") or [None])[0] or default_world
            raw_limit = (qs.get("limit") or [None])[0]
            req_limit = 12
            if raw_limit is not None:
                try:
                    req_limit = max(1, min(100, int(raw_limit)))
                except ValueError:
                    req_limit = 12

            if path == "/api/status":
                snap = collect_status(
                    runtime_dir=configured_runtime,
                    world_id=req_world,
                    recent_limit=req_limit,
                )
                self._send_json(HTTPStatus.OK, snap)
                return

            if path == "/":
                snap = collect_status(
                    runtime_dir=configured_runtime,
                    world_id=req_world,
                    recent_limit=req_limit,
                )
                body = render_html(snap).encode("utf-8")
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", body)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def do_POST(self) -> None:
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "readonly_get_only"})

        def do_PUT(self) -> None:
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "readonly_get_only"})

        def do_DELETE(self) -> None:
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "readonly_get_only"})

    return server_cls((bind_host, port), DashboardHandler)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="DST-Buddy read-only live status inspector & HTTP dashboard")
    parser.add_argument("--runtime", type=Path, default=None, help="Runtime directory (default: DST_BUDDY_HOME or LOCALAPPDATA/Fern-DST-Team)")
    parser.add_argument("--world", default=None, help="Filter by world_id (default: latest non-unassigned world)")
    parser.add_argument("--limit", type=int, default=12, help="Max recent receipts/blockers to include")
    parser.add_argument("--json", action="store_true", help="Print JSON status snapshot and exit")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown status snapshot and exit (default)")
    parser.add_argument("--once", action="store_true", help="Collect and print a single read-only status snapshot and exit")
    parser.add_argument("--serve", action="store_true", help="Start read-only loopback HTTP dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host for --serve (127.0.0.1, localhost, or ::1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port for --serve (default: {DEFAULT_PORT})")
    args = parser.parse_args(argv)

    if args.serve:
        server = create_server(args.host, args.port, runtime_dir=args.runtime, world_id=args.world)
        bound_host, bound_port = server.server_address[:2]
        display_host = f"[{bound_host}]" if ":" in str(bound_host) else str(bound_host)
        print(f"DST-Buddy 只读状态面板已启动: http://{display_host}:{bound_port}/ (Ctrl+C 退出)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    status = collect_status(runtime_dir=args.runtime, world_id=args.world, recent_limit=args.limit)
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
