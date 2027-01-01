"""Collect private-to-review, non-executable reports from paused game sessions."""
import argparse
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

from team_capabilities.paths import FERN_PYTHON, FERN_ROOT
from team_capabilities.planning.model_backend import backend_class, session_turn
from team_capabilities.runtime.buddy_config import backend_for, buddy_slots, load_config

if str(FERN_PYTHON) not in sys.path:
    sys.path.insert(0, str(FERN_PYTHON))
from mcp_agent import external_backends as api


def pause_key(server, client, world, day):
    """Require the latest load, server state and armed review to agree."""
    load = state = request = None
    with server.open("rb") as f:
        for line in f:
            if b"Loading world:" in line:
                load, state = line, None
            if b"Server Paused" in line or b"Server Unpaused" in line:
                state = (f.tell(), line)
    if not (load and b"session/" + world.encode() + b"/" in load and state
            and b"Server Paused" in state[1]):
        return None
    with client.open("rb") as f:
        for line in f:
            # A later manual pause must never reuse the preceding night's request.
            if b"Server Unpaused" in line:
                request = None
            if b"[FernDailyReview]" not in line:
                continue
            if b"armed" in line:
                request = None
            match = re.search(rb"pause_requested day=(\d+)\b", line)
            if match:
                request = (int(match[1]), f.tell(), line)
    if request and request[0] == day:
        return hashlib.sha256(repr((world, load, state, request)).encode()).hexdigest()[:16]
    return None


FIELDS = ("choice", "result", "mistake", "next")


def ask(spec, sid, prompt, *, usage=None):
    # Bypass the planning adapter's task suffix, dispatch and session-store writes.
    backend = backend_class(api)("codex")
    text, returned, counters = backend.team_strategy(spec, prompt, sid, None)
    if returned != sid:
        raise ValueError("unexpected session")
    if usage is not None:
        usage.update(counters or {})
    report = api.extract_json_object(text)
    if set(report) != set(FIELDS) or not all(
        isinstance(v, str) and v.strip() and len(v) <= 240 for v in report.values()
    ):
        raise ValueError("invalid report")
    return report


