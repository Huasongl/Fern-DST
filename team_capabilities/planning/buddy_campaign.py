"""Event-driven team strategy. The background worker cannot issue game RPCs."""
import asyncio
import json
import threading
import time

from team_capabilities.perception.buddy_strategy import Survey, SLOTS, JOBS, compact, normalize, event_key, payload
from team_capabilities.perception.safety import immediate_risk

BUILD_FOCUS = (
    "全程以建家和持续供给为主，紧急先自救。按现场、路程、持料和已有负责人动态分工，可换人或拒绝。"
    "核对已建和缺料，有料先建，缺什么补什么。野果萝卜顺手补给，不为凑整组耽误施工。"
    "对照当前人物特长、饮食和恢复方式，选择最有价值的机会。职责随现场变化。"
    "移栽也是建设。有铲沿路挖成熟野草、树苗和浆果丛，带回按种类分区种，优先给缺肥的植株施肥。"
    "苗在包里不算种好，缺肥不算稳定产出。根据季节推进二本、帐篷、储藏保鲜和保暖，维护农田、移栽区与肉源，已完成不重复。"
    "有竿有鱼才安排下竿，无竿不为钓鱼跑塘。火把先保照明，点树后离火、白天收起火把，树烧完就砍，捡到炭才计数。"
)

BRIEF = BUILD_FOCUS + """
根据本轮实际成员安排下一阶段分工。各自带光、路粮和装备开荒，共用一个家，按实有条件发展生产。nursery 是移栽进度，carried 为背包苗，planted 为营地实种数，barren 为其中待施肥数，未观测时先核实。用 local 或 camp 衔接现场移栽。
一本解锁后优先合做首锅，备齐石砖、木炭、树枝和填料。能做肉丸先做菜，没锅找火烤熟，一次一份，缺火先用安全口粮。
needs 为按已建项目扣除随身物资的估缺，首金可就近交接。粮食天数只估计本人随身可吃的量。
无工具选local走原有补工具流程。区域只引导路线。未经确认不能认定物资已到手。仅输出JSON，不使用工具。
historical_mines 是本局旧线索。根据实际角色与装备选择探矿、觅食、备炭或其他建设机会。点火交给现场防火检查。
每人一项，jobs键恰好覆盖当前actors。job只能选""" + ','.join(JOBS) + """。area是当前areas中的id或null。
同时写 dialogue 数组，可选一个有新情况的队员，遇险时可优先求救或提醒队友，用第一人称说句生动自然的中文，最好十八字内。
每项含 speaker（与 jobs 同一套角色键）和 text（纯台词）。按实际角色和眼前处境说话。
根据刚发现的猎场、包里变化、困难或分工取舍说具体的事，别复述任务表、念坐标、套用开场白或把打算当成果。
偶尔让另一个安全队员顺着第一句接梗或补充线索，最多两人两句。不为聊天派任务。没合适的事可留空。
输出含 jobs 和 dialogue 的对象，黄昏可选 fireside。jobs 的每个成员对应一项，例如 {"job":"silk","area":null}。
possible_nest_areas 仅为见过高脚鸟的找巢线索，没看到巢不能说找到巢。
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
        self.roster=None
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
        # A shared plan belongs to one world and the exact set of observed actors.
        for row in rows.values():
            row.pop('_strategy', None)
        worlds={identity(r)[0] for r in rows.values() if identity(r)[0]}
        if len(worlds)!=1 or len(rows)<2 or not set(rows).issubset(SLOTS) or not all(identity(r)[0] for r in rows.values()):
            self.suspend()
            return False
        world=next(iter(worlds))
        if world!=self.world:
            self.reset()
            self.world=world
        roster = {k: (identity(r)[1], ((r.get("observation") or {}).get("buddy") or {}).get("prefab"))
                  for k,r in rows.items()}
        if self.roster is not None and self.roster != roster:
            self.suspend()
        self.roster = roster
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
            mission=self.jobs.get(slot) or {'job':'local'}
            job=mission['job']
            if job=='fish' and 'fishingrod' not in state['actors'][slot].get('tools',()):
                job='local'
            resource=dict(mine='goldnugget',hunt='froglegs',fish='pondfish',silk='silk',
                          camp='rocks',deliver='goldnugget').get(job,job)
            r['_strategy']=dict(job=job,resource=resource,areas=state['areas'],
                mineral_scouts=self.survey.mineral_scouts(),
                area=mission.get('area'),needs=state['needs'],guard_gold=state['guard_gold'],
                guard_days=min((a.get('food_days',0) for a in state['actors'].values()
                                if a.get('role')=='wathgrithr'),default=0))
        return True

def use_team(cfg, rows, backend):
    from team_capabilities.runtime.buddy_config import backend_for,backend_signature
    from team_capabilities.camp.buddy_foundation import survival_goal
    if (cfg.get("team_strategy",True) is not True or not cfg.get("shared_codex_planner")
            or len(rows)<2 or not set(rows).issubset(SLOTS) or not callable(getattr(backend,"team_strategy",None))):return
    if not set(rows).issubset(cfg.get("buddies") or {}):return
    specs=[backend_for(k,cfg) for k in rows]
    if (any(s.get('type')!='codex' or s.get('session_mode','persistent')!='persistent'
            for s in specs) or len({backend_signature(s) for s in specs})!=1):return
    # A player message reserves its actor. Keep the team memory and the
    # pending result for the others, but never replace a different goal.
    if any(not survival_goal(dict(r, interaction=dict(r.get("interaction") or {}, messages=[])))
           or not (r.get('observation') or {}).get('buddy')
           or (r.get('interaction') or {}).get('mode')!='autonomous'
           or not (r.get('interaction') or {}).get('enabled') for r in rows.values()):return
    return specs[0]
