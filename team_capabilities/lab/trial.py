"""One process per run, one fresh controller per retry, no live-world actions."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime

from team_capabilities.lab import TARGET_NIGHT

from team_capabilities.lab.review import BASE, Day, LABELS, RECIPES, ROLES, ROOT, compose, dump, read, reflect, stats, write


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def status(root, phase, **extra):
    dump(root/"status.json", dict(at=now(), phase=phase, pid=os.getpid(), **extra))


def render(role, history):
    lines = [f"# {ROLES[role]} · 单人 {TARGET_NIGHT} 夜实测", "",
             "每行来自一次实际尝试。生命、饱食、理智取当晚检查或倒下时的最后观测。设施只列当天亲眼见到的。",
             "", "|日|轮|结论|生命 / 饱食 / 理智|AI 成功 / 发起|曾见设施|复盘要点|",
             "|---|---|---|---|---|---|---|"]
    for r in history:
        values = " / ".join(str(round(r["end"][key])) for key in ("health","hunger","sanity"))
        calls = r["planning"]
        findings = "、".join(LABELS[k] for k in r["signals"]) or "未触发专项提醒"
        buildings = "、".join(r["buildings_seen"]) or "未记录"
        lines.append(f'|{r["day"]}|{r["attempt"]}|{"通过" if r["passed"] else "回档"}|{values}|'
                     f'{calls.get("model_ok",0)} / {calls.get("model_start",0)}|{buildings}|{findings}|')
    lines.extend(["","## 逐夜分析与待验证的改动",""])
    for r in history:
        notes = r.get("analysis") or {}
        lines.append(f'### 第 {r["day"]} 天第 {r["attempt"]} 轮')
        lines.extend(["", notes.get("finding","已保存观测数据，缺少模型分析。"),
                      notes.get("next",""),notes.get("gap",""),""])
    return "\n".join(lines)+"\n"


def next_day(history):
    done = 0
    for r in history:
        if r["day"] != done+1:
            raise RuntimeError("Inconsistent review order")
        done += int(r["passed"])
    return done+1


def night_due(world, elapsed):
    if world["phase"] != "night":
        return False
    length = (world.get("phase_duration_seconds") or {}).get("night")
    left = world.get("seconds_until_next_phase")
    if length and left is not None:
        return length-left >= min(15, length/2)
    return elapsed >= 15


def terminal_observation(engine, role, number, previous):
    """Only a confirmed death can replace a missing companion snapshot."""
    if not previous:
        return None
    check = engine.status()
    if not check.get("dead") or check.get("character") != role or check.get("day") != number:
        return None
    return dict(world=dict(day=number,phase=check["phase"]),
                buddy=dict(previous,prefab=role,dead=True,health=0))


def observed_sites(lane, role, history):
    """Landmarks survive process changes as hints, never as reusable server GUIDs."""
    binding = lane/"engine"/"bound-world.txt"
    world = binding.read_text(encoding="utf8").strip() if binding.is_file() else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",world):
        return []
    cutoffs = {}
    for row in history:
        run = row.get("run")
        if (row.get("role")==role and row.get("passed") and not row.get("interrupted")
                and isinstance(run,str) and re.fullmatch(r"[0-9-]+",run) and row.get("at")):
            cutoffs[run] = datetime.fromisoformat(row["at"]).timestamp()
    sites = {}
    for run, end in cutoffs.items():
        root = lane/"attempts"/run/"Fern-DST"
        # The graph may contain later exploration. Only use its scoped path for identity.
        log = root/"logs/companion_agent.jsonl"
        if not log.is_file() or not (root/"data/agent_memory/worlds"/world/"world_graph.json").is_file():
            continue
        with log.open(encoding="utf8") as stream:
            for line in stream:
                if '"recent_buildings"' not in line:
                    continue
                try:
                    event = json.loads(line)
                    if datetime.fromisoformat(event["timestamp_utc"]).timestamp()>end:
                        continue
                except (KeyError, ValueError, TypeError):
                    continue
                if event.get("event")!="observation" or event.get("buddy_id")!="buddy1":
                    continue
                for site in event.get("recent_buildings") or ():
                    prefab, x, z = site.get("prefab"), site.get("x"), site.get("z")
                    if prefab not in RECIPES or not all(type(v) in (int,float) and math.isfinite(v) for v in (x,z)):
                        continue
                    key = (prefab,round(x,1),round(z,1))
                    if site.get("status")=="observed":
                        sites[key] = event["timestamp_utc"]
                    elif site.get("status") in ("missing","unavailable"):
                        sites.pop(key,None)
    return sorted(sites,key=sites.get,reverse=True)[:8]


def past_food_sites(lane, role, history, *, clusters=False):
    """Legacy dawn hints, or berry patches observed across accepted days."""
    passed = {}
    for row in history:
        run, day = row.get("run"), row.get("day")
        if (row.get("role")==role and row.get("passed") is True and not row.get("interrupted")
                and type(day) is int and isinstance(run,str) and re.fullmatch(r"[0-9-]+",run)):
            passed[day] = run
    if not passed:
        return []
    dawn = max(passed)+1
    folder = lane/"engine"/"checkpoints"/str(dawn)
    binding = lane/"engine"/"bound-world.txt"
    archive = folder/"observed-map.json"
    if not binding.is_file() or (archive.is_file() and not clusters):
        return []
    world = binding.read_text(encoding="utf8").strip()
    status = read(folder/"status.json",{})
    def numeric(v):
        return type(v) in (int,float) and math.isfinite(v)
    if (not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",world) or status.get("world_id")!=world
            or status.get("character")!=role or status.get("day")!=dawn or status.get("phase")!="day"
            or not numeric(status.get("x")) or not numeric(status.get("z"))):
        return []
    known = {}
    def record(item, seen, product, x, z):
        key = product,round(x,1),round(z,1)
        if key in known and seen<known[key][0]:
            return
        due = item.get("due")
        ripe = item.get("status")=="ripe"
        check = (clusters and item.get("status")=="growing" and numeric(due) and seen<due<=dawn)
        known[key] = seen, product=="pond" or ripe or check
    for run in dict.fromkeys(passed.values()):
        path = lane/"attempts"/run/"Fern-DST/data/agent_memory/worlds"/world/"world_graph.json"
        graph = read(path,{})
        if graph.get("version")!=1 or graph.get("world_id")!=world:
            continue
        for item in [*(graph.get("regrowth") or {}).get("plants",[]), *graph.get("pois",[])]:
            pond = item.get("prefab")=="pond"
            product = "pond" if pond else item.get("product")
            if product not in ("pond","cutgrass","berries","berries_juicy"):
                continue
            seen = item.get("fish_seen" if pond else "seen")
            x, z = item.get("x"), item.get("z")
            # Graph files can also contain a subsequent failed day. Ignore untagged
            # points, ambiguous rounded dawn times and the late part of the day.
            if (not all(numeric(v) for v in (seen,x,z)) or passed.get(int(seen))!=run
                    or not .01 <= seen%1 < .75):
                continue
            record(item,seen,product,x,z)
    def distance(key):
        return math.hypot(key[1]-status["x"],key[2]-status["z"])
    if clusters:
        # Newer dawns may contain only the final session's observations.
        # A more recent unripe or dug plant supersedes a stale harvest forecast.
        if archive.is_file():
            snapshot = read(archive,{})
            growth = snapshot.get("regrowth") or {}
            if (snapshot.get("world_id")!=world or snapshot.get("version")!=1
                    or not numeric(growth.get("now")) or growth["now"]>dawn+.1):
                return []
            for item in growth.get("plants",[]):
                seen,x,z=item.get("seen"),item.get("x"),item.get("z")
                if (item.get("product") in ("berries","berries_juicy") and
                        all(numeric(v) for v in (seen,x,z)) and 0<seen<=growth["now"]):
                    record(item,seen,item["product"],x,z)
        candidates={k for k,v in known.items() if v[1] and k[0] in ("berries","berries_juicy") and distance(k)<=180}
        patches=[]
        while len(candidates)>=2 and len(patches)<3:
            def nearby(k):
                return {other for other in candidates if math.hypot(k[1]-other[1],k[2]-other[2])<=16}
            center=min(candidates,key=lambda k:(-len(nearby(k)),distance(k),k))
            group=nearby(center)
            if len(group)<2:
                break
            patches.append((center[1],center[2],len(group),round(distance(center)),int(max(known[k][0] for k in group))))
            candidates-=group
        return patches
    result = []
    for key in sorted(known,key=distance):
        product,x,z = key
        seen,available = known[key]
        matching = [row for row in result if row[0]==product]
        if (not available or len(matching)>=3 or distance(key)>180 or
                any(math.hypot(x-row[1],z-row[2])<14 for row in matching)):
            continue
        result.append((product,x,z,int(seen)))
    return result


def refresh_guide(lane, attempt, role, history):
    guide = compose(role, history)
    sites = observed_sites(lane, role, history)
    if sites:
        guide += ("\n## 本图已通过日的旧地标（设施名、x、z）\n" +
                  json.dumps(sites,ensure_ascii=False) +
                  "\n只供选路，尚未确认仍在。优先核对当前 places。远处没有有效编号时可分段探路，"
                  "走近后再查实际位置、可用科技与燃料，不能用旧编号或据此声称已到达。\n")
    old_food = past_food_sites(lane,role,history)
    patches = past_food_sites(lane,role,history,clusters=True)
    if patches:
        guide += ("\n## 本图可复查的成片浆果丛（中心x、z、曾见株数、距清晨位置约几单位、最近观测日）\n"
                  + json.dumps(patches) + "\n仅含曾可采或按旧记录可能已长回的灌木。并非当前成熟数，可能已采空或需补肥。"
                  "与单株比较绕路成本，靠近时按现场重新判断。能否遇见火鸡也要看现场。\n")
    if old_food:
        guide += ("\n## 本图往日所见（种类、x、z、观测日）\n" + json.dumps(old_food) +
                  "\n这是清晨附近可复查的旧记录。草或浆果当时可采，今天需重新观察。池塘是可能遇蛙的地方，"
                  "不保证有蛙，也不等于有钓具。按当前缺口、距离和风险选择，现场落空便换点。\n")
    write(lane/"guide.md", guide)
    write(attempt/"guide.md", guide)
    return hashlib.sha256(guide.encode("utf8")).hexdigest()


def dawn_map(attempt, checkpoint, role, day, world_id, *, restore):
    """Keep only the observed map from this dawn, never a later retry's map or task board."""
    if not isinstance(world_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", world_id):
        return False
    info = read(checkpoint/"status.json", {})
    if (info.get("world_id") != world_id or info.get("character") != role
            or info.get("day") != day or info.get("phase") != "day"):
        return False
    local = attempt/"Fern-DST/data/agent_memory/worlds"/world_id/"world_graph.json"
    archive = checkpoint/"observed-map.json"
    source, dest = (archive, local) if restore else (local, archive)
    if not source.is_file() or dest.exists():
        return False
    graph = read(source, {})
    if graph.get("version") != 1 or graph.get("world_id") != world_id:
        return False
    observed_at = (graph.get("regrowth") or {}).get("now")
    if isinstance(observed_at, (int, float)) and observed_at > day + .1:
        return False
    dump(dest, {k:graph[k] for k in ("version","world_id","cells","products","pois","regrowth") if k in graph})
    return True


def run(role, lane, attempt, history, restore):
    from team_capabilities.lab.controller import prepare_lab
    prepare_lab(attempt, role)
    from team_capabilities.lab.controller import LabController
    from team_capabilities.lab.engine import LabEngine
    from transport.http_bridge import BridgeError
    engine = LabEngine(list(ROLES).index(role)+1, role, run_dir=lane/"engine")
    ctl = None
    n = next_day(history)
    previous = lane/"interrupted.json"
    notes = [dict(r,interrupted=True) for r in read(previous, [])]
    guide_hash = refresh_guide(lane, attempt, role, notes+history)
    log = attempt/"controller.jsonl"
    status(lane, "loading", day=n, attempt=attempt.name)
    try:
        initial = engine.restore(n) if restore else engine.start()
        if initial["day"] != n or initial["phase"]!="day" or initial["dead"]:
            raise RuntimeError("Expected a live dawn checkpoint")
        if initial.get("invincible"):
            raise RuntimeError("Trials require vulnerable actors")
        checkpoint = engine.checkpoint(n)
        if restore:
            dawn_map(attempt, checkpoint, role, n, initial.get("world_id"), restore=True)
        ctl = LabController(engine.bridge, role, attempt)
        ctl.start()
        day, reviewed = Day(role,n), False
        offset = 0
        night_since = last_frame = last_publish = last_trace = 0
        last_time = None
        changed = time.monotonic()
        next_probe = changed
        with (attempt/"frames.jsonl").open("a", encoding="utf8") as out:
            while True:
                if (lane/"STOP").exists():
                    status(lane,"stopped",day=n)
                    return 0
                if ctl.error:
                    raise RuntimeError("Controller failure: "+str(ctl.error)[:180])
                if engine.proc.poll() is not None:
                    raise RuntimeError("DST server exited")
                tick = time.monotonic()
                if tick-changed>45:
                    raise RuntimeError("No advancing world clock")
                obs = None
                if tick-changed >= 3 and tick >= next_probe:
                    next_probe = tick+3
                    obs = terminal_observation(engine,role,n,day.last)
                if obs is None:
                    try:
                        obs = engine.bridge.member_call("observe","buddy1")["state"]["companion"]
                    except (BridgeError,KeyError,RuntimeError,TimeoutError,ConnectionError):
                        time.sleep(.25)
                        continue
                w, b = obs.get("world") or {}, obs.get("buddy") or {}
                if not b or not w.get("day"):
                    time.sleep(.25)
                    continue
                key = (w["day"], w["phase"], w.get("time"), w.get("seconds_until_next_phase"))
                if key != last_time:
                    changed, last_time = tick,key
                if tick-last_frame < .45:
                    time.sleep(.12)
                    continue
                last_frame = tick
                if w["day"] != n:
                    if not reviewed or w["day"]!=n+1 or w["phase"]!="day":
                        raise RuntimeError("Night was not verified")
                    n += 1
                    ctl.pause()
                    checkpoint = engine.checkpoint(n)
                    dawn_map(attempt, checkpoint, role, n, initial.get("world_id"), restore=False)
                    ctl.resume()
                    day, reviewed, night_since = Day(role,n),False,0
                    offset = log.stat().st_size if log.exists() else 0
                board = ((ctl.snapshot().get("members") or {}).get("buddy1") or {}).get("current_task_board") or {}
                day.observe(obs,board)
                dead = b.get("dead") or b["health"]<=0
                if tick-last_trace>5 or dead:
                    out.write(json.dumps(dict(at=now(),day=n, **day.last,
                        tasks=[dict(type=(t.get("target") or {}).get("type"),
                                    item=(t.get("target") or {}).get("prefab"),status=t.get("status"),
                                    reason=t.get("blocked_reason")) for t in board.get("tasks") or []]),
                        ensure_ascii=False)+"\n")
                    out.flush()
                    last_trace=tick
                if tick-last_publish>10:
                    counts = stats(log,offset)
                    status(lane,"running",day=n, attempt=attempt.name, last=day.last, planning=counts)
                    if not counts.get("model_ok") and counts.get("model_error",0)>=3:
                        raise RuntimeError("No successful model response after three failures")
                    last_publish=tick
                if w["phase"]=="night" and not night_since:
                    night_since=tick
                if not dead and (reviewed or not night_due(w,tick-night_since)):
                    continue
                ctl.pause()
                engine.pause()
                checked = engine.status()
                if checked["day"]!=n or checked.get("character")!=role:
                    raise RuntimeError("Paused state not matched to this character")
                if checked.get("dead"):
                    day.last.update(dead=True, health=0)
                    if checked.get("death_source"):
                        day.last["death_source"]=checked["death_source"]
                counts = stats(log,offset,day.targets,day.pickups)
                if reviewed:
                    # A death between review and dawn invalidates that night's pass.
                    dump(attempt/"revoked-night.json",history.pop())
                if not counts.get("model_ok") or not counts.get("board_model"):
                    raise RuntimeError("No accepted AI plan for this day")
                status(lane,"review", day=n,attempt=attempt.name)
                row = day.review(counts)
                if type(checked.get("web_entries")) is int:
                    row["web_entries"] = checked["web_entries"]
                row.update(at=now(), attempt=1+sum(t["day"]==n for t in history),
                           guide_hash=guide_hash, run=attempt.name)
                row["analysis"] = reflect(attempt,row,history)
                history.append(row)
                dump(lane/"reviews.json", history)
                dump(attempt/f"night-{n}.json",row)
                write(lane/"report.md",render(role,history))
                guide_hash=refresh_guide(lane,attempt,role,notes+history)
                if not row["passed"]:
                    status(lane,"retry",day=n,causes=row["failures"])
                    return 10
                if n==TARGET_NIGHT:
                    status(lane,"complete",day=n,passed=n)
                    return 0
                reviewed=True
                engine.resume()
                # No RPC frames arrive while the engine is paused for the reviewer.
                # Wait for a fresh game snapshot before re-enabling the planner.
                engine.wait_observed(lambda o: (o.get("buddy") or {}).get("prefab")==role,
                                     member_id="buddy1", timeout=15)
                ctl.resume()
                changed = time.monotonic()
    finally:
        try:
            if ctl:
                ctl.stop()
        finally:
            engine.stop()


def supervise(role):
    lane = ROOT / role
    lane.mkdir(parents=True,exist_ok=True)
    with (lane/"runner.lock").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while not (lane/"STOP").exists():
            history = read(lane/"reviews.json", [])
            n = next_day(history)
            if n>TARGET_NIGHT:
                return 0
            run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            attempt=lane/"attempts"/run_id
            attempt.mkdir(parents=True)
            with (attempt/"process.log").open("wb") as log:
                cmd=[sys.executable,"-B","-m","team_capabilities.lab.trial",role,"--worker",run_id]
                result=subprocess.run(cmd, cwd=BASE,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if result.returncode!=10:
                return result.returncode
            time.sleep(2)
    return 0


def main():
    p=argparse.ArgumentParser()
    p.add_argument("role",choices=ROLES)
    p.add_argument("--worker")
    args=p.parse_args()
    if not args.worker:
        return supervise(args.role)
    if not all(c.isdigit() or c=="-" for c in args.worker):
        p.error("Invalid attempt")
    lane=ROOT/args.role
    attempt=lane/"attempts"/args.worker
    history=read(lane/"reviews.json",[])
    n=next_day(history)
    if n>TARGET_NIGHT:
        return 0
    try:
        checkpoint=lane/"engine"/"checkpoints"/str(n)/"status.json"
        if history and history[-1]["passed"] and not checkpoint.exists():
            # A process may stop between night review and the next dawn.
            # Keep that review as evidence but repeat the interrupted day.
            prev=lane/"engine"/"checkpoints"/str(n-1)/"status.json"
            if not prev.is_file():
                raise RuntimeError("No checkpoint for interrupted night")
            interrupted=history.pop()
            dump(attempt/"interrupted-night.json",interrupted)
            dump(lane/"interrupted.json",read(lane/"interrupted.json",[])+[interrupted])
            dump(lane/"reviews.json",history)
            write(lane/"report.md",render(args.role,history))
            checkpoint=prev
        if history and not checkpoint.exists():
            raise RuntimeError("Missing required dawn checkpoint")
        return run(args.role,lane,attempt,history,checkpoint.exists())
    except Exception as exc:
        traceback.print_exc()
        status(lane,"blocked", day=next_day(history), attempt=args.worker, error=type(exc).__name__)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
