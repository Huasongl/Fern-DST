"""Event-driven team strategy. The background worker cannot issue game RPCs."""
import asyncio
import json
import threading
import time

from team_capabilities.perception.buddy_strategy import Survey, SLOTS, JOBS, ROLES, compact, normalize, event_key, payload
from team_capabilities.perception.safety import immediate_risk

BRIEF = """为饥荒联机版四人定下一阶段的持续分工。长期目标为全员活过冬、可持续产粮、建家储备。
一本只解锁能力，平行备燃料、锅、肉、恢复和种植。按路程、工具、风险、库存和近期发现决定分工。
肥鱼温蒂优先蜘蛛丝、蛙腿和鱼；小克管家；阿吉矿木、制炭；米妮先备矛盔再狩猎。专长可替换。
优质矿区保持开采，20金40木是全队首趟参考，首金可就近交接。粮食天数只估计本人随身可吃的量。
无工具选local走原有补工具流程。区域只引导路线。未经确认不能认定物资已到手。仅输出JSON，不使用工具。
每人一项，jobs键恰好覆盖四位。job只能选""" + ','.join(JOBS) + """。area是当前areas中的id或null。
格式 {"jobs":{"buddy1":{"job":"silk","area":null},"buddy2":{"job":"camp","area":null},"buddy3":{"job":"mine","area":null},"buddy4":{"job":"hunt","area":null}}}
"""


def identity(r):
    o=r.get("observation") or {}
    return ((o.get("world") or {}).get("world_id"), (o.get("buddy") or {}).get("guid"), r.get("intent_version"))


def allowed(r):
    c=r.get("interaction") or {}
    o=r.get("observation") or {}
    return (c.get('enabled') and c.get('mode')=='autonomous' and not c.get('messages')
            and not c.get('instruction') and not r.get('is_self') and not o.get('is_self')
            and o.get("bound") and not (o.get("buddy") or {}).get("dead"))


def request(fn, spec, state, prev, sid, world, cancel):
    from team_capabilities.observability import model_metrics
    start=time.monotonic()
    usage={}
    failure=None
    prompt=''
    try:
        body=payload(state,prev if sid else None)
        prompt=BRIEF+compact(body)
        text, newsid, usage=fn(spec,prompt,sid,cancel)
        jobs=normalize(json.loads(text),state)
        return jobs,newsid
    except Exception as exc:
        failure=type(exc).__name__
        raise
    finally:
        model_metrics.record(world_id=world,slots=list(state['actors']),backend="codex",
            model=spec.get('model'),effort=spec.get('effort'),resumed=bool(sid),lane="strategy",
            latency_ms=(time.monotonic()-start)*1000,ok=not failure,error_type=failure,
            prompt_chars=len(prompt),usage=usage)


