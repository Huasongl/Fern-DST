"""Generate a compact report from accepted lab attempts, never from live gameplay."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from datetime import datetime
import json
from team_capabilities.lab import TARGET_NIGHT
from team_capabilities.lab.review import ROOT, ROLES, read, write, valid_note

PHASES={"stopped":"已停","loading":"加载中","running":"运行中","retry":"回档中","review":"暂停复盘",
        "complete":"已通过当夜","blocked":"环境需检查"}
ITEMS={"torch":"火把","axe":"斧头","pickaxe":"镐","wathgrithrhat":"战盔","spear_wathgrithr":"战矛",
       "shovel":"铲子","backpack":"背包","charcoal":"木炭","goldnugget":"金子","meat":"大肉",
       "smallmeat":"小肉","froglegs":"蛙腿","meatballs":"肉丸","berries":"浆果","carrot":"胡萝卜"}
BUILDINGS={"researchlab":"一本","researchlab2":"二本","cookpot":"锅","firepit":"石火坑",
           "tent":"帐篷","icebox":"冰箱","dryingrack":"晾肉架","treasurechest":"箱子"}
WINTER_GEAR={"heatrock":"暖石","winterhat":"冬帽","beefalohat":"牛角帽","earmuffshat":"兔耳罩"}


def receipts(path: Path):
    queued, finished, jobs = {},set(),Counter()
    problems, ally = Counter(),{}
    if path.is_file():
        with path.open(encoding="utf8") as log:
            for line in log:
                try:
                    row=json.loads(line)
                except ValueError:
                    continue
                event, key = row.get("event"), row.get("action_id")
                if event=="action_queued" and key:
                    queued[key]=row.get("op")
                if event=="action_result" and key in queued and key not in finished:
                    finished.add(key)
                    if row.get("status")=="completed":
                        jobs[queued[key]]+=1
                    else:
                        problems[row.get("reason")]+=1
                if event=="observation" and row.get("sister"):
                    ally=row["sister"]
    return jobs, problems, ally


def construction(lane, passed, active):
    """Count completed builds once. Exclude rolled-back tails of a successful run."""
    runs = {}
    for r in passed:
        if r.get("at") and r.get("run"):
            runs[r["run"]] = datetime.fromisoformat(r["at"]).timestamp()
    if active:
        runs[active] = float("inf")
    totals = Counter()
    for run, limit in runs.items():
        if not all(c.isdigit() or c=="-" for c in run):
            continue
        path = lane/"attempts"/run/"Fern-DST/logs/companion_agent.jsonl"
        if not path.is_file():
            continue
        queued, done, fertilized = {}, set(), set()
        with path.open(encoding="utf8") as src:
            for line in src:
                if '"action_' not in line:
                    continue
                try:
                    row=json.loads(line)
                    if datetime.fromisoformat(row["timestamp_utc"]).timestamp() > limit:
                        continue
                except (ValueError, KeyError, TypeError):
                    continue
                key=row.get("action_id")
                if not key or key in done:
                    continue
                if row.get("event")=="action_queued":
                    queued[key]=(row.get("op"),row.get("args") or {})
                elif row.get("event")=="action_result" and key in queued:
                    done.add(key)
                    if row.get("status")!="completed":
                        continue
                    op,args=queued.pop(key)
                    reason=row.get("reason")
                    if op=="place" and reason=="new_structure_observed" and args.get("recipe_id") in BUILDINGS:
                        totals[BUILDINGS[args["recipe_id"]]]+=1
                    elif op=="craft" and reason=="inventory_increased" and args.get("recipe_id") in WINTER_GEAR:
                        totals[WINTER_GEAR[args["recipe_id"]]]+=1
                    elif op=="deploy" and reason=="deployed" and args.get("prefab")=="dug_berrybush":
                        totals["移栽浆果丛"]+=1
                    elif op=="fertilize" and reason=="fertilized":
                        totals["施肥"]+=1
                        if type(args.get("target_guid")) is int and args["target_guid"]>0:
                            fertilized.add(args["target_guid"])
                    elif (op=="collect" and reason=="inventory_increased" and not args.get("follow_guids")
                          and args.get("target_guid") in fertilized):
                        totals["施肥后同株采收"]+=1
    return totals


def first_pot(bag, built):
    if built.get("锅"):
        return "已有建锅回执"
    if not isinstance(bag,dict):
        return "等背包更新"
    bricks = max(0,3-bag.get("cutstone",0))
    missing = (("木炭",6-bag.get("charcoal",0)),("原石",bricks*3-bag.get("rocks",0)),
               ("树枝",6-bag.get("twigs",0)))
    needs = "、".join(f"{name} × {count}" for name,count in missing if count>0)
    if needs:
        return "缺"+needs
    if bricks:
        return f"原料齐，待做 {bricks} 块石砖"
    return "材料齐，待核实科技和放置"


def summary(root=ROOT):
    now=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    lines=[f"# 单人 {TARGET_NIGHT} 夜 · 三线实测", "", f"更新于 {now}。三个独立地表世界，按各自清晨检查点重试。复盘次数包含已记录的失败轮次，不能直接当作死亡次数。", "",
           "|角色|实局|通过夜数|已复盘尝试|最近生命 / 饱食 / 理智|通过日见过的设施|",
           "|---|---|---|---|---|---|"]
    sections=[]
    builds=["","## 建设进展","","|角色|建造、种植与备冬回执|木炭|石砖|原石|树枝|首锅进度|",
            "|---|---|---:|---:|---:|---:|---|"]
    for role,name in ROLES.items():
        lane=root/role
        history=read(lane/"reviews.json",[])
        state=read(lane/"status.json",{})
        passed=[r for r in history if r["passed"]]
        n=state.get("day",1)
        day=f'第 {n} 天 · '+PHASES.get(state.get("phase"),"待启动")
        frame=state.get("last") or {}
        if not frame and state.get("phase")=="complete" and passed:
            frame=passed[-1]["end"]
        active=state.get("attempt") if state.get("phase") in ("running","review") else None
        built=construction(lane,passed,active)
        report="、".join(f"{key} × {value}" for key,value in built.items()) or "暂无"
        bag=frame.get("inventory")
        stock="|".join(str(bag.get(key,0)) if isinstance(bag,dict) else "?" for key in
                       ("charcoal","cutstone","rocks","twigs"))
        builds.append(f"|{name}|{report}|{stock}|{first_pot(bag,built)}|")
        vitals=" / ".join(str(round(frame[k])) if frame.get(k) is not None else "?" for k in ("health","hunger","sanity"))
        facilities={b for r in passed for b in r["buildings_seen"]}
        buildings="、".join(label for key,label in BUILDINGS.items() if key in facilities) or "暂无通过夜记录"
        lines.append(f"|{name}|{day}|{len(passed)} / {TARGET_NIGHT}|{len(history)}|{vitals}|{buildings}|")
        sections.extend(["",f"## {name}",""])
        if frame:
            items=frame.get("inventory") or {}
            seen="、".join(f"{label} × {items[key]}" for key,label in ITEMS.items() if items.get(key))
            sections.append("最近记录的部分物资有"+seen+"。" if seen else "最近没有记录到重点物资。")
        run=state.get("attempt") or (history[-1].get("run") if history else None)
        if run and all(c.isdigit() or c=="-" for c in run):
            path=lane/"attempts"/run/"Fern-DST/logs/companion_agent.jsonl"
            jobs, problems, ally=receipts(path)
            sections.append(f"本次进程收到 {sum(jobs.values())} 条成功动作回执，其中搜索 {jobs['search']} 条、采集 {jobs['collect']} 条、制作 {jobs['craft']} 条。另有 {sum(problems.values())} 条未完成。")
            if role=="wendy":
                if ally:
                    sections.append(("阿比盖尔已就绪" if ally.get("ready") else "阿比盖尔未就绪")+f"，专项狩猎计数 {ally.get('hits','未知')}（仅指定状态下的青蛙和普通蜘蛛）。")
                if "sister_hits_today" in frame:
                    sections.append(f"本日观测期间，阿比盖尔对各类目标造成伤害的命中共 {frame['sister_hits_today']} 次。命中不等于击杀或取得食材。")
        if history:
            plan=Counter()
            for row in history:
                plan.update(row["planning"])
            sections.append(f"已复盘轮次共发起 {plan['model_start']} 次规划，模型成功 {plan['model_ok']} 次，提交 {plan['board_model']} 张任务单。")
            for k in ("finding","gap","next"):
                note=(history[-1].get("analysis") or {}).get(k)
                if valid_note(note):
                    sections.append(note)
            sections.append(f"[打开逐夜记录]({role}/report.md)")
        if (lane/"guide.md").is_file():
            sections.append(f"[查看本角色攻略]({role}/guide.md)")
    builds.extend(["","首锅需 6 木炭、3 石砖、6 树枝。原石须加工，每 3 块可制 1 石砖。"
                   "材料取各自最近的背包记录。回执统计已通过轮次和当前尝试，排除临时营火，次数不代表现存数量。",
                   "同株采收仅计同次运行中已施肥、随后单独采集且背包增加的记录。跨次重载和批量拾取不计，尚不能据此认定稳定产量。"])
    return "\n".join(lines+builds+sections)+"\n"


if __name__=="__main__":
    write(ROOT/"overview.md",summary())
