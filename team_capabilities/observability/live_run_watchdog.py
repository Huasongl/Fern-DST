"""Strictly read-only live run watchdog for 2-to-4 buddy DST survival runs.

Inspects any active or completed ``decisions.sqlite3`` (opened strictly in
SQLite ``?mode=ro`` URI mode with ``timeout=2.0``) and sibling
``model_calls.jsonl`` without ever writing to disk, modifying databases, or
touching any running process.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import argparse
from collections import Counter, defaultdict
import datetime
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any
from urllib.parse import quote

HERE = PROJECT_ROOT
DEFAULT_RUNTIME_DIR = Path(
    os.environ.get("DST_BUDDY_HOME")
    or (Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Fern-DST-Team")
)
DEFAULT_DB_PATH = DEFAULT_RUNTIME_DIR / "decision_history" / "decisions.sqlite3"

DEFAULT_SLOT_NAMES: dict[str, str] = {
    "buddy1": "肥鱼",
    "buddy2": "小克",
    "buddy3": "阿吉",
    "buddy4": "小妮",
}

PERMANENT_STRUCTURES: tuple[str, ...] = (
    "firepit",
    "researchlab",
    "researchlab2",
    "cookpot",
    "treasurechest",
    "meatrack",
    "birdcage",
    "tent",
)
PERMANENT_STRUCTURE_SET = frozenset(PERMANENT_STRUCTURES) | frozenset(
    {
        "coldfirepit",
        "dragonflychest",
        "researchlab3",
        "researchlab4",
        "lightning_rod",
        "firesuppressor",
        "icebox",
        "siestahut",
    }
)
WARM_HAT_PREFABS = frozenset({"winterhat", "beefalohat", "earmuffshat", "catcoonhat", "walrushat"})
TRANSPLANT_ITEM_PREFABS = frozenset(
    {
        "dug_grass",
        "dug_sapling",
        "dug_sapling_moon",
        "dug_berrybush",
        "dug_berrybush2",
        "dug_berrybush_juicy",
    }
)
TRANSPLANT_TARGET_PREFABS = TRANSPLANT_ITEM_PREFABS | frozenset(
    {"grass", "sapling", "sapling_moon", "berrybush", "berrybush2", "berrybush_juicy"}
)
PLANT_ONLY_FOODS = frozenset(
    {
        "berries",
        "berries_cooked",
        "berries_juicy",
        "berries_juicy_cooked",
        "carrot",
        "carrot_cooked",
        "seeds",
        "seeds_cooked",
        "acorn_cooked",
        "red_cap",
        "green_cap",
        "blue_cap",
        "butterflywings",
        "petals",
        "kelp",
        "corn",
        "pumpkin",
        "eggplant",
        "watermelon",
        "dragonfruit",
        "ratatouille",
        "jammypreserves",
    }
)
MEAT_FOODS = frozenset(
    {
        "meat",
        "cookedmeat",
        "meat_dried",
        "smallmeat",
        "cookedsmallmeat",
        "smallmeat_dried",
        "monstermeat",
        "cookedmonstermeat",
        "monstermeat_dried",
        "drumstick",
        "drumstick_cooked",
        "froglegs",
        "froglegs_cooked",
        "fish",
        "fish_cooked",
        "fishmeat",
        "fishmeat_cooked",
        "fishmeat_small",
        "fishmeat_small_cooked",
        "bird_egg",
        "bird_egg_cooked",
        "tallbirdegg",
        "tallbirdegg_cooked",
        "meatballs",
        "bonestew",
        "baconeggs",
        "honeyham",
        "honeynuggets",
        "kabobs",
        "turkeydinner",
        "perogies",
        "frogglebunwich",
        "surfnturf",
        "seafoodgumbo",
    }
)

EMPTY_SEARCH_REASONS = frozenset(
    {
        "search_budget_exhausted",
        "not_found",
        "frontier_exhausted",
        "no_safe_frontier",
        "no_target",
        "search_exhausted",
    }
)
EMPTY_SEARCH_LEG_REASONS = frozenset({"search_leg_arrived", "search_leg_timeout"})
GAIN_RESET_OPS = frozenset({"collect", "work", "eat", "farm_plot", "harvest_meal"})
DONE_TASK_STATUSES = frozenset({"done", "completed", "cancelled", "canceled"})
BLOCKED_TASK_STATUSES = frozenset({"blocked", "failed", "deferred"})

SEVERITY_RANK: dict[str, int] = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "INFO": 1,
}

SEASON_ZH: dict[str, str] = {
    "autumn": "秋季",
    "winter": "冬季",
    "spring": "春季",
    "summer": "夏季",
}
PHASE_ZH: dict[str, str] = {
    "day": "白天",
    "dusk": "黄昏",
    "night": "夜晚",
}

_SLOT_RE = re.compile(r"^buddy[1-9]\d*$")
_SECRET_RE = re.compile(
    r"(?:"
    r"sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{6,}"
    r"|gh[pousr]_[A-Za-z0-9_]{6,}"
    r"|github_pat_[A-Za-z0-9_]{8,}"
    r"|AIza[0-9A-Za-z_-]{8,}"
    r"|AKIA[0-9A-Z]{10,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{6,}"
    r"|(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|token)\s*[:=]\s*['\"]?[^\s'\",;)}\]]+['\"]?"
    r")",
    re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _parse_iso(raw: Any) -> datetime.datetime | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except (ValueError, TypeError, OverflowError):
        return None


def _scrub(value: Any, *, max_len: int = 120) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _SECRET_RE.sub("[REDACTED]", value)
    cleaned = "".join(ch for ch in cleaned.strip() if ord(ch) >= 32)
    return cleaned[:max_len]


def _as_num(value: Any, *, digits: int = 2) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return round(float(value), digits)
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _loads_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _extract_pos(raw: Any) -> dict[str, float] | None:
    if isinstance(raw, dict):
        x = _as_num(raw.get("x"), digits=2)
        z = _as_num(raw.get("z"), digits=2)
        if x is not None and z is not None:
            return {"x": x, "z": z}
        if isinstance(raw.get("position"), dict):
            return _extract_pos(raw.get("position"))
    elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
        x = _as_num(raw[0], digits=2)
        z = _as_num(raw[1], digits=2)
        if x is not None and z is not None:
            return {"x": x, "z": z}
    return None


def _dist(p1: dict[str, float], p2: dict[str, float]) -> float:
    return math.hypot(p1["x"] - p2["x"], p1["z"] - p2["z"])


def _extract_prefab_counts(raw: Any) -> dict[str, int] | None:
    if raw is None:
        return None
    if raw == []:
        return {}
    if isinstance(raw, dict):
        out: dict[str, int] = {}
        for k, v in raw.items():
            key = _scrub(str(k), max_len=64).lower()
            if not key:
                continue
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                out[key] = out.get(key, 0) + v
            elif isinstance(v, float) and math.isfinite(v) and v >= 0 and v.is_integer():
                out[key] = out.get(key, 0) + int(v)
            elif isinstance(v, str):
                item_key = _scrub(v, max_len=64).lower()
                if item_key:
                    out[item_key] = out.get(item_key, 0) + 1
            elif isinstance(v, dict):
                item_key = _scrub(v.get("prefab") or v.get("item") or "", max_len=64).lower()
                cnt = _as_int(v.get("count"))
                if item_key:
                    out[item_key] = out.get(item_key, 0) + (cnt if cnt and cnt > 0 else 1)
        return out
    if isinstance(raw, list):
        out = {}
        for item in raw:
            if isinstance(item, str):
                key = _scrub(item, max_len=64).lower()
                if key:
                    out[key] = out.get(key, 0) + 1
            elif isinstance(item, dict):
                if isinstance(item.get("items"), (dict, list)):
                    nested = _extract_prefab_counts(item.get("items")) or {}
                    for nk, nv in nested.items():
                        out[nk] = out.get(nk, 0) + nv
                else:
                    key = _scrub(item.get("prefab") or item.get("item") or item.get("recipe_id") or "", max_len=64).lower()
                    cnt = _as_int(item.get("count"))
                    if key:
                        out[key] = out.get(key, 0) + (cnt if cnt and cnt > 0 else 1)
        return out
    return None


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil(pct * len(sorted_vals))) - 1))
    return round(sorted_vals[idx], 1)


def _slot_sort_key(slot: str) -> tuple[int, str]:
    m = re.match(r"^buddy(\d+)$", slot)
    if m:
        return (int(m.group(1)), slot)
    return (999, slot)


def _load_optional_slot_names(db_path: Path) -> dict[str, str]:
    """Read-only lookup of slot display names from sibling team_config.json if present."""
    names = dict(DEFAULT_SLOT_NAMES)
    candidates = [
        db_path.parent.parent / "team_config.json",
        db_path.parent / "team_config.json",
    ]
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            if cand.stat().st_size > 512_000:
                continue
            obj = json.loads(cand.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        buddies = obj.get("buddies") if isinstance(obj, dict) else None
        if isinstance(buddies, dict):
            for slot, entry in buddies.items():
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip():
                    names[str(slot)] = _scrub(entry["name"], max_len=48)
        break
    return names


def open_sqlite_readonly(db_path: Path, *, timeout: float = 2.0) -> sqlite3.Connection:
    """Open SQLite strictly in read-only URI mode (never creates or writes)."""
    target = Path(db_path)
    if not target.is_file():
        raise FileNotFoundError(f"SQLite database not found: {target}")
    resolved = target.resolve()
    quoted = quote(resolved.as_posix(), safe="/:")
    uri = f"file:{quoted}?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=max(0.1, float(timeout)))


def _aggregate_model_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_provider_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_provider: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        provider = _scrub(str(rec.get("backend") or rec.get("provider") or "unknown"), max_len=48).lower() or "unknown"
        model = _scrub(str(rec.get("model") or "default"), max_len=80) or "default"
        by_provider[provider].append(rec)
        by_provider_model[f"{provider}:{model}"].append(rec)

    def _summarize_group(grouped: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for key, items in sorted(grouped.items()):
            total = len(items)
            ok_n = sum(1 for x in items if x.get("ok") is True)
            fail_n = total - ok_n
            lats: list[float] = []
            errs: Counter[str] = Counter()
            for x in items:
                raw_lat = x.get("latency_ms")
                if raw_lat is None and isinstance(x.get("latency_s"), (int, float)):
                    raw_lat = float(x["latency_s"]) * 1000.0
                lat = _as_num(raw_lat, digits=1)
                if lat is not None and lat >= 0.0:
                    lats.append(lat)
                if x.get("ok") is not True:
                    err = _scrub(str(x.get("error_type") or x.get("error") or x.get("status_code") or "unknown_error"), max_len=64)
                    errs[err or "unknown_error"] += 1
            lats.sort()
            p50_ms = _percentile(lats, 0.50)
            p95_ms = _percentile(lats, 0.95)
            avg_ms = round(sum(lats) / len(lats), 1) if lats else 0.0
            provider_part, _, model_part = key.partition(":")
            out[key] = {
                "provider": provider_part,
                "model": model_part or None,
                "total_calls": total,
                "ok_calls": ok_n,
                "failed_calls": fail_n,
                "success_rate": round(ok_n / total, 4) if total else 0.0,
                "failure_rate": round(fail_n / total, 4) if total else 0.0,
                "avg_latency_ms": avg_ms,
                "p50_latency_ms": p50_ms,
                "p95_latency_ms": p95_ms,
                "p50_latency_s": round(p50_ms / 1000.0, 2),
                "p95_latency_s": round(p95_ms / 1000.0, 2),
                "top_errors": [{"error": e, "count": c} for e, c in errs.most_common(5)],
            }
        return out

    return {
        "total_calls": len(records),
        "by_provider_model": _summarize_group(by_provider_model),
        "by_provider": _summarize_group(by_provider),
    }


def analyze_model_log(
    log_path: Path,
    *,
    window_start: datetime.datetime | None = None,
    window_end: datetime.datetime | None = None,
    world_id: str | None = None,
    window_padding_sec: float = 60.0,
) -> dict[str, Any]:
    """Read-only analysis of ``model_calls.jsonl`` (run window + overall)."""
    target = Path(log_path)
    empty_bucket = _aggregate_model_records([])
    if not target.is_file():
        return {
            "path": str(target),
            "file_exists": False,
            "valid_lines": 0,
            "malformed_lines": 0,
            "window_filtered": False,
            "run_window": empty_bucket,
            "overall": empty_bucket,
        }

    all_records: list[dict[str, Any]] = []
    window_records: list[dict[str, Any]] = []
    malformed = 0

    pad = datetime.timedelta(seconds=max(0.0, float(window_padding_sec)))
    has_window = window_start is not None and window_end is not None
    w_start = (window_start - pad) if has_window else None
    w_end = (window_end + pad) if has_window else None

    try:
        with target.open("r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    malformed += 1
                    continue
                if not isinstance(obj, dict):
                    malformed += 1
                    continue
                all_records.append(obj)

                if has_window:
                    ts = _parse_iso(obj.get("utc") or obj.get("timestamp_utc") or obj.get("ts"))
                    if ts is not None and w_start is not None and w_end is not None:
                        if w_start <= ts <= w_end:
                            window_records.append(obj)
                    elif world_id and isinstance(obj.get("world_id"), str) and obj["world_id"].lower() == world_id.lower():
                        window_records.append(obj)
                elif world_id and isinstance(obj.get("world_id"), str) and obj["world_id"].lower() == world_id.lower():
                    window_records.append(obj)
    except OSError:
        return {
            "path": str(target),
            "file_exists": True,
            "valid_lines": 0,
            "malformed_lines": malformed,
            "window_filtered": has_window,
            "run_window": empty_bucket,
            "overall": empty_bucket,
            "read_error": True,
        }

    return {
        "path": str(target),
        "file_exists": True,
        "valid_lines": len(all_records),
        "malformed_lines": malformed,
        "window_filtered": has_window,
        "run_window": _aggregate_model_records(window_records),
        "overall": _aggregate_model_records(all_records),
    }


def _extract_world_meta(detail: dict[str, Any]) -> tuple[int | None, str | None, str | None]:
    world_obj = detail.get("world") if isinstance(detail.get("world"), dict) else {}
    raw_day = detail.get("day")
    if raw_day is None:
        raw_day = world_obj.get("day")
    if raw_day is None:
        raw_day = detail.get("cycles") if "cycles" in detail else world_obj.get("cycles")
    day = _as_int(raw_day)
    if day is not None and day < 1:
        day = None

    raw_season = detail.get("season") if detail.get("season") is not None else world_obj.get("season")
    season = _scrub(raw_season, max_len=32).lower() if isinstance(raw_season, str) else ""

    raw_phase = (
        detail.get("phase")
        if detail.get("phase") is not None
        else (world_obj.get("phase") if world_obj.get("phase") is not None else detail.get("day_phase"))
    )
    phase = _scrub(raw_phase, max_len=32).lower() if isinstance(raw_phase, str) else ""
    return day, (season or None), (phase or None)


def _extract_buildings_and_traps(detail: dict[str, Any]) -> tuple[dict[str, int], dict[str, int]]:
    places = detail.get("places") if isinstance(detail.get("places"), dict) else {}
    camp = detail.get("camp") if isinstance(detail.get("camp"), dict) else {}
    buildings: dict[str, int] = {}
    for src in (
        detail.get("buildings"),
        detail.get("structures"),
        places.get("buildings"),
        camp.get("buildings"),
    ):
        parsed = _extract_prefab_counts(src)
        if parsed:
            for k, v in parsed.items():
                buildings[k] = max(buildings.get(k, 0), v)
    traps = _extract_prefab_counts(detail.get("traps")) or {}
    for k, v in traps.items():
        buildings[k] = max(buildings.get(k, 0), v)
    return buildings, traps


def _extract_containers(detail: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in ("containers", "storage"):
        if key not in detail:
            continue
        parsed = _extract_prefab_counts(detail.get(key))
        if parsed:
            for k, v in parsed.items():
                out[k] = max(out.get(k, 0), v)
    return out


def _is_empty_search_reason(reason: str) -> bool:
    r = reason.lower()
    if r in EMPTY_SEARCH_REASONS:
        return True
    return any(tok in r for tok in ("search_budget_exhausted", "not_found", "frontier_exhausted", "search_exhausted"))


def _reason_from_detail(detail: dict[str, Any]) -> str:
    for key in ("blocked_reason", "reason", "error", "error_type"):
        val = detail.get(key)
        if isinstance(val, str) and val.strip():
            return _scrub(val, max_len=80)
    return ""


def diagnose_bottlenecks(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate ranked actionable bottleneck diagnostics from a watchdog report."""
    findings: list[dict[str, Any]] = []

    def add(severity: str, code: str, target: str, message: str, evidence: dict[str, Any] | None = None) -> None:
        findings.append(
            {
                "severity": severity,
                "code": code,
                "target": target,
                "message": message,
                "evidence": evidence or {},
            }
        )

    world = report.get("world") or {}
    buddies: dict[str, dict[str, Any]] = report.get("buddies") or {}
    risk = report.get("survival_risk") or {}
    exec_h = report.get("execution_health") or {}
    milestones = report.get("milestones") or {}
    model_sla = report.get("model_sla") or {}

    if not report.get("db_exists"):
        add("INFO", "db_missing", "database", "未找到决策数据库 decisions.sqlite3", {"path": report.get("db_path")})
        return findings

    if world.get("event_count", 0) == 0:
        add("INFO", "no_events", "world", "当前数据库或指定世界暂无事件记录", {"world_id": world.get("world_id")})
        return findings

    deaths_by = risk.get("deaths_by_buddy") or {}
    hunger_zero_by = risk.get("hunger_zero_events_by_buddy") or {}
    starv_by = risk.get("starvation_dips_by_buddy") or {}
    freeze_by = risk.get("freezing_events_by_buddy") or {}
    min_temp_by = risk.get("min_temperature_by_buddy") or {}
    dark_by = risk.get("darkness_danger_by_buddy") or {}

    # 1. Deaths
    for slot, cnt in sorted(deaths_by.items(), key=lambda x: _slot_sort_key(x[0])):
        b = buddies.get(slot) or {}
        if cnt > 0 or b.get("dead") is True:
            eff_cnt = max(1, int(cnt))
            name = b.get("name") or slot
            add(
                "CRITICAL",
                "buddy_death",
                slot,
                f"{slot}({name}) 阵亡 {eff_cnt} 次（当前状态：{'已阵亡' if b.get('dead') else '已复活'}）",
                {"deaths": eff_cnt, "currently_dead": bool(b.get("dead"))},
            )

    # 2. Starvation & Wathgrithr carnivore issue
    wathgrithr_eat_fails = risk.get("wathgrithr_eat_failures_by_buddy") or {}
    for slot, b in sorted(buddies.items(), key=lambda x: _slot_sort_key(x[0])):
        name = b.get("name") or slot
        prefab = (b.get("prefab") or "").lower()
        hz = int(hunger_zero_by.get(slot, 0))
        sd = int(starv_by.get(slot, 0))
        if hz > 0:
            add(
                "CRITICAL",
                "starvation_zero",
                slot,
                f"{slot}({name}) 饿至 0% 达 {hz} 次（低饥饿<10 共 {sd} 次）",
                {"hunger_zero_count": hz, "starvation_dip_count": sd, "latest_hunger": b.get("hunger")},
            )
        elif sd > 0:
            add(
                "HIGH",
                "starvation_dip",
                slot,
                f"{slot}({name}) 饥饿跌破 10 达 {sd} 次（最新饥饿：{b.get('hunger')}）",
                {"starvation_dip_count": sd, "latest_hunger": b.get("hunger")},
            )

        if prefab == "wathgrithr":
            eat_fail_cnt = int(wathgrithr_eat_fails.get(slot, 0))
            inv = b.get("inventory") or {}
            has_meat = any(k.lower() in MEAT_FOODS and v > 0 for k, v in inv.items())
            has_plant = any(k.lower() in PLANT_ONLY_FOODS and v > 0 for k, v in inv.items())
            latest_h = b.get("hunger")
            low_now = isinstance(latest_h, (int, float)) and latest_h < 35
            if eat_fail_cnt > 0 or ((hz > 0 or sd > 0 or low_now) and not has_meat):
                sev = "CRITICAL" if (hz > 0 or eat_fail_cnt >= 2) else "HIGH"
                reason_bits: list[str] = []
                if eat_fail_cnt > 0:
                    reason_bits.append(f"进食受阻/失败 {eat_fail_cnt} 次")
                if has_plant and not has_meat:
                    reason_bits.append("背包仅含素食而缺肉类")
                elif not has_meat:
                    reason_bits.append("背包无肉类食物")
                detail_str = "，".join(reason_bits) or "肉食补给不足"
                add(
                    sev,
                    "wathgrithr_carnivore_starvation",
                    slot,
                    f"{slot}({name}/wathgrithr) 触发女武神纯肉食限制风险：{detail_str}，需优先补肉或肉丸",
                    {
                        "eat_failures": eat_fail_cnt,
                        "hunger_zero_count": hz,
                        "starvation_dip_count": sd,
                        "has_meat": has_meat,
                        "has_plant_food": has_plant,
                    },
                )

    # 3. Freezing / low temperature
    for slot, cnt in sorted(freeze_by.items(), key=lambda x: _slot_sort_key(x[0])):
        if cnt <= 0:
            continue
        b = buddies.get(slot) or {}
        name = b.get("name") or slot
        min_t = min_temp_by.get(slot)
        sev = "CRITICAL" if (isinstance(min_t, (int, float)) and min_t <= 0.0) or cnt >= 3 else "HIGH"
        temp_desc = f"最低 {min_t:.1f}°C" if isinstance(min_t, (int, float)) else "触发 freezing"
        add(
            sev,
            "freezing_risk",
            slot,
            f"{slot}({name}) 低温/冻伤告警 {cnt} 次（{temp_desc}）",
            {"freezing_events": cnt, "min_temperature": min_t},
        )

    # 4. Darkness danger
    for slot, cnt in sorted(dark_by.items(), key=lambda x: _slot_sort_key(x[0])):
        if cnt <= 0:
            continue
        b = buddies.get(slot) or {}
        name = b.get("name") or slot
        sev = "CRITICAL" if cnt >= 3 else "HIGH"
        add(
            sev,
            "darkness_danger",
            slot,
            f"{slot}({name}) 夜间无光源暴露 {cnt} 次（查理致死风险）",
            {"darkness_events": cnt},
        )

    # 5. Placement site failures & 0 permanent structures
    perm_total = int(milestones.get("permanent_structures_total", 0))
    reason_counts = {item["reason"]: item["count"] for item in (exec_h.get("all_blocked_reasons") or exec_h.get("top_blocked_reasons") or [])}
    no_site_cnt = sum(c for r, c in reason_counts.items() if "no_safe_placement_site" in r)
    if perm_total == 0 and no_site_cnt > 0:
        add(
            "HIGH",
            "zero_structures_placement_blocked",
            "camp",
            f"0 座永久建筑且出现 no_safe_placement_site（{no_site_cnt} 次），建家选址受阻",
            {"permanent_structures_total": perm_total, "no_safe_placement_site_count": no_site_cnt},
        )
    elif no_site_cnt >= 3:
        add(
            "MEDIUM",
            "placement_site_blocked",
            "camp",
            f"选址失败 no_safe_placement_site 累计 {no_site_cnt} 次（当前永久建筑 {perm_total} 座）",
            {"permanent_structures_total": perm_total, "no_safe_placement_site_count": no_site_cnt},
        )

    # 6. Separation & Camp Drift (>95u HIGH, >85u MEDIUM)
    max_pair = risk.get("max_pairwise_distance")
    max_pair_slots = risk.get("max_pairwise_pair")
    if isinstance(max_pair, (int, float)):
        pair_txt = " / ".join(max_pair_slots) if max_pair_slots else "队伍成员"
        if max_pair > 95.0:
            add(
                "HIGH",
                "team_separation_drift",
                "team",
                f"最大走散距离 {max_pair:.1f}u > 95u（{pair_txt}，超95u共 {risk.get('pairwise_over_95u_count', 0)} 次）",
                {"max_pairwise_distance": max_pair, "pair": max_pair_slots, "over_95u_count": risk.get("pairwise_over_95u_count", 0)},
            )
        elif max_pair > 85.0:
            add(
                "MEDIUM",
                "team_separation_warn",
                "team",
                f"队伍分散距离 {max_pair:.1f}u > 85u（{pair_txt}）",
                {"max_pairwise_distance": max_pair, "pair": max_pair_slots, "over_85u_count": risk.get("pairwise_over_85u_count", 0)},
            )

    max_camp = risk.get("max_distance_from_camp")
    if isinstance(max_camp, (int, float)):
        worst_slot = risk.get("max_camp_distance_buddy") or "buddy"
        if max_camp > 95.0:
            add(
                "HIGH",
                "camp_drift_high",
                worst_slot,
                f"最大离营距离 {max_camp:.1f}u > 95u（{worst_slot}，超95u共 {risk.get('camp_drift_over_95u_count', 0)} 次）",
                {"max_distance_from_camp": max_camp, "buddy": worst_slot, "camp_drift_over_95u_count": risk.get("camp_drift_over_95u_count", 0)},
            )
        elif max_camp > 85.0:
            add(
                "MEDIUM",
                "camp_drift_warn",
                worst_slot,
                f"离营距离 {max_camp:.1f}u > 85u（{worst_slot}，超85u共 {risk.get('camp_drift_over_85u_count', 0)} 次）",
                {"max_distance_from_camp": max_camp, "buddy": worst_slot, "camp_drift_over_85u_count": risk.get("camp_drift_over_85u_count", 0)},
            )

    # 7. Consecutive empty searches
    empty_by = exec_h.get("consecutive_empty_searches_by_buddy") or {}
    for slot, info in sorted(empty_by.items(), key=lambda x: _slot_sort_key(x[0])):
        mx = int(info.get("max", 0))
        if mx >= 5:
            add(
                "HIGH",
                "empty_search_loop",
                slot,
                f"{slot} 连续空搜达 {mx} 次（>=5，可能陷入搜索空转）",
                {"max_consecutive_empty_searches": mx, "current": info.get("current", 0)},
            )
        elif mx >= 3:
            add(
                "MEDIUM",
                "empty_search_streak",
                slot,
                f"{slot} 连续空搜达 {mx} 次（>=3）",
                {"max_consecutive_empty_searches": mx, "current": info.get("current", 0)},
            )

    # 8. Low task completion ratio
    tc = exec_h.get("task_completion") or {}
    ratio = tc.get("completion_ratio")
    terminal = int(tc.get("total_terminal", 0))
    if isinstance(ratio, (int, float)) and terminal >= 10:
        top_r = (exec_h.get("top_blocked_reasons") or [{}])[0].get("reason") or "未知"
        if ratio < 0.40:
            add(
                "HIGH",
                "low_task_completion",
                "execution",
                f"任务/动作完成率仅 {ratio * 100:.1f}%（{tc.get('completed', 0)}/{terminal}，主因：{top_r}）",
                {"completion_ratio": ratio, "total_terminal": terminal, "top_reason": top_r},
            )
        elif ratio < 0.60:
            add(
                "MEDIUM",
                "degraded_task_completion",
                "execution",
                f"任务/动作完成率偏低 {ratio * 100:.1f}%（{tc.get('completed', 0)}/{terminal}，主因：{top_r}）",
                {"completion_ratio": ratio, "total_terminal": terminal, "top_reason": top_r},
            )

    # 9. Pre-winter & Winter milestone gaps (day/season-aware)
    day = world.get("day")
    season = world.get("season")
    warmth = milestones.get("warmth_gear") or {}
    n_buddies = max(1, len(world.get("active_slots") or buddies))
    if season == "winter" or (isinstance(day, int) and day >= 14):
        missing_core = [
            k for k in ("firepit", "researchlab2", "cookpot")
            if not (milestones.get(k) or {}).get("achieved")
        ]
        if missing_core:
            sev = "CRITICAL" if season == "winter" else "HIGH"
            add(
                sev,
                "prewinter_core_missing",
                "milestones",
                f"第 {day or '?'} 天（{SEASON_ZH.get(season or '', season or '未知')}）缺少核心建筑：{', '.join(missing_core)}",
                {"day": day, "season": season, "missing": missing_core},
            )
        if int(warmth.get("heatrock_count", 0)) < n_buddies or int(warmth.get("warm_hat_count", 0)) < n_buddies:
            sev = "CRITICAL" if season == "winter" else "HIGH"
            add(
                sev,
                "warmth_gear_gap",
                "milestones",
                f"保暖装备缺口：暖石 {warmth.get('heatrock_count', 0)}/{n_buddies}，保暖帽 {warmth.get('warm_hat_count', 0)}/{n_buddies}",
                {
                    "day": day,
                    "season": season,
                    "heatrock_count": warmth.get("heatrock_count", 0),
                    "winterhat_count": warmth.get("winterhat_count", 0),
                    "warm_hat_count": warmth.get("warm_hat_count", 0),
                    "target": n_buddies,
                },
            )

    # 10. Model SLA health (prefer run_window if non-empty, else overall)
    sla_scope = "run_window"
    sla_bucket = model_sla.get("run_window") or {}
    if int(sla_bucket.get("total_calls", 0)) == 0:
        sla_scope = "overall"
        sla_bucket = model_sla.get("overall") or {}

    for prov, st in sorted((sla_bucket.get("by_provider") or {}).items()):
        calls = int(st.get("total_calls", 0))
        if calls <= 0:
            continue
        fail_rate = float(st.get("failure_rate", 0.0))
        p95_s = float(st.get("p95_latency_s", 0.0))
        if calls >= 3 and fail_rate >= 0.40:
            add(
                "CRITICAL",
                "model_sla_failure_critical",
                prov,
                f"{prov} 失败率 {fail_rate * 100:.1f}% >= 40%（{st.get('failed_calls')}/{calls}，范围:{sla_scope}）",
                {"provider": prov, "scope": sla_scope, "failure_rate": fail_rate, "calls": calls, "top_errors": st.get("top_errors", [])},
            )
        elif calls >= 3 and fail_rate >= 0.20:
            add(
                "HIGH",
                "model_sla_failure_high",
                prov,
                f"{prov} 失败率 {fail_rate * 100:.1f}% >= 20%（{st.get('failed_calls')}/{calls}，范围:{sla_scope}）",
                {"provider": prov, "scope": sla_scope, "failure_rate": fail_rate, "calls": calls, "top_errors": st.get("top_errors", [])},
            )

        if p95_s >= 45.0:
            add(
                "HIGH",
                "model_sla_latency_high",
                prov,
                f"{prov} P95 延迟 {p95_s:.1f}s >= 45s（P50 {st.get('p50_latency_s', 0.0):.1f}s，范围:{sla_scope}）",
                {"provider": prov, "scope": sla_scope, "p95_latency_s": p95_s, "p50_latency_s": st.get("p50_latency_s", 0.0), "calls": calls},
            )
        elif p95_s > 25.0:
            add(
                "MEDIUM",
                "model_sla_latency_medium",
                prov,
                f"{prov} P95 延迟 {p95_s:.1f}s > 25s（P50 {st.get('p50_latency_s', 0.0):.1f}s，范围:{sla_scope}）",
                {"provider": prov, "scope": sla_scope, "p95_latency_s": p95_s, "p50_latency_s": st.get("p50_latency_s", 0.0), "calls": calls},
            )

    findings.sort(key=lambda item: (-SEVERITY_RANK.get(item["severity"], 0), item["code"], item["target"]))
    return findings


