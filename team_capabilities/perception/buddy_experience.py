"""Low-priority context only. No plans, RPCs or changes to survival thresholds."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import time

LABELS={'search':'搜索','collect':'采集','work':'采矿砍树等劳作','craft':'制作','place':'建造',
        'eat':'进食','farm_plot':'田间操作','start_meal':'开锅','harvest_meal':'取餐',
        'give_buddy':'交接','deploy':'移栽','fertilize':'施肥','dry_meat':'晾晒'}
OUTCOMES=('completed','failed','interrupted')
SLOTS=('buddy1','buddy2','buddy3','buddy4')
NOTE='极低权重，仅当现状同等可行时参考。不得据此发起任务、改变优先级或推断本局库存。搜索完成不等于找到食物。'
def folder():
    if os.getenv('DST_BUDDY_STATE'):return Path(os.environ['DST_BUDDY_STATE']).parent/'decision_history'
    return Path(os.getenv('DST_BUDDY_HOME') or Path(os.getenv('LOCALAPPDATA','.'))/'Fern-DST-Team')/'decision_history'

def summarize(path,exclude=None):
    """Last 4,000 verified result records, matching a queue in the same world and slot."""
    if not path.is_file():return {}
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.25)
    counts={}
    seen=set()
    try:
        rows=db.execute("""
        SELECT r.actor,r.world,r.action,r.detail,
          (SELECT q.detail FROM events q WHERE q.actor=r.actor AND q.world=r.world
           AND q.kind='action_queued' AND q.action=r.action AND q.id<r.id ORDER BY q.id DESC LIMIT 1)
        FROM events r WHERE r.kind='action_result' AND r.world<>? AND r.world<>'unassigned'
        ORDER BY r.id DESC LIMIT 4000""",(exclude or '',))
        for slot,world,action,result,queued in rows:
            if not queued or not action or slot not in SLOTS or not world or len(world)!=16:continue
            if any(c not in '0123456789abcdef' for c in world):continue
            if (slot,world,action) in seen:continue
            try:
                op=json.loads(queued).get('op')
                status=json.loads(result).get('status')
            except (ValueError,TypeError,AttributeError):continue
            if not isinstance(op,str) or op not in LABELS or status not in OUTCOMES:continue
            seen.add((slot,world,action))
            counts.setdefault(slot,{}).setdefault(op,Counter())[status]+=1
    finally:db.close()
    return {slot:{LABELS[k]:[c[t] for t in OUTCOMES] for k,c in group.items()} for slot,group in counts.items()}

def hint(summary,slot):
    group=summary.get(slot,{})
    rows=sorted(((k,v) for k,v in group.items() if sum(v)>=5),key=lambda kv:-sum(kv[1]))[:3]
    if not rows:return None
    return NOTE+' 过往动作（完成/失败/中断）'+'，'.join(k+' '+'/'.join(map(str,v)) for k,v in rows)

_cache=(None,0,{})
_busy=threading.Lock()
def _refresh(key):
    global _cache
    try:
        try:data=summarize(folder()/'decisions.sqlite3',key)
        except (sqlite3.Error,OSError,ValueError):data={}
        _cache=(key,time.monotonic(),data)
    finally:_busy.release()

def reference(world_id,slot):
    if not world_id or slot not in SLOTS:return None
    key=hashlib.sha256(str(world_id).encode()).hexdigest()[:16]
    previous,stamp,data=_cache
    if (key!=previous or time.monotonic()-stamp>120) and _busy.acquire(False):
        try:threading.Thread(target=_refresh,args=(key,),daemon=True,name='PriorOutcomes').start()
        except RuntimeError:_busy.release()
    if key==previous and time.monotonic()-stamp<300:return hint(data,slot)
    return None

def report():
    rows=summarize(folder()/'decisions.sqlite3')
    lines=['# 伙伴行动记录摘要','',time.strftime('本机快照 %Y-%m-%d %H:%M:%S'),
           '', '统计最近最多 4000 条可归属的动作回执，按世界、伙伴和动作编号去重。这里只列出已核实发起记录的动作。搜索完成只表示搜索动作结束。','',
           '这份人工查阅的快照包括当前存档。规划器只接收其他世界中同一槽位至少尝试过五次的统计，最多三项，仅供条件相同时参考。','',
           '| 伙伴槽位 | 动作 | 完成 | 失败 | 中断 |','|---|---|---:|---:|---:|']
    for slot in SLOTS:
        for k,v in sorted(rows.get(slot,{}).items(),key=lambda kv:-sum(kv[1])):
            lines.append('| '+' | '.join([slot,k,*map(str,v)])+' |')
    return '\n'.join(lines)+'\n'

if __name__=='__main__':print(report())
