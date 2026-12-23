"""Separate kill evidence, observed returns with food, and confirmed single-item transfers."""
import json
from pathlib import Path
from collections import Counter
from team_capabilities.combat.buddy_hunts import MEAT, RATIONS

def _records(p):
    if p.exists():
        with p.open(encoding="utf-8-sig") as f:
            for line in f:
                try: yield json.loads(line)
                except ValueError: continue

def summary(folder, *, trips=None):
    folder=Path(folder)
    returning=set()
    at_camp={}
    kills=Counter()
    arrivals=Counter()
    transfers=Counter()
    pending={}
    for e in _records(folder/"events.jsonl"):
        if e.get('kind')=="hunt":
            kills[(e.get("hunter") or "abigail",e.get("prefab"))]+=1
        if e.get("kind")!="sample":continue
        for slot,b in e.get("party",{}).items():
            if slot not in ("buddy1","buddy2","buddy3","buddy4"):continue
            if b.get("dead") or not b.get("bound",True):
                returning.discard(slot)
                at_camp.pop(slot,None)
                continue
            distance=(b.get("base") or {}).get("distance")
            if distance is None:continue
            if distance>12:returning.add(slot)
            held=b.get("inv")
            if distance<=8 and not isinstance(held,dict):
                returning.discard(slot)
                at_camp.pop(slot,None)
                continue
            if distance<=8 and slot in returning:
                returning.remove(slot)
                if trips is not None and slot in at_camp and sum(held.get(p,0) for p in MEAT)>at_camp[slot]:
                    trips[(slot,)]+=1
                for item in (*MEAT,"monstermeat"):
                    if held.get(item):arrivals[(slot,item)]+=held[item]
            if distance<=8:
                at_camp[slot]=sum(held.get(p,0) for p in MEAT)
    for e in _records(folder/"Fern-DST/logs/companion_agent.jsonl"):
        key=e.get("buddy_id"),e.get("action_id")
        if e.get("event")=="action_queued" and e.get("op")=="give_buddy":
            pending[key]=e.get("args") or {}
        if e.get("event")!="action_result":continue
        a=pending.pop(key,None)
        if not a or e.get("status")!="completed" or e.get("reason")!="one_item_transferred":continue
        if a.get("prefab") in (*RATIONS,"monstermeat"):
            transfers[(key[0],a.get("target_buddy_id"),a["prefab"])]+=1
    return kills,arrivals,transfers

def write(folder):
    folder=Path(folder)
    trips=Counter()
    data=(*summary(folder,trips=trips),trips)
    lines=["# 狩猎与分享","", "四位伙伴的击杀、携肉回营和单件交接按各自回执或快照分开统计。普通肉包括生大肉、小肉、蛙腿和鸡腿。回营携带量可能重复计入随身口粮。离营超过12单位、回到8单位内且普通肉总数高于上次营地快照才记一次净增，不能据此证明来源。交接另含熟肉、肉干和肉丸，怪物肉只作锅料。没有记录时不推算。",""]
    for title,counts in zip(("击杀记录","从营地外返回时携带","成功交接","普通肉净增回营趟数"),data):
        lines+=["## "+title,""]
        lines+=["- "+" → ".join(map(str,key))+" × "+str(n) for key,n in counts.items()] or ["未记录"]
        lines+=[""]
    (folder/"hunt_report.md").write_text("\n".join(lines),encoding="utf8")