def analyze_run(
    db_path: Path | str | None = None,
    *,
    model_log_path: Path | str | None = None,
    world_id: str | None = None,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Run a strictly read-only inspection of a DST-Buddy run DB and model log."""
    resolved_db = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    resolved_ml = Path(model_log_path) if model_log_path is not None else (resolved_db.parent / "model_calls.jsonl")
    warnings: list[str] = []

    if not resolved_db.is_file():
        warnings.append(f"决策数据库不存在：{resolved_db}")
        model_sla = analyze_model_log(resolved_ml, world_id=world_id)
        report = _empty_report(resolved_db, resolved_ml, db_exists=False, selected_world=world_id, model_sla=model_sla, warnings=warnings)
        report["bottlenecks"] = diagnose_bottlenecks(report)
        return report

    slot_names = _load_optional_slot_names(resolved_db)
    available_worlds: list[dict[str, Any]] = []
    selected_world = _scrub(world_id, max_len=128) if world_id else None
    rows: list[tuple[Any, ...]] = []

    conn: sqlite3.Connection | None = None
    try:
        conn = open_sqlite_readonly(resolved_db, timeout=timeout)
        has_events = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
        ).fetchone()
        if not has_events:
            warnings.append("数据库中未找到 events 表（空库或未初始化）")
        else:
            world_rows = conn.execute(
                """
                SELECT world, COUNT(*) AS cnt, MIN(utc) AS first_utc, MAX(utc) AS last_utc, MAX(id) AS max_id
                FROM events
                WHERE world IS NOT NULL AND world != ''
                GROUP BY world
                ORDER BY max_id DESC
                """
            ).fetchall()
            for w, cnt, f_utc, l_utc, _ in world_rows:
                ws = _scrub(str(w), max_len=128)
                if not ws:
                    continue
                available_worlds.append(
                    {
                        "world_id": ws,
                        "events": int(cnt),
                        "first_utc": _scrub(f_utc, max_len=48) or None,
                        "last_utc": _scrub(l_utc, max_len=48) or None,
                    }
                )

            non_unassigned = [w["world_id"] for w in available_worlds if w["world_id"].lower() != "unassigned"]
            if selected_world is None:
                if non_unassigned:
                    selected_world = non_unassigned[0]
                elif available_worlds:
                    selected_world = available_worlds[0]["world_id"]
            else:
                if selected_world not in {w["world_id"] for w in available_worlds}:
                    warnings.append(f"数据库中未找到指定世界：{selected_world}")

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
        warnings.append(f"只读读取数据库失败：{type(exc).__name__}")
        model_sla = analyze_model_log(resolved_ml, world_id=selected_world)
        report = _empty_report(resolved_db, resolved_ml, db_exists=True, selected_world=selected_world, model_sla=model_sla, warnings=warnings)
        report["bottlenecks"] = diagnose_bottlenecks(report)
        return report
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    if not rows:
        model_sla = analyze_model_log(resolved_ml, world_id=selected_world)
        report = _empty_report(
            resolved_db,
            resolved_ml,
            db_exists=True,
            selected_world=selected_world,
            available_worlds=available_worlds,
            model_sla=model_sla,
            warnings=warnings,
        )
        report["bottlenecks"] = diagnose_bottlenecks(report)
        return report

    # Parse timestamps for timeline
    parsed_dts = [dt for r in rows if (dt := _parse_iso(r[1])) is not None]
    first_dt = min(parsed_dts) if parsed_dts else None
    last_dt = max(parsed_dts) if parsed_dts else None
    first_utc = _scrub(rows[0][1], max_len=48) or None
    last_utc = _scrub(rows[-1][1], max_len=48) or None
    duration_minutes: float | None = None
    if first_dt is not None and last_dt is not None:
        duration_minutes = round(max(0.0, (last_dt - first_dt).total_seconds()) / 60.0, 2)

    # State accumulators
    world_day: int | None = None
    world_season: str | None = None
    world_phase: str | None = None

    buddies: dict[str, dict[str, Any]] = {}
    first_positions: dict[str, dict[str, float]] = {}
    latest_positions: dict[str, dict[str, float]] = {}

    deaths_by: dict[str, int] = defaultdict(int)
    hunger_zero_by: dict[str, int] = defaultdict(int)
    starvation_dips_by: dict[str, int] = defaultdict(int)
    freezing_by: dict[str, int] = defaultdict(int)
    min_temp_by: dict[str, float] = {}
    darkness_by: dict[str, int] = defaultdict(int)
    wathgrithr_eat_fails: dict[str, int] = defaultdict(int)

    # Position & drift tracking
    explicit_camp_anchor: dict[str, Any] | None = None
    position_trace: list[tuple[str, dict[str, float]]] = []
    max_pairwise_dist: float | None = None
    max_pairwise_pair: list[str] | None = None
    pairwise_over_85 = 0
    pairwise_over_95 = 0

    # Execution & search tracking
    queued_ops: dict[tuple[str, str], dict[str, Any]] = {}
    seen_results: set[tuple[str, str, str]] = set()
    seen_board_blocked_tasks: set[tuple[str, str, str, str]] = set()
    blocked_reasons: Counter[str] = Counter()
    empty_search_cur: dict[str, int] = defaultdict(int)
    empty_search_max: dict[str, int] = defaultdict(int)

    action_completed = 0
    action_failed = 0
    action_interrupted = 0
    task_deferred_count = 0
    board_blocked_task_count = 0

    # Milestone accumulators
    first_meal_achieved = False
    first_meal_evidence: list[str] = []
    buildings_max_observed: dict[str, int] = defaultdict(int)
    buildings_latest: dict[str, int] = {}
    containers_latest: dict[str, int] = {}
    built_action_counts: dict[str, int] = defaultdict(int)
    crafted_counts: dict[str, int] = defaultdict(int)
    meatballs_observed = 0
    meatballs_cooked = 0
    transplants_evidence: set[str] = set()
    transplants_count = 0
    team_peak_items: dict[str, int] = defaultdict(int)
    malformed_detail_rows = 0

    def _ensure_buddy(slot: str) -> dict[str, Any]:
        acc = buddies.get(slot)
        if acc is None:
            acc = buddies[slot] = {
                "slot": slot,
                "name": slot_names.get(slot, slot),
                "prefab": None,
                "day": None,
                "health": None,
                "health_max": None,
                "hunger": None,
                "hunger_max": None,
                "sanity": None,
                "sanity_max": None,
                "temperature": None,
                "dead": None,
                "in_light": None,
                "freezing": None,
                "position": None,
                "task_count": 0,
                "active_task_count": 0,
                "latest_task_status": None,
                "task_status_counts": {},
                "last_observed_utc": None,
                "inventory": {},
                "equipment": {},
                "_prev_dead": None,
                "_prev_hunger": None,
                "_prev_inv": None,
            }
        return acc

    def _update_team_peak_items() -> None:
        totals: dict[str, int] = Counter()
        for b in buddies.values():
            for src in (b["inventory"], b["equipment"]):
                for k, v in src.items():
                    if v > 0:
                        totals[k.lower()] += v
        for k, v in containers_latest.items():
            if v > 0:
                totals[k.lower()] += v
        for k, v in totals.items():
            if v > team_peak_items[k]:
                team_peak_items[k] = v

    for row_id, raw_utc, raw_actor, raw_kind, raw_task, raw_action, raw_detail in rows:
        actor = _scrub(str(raw_actor or ""), max_len=48)
        if not actor:
            continue
        kind = _scrub(str(raw_kind or ""), max_len=48)
        utc_str = _scrub(str(raw_utc or ""), max_len=48) or None
        task_id = _scrub(str(raw_task or ""), max_len=80) or None
        action_id = _scrub(str(raw_action or ""), max_len=80) or None

        if isinstance(raw_detail, str) and raw_detail.strip():
            try:
                parsed_detail = json.loads(raw_detail)
                detail = parsed_detail if isinstance(parsed_detail, dict) else {}
            except ValueError:
                malformed_detail_rows += 1
                detail = {}
        else:
            detail = {}

        if not _SLOT_RE.fullmatch(actor) and actor not in slot_names:
            # Skip non-buddy system actors unless they are buddy slots
            continue

        b = _ensure_buddy(actor)

        if kind == "observed_board":
            b["last_observed_utc"] = utc_str
            if isinstance(detail.get("name"), str) and detail["name"].strip():
                b["name"] = _scrub(detail["name"], max_len=48)
            if isinstance(detail.get("prefab"), str) and detail["prefab"].strip():
                b["prefab"] = _scrub(detail["prefab"], max_len=48).lower()

            d_day, d_season, d_phase = _extract_world_meta(detail)
            if d_day is not None:
                world_day = max(world_day, d_day) if world_day is not None else d_day
                b["day"] = d_day
            if d_season is not None:
                world_season = d_season
            if d_phase is not None:
                world_phase = d_phase

            for k in ("health", "health_max", "hunger", "hunger_max", "sanity", "sanity_max", "temperature"):
                val = _as_num(detail.get(k), digits=2)
                if val is not None:
                    b[k] = val

            dead = detail.get("dead") if isinstance(detail.get("dead"), bool) else None
            if dead is not None:
                prev_dead = b["_prev_dead"]
                if (prev_dead is False and dead is True) or (prev_dead is None and dead is True):
                    deaths_by[actor] += 1
                b["_prev_dead"] = dead
                b["dead"] = dead

            # Starvation & meal recovery via hunger delta
            cur_hunger = _as_num(detail.get("hunger"), digits=2)
            if cur_hunger is not None:
                prev_hunger = b["_prev_hunger"]
                if dead is not True:
                    if cur_hunger <= 0.0:
                        hunger_zero_by[actor] += 1
                    if cur_hunger < 10.0:
                        starvation_dips_by[actor] += 1
                    if prev_hunger is not None and (cur_hunger - prev_hunger) >= 10.0 and b["_prev_dead"] is not True:
                        first_meal_achieved = True
                        if len(first_meal_evidence) < 5:
                            first_meal_evidence.append(f"{actor}:hunger_gain(+{cur_hunger - prev_hunger:.1f})")
                b["_prev_hunger"] = cur_hunger

            # Freezing / low temp
            cur_temp = _as_num(detail.get("temperature"), digits=2)
            freezing_flag = detail.get("freezing") if isinstance(detail.get("freezing"), bool) else None
            if freezing_flag is not None:
                b["freezing"] = freezing_flag
            if cur_temp is not None:
                prev_min = min_temp_by.get(actor)
                if prev_min is None or cur_temp < prev_min:
                    min_temp_by[actor] = cur_temp
            if (cur_temp is not None and cur_temp < 5.0) or freezing_flag is True:
                freezing_by[actor] += 1

            # Darkness danger
            in_light = detail.get("in_light") if isinstance(detail.get("in_light"), bool) else None
            if in_light is not None:
                b["in_light"] = in_light
            eff_phase = d_phase or world_phase
            if eff_phase == "night" and in_light is False and dead is not True:
                darkness_by[actor] += 1

            # Explicit camp/home anchor in board
            if explicit_camp_anchor is None:
                for ck in ("home", "camp", "camp_pos", "home_pos"):
                    cp = _extract_pos(detail.get(ck))
                    if cp is not None:
                        explicit_camp_anchor = {"x": cp["x"], "z": cp["z"], "source": f"board:{ck}"}
                        break
                if explicit_camp_anchor is None and isinstance(detail.get("world"), dict):
                    cp = _extract_pos(detail["world"].get("camp") or detail["world"].get("home"))
                    if cp is not None:
                        explicit_camp_anchor = {"x": cp["x"], "z": cp["z"], "source": "board:world.camp"}

            # Position & pairwise distance
            pos = _extract_pos(detail.get("position"))
            if pos is not None:
                b["position"] = pos
                if actor not in first_positions:
                    first_positions[actor] = pos
                latest_positions[actor] = pos
                position_trace.append((actor, pos))
                if len(latest_positions) >= 2:
                    step_max = 0.0
                    step_pair: list[str] | None = None
                    for other_slot, other_pos in latest_positions.items():
                        if other_slot == actor:
                            continue
                        d = _dist(pos, other_pos)
                        if d > step_max:
                            step_max = d
                            step_pair = sorted([actor, other_slot], key=_slot_sort_key)
                    if step_pair is not None:
                        if max_pairwise_dist is None or step_max > max_pairwise_dist:
                            max_pairwise_dist = round(step_max, 2)
                            max_pairwise_pair = step_pair
                        if step_max > 85.0:
                            pairwise_over_85 += 1
                        if step_max > 95.0:
                            pairwise_over_95 += 1

            # Tasks summary & blocked reasons on task board
            raw_tasks = detail.get("tasks")
            if isinstance(raw_tasks, list):
                valid_tasks = [t for t in raw_tasks if isinstance(t, dict)]
                b["task_count"] = len(valid_tasks)
                status_counts: Counter[str] = Counter()
                active_n = 0
                latest_status: str | None = None
                for t in valid_tasks:
                    st = _scrub(str(t.get("status") or "unknown"), max_len=32).lower() or "unknown"
                    status_counts[st] += 1
                    latest_status = st
                    if st not in DONE_TASK_STATUSES:
                        active_n += 1
                    if st in BLOCKED_TASK_STATUSES:
                        t_reason = _reason_from_detail(t)
                        tid = _scrub(str(t.get("id") or ""), max_len=64)
                        if t_reason:
                            key = (actor, tid, st, t_reason)
                            if key not in seen_board_blocked_tasks:
                                seen_board_blocked_tasks.add(key)
                                blocked_reasons[t_reason] += 1
                                board_blocked_task_count += 1
                                if _is_empty_search_reason(t_reason):
                                    empty_search_cur[actor] += 1
                                    empty_search_max[actor] = max(empty_search_max[actor], empty_search_cur[actor])
                b["active_task_count"] = active_n
                b["latest_task_status"] = latest_status
                b["task_status_counts"] = dict(status_counts)

            # Inventory & equipment
            inv = _extract_prefab_counts(detail.get("inventory"))
            if inv is not None:
                prev_inv = b["_prev_inv"]
                if isinstance(prev_inv, dict):
                    if any(v > prev_inv.get(k, 0) for k, v in inv.items()):
                        empty_search_cur[actor] = 0
                b["_prev_inv"] = dict(inv)
                b["inventory"] = inv
                if inv.get("meatballs", 0) > 0:
                    meatballs_observed = max(meatballs_observed, inv["meatballs"])
                for tk in TRANSPLANT_ITEM_PREFABS:
                    if inv.get(tk, 0) > 0:
                        transplants_evidence.add(f"inv:{tk}")
                        transplants_count = max(transplants_count, inv[tk])

            equip_raw = detail.get("equipment") if "equipment" in detail else detail.get("equipped")
            equip = _extract_prefab_counts(equip_raw)
            if equip is not None:
                b["equipment"] = equip

            # Buildings, traps, containers
            bldgs, _ = _extract_buildings_and_traps(detail)
            if bldgs:
                buildings_latest = dict(bldgs)
                for k, v in bldgs.items():
                    buildings_max_observed[k] = max(buildings_max_observed[k], v)
            conts = _extract_containers(detail)
            if conts:
                containers_latest = dict(conts)
                if conts.get("meatballs", 0) > 0:
                    meatballs_observed = max(meatballs_observed, conts["meatballs"])
                for tk in TRANSPLANT_ITEM_PREFABS:
                    if conts.get(tk, 0) > 0:
                        transplants_evidence.add(f"container:{tk}")
                        transplants_count = max(transplants_count, conts[tk])

            # Direct transplant telemetry fields if provided
            for t_field in ("transplants", "planted_grass", "planted_sapling", "transplanted_count"):
                tv = _as_int(detail.get(t_field))
                if tv and tv > 0:
                    transplants_evidence.add(f"board:{t_field}")
                    transplants_count = max(transplants_count, tv)

            _update_team_peak_items()
            continue

        if kind == "action_queued":
            if action_id:
                queued_ops[(actor, action_id)] = {
                    "op": _scrub(str(detail.get("op") or ""), max_len=48).lower(),
                    "args": detail.get("args") if isinstance(detail.get("args"), dict) else {},
                    "task": task_id,
                    "utc": utc_str,
                }
            continue

        if kind == "task_deferred":
            task_deferred_count += 1
            reason = _reason_from_detail(detail) or "deferred"
            blocked_reasons[reason] += 1
            if _is_empty_search_reason(reason):
                empty_search_cur[actor] += 1
                empty_search_max[actor] = max(empty_search_max[actor], empty_search_cur[actor])
            continue

        if kind == "action_result":
            status = _scrub(str(detail.get("status") or "unknown"), max_len=32).lower() or "unknown"
            dedupe_key = (actor, action_id or str(row_id), status)
            if action_id and dedupe_key in seen_results:
                continue
            seen_results.add(dedupe_key)

            qinfo = queued_ops.get((actor, action_id), {}) if action_id else {}
            op = _scrub(str(detail.get("op") or qinfo.get("op") or "unknown"), max_len=48).lower() or "unknown"
            args = detail.get("args") if isinstance(detail.get("args"), dict) and detail.get("args") else (qinfo.get("args") or {})
            reason = _reason_from_detail(detail)

            if status == "completed":
                action_completed += 1
            elif status == "failed":
                action_failed += 1
                eff_reason = reason or f"{op}:failed"
                blocked_reasons[eff_reason] += 1
                if op == "eat" and (b.get("prefab") == "wathgrithr"):
                    wathgrithr_eat_fails[actor] += 1
                elif b.get("prefab") == "wathgrithr" and any(
                    tok in eff_reason.lower() for tok in ("carnivore", "not_meat", "cannot_eat", "inedible", "no_meat")
                ):
                    wathgrithr_eat_fails[actor] += 1
            elif status == "interrupted":
                action_interrupted += 1

            # Empty search tracking
            if op in ("search", "explore") and status == "failed":
                if _is_empty_search_reason(reason) or not reason:
                    empty_search_cur[actor] += 1
                    empty_search_max[actor] = max(empty_search_max[actor], empty_search_cur[actor])
            elif op == "search" and status == "completed" and reason.lower() in EMPTY_SEARCH_LEG_REASONS:
                empty_search_cur[actor] += 1
                empty_search_max[actor] = max(empty_search_max[actor], empty_search_cur[actor])
            elif status == "failed" and _is_empty_search_reason(reason):
                empty_search_cur[actor] += 1
                empty_search_max[actor] = max(empty_search_max[actor], empty_search_cur[actor])
            elif (op == "search" and status == "completed" and reason.lower() == "resource_found") or (
                op in GAIN_RESET_OPS and status == "completed"
            ):
                empty_search_cur[actor] = 0

            # Completed action milestone detection
            if status == "completed":
                item_name = _scrub(
                    str(args.get("recipe_id") or args.get("prefab") or args.get("product") or ""),
                    max_len=64,
                ).lower()

                if op == "eat":
                    first_meal_achieved = True
                    if len(first_meal_evidence) < 5:
                        first_meal_evidence.append(f"{actor}:eat({reason or 'completed'})")

                if op == "set_home" and explicit_camp_anchor is None:
                    ap = _extract_pos(args) or b.get("position")
                    if ap is not None:
                        explicit_camp_anchor = {"x": ap["x"], "z": ap["z"], "source": f"action:set_home({actor})"}

                if op in ("place", "build") and item_name:
                    built_action_counts[item_name] += 1
                    if item_name in PERMANENT_STRUCTURE_SET and explicit_camp_anchor is None:
                        ap = _extract_pos(args) or b.get("position")
                        if ap is not None:
                            explicit_camp_anchor = {"x": ap["x"], "z": ap["z"], "source": f"action:place({item_name})"}

                if op in ("craft", "equip") and item_name:
                    crafted_counts[item_name] += 1

                if item_name == "meatballs" or "meatballs" in reason.lower():
                    meatballs_cooked += 1

                if op in ("deploy", "plant", "fertilize", "transplant", "dig") and (
                    item_name in TRANSPLANT_TARGET_PREFABS
                    or any(tok in reason.lower() for tok in ("deployed", "planted", "fertilized", "transplanted", "dug_grass", "dug_sapling"))
                ):
                    transplants_evidence.add(f"action:{op}:{item_name or reason}")
                    transplants_count += 1

    # Resolve camp anchor (explicit -> fallback initial centroid)
    camp_anchor = explicit_camp_anchor
    if camp_anchor is None and first_positions:
        xs = [p["x"] for p in first_positions.values()]
        zs = [p["z"] for p in first_positions.values()]
        camp_anchor = {
            "x": round(sum(xs) / len(xs), 2),
            "z": round(sum(zs) / len(zs), 2),
            "source": "initial_centroid",
        }

    # Compute camp drift metrics across full position trace
    max_camp_dist: float | None = None
    max_camp_buddy: str | None = None
    max_camp_by_buddy: dict[str, float] = {}
    camp_over_85 = 0
    camp_over_95 = 0
    camp_over_85_by: dict[str, int] = defaultdict(int)
    camp_over_95_by: dict[str, int] = defaultdict(int)

    if camp_anchor is not None:
        for slot, pos in position_trace:
            d = round(_dist(pos, camp_anchor), 2)
            prev = max_camp_by_buddy.get(slot)
            if prev is None or d > prev:
                max_camp_by_buddy[slot] = d
            if max_camp_dist is None or d > max_camp_dist:
                max_camp_dist = d
                max_camp_buddy = slot
            if d > 85.0:
                camp_over_85 += 1
                camp_over_85_by[slot] += 1
            if d > 95.0:
                camp_over_95 += 1
                camp_over_95_by[slot] += 1

    # Finalize buddy snapshots (strip internal keys)
    active_slots = sorted(buddies.keys(), key=_slot_sort_key)
    clean_buddies: dict[str, dict[str, Any]] = {}
    for slot in active_slots:
        b = buddies[slot]
        clean_buddies[slot] = {
            "slot": slot,
            "name": b["name"],
            "prefab": b["prefab"],
            "day": b["day"] if b["day"] is not None else world_day,
            "health": b["health"],
            "health_max": b["health_max"],
            "hunger": b["hunger"],
            "hunger_max": b["hunger_max"],
            "sanity": b["sanity"],
            "sanity_max": b["sanity_max"],
            "temperature": b["temperature"],
            "dead": b["dead"],
            "in_light": b["in_light"],
            "freezing": b["freezing"],
            "position": b["position"],
            "task_count": b["task_count"],
            "active_task_count": b["active_task_count"],
            "latest_task_status": b["latest_task_status"],
            "task_status_counts": b["task_status_counts"],
            "last_observed_utc": b["last_observed_utc"],
            "inventory": b["inventory"],
            "equipment": b["equipment"],
        }

    # Build milestones checklist
    def _struct_entry(prefab: str) -> dict[str, Any]:
        cnt = max(buildings_max_observed.get(prefab, 0), built_action_counts.get(prefab, 0))
        return {"achieved": cnt >= 1, "count": cnt}

    milestones_dict: dict[str, Any] = {
        "first_meal": {
            "achieved": first_meal_achieved,
            "evidence": first_meal_evidence,
        },
    }
    perm_total = 0
    for s_prefab in PERMANENT_STRUCTURES:
        entry = _struct_entry(s_prefab)
        milestones_dict[s_prefab] = entry
        perm_total += entry["count"]

    meatballs_cnt = max(meatballs_observed, meatballs_cooked, team_peak_items.get("meatballs", 0))
    milestones_dict["meatballs"] = {
        "achieved": meatballs_cnt >= 1,
        "count": meatballs_cnt,
    }
    milestones_dict["transplants"] = {
        "achieved": len(transplants_evidence) > 0,
        "count": max(transplants_count, len(transplants_evidence)),
        "evidence": sorted(transplants_evidence)[:10],
    }

    heatrock_cnt = max(team_peak_items.get("heatrock", 0), crafted_counts.get("heatrock", 0))
    winterhat_cnt = max(team_peak_items.get("winterhat", 0), crafted_counts.get("winterhat", 0))
    warm_hat_cnt = max(
        sum(team_peak_items.get(p, 0) for p in WARM_HAT_PREFABS),
        sum(crafted_counts.get(p, 0) for p in WARM_HAT_PREFABS),
    )
    milestones_dict["warmth_gear"] = {
        "achieved": heatrock_cnt >= 1 and warm_hat_cnt >= 1,
        "heatrock_count": heatrock_cnt,
        "winterhat_count": winterhat_cnt,
        "warm_hat_count": warm_hat_cnt,
        "full_team_ready": heatrock_cnt >= max(1, len(active_slots)) and warm_hat_cnt >= max(1, len(active_slots)),
    }

    wath_hat_cnt = max(team_peak_items.get("wathgrithrhat", 0), crafted_counts.get("wathgrithrhat", 0))
    wath_spear_cnt = max(team_peak_items.get("spear_wathgrithr", 0), crafted_counts.get("spear_wathgrithr", 0))
    milestones_dict["wathgrithr_gear"] = {
        "achieved": wath_hat_cnt >= 1 and wath_spear_cnt >= 1,
        "wathgrithrhat_count": wath_hat_cnt,
        "spear_wathgrithr_count": wath_spear_cnt,
    }

    trap_cnt = max(
        buildings_max_observed.get("trap_teeth", 0),
        built_action_counts.get("trap_teeth", 0),
        team_peak_items.get("trap_teeth", 0),
        crafted_counts.get("trap_teeth", 0),
    )
    milestones_dict["hound_defense"] = {
        "achieved": trap_cnt >= 1,
        "trap_teeth_count": trap_cnt,
    }

    checklist_keys = (
        "first_meal",
        *PERMANENT_STRUCTURES,
        "meatballs",
        "transplants",
        "warmth_gear",
        "wathgrithr_gear",
        "hound_defense",
    )
    milestones_dict["completed_milestones"] = sum(1 for k in checklist_keys if milestones_dict[k]["achieved"])
    milestones_dict["total_milestones"] = len(checklist_keys)
    milestones_dict["permanent_structures_total"] = perm_total

    # Execution health
    blocked_total = task_deferred_count + board_blocked_task_count
    total_terminal = action_completed + action_failed + blocked_total
    completion_ratio = round(action_completed / total_terminal, 4) if total_terminal > 0 else None
    empty_search_by = {
        slot: {
            "current": int(empty_search_cur.get(slot, 0)),
            "max": int(empty_search_max.get(slot, 0)),
        }
        for slot in active_slots
    }

    execution_health = {
        "max_consecutive_empty_searches": max((v["max"] for v in empty_search_by.values()), default=0),
        "consecutive_empty_searches_by_buddy": empty_search_by,
        "top_blocked_reasons": [{"reason": r, "count": c} for r, c in blocked_reasons.most_common(5)],
        "all_blocked_reasons": [{"reason": r, "count": c} for r, c in blocked_reasons.most_common(25)],
        "task_completion": {
            "completed": action_completed,
            "failed": action_failed,
            "blocked": blocked_total,
            "interrupted": action_interrupted,
            "task_deferred": task_deferred_count,
            "total_terminal": total_terminal,
            "completion_ratio": completion_ratio,
        },
    }

    survival_risk = {
        "total_deaths": sum(deaths_by.values()),
        "deaths_by_buddy": {s: int(deaths_by.get(s, 0)) for s in active_slots},
        "hunger_zero_events_by_buddy": {s: int(hunger_zero_by.get(s, 0)) for s in active_slots},
        "starvation_dips_by_buddy": {s: int(starvation_dips_by.get(s, 0)) for s in active_slots},
        "freezing_events_by_buddy": {s: int(freezing_by.get(s, 0)) for s in active_slots},
        "min_temperature_by_buddy": {s: min_temp_by[s] for s in active_slots if s in min_temp_by},
        "darkness_danger_by_buddy": {s: int(darkness_by.get(s, 0)) for s in active_slots},
        "wathgrithr_eat_failures_by_buddy": {s: int(wathgrithr_eat_fails.get(s, 0)) for s in active_slots if wathgrithr_eat_fails.get(s, 0) > 0},
        "camp_anchor": camp_anchor,
        "max_pairwise_distance": max_pairwise_dist,
        "max_pairwise_pair": max_pairwise_pair,
        "pairwise_over_85u_count": pairwise_over_85,
        "pairwise_over_95u_count": pairwise_over_95,
        "max_distance_from_camp": max_camp_dist,
        "max_camp_distance_buddy": max_camp_buddy,
        "max_camp_distance_by_buddy": {s: max_camp_by_buddy[s] for s in active_slots if s in max_camp_by_buddy},
        "camp_drift_over_85u_count": camp_over_85,
        "camp_drift_over_95u_count": camp_over_95,
        "camp_drift_over_85u_by_buddy": {s: int(camp_over_85_by.get(s, 0)) for s in active_slots},
        "camp_drift_over_95u_by_buddy": {s: int(camp_over_95_by.get(s, 0)) for s in active_slots},
        "drift_over_85u_count": camp_over_85 + pairwise_over_85,
        "drift_over_95u_count": camp_over_95 + pairwise_over_95,
    }

    if malformed_detail_rows > 0:
        warnings.append(f"跳过 {malformed_detail_rows} 条损坏的 JSON 事件详情")

    model_sla = analyze_model_log(
        resolved_ml,
        window_start=first_dt,
        window_end=last_dt,
        world_id=selected_world,
    )
    if not model_sla["file_exists"]:
        warnings.append(f"未找到模型调用日志：{resolved_ml}")
    elif model_sla["malformed_lines"] > 0:
        warnings.append(f"model_calls.jsonl 存在 {model_sla['malformed_lines']} 行畸形 JSON，已安全跳过")

    report: dict[str, Any] = {
        "generated_utc": _utc_now_iso(),
        "readonly": True,
        "db_path": str(resolved_db),
        "db_exists": True,
        "model_log_path": str(resolved_ml),
        "available_worlds": available_worlds,
        "world": {
            "world_id": selected_world,
            "event_count": len(rows),
            "first_utc": first_utc,
            "last_utc": last_utc,
            "duration_minutes": duration_minutes,
            "day": world_day,
            "season": world_season,
            "phase": world_phase,
            "active_slots": active_slots,
        },
        "buddies": clean_buddies,
        "survival_risk": survival_risk,
        "execution_health": execution_health,
        "milestones": milestones_dict,
        "model_sla": model_sla,
        "warnings": warnings,
        "bottlenecks": [],
    }
    report["bottlenecks"] = diagnose_bottlenecks(report)
    return report


def _empty_report(
    db_path: Path,
    model_log_path: Path,
    *,
    db_exists: bool,
    selected_world: str | None,
    model_sla: dict[str, Any],
    warnings: list[str],
    available_worlds: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "generated_utc": _utc_now_iso(),
        "readonly": True,
        "db_path": str(db_path),
        "db_exists": db_exists,
        "model_log_path": str(model_log_path),
        "available_worlds": available_worlds or [],
        "world": {
            "world_id": selected_world,
            "event_count": 0,
            "first_utc": None,
            "last_utc": None,
            "duration_minutes": None,
            "day": None,
            "season": None,
            "phase": None,
            "active_slots": [],
        },
        "buddies": {},
        "survival_risk": {
            "total_deaths": 0,
            "deaths_by_buddy": {},
            "hunger_zero_events_by_buddy": {},
            "starvation_dips_by_buddy": {},
            "freezing_events_by_buddy": {},
            "min_temperature_by_buddy": {},
            "darkness_danger_by_buddy": {},
            "wathgrithr_eat_failures_by_buddy": {},
            "camp_anchor": None,
            "max_pairwise_distance": None,
            "max_pairwise_pair": None,
            "pairwise_over_85u_count": 0,
            "pairwise_over_95u_count": 0,
            "max_distance_from_camp": None,
            "max_camp_distance_buddy": None,
            "max_camp_distance_by_buddy": {},
            "camp_drift_over_85u_count": 0,
            "camp_drift_over_95u_count": 0,
            "camp_drift_over_85u_by_buddy": {},
            "camp_drift_over_95u_by_buddy": {},
            "drift_over_85u_count": 0,
            "drift_over_95u_count": 0,
        },
        "execution_health": {
            "max_consecutive_empty_searches": 0,
            "consecutive_empty_searches_by_buddy": {},
            "top_blocked_reasons": [],
            "all_blocked_reasons": [],
            "task_completion": {
                "completed": 0,
                "failed": 0,
                "blocked": 0,
                "interrupted": 0,
                "task_deferred": 0,
                "total_terminal": 0,
                "completion_ratio": None,
            },
        },
        "milestones": {
            "first_meal": {"achieved": False, "evidence": []},
            **{k: {"achieved": False, "count": 0} for k in PERMANENT_STRUCTURES},
            "meatballs": {"achieved": False, "count": 0},
            "transplants": {"achieved": False, "count": 0, "evidence": []},
            "warmth_gear": {"achieved": False, "heatrock_count": 0, "winterhat_count": 0, "warm_hat_count": 0, "full_team_ready": False},
            "wathgrithr_gear": {"achieved": False, "wathgrithrhat_count": 0, "spear_wathgrithr_count": 0},
            "hound_defense": {"achieved": False, "trap_teeth_count": 0},
            "completed_milestones": 0,
            "total_milestones": 14,
            "permanent_structures_total": 0,
        },
        "model_sla": model_sla,
        "warnings": warnings,
        "bottlenecks": [],
    }


def _fmt_ratio(cur: Any, mx: Any) -> str:
    if cur is None and mx is None:
        return "-"
    c_s = f"{cur:.0f}" if isinstance(cur, (int, float)) else "-"
    if mx is None:
        return c_s
    m_s = f"{mx:.0f}" if isinstance(mx, (int, float)) else "-"
    return f"{c_s}/{m_s}"


def render_summary(report: dict[str, Any]) -> str:
    """Render a compact, human-readable Chinese Markdown/terminal summary."""
    world = report.get("world") or {}
    buddies = report.get("buddies") or {}
    risk = report.get("survival_risk") or {}
    exec_h = report.get("execution_health") or {}
    ms = report.get("milestones") or {}
    sla = report.get("model_sla") or {}
    bottlenecks = report.get("bottlenecks") or []
    warnings = report.get("warnings") or []

    wid = world.get("world_id") or "未检测到世界"
    dur = f"{world['duration_minutes']:.1f} 分钟" if isinstance(world.get("duration_minutes"), (int, float)) else "未知"
    day_s = f"第 {world['day']} 天" if world.get("day") is not None else "未知"
    season_s = SEASON_ZH.get(str(world.get("season") or ""), str(world.get("season") or "未知"))
    phase_s = PHASE_ZH.get(str(world.get("phase") or ""), str(world.get("phase") or "未知"))
    slots_s = ", ".join(world.get("active_slots") or []) or "无"

    lines = [
        f"# DST-Buddy 实时只读看门狗 · 世界 `{wid}`",
        "",
        f"- **时间线**：{world.get('first_utc') or '-'} ～ {world.get('last_utc') or '-'}（时长：{dur}，事件：{world.get('event_count', 0)}）",
        f"- **世界进度**：{day_s} / {season_s} / {phase_s} | **活跃槽位**：{slots_s}",
    ]
    if warnings:
        lines.append(f"- **提示**：{'；'.join(warnings)}")

    # 1. Bottlenecks first for fast triage
    lines.extend(["", "## 自动化瓶颈诊断", ""])
    if bottlenecks:
        for b in bottlenecks:
            lines.append(f"- **[{b['severity']}]** `{b['target']}`: {b['message']}")
    else:
        lines.append("- 未检测到显著生存/执行/模型 SLA 瓶颈。")

    # 2. Per-buddy live snapshot
    lines.extend(["", "## 伙伴实时快照", ""])
    if buddies:
        lines.extend(
            [
                "| 槽位 | 名称 (角色) | 血 / 饱 / 理 | 体温 | 状态/光源 | 位置 | 任务(活跃/总) · 最新状态 |",
                "|---|---|---|---:|---|---|---|",
            ]
        )
        for slot, b in buddies.items():
            hp = _fmt_ratio(b.get("health"), b.get("health_max"))
            hu = _fmt_ratio(b.get("hunger"), b.get("hunger_max"))
            sa = _fmt_ratio(b.get("sanity"), b.get("sanity_max"))
            temp_s = f"{b['temperature']:.1f}°C" if isinstance(b.get("temperature"), (int, float)) else "-"
            alive_s = "阵亡" if b.get("dead") is True else ("存活" if b.get("dead") is False else "-")
            light_s = "有光" if b.get("in_light") is True else ("无光" if b.get("in_light") is False else "-")
            pos = b.get("position")
            pos_s = f"({pos['x']:.1f}, {pos['z']:.1f})" if isinstance(pos, dict) else "-"
            t_s = f"{b.get('active_task_count', 0)}/{b.get('task_count', 0)} · {b.get('latest_task_status') or '-'}"
            prefab_s = b.get("prefab") or "-"
            lines.append(f"| `{slot}` | {b.get('name', slot)} ({prefab_s}) | {hp} / {hu} / {sa} | {temp_s} | {alive_s}/{light_s} | {pos_s} | {t_s} |")
    else:
        lines.append("- 暂无伙伴观测数据。")

    # 3. Survival risk telemetry
    lines.extend(["", "## 生存风险遥测", ""])
    max_pair = risk.get("max_pairwise_distance")
    pair_str = f"{max_pair:.1f}u ({'/'.join(risk.get('max_pairwise_pair') or [])})" if isinstance(max_pair, (int, float)) else "-"
    max_camp = risk.get("max_distance_from_camp")
    camp_str = f"{max_camp:.1f}u ({risk.get('max_camp_distance_buddy') or '-'})" if isinstance(max_camp, (int, float)) else "-"
    lines.append(
        f"- **阵亡总计**：{risk.get('total_deaths', 0)} | **最大走散**：{pair_str} | "
        f"**最大离营**：{camp_str} | **漂移次数 (>85u / >95u)**：{risk.get('drift_over_85u_count', 0)} / {risk.get('drift_over_95u_count', 0)}"
    )
    if buddies:
        risk_parts: list[str] = []
        for slot in buddies:
            d = (risk.get("deaths_by_buddy") or {}).get(slot, 0)
            hz = (risk.get("hunger_zero_events_by_buddy") or {}).get(slot, 0)
            sd = (risk.get("starvation_dips_by_buddy") or {}).get(slot, 0)
            fr = (risk.get("freezing_events_by_buddy") or {}).get(slot, 0)
            dk = (risk.get("darkness_danger_by_buddy") or {}).get(slot, 0)
            risk_parts.append(f"`{slot}`(死{d}/饿0:{hz}/低饱:{sd}/冻:{fr}/暗:{dk})")
        lines.append(f"- **分角色风险**：{' | '.join(risk_parts)}")

    # 4. Execution & Search health
    tc = exec_h.get("task_completion") or {}
    ratio = tc.get("completion_ratio")
    ratio_s = f"{ratio * 100:.1f}%" if isinstance(ratio, (int, float)) else "-"
    lines.extend(
        [
            "",
            "## 执行与搜索健康",
            "",
            f"- **完成率**：{ratio_s}（完成 {tc.get('completed', 0)} / 失败 {tc.get('failed', 0)} / 阻塞 {tc.get('blocked', 0)} / 中断 {tc.get('interrupted', 0)}）",
            f"- **最长连续空搜**：{exec_h.get('max_consecutive_empty_searches', 0)} 次",
        ]
    )
    top_reasons = exec_h.get("top_blocked_reasons") or []
    if top_reasons:
        r_str = ", ".join(f"`{x['reason']}`×{x['count']}" for x in top_reasons)
        lines.append(f"- **Top 5 阻塞/失败原因**：{r_str}")

    # 5. Pre-winter & Winter milestones
    lines.extend(
        [
            "",
            f"## 备冬与过冬里程碑 ({ms.get('completed_milestones', 0)}/{ms.get('total_milestones', 14)} · 永久建筑 {ms.get('permanent_structures_total', 0)} 座)",
            "",
        ]
    )
    def _ok(flag: bool) -> str:
        return "[x]" if flag else "[ ]"

    wg = ms.get("warmth_gear") or {}
    vg = ms.get("wathgrithr_gear") or {}
    hd = ms.get("hound_defense") or {}
    tr = ms.get("transplants") or {}
    mb = ms.get("meatballs") or {}
    fm = ms.get("first_meal") or {}

    struct_items = [f"{_ok((ms.get(s) or {}).get('achieved', False))} {s}({(ms.get(s) or {}).get('count', 0)})" for s in PERMANENT_STRUCTURES]
    lines.append(f"- **建筑**：{' · '.join(struct_items)}")
    lines.append(
        f"- **生存与备冬**：{_ok(fm.get('achieved', False))} 首餐 | "
        f"{_ok(mb.get('achieved', False))} 肉丸({mb.get('count', 0)}) | "
        f"{_ok(tr.get('achieved', False))} 移植({tr.get('count', 0)}) | "
        f"{_ok(wg.get('achieved', False))} 保暖(暖石:{wg.get('heatrock_count', 0)}, 冬帽:{wg.get('winterhat_count', 0)}/保暖帽:{wg.get('warm_hat_count', 0)}) | "
        f"{_ok(vg.get('achieved', False))} 女武神装(头盔:{vg.get('wathgrithrhat_count', 0)}, 长矛:{vg.get('spear_wathgrithr_count', 0)}) | "
        f"{_ok(hd.get('achieved', False))} 防狗(犬牙陷阱:{hd.get('trap_teeth_count', 0)})"
    )

    # 6. Model SLA health
    lines.extend(["", "## 模型 SLA 健康", ""])
    if not sla.get("file_exists"):
        lines.append(f"- 未找到模型调用日志 `{sla.get('path')}`。")
    else:
        rw = sla.get("run_window") or {}
        ov = sla.get("overall") or {}
        lines.append(
            f"- **日志统计**：有效 {sla.get('valid_lines', 0)} 条（畸形跳过 {sla.get('malformed_lines', 0)} 条）| "
            f"本局窗口 {rw.get('total_calls', 0)} 次 | 全量 {ov.get('total_calls', 0)} 次"
        )
        for label, bucket in (("本局窗口", rw), ("全量日志", ov)):
            pm = bucket.get("by_provider_model") or {}
            if not pm:
                continue
            lines.extend(
                [
                    "",
                    f"### {label}",
                    "",
                    "| Provider:Model | 调用 | 成功率 | 失败率 | P50 | P95 | 主要错误 |",
                    "|---|---:|---:|---:|---:|---:|---|",
                ]
            )
            for k, st in pm.items():
                errs = ", ".join(f"{e['error']}×{e['count']}" for e in (st.get("top_errors") or [])[:3]) or "-"
                lines.append(
                    f"| `{k}` | {st['total_calls']} | {st['success_rate'] * 100:.1f}% | {st['failure_rate'] * 100:.1f}% | "
                    f"{st['p50_latency_s']:.2f}s | {st['p95_latency_s']:.2f}s | {errs} |"
                )

    return "\n".join(lines) + "\n"


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="live_run_watchdog",
        description="Strictly read-only live run watchdog for 2-to-4 buddy DST survival runs.",
    )
    p.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to decisions.sqlite3 (default: %%LOCALAPPDATA%%\\Fern-DST-Team\\decision_history\\decisions.sqlite3)",
    )
    p.add_argument(
        "--model-log",
        type=Path,
        default=None,
        help="Path to model_calls.jsonl (default: sibling model_calls.jsonl next to --db)",
    )
    p.add_argument(
        "--world-id",
        type=str,
        default=None,
        help="Target world_id to inspect (default: latest world in DB)",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON instead of Chinese Markdown summary",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass
    args = build_arg_parser().parse_args(argv)
    report = analyze_run(
        db_path=args.db,
        model_log_path=args.model_log,
        world_id=args.world_id,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_summary(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
