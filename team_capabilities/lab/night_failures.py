"""Read-only, per-pause counters. Do not store prompts or raw model errors."""
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone


def pause_window(server, notice):
    """Estimate the latest active interval from server time and the notice timestamp."""
    start = end = None
    for line in server.read_bytes().splitlines():
        m = re.match(rb"^\[(\d+):(\d+):(\d+)\]: (Loading world:|Sim unpaused|Server Unpaused|Server Paused)", line)
        if not m:
            continue
        h, minute, sec = map(int, m.groups()[:3])
        stamp = h*3600 + minute*60 + sec
        if m[4] == b"Server Paused":
            end = stamp
        else:
            start, end = stamp, None
    if start is None or end is None or start >= end:
        return
    stop = notice.stat().st_mtime
    return stop - (end - start), stop


def summarize(history, world, slots, start, stop):
    roles = {s:dict(requests=0, failures=0, validation=0, invocation=0,
                    consecutive=0, longest_streak=0, actions=0, reasons=Counter()) for s in slots}
    log = history / "model_calls.jsonl"
    for path in (log.with_suffix(".jsonl.1"), log):
        if not path.is_file():
            continue
        with path.open("rb") as lines:
            for line in lines:
                try:
                    c = json.loads(line)
                    if (not isinstance(c,dict) or c.get("world_id") != world or c.get("lane") != "tasks"
                            or type(c.get("ok")) is not bool or not isinstance(c.get("slots"),list)
                            or not start <= datetime.fromisoformat(c["utc"]).timestamp() <= stop):
                        continue
                except (KeyError, ValueError, TypeError, OverflowError, OSError):
                    continue
                for slot, row in roles.items():
                    if slot not in c["slots"]:
                        continue
                    if not c["ok"] and c.get("error_type") == "PlanningSuperseded":
                        # A cancelled turn has no answer to validate or execute.
                        row["cancelled"] = row.get("cancelled", 0) + 1
                        continue
                    row["requests"] += 1
                    if c["ok"]:
                        row["consecutive"] = 0
                    else:
                        row["failures"] += 1
                        row["validation" if c.get("error_type") == "ValidationError" else "invocation"] += 1
                        row["consecutive"] += 1
                        row["longest_streak"] = max(row["longest_streak"],row["consecutive"])

    db = history / "decisions.sqlite3"
    source = hashlib.sha256(world.encode()).hexdigest()[:16]
    lo, hi = [datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="microseconds") for t in (start,stop)]
    con = sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)
    try:
        for slot, row in roles.items():
            for (detail,) in con.execute(
                    "SELECT detail FROM events WHERE world=? AND actor=? AND kind='action_result' AND utc BETWEEN ? AND ?",
                    (source,slot,lo,hi)):
                try:
                    data = json.loads(detail)
                except (ValueError,TypeError):
                    continue
                if not isinstance(data,dict) or data.get("status") not in ("completed","failed","interrupted"):
                    continue
                row["actions"] += 1
                if data["status"] != "completed":
                    reason = str(data.get("reason"))
                    row["reasons"][reason if re.fullmatch("[a-z_]{1,60}",reason) else "other"] += 1
    finally:
        con.close()
    return dict(start_utc=lo, end_utc=hi, estimated=True, roles=roles)


def audit(history, server, folder, world, day, token, slots):
    notice = folder / (token + ".notice")
    if not notice.exists() or not (history / "model_calls.jsonl").is_file():
        return
    window = pause_window(server,notice)
    if not window:
        return
    result = summarize(history,world,slots,*window)
    output = folder.parent / "night_failures"
    output.mkdir(exist_ok=True)
    dest = output / f"{world}-day{day:02d}-{token}.json"
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2), encoding="utf8")
    return result["roles"]