class Director:
    def __init__(self):
        self.world=None
        self.survey=Survey()
        self.jobs={}
        self.owners={}
        self.prev=None
        self.current=None
        self.sid=None
        self.rounds=0
        self.pending=None
        self.cancel=None
        self.requested=None
        self.signature=None
        self.next_call=self.refresh=self.last_change=0
        self.failures=0
        self.stalled=set()
        self.last_leg={}
        self.idle_since={}
        self.last_report=None

    def stop(self):
        if self.cancel:self.cancel.set()
        if self.pending:
            self.pending.cancel()
            if self.pending.done() and not self.pending.cancelled():self.pending.exception()
        self.pending=None

    def reset(self):
        self.stop()
        self.__init__()

    def accept(self, rows, owners, jobs):
        for slot,mission in jobs.items():
            r=rows.get(slot) or {}
            if (not allowed(r) or identity(r)!=owners[slot] or immediate_risk(r['observation'])):
                continue
            self.jobs[slot]=mission
            self.owners[slot]=owners[slot]

    def update(self, rows, now, fn, spec):
        # Only one world, one matching Codex backend and four autonomous slots.
        for row in rows.values():
            row.pop('_strategy', None)
        worlds={identity(r)[0] for r in rows.values() if identity(r)[0]}
        if len(worlds)!=1 or set(rows)!=set(SLOTS) or not all(identity(r)[0] for r in rows.values()):
            self.reset()
            return False
        world=next(iter(worlds))
        if world!=self.world:
            self.reset()
            self.world=world
        if self.pending and self.pending.done():
            state,owners,started=self.requested
            done,self.pending=self.pending,None
            try:
                jobs,sid=done.result()
                if now-started>60:raise TimeoutError("expired strategy")
            except (Exception,asyncio.CancelledError) as exc:
                self.sid=None
                self.rounds=0
                self.failures=min(4,self.failures+1)
                self.next_call=now+min(120,10*(2**self.failures))
                print("strategy fallback",type(exc).__name__,flush=True)
            else:
                self.accept(rows,owners,jobs)
                self.prev,self.sid=state,sid
                self.rounds+=1
                self.signature=event_key(state)
                self.failures=0
                self.last_change=now
                self.next_call=max(self.next_call,now+10)
        if self.pending and now-self.requested[2]>50:
            self.cancel.set()
        for slot,r in rows.items():
            if not allowed(r) or self.owners.get(slot)!=identity(r):
                self.jobs.pop(slot,None)
                self.owners.pop(slot,None)
        if self.current is None or now>=self.refresh:
            self.refresh=now+2
            tick=max((r['observation'].get('sampled_at') or 0) for r in rows.values())
            self.current=self.survey.summary(rows,tick,self.jobs)
        state=self.current
        reason=event_key(state)
        if (not self.pending and now>=self.next_call and any(allowed(r) for r in rows.values())
                and not any((r.get('interaction') or {}).get('messages') or
                            (r.get('interaction') or {}).get('instruction') for r in rows.values())
                and (reason!=self.signature or now-self.last_change>=180 or self.stalled)):
            if self.rounds>=10:
                self.sid=None
                self.rounds=0
            self.stalled.clear()
            self.cancel=threading.Event()
            self.requested=(state,{k:identity(r) for k,r in rows.items()},now)
            self.pending=asyncio.create_task(asyncio.to_thread(request,fn,spec,state,self.prev,self.sid,world,self.cancel))
            self.next_call=now+40
        for slot,r in rows.items():
            if not allowed(r):continue
            mission=self.jobs.get(slot) or {'job':ROLES[slot]}
            job=mission['job']
            resource=dict(mine='goldnugget',hunt='froglegs',fish='pondfish',silk='silk',
                          camp='rocks',deliver='goldnugget').get(job,job)
            r['_strategy']=dict(job=job,resource=resource,areas=state['areas'],
                area=mission.get('area'),needs=state['needs'],guard_gold=state['guard_gold'],
                guard_days=state['actors']['buddy4'].get('food_days',0))
        return True

def use_team(cfg, rows, backend):
    from team_capabilities.runtime.buddy_config import backend_for,backend_signature
    from team_capabilities.camp.buddy_foundation import survival_goal
    if (cfg.get("team_strategy",True) is not True or not cfg.get("shared_codex_planner")
            or set(rows)!=set(SLOTS) or not callable(getattr(backend,"team_strategy",None))):return
    specs=[backend_for(k,cfg) for k in SLOTS]
    if (any(s.get('type')!='codex' or s.get('session_mode','persistent')!='persistent'
            for s in specs) or len({backend_signature(s) for s in specs})!=1):return
    # A player message reserves its actor. Keep the team memory and the
    # pending result for the others, but never replace a different goal.
    if any(not survival_goal(dict(r, interaction=dict(r.get("interaction") or {}, messages=[])))
           or not (r.get('observation') or {}).get('buddy')
           or (r.get('interaction') or {}).get('mode')!='autonomous'
           or not (r.get('interaction') or {}).get('enabled') for r in rows.values()):return
    return specs[0]
