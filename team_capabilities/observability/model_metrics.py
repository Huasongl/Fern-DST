"""Non-blocking per-slot / per-model planning call telemetry (P2 observability).

Records only safe operational telemetry (never prompts, replies, keys, or tokens):
world_id, slot, backend, model, effort, session_mode, resumed, latency_ms, ok,
error_type, and optional reported token counts.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import argparse
from collections import defaultdict
import datetime
import json
import math
import os
from pathlib import Path
import sys
import threading
from typing import Any

HERE = PROJECT_ROOT
DEFAULT_RUNTIME = Path(
    os.environ.get("DST_BUDDY_HOME")
    or (Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Fern-DST-Team")
)
DEFAULT_LOG = DEFAULT_RUNTIME / "decision_history" / "model_calls.jsonl"
USAGE_KEYS = ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens", "total_tokens")
_LOCK = threading.Lock()


def _clean_usage(usage: dict[str, Any] | None) -> dict[str, int]:
    if not isinstance(usage, dict):
        return {}
    out: dict[str, int] = {}
    for k in USAGE_KEYS:
        v = usage.get(k)
        if type(v) is int and v >= 0:
            out[k] = v
    return out


def record(
    *,
    world_id: str | None,
    slots: list[str] | tuple[str, ...],
    backend: str,
    model: str | None = None,
    effort: str | None = None,
    session_mode: str = "persistent",
    resumed: bool = False,
    latency_ms: float = 0.0,
    ok: bool = True,
    error_type: str | None = None,
    usage: dict[str, Any] | None = None,
    lane: str = "tasks",
    prompt_chars: int = 0,
    path: Path | None = None,
) -> bool:
    """Append one safe telemetry line; never raises or blocks game execution."""
    target = Path(path) if path is not None else DEFAULT_LOG
    entry = {
        "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "world_id": str(world_id) if world_id else None,
        "slots": [str(s) for s in (slots or ())],
        "backend": str(backend or "unknown"),
        "model": str(model) if model else None,
        "effort": str(effort) if effort else None,
        "session_mode": str(session_mode or "persistent"),
        "resumed": bool(resumed),
        "latency_ms": round(max(0.0, float(latency_ms)), 1) if isinstance(latency_ms, (int, float)) and math.isfinite(latency_ms) else 0.0,
        "ok": bool(ok),
        "error_type": str(error_type)[:64] if error_type else None,
        "usage": _clean_usage(usage),
        "lane": "strategy" if lane == "strategy" else "tasks",
        "prompt_chars": max(0, int(prompt_chars or 0)),
    }
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.stat().st_size >= 8 * 1024 * 1024:
                target.replace(target.with_name(target.name + ".1"))
            with target.open("a", encoding="utf-8") as fh:
                fh.write(line)
        return True
    except OSError:
        return False


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil(pct * len(sorted_vals))) - 1))
    return round(sorted_vals[idx], 1)


def summarize(path: Path | None = None, *, world_id: str | None = None) -> dict[str, Any]:
    target = Path(path) if path is not None else DEFAULT_LOG
    if not target.is_file():
        return {"world_id": world_id, "total_calls": 0, "by_slot": {}, "by_model": {}}

    records: list[dict[str, Any]] = []
    try:
        with target.open("r", encoding="utf-8", errors="ignore") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if world_id is not None and obj.get("world_id") != world_id:
                    continue
                records.append(obj)
    except OSError:
        return {"world_id": world_id, "total_calls": 0, "by_slot": {}, "by_model": {}}

    def _agg(grouped: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for key, items in sorted(grouped.items()):
            lats = sorted(float(x.get("latency_ms", 0.0)) for x in items if isinstance(x.get("latency_ms"), (int, float)))
            ok_n = sum(1 for x in items if x.get("ok"))
            res_n = sum(1 for x in items if x.get("resumed"))
            tok = {k: 0 for k in USAGE_KEYS}
            tok_reported = 0
            errors: dict[str, int] = defaultdict(int)
            for x in items:
                u = x.get("usage") or {}
                if isinstance(u, dict) and any(type(u.get(k)) is int for k in USAGE_KEYS):
                    tok_reported += 1
                    for k in USAGE_KEYS:
                        if type(u.get(k)) is int:
                            tok[k] += u[k]
                if not x.get("ok") and x.get("error_type"):
                    errors[str(x["error_type"])] += 1
            out[key] = {
                "calls": len(items),
                "ok": ok_n,
                "failed": len(items) - ok_n,
                "resumed": res_n,
                "avg_ms": round(sum(lats) / len(lats), 1) if lats else 0.0,
                "p50_ms": _percentile(lats, 0.50),
                "p95_ms": _percentile(lats, 0.95),
                "tokens_reported_calls": tok_reported,
                "tokens": {k: v for k, v in tok.items() if v > 0},
                "errors": dict(errors),
            }
        return out

    by_slot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        for slot in rec.get("slots") or ["unknown"]:
            by_slot[str(slot)].append(rec)
        mkey = f"{rec.get('backend') or 'unknown'}:{rec.get('model') or 'default'}"
        by_model[mkey].append(rec)

    return {
        "world_id": world_id,
        "total_calls": len(records),
        "by_slot": _agg(by_slot),
        "by_model": _agg(by_model),
    }


def format_markdown(summary: dict[str, Any]) -> str:
    lines = [
        f"# 模型调用统计（总计 {summary['total_calls']} 次）",
        "",
        "| 维度 | 调用数 | 成功 | 失败 | 续聊次数 | 平均耗时(ms) | P95(ms) | 已上报Token(次) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, section in (("槽位", summary["by_slot"]), ("模型", summary["by_model"])):
        for k, v in section.items():
            lines.append(
                f"| {label}: `{k}` | {v['calls']} | {v['ok']} | {v['failed']} | {v['resumed']} | "
                f"{v['avg_ms']} | {v['p95_ms']} | {v['tokens_reported_calls']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--log", type=Path, default=DEFAULT_LOG)
    p.add_argument("--world", help="Filter by world_id")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    rep = summarize(args.log, world_id=args.world)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