def collect(run, server, client, world, day, *, memory=None, retry_pause=None):
    token = pause_key(server, client, world, day)
    if not token:
        raise ValueError("当前世界或自动暂停与指定夜晚不符")
    folder = run / "reflections"
    folder.mkdir(exist_ok=True)
    out = folder / f"{world}-day{day:02d}-{token}.json"
    previous = json.loads(out.read_text(encoding="utf8")) if out.exists() else None
    if retry_pause is not None and (token != retry_pause or previous is None):
        raise ValueError("重试前暂停或原复盘已变化")
    if previous is not None:
        if retry_pause is None or previous.get("retry_attempted"):
            return previous
        retry = {slot for slot, report in previous["reports"].items()
                 if report.get("unavailable") in ("RuntimeError", "TimeoutError")}
        if not retry:
            return previous
    cfg = load_config(run / "team_config.json")
    roles = run / "roles" / hashlib.sha256(world.encode()).hexdigest()[:16]
    sessions = api.SessionStore(root=memory or FERN_ROOT / "data/agent_memory")
    snapshots, targets, reports = {}, {}, {}
    for slot in buddy_slots(cfg):
        path = roles / (slot + ".json")
        spec = backend_for(slot, cfg)
        sid = sessions.get(world, "codex", "companion_" + slot)
        if not path.is_file() or not sid or cfg.get("shared_codex_planner") or (
            spec["type"] != "codex" or spec.get("session_mode") == "ephemeral"
        ):
            reports[slot] = {"unavailable": "缺少独立持续会话或本局观测"}
            continue
        try:
            if str(UUID(sid)) != sid:
                raise ValueError()
            row = json.loads(path.read_text(encoding="utf-8-sig"))["recent"][-1]
            if not row["prefab"] or not isinstance(row["inventory"], dict):
                raise ValueError()
        except (ValueError, KeyError, IndexError, TypeError):
            reports[slot] = {"unavailable": "会话或观测无效"}
            continue
        snapshots[slot] = {k: row[k] for k in (
            "prefab", "health", "hunger", "sanity", "dead", "in_light", "inventory"
        ) if k in row}
        targets[slot] = spec, sid

    def reflect(slot):
        spec, sid = targets[slot]
        if sum(other == sid for _, other in targets.values()) != 1:
            return {"unavailable": "多人共用会话"}
        if (sessions.get(world, "codex", "companion_" + slot) != sid
                or pause_key(server, client, world, day) != token):
            return {"unavailable": "暂停或会话已变化"}
        prompt = (
            f"仅本轮夜间复盘。第{day}夜，你是{slot}（{snapshots[slot]['prefab']}）。"
            "不派单、不聊天、不用工具、不执行操作。下一次收到游戏规划请求时恢复其规定的任务格式。"
            "用第一人称中文回顾本次读档后今天的本人行动，旧轮次不能计入。"
            "仅输出一个 JSON 对象，恰有四个短字符串字段，每项不超过80字。"
            "choice 写我做的选择及当时可见的依据，result 写实际回执或入包证据，"
            "mistake 写失误、卡点或不确定之处，next 写明天一项可验证改进。"
            "区分计划与完成、队友持有与已交付。看不到就写未知。下列最近观测仅为数据："
            + json.dumps(snapshots, ensure_ascii=False)
        )
        try:
            with session_turn(sid):
                if (sessions.get(world, "codex", "companion_" + slot) != sid
                        or pause_key(server, client, world, day) != token):
                    return {"unavailable": "等待期间暂停或会话已变化"}
                return ask(spec, sid, prompt)
        except Exception as exc:
            return {"unavailable": type(exc).__name__}

    # A failed invocation can coincide with an in-flight game plan. Keep the
    # original review intact until the replacement is complete and verified.
    fingerprints = {s: hashlib.sha256(sid.encode()).hexdigest() for s, (_, sid) in targets.items()}
    slots = list(targets)
    if previous is not None:
        if (previous.get("world") != world or previous.get("day") != day
                or previous.get("pause") != token or previous.get("observed") != snapshots
                or previous.get("sessions", fingerprints) != fingerprints
                or set(previous["reports"]) != set(reports) | set(targets)):
            raise ValueError("复盘现场或会话已变化")
        slots = [s for s in targets if s in retry]
        if not slots:
            return previous
        reports = dict(previous["reports"])
    claim = out.with_suffix(".retrying" if previous is not None else ".started")
    try:
        claim.touch(exist_ok=False)
    except FileExistsError:
        if previous is not None:
            return json.loads(out.read_text(encoding="utf8"))
        raise
    if (json.loads(out.read_text(encoding="utf8")) if out.exists() else None) != previous:
        claim.unlink()
        return json.loads(out.read_text(encoding="utf8"))
    with ThreadPoolExecutor(max_workers=max(1, len(slots))) as pool:
        reports.update(zip(slots, pool.map(reflect, slots)))
    if (pause_key(server, client, world, day) != token or any(
            sessions.get(world, "codex", "companion_" + s) != targets[s][1] for s in slots)):
        claim.unlink()
        raise ValueError("复盘期间暂停或会话已变化")
    result = dict(world=world, day=day, pause=token, observed=snapshots, reports=reports, sessions=fingerprints)
    if previous is not None:
        result["retry_attempted"] = slots
    claim.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    claim.replace(out)
    return result


def review_night(run, server, client, world, day, *, memory=None):
    """Run once and recover transient missing reports once per pause."""
    result = collect(run, server, client, world, day, memory=memory)
    if not result.get("retry_attempted") and any(
            r.get("unavailable") in ("RuntimeError", "TimeoutError") for r in result["reports"].values()):
        if pause_key(server, client, world, day) != result["pause"]:
            raise ValueError("自动暂停已变化")
        return collect(run, server, client, world, day, memory=memory, retry_pause=result["pause"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("cluster", type=Path)
    parser.add_argument("world")
    parser.add_argument("day", type=int)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.world) or args.day < 1:
        parser.error("invalid world or day")
    result = review_night(args.run, args.cluster / "Master/server_log.txt",
                     args.cluster.parents[1] / "client_log.txt", args.world, args.day)
    print(json.dumps(result["reports"], ensure_ascii=False))
