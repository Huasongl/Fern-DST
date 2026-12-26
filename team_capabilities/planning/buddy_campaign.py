"""Event-driven team strategy. The background worker cannot issue game RPCs."""
import asyncio
import json
import threading
import time

from team_capabilities.perception.buddy_strategy import Survey, SLOTS, JOBS, ROLES, compact, normalize, event_key, payload
from team_capabilities.perception.safety import immediate_risk

BRIEF = """为饥荒联机版四人定下一阶段的持续分工。长期目标为全员活过冬、可持续产粮、建家储备。
一本只解锁能力，平行备燃料、锅、肉、恢复和种植。按路程、工具、风险、库存和近期发现决定分工。
解锁一本后优先合做首锅，备齐石砖、木炭、树枝和填料。能做肉丸先做菜，没锅找火烤熟，一次一份，绝不直接吃生肉。缺火先用安全口粮。
肥鱼温蒂优先蜘蛛丝、蛙腿和鱼；小克管家；阿吉矿木、制炭；小妮先备矛盔再狩猎。专长可替换。
优质矿区保持开采，20金40木是全队首趟参考，首金可就近交接。粮食天数只估计本人随身可吃的量。
无工具选local走原有补工具流程。区域只引导路线。未经确认不能认定物资已到手。仅输出JSON，不使用工具。
historical_mines 是本局旧线索。缺护卫装备、石料且没有明确矿点时，派有镐且吃饱的队员 mine、area 留空，本地先复查陆地再判断能否开采。
造锅缺木炭时优先让带斧和火把的阿吉做 charcoal，其他人补石料。只允许在远离营地的安全孤树制炭。队员挨饿先解决熟食。
每人一项，jobs键恰好覆盖四位。job只能选""" + ','.join(JOBS) + """。area是当前areas中的id或null。
同时写 dialogue 数组，可选一个有新情况的队员，遇险时可优先求救或提醒队友，用第一人称说句生动自然的中文，最好十八字内。
每项含 speaker（与 jobs 同一套角色键）和 text（纯台词）。肥鱼细腻，小克爱接梗，阿吉务实，小妮爽快。
根据刚发现的猎场、包里变化、困难或分工取舍说具体的事，别复述任务表、念坐标、套用开场白或把打算当成果。
偶尔让另一个安全队员顺着第一句接梗或补充线索，最多两人两句。不为聊天派任务。没合适的事可留空。
输出含 jobs 和 dialogue 的对象，黄昏可选 fireside。jobs 格式 {"buddy1":{"job":"silk","area":null},"buddy2":{"job":"camp","area":null},"buddy3":{"job":"mine","area":null},"buddy4":{"job":"hunt","area":null}}
possible_nest_areas 仅为见过高脚鸟的找巢线索，没看到巢不能说找到巢。小妮缺装备先到安全矿点，别赤手追鸟。
夜里结合 day_notes 聊当天实际遇到的事和明天的打算。黄昏有 day_notes 时可另附 fireside 数组，格式同 dialogue，
预写一段等今晚在火边再聊的回忆，用过去时，别虚构成果或承诺未来库存。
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


def dialogue(raw):
    """Optional lines never decide whether a valid work plan is accepted."""
    lines = raw.get("dialogue")
    result = []
    if isinstance(lines, list):
        for item in lines[:2]:
            if not isinstance(item, dict):
                break
            who, text = item.get("speaker"), item.get("text")
            if (who not in SLOTS or not isinstance(text, str) or not text.strip()
                    or len(text) > 40 or not text.isprintable() or text.strip().startswith("/")
                    or any(who == actor or text.strip() == said for actor, said in result)):
                break
            result.append((who, text.strip()))
    return tuple(result)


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
        raw=json.loads(text)
        jobs=normalize(raw,state)
        night=dialogue({"dialogue":raw.get("fireside")}) if state.get("phase")=="dusk" and state.get("day_notes") else ()
        return jobs,newsid,dialogue(raw),night
    except Exception as exc:
        failure=type(exc).__name__
        raise
    finally:
        model_metrics.record(world_id=world,slots=list(state['actors']),backend="codex",
            model=spec.get('model'),effort=spec.get('effort'),resumed=bool(sid),lane="strategy",
            latency_ms=(time.monotonic()-start)*1000,ok=not failure,error_type=failure,
            prompt_chars=len(prompt),usage=usage)


class Director:
    def __init__(self,cache_root=None):
        self.cache_root=cache_root
        self.cache=None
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
        self.pending_dialogue=None
        self.fireside=None

    def take_dialogue(self):
        report, self.pending_dialogue = self.pending_dialogue, None
        return report

    def stop(self):
        self.pending_dialogue=None
        self.fireside=None
        if self.cancel:self.cancel.set()
        if self.pending:
            self.pending.cancel()
            if self.pending.done() and not self.pending.cancelled():self.pending.exception()
        self.pending=None

    def reset(self):
        self.stop()
        self.__init__(self.cache_root)

    def suspend(self):
        # Temporary roster loss invalidates commands, not the world's geography.
        # A confirmed change of world still does a full reset in update().
        if self.world is None:return
        world,survey,cache=self.world,self.survey,self.cache
        self.reset()
        self.world,self.survey,self.cache=world,survey,cache

    def accept(self, rows, owners, jobs):
        accepted=set()
        for slot,mission in jobs.items():
            r=rows.get(slot) or {}
            if (not allowed(r) or identity(r)!=owners[slot] or immediate_risk(r['observation'])):
                continue
            self.jobs[slot]=mission
            self.owners[slot]=owners[slot]
            accepted.add(slot)
        return accepted

    def update(self, rows, now, fn, spec):
        # Only one world, one matching Codex backend and four autonomous slots.
        for row in rows.values():
            row.pop('_strategy', None)
        worlds={identity(r)[0] for r in rows.values() if identity(r)[0]}
        if len(worlds)!=1 or set(rows)!=set(SLOTS) or not all(identity(r)[0] for r in rows.values()):
            self.suspend()
            return False
        world=next(iter(worlds))
        if world!=self.world:
            self.reset()
            self.world=world
        if self.pending and self.pending.done():
            state,owners,started=self.requested
            done,self.pending=self.pending,None
            try:
                jobs,sid,lines,night=done.result()
                if now-started>60:raise TimeoutError("expired strategy")
            except (Exception,asyncio.CancelledError) as exc:
                self.sid=None
                self.rounds=0
                self.failures=min(4,self.failures+1)
                self.next_call=now+min(120,10*(2**self.failures))
                print("strategy fallback",type(exc).__name__,flush=True)
            else:
                accepted=self.accept(rows,owners,jobs)
                self.pending_dialogue=None
                # A valid warning does not require accepting a job during danger.
                if lines and now-started<=30:
                    turns=[]
                    for k,text in lines:
                        if k not in rows or not allowed(rows[k]) or identity(rows[k])!=owners[k]:break
                        turns.append((k,text,owners[k]))
                    if turns:self.pending_dialogue=(now,tuple(turns))
                if night and all(k in accepted for k,_ in night):
                    self.fireside=(state['day'],tuple((k,text,owners[k]) for k,text in night))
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
            if self.cache_root and not self.cache:
                from team_capabilities.perception.survey_cache import SurveyCache
                self.cache=SurveyCache(self.cache_root,world)
                self.cache.restore(self.survey,tick)
            self.current=self.survey.summary(rows,tick,self.jobs)
            if self.cache:self.cache.save(self.survey,tick)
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
                mineral_scouts=self.survey.mineral_scouts(),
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
