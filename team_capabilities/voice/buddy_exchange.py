"""Ephemeral peer speech. Never enqueue a user command or an extra planning turn."""
import threading,time,re,os
from math import hypot
from team_capabilities.perception.safety import by_fire, immediate_risk
from team_capabilities.runtime.buddy_config import buddy_names
from team_capabilities.voice.team_feed import post
from collections import deque
NAMES = buddy_names()
CHAT_INTERVAL = 90  # Solo minimum, team pacing hint only.
CASUAL_DEBOUNCE = 20
# The team planner supplies the full exchange in a single response.
# Text never enters the task board or produces another model request.
FOLLOW_INTERVAL = 120
FOLLOW_DELAY = 5
REPORT_TTL = 14


def speech_key(text):
    return re.sub(r'[\W_]+', '', text).casefold()


class PlanConversation:
    def __init__(self):
        self.pending=None
        self.last_follow={}
        self.recent=deque(maxlen=16)
        self.camp_pair=None

    @staticmethod
    def together(rows,speakers):
        idle={}
        for k,row in rows.items():
            o=row.get('observation') or {}
            if (row.get('active_task_id') or (o.get('action') or {}).get('status')=='running'
                    or (o.get('world') or {}).get('phase')!='night' or not by_fire(o)
                    or immediate_risk(o)):continue
            pos=(o.get("buddy") or {}).get("position") or {}
            if all(isinstance(pos.get(c),(int,float)) for c in ("x","z")):idle[k]=pos
        if not speakers or not all(k in idle for k in speakers):return False
        p=idle[speakers[0]]
        near={k for k,q in idle.items() if hypot(p['x']-q['x'],p['z']-q['z'])<=7}
        return len(near)>=2 and all(k in near for k in speakers)

    def fireside_turn(self, director, rows, channel, now):
        """Consume a dusk anecdote once, only with its intended listeners at camp."""
        from team_capabilities.planning.buddy_campaign import identity
        if not director.fireside or self.pending:return
        day,lines=director.fireside
        if any(k not in rows or identity(rows[k])!=owner for k,_,owner in lines):
            director.fireside=None
            return
        w=rows[lines[0][0]]['observation']['world']
        if w.get('day')!=day:
            director.fireside=None
            return
        speakers=tuple(k for k,_,_ in lines)
        if (w.get('phase')!='night' or not set(speakers)<=channel.available or
                any(k in speakers and now-t<22 for t,k,_ in channel.recent)):return
        if not self.together(rows,speakers):return
        director.fireside=None
        return now,lines,speakers

    def next_line(self,report,rows,channel,now,interrupted=False):
        from team_capabilities.planning.buddy_campaign import allowed, identity
        from team_capabilities.perception.safety import immediate_risk
        pending,self.pending=self.pending,None
        if interrupted or not channel.local_active or any(
                (r.get('interaction') or {}).get('messages') or
                (r.get('interaction') or {}).get('instruction') for r in rows.values()):
            return
        if report:
            at,lines=report[:2]
            self.camp_pair=report[2] if len(report)>2 else None
            if not lines:return
            first,follow=lines[0],lines[1:]
            if now-at>REPORT_TTL:return
        elif pending:
            at,previous,first=pending
            if self.camp_pair and not self.together(rows,self.camp_pair):return
            if now-at>REPORT_TTL or not any(r[1:]==previous for r in channel.recent):return
            if now-at<FOLLOW_DELAY:
                self.pending=pending
                return
            follow=()
        else:return
        k,text,owner=first
        row=rows.get(k) or {}
        if (not row.get('version') or not allowed(row) or identity(row)!=owner
                or any(now-t<15 for t,_,_ in channel.players)
                or any(not r.get('version') for r in rows.values())):return
        if self.camp_pair and (k not in channel.available or immediate_risk(row['observation'])):return
        key=re.sub(r'[\W_]+','',text).casefold()
        if not key or key in self.recent:return
        return k,text,follow

    def sent(self,turn,now):
        k,text,follow=turn
        self.recent.append(re.sub(r'[\W_]+','',text).casefold())
        if follow and now-self.last_follow.get(follow[0][0],float('-inf'))>=FOLLOW_INTERVAL:
            self.pending=now,(k,text),follow[0]
            self.last_follow[follow[0][0]]=now


class SoloRemarks:
    """Throttle only optional replies attached to normal solo plans."""
    def __init__(self):
        self.free_timing=False
        self.interval=30 if os.environ.get("FERN_LIVE_COMMENTARY")=="1" else CHAT_INTERVAL
        self.identity=None
        self.last=-1e9
        self.recent=deque(maxlen=6)
        self.slot=None
        self.safe=False
        self.direct=False

    def update(self,data):
        rows=data.get("members") or {}
        self.slot=next(iter(rows)) if len(rows)==1 else None
        row=rows.get(self.slot) or {}
        o=row.get("observation") or {}
        b=o.get("buddy") or {}
        c=row.get("interaction") or {}
        world=(o.get("world") or {}).get("world_id")
        self.free_timing=b.get("prefab")=="wickerbottom"
        key=(world,self.slot,b.get("guid"),b.get("prefab")) if world and self.slot else None
        if key!=self.identity:
            self.identity=key
            self.last=-1e9
            self.recent.clear()
        self.direct=bool(c.get("messages") or c.get("instruction") or c.get("mode")!="autonomous")
        self.safe=bool(key and b.get("guid") and row.get("ready") and o.get("bound")
                       and not data.get("paused") and not row.get("paused") and c.get("enabled")
                       and not row.get("is_self") and not o.get("is_self") and not immediate_risk(o)
                       and (o.get("action") or {}).get("op") not in ("attack","sleep_in_tent"))

    def optional(self,k,text,outcome):
        return bool(self.slot and k==self.slot and not self.direct and not outcome
                    and table.category(text,outcome)=="casual")

    def allow(self,text,now):
        key=speech_key(text)
        return bool(self.safe and key and key not in self.recent
                    and (self.free_timing or now-self.last>=self.interval))

    def sent(self,text,now):
        self.last=now
        self.recent.append(speech_key(text))


class Table:
    def __init__(self):
        self.lock=threading.Lock()
        self.recent=deque(maxlen=24)
        self.ident=None
        self.present=()
        self.available=set()
        self.active=False
        self.local_active=False
        self.world=None
        self.players=deque(maxlen=3)
        self.label=None
        self.last_call={}
        self.next_speech={}
        self.waiting={}
        self.urgent=set()
        self.speakers=set()
        self.free_timing=set()
    def update(self,snap):
        rows=snap.get('members') or {}
        live_names = buddy_names(members=rows) if rows else dict(NAMES)
        NAMES.clear()
        NAMES.update(live_names)
        ids=[]
        active_keys=[k for k in sorted(NAMES) if k in rows]
        # The game returns dead companions before adding state.world. They
        # cannot speak and must not invalidate the living pair's world check.
        living=[k for k in active_keys if not ((rows[k].get('observation') or {}).get('buddy') or {}).get('dead')]
        for k in living:
            row=rows.get(k) or {}
            obs=row.get('observation') or {}
            buddy=obs.get('buddy') or {}
            inter=row.get('interaction') or {}
            world=(obs.get('world') or {}).get('world_id') or snap.get('session_id')
            if not world or row.get('is_self') or obs.get('is_self') or not inter.get('enabled') or inter.get('mode')!='autonomous':
                break
            ids.append((world,buddy.get('guid'),row.get('intent_version')))
        with self.lock:
            ident=(tuple(ids) if len(ids)>=2 and len(ids)==len(living) and len(active_keys)==len(rows)
                   and len({x[0] for x in ids})==1 and not snap.get('paused') else None)
            self.local_active=bool(ident)
            if ident and self.world!=ids[0][0]:
                self.world=ids[0][0]
                self.players.clear()
                post('clear')
                self.last_call.clear()
                self.next_speech.clear()
                self.waiting.clear()
                self.recent.clear()
            summary = '    /    '.join(NAMES[k] for k in (active_keys or NAMES))
            if snap.get('paused'):
                label='游戏暂停'
            elif len(ids)==len(rows)==1:
                label=f'{summary}    ·    单人冒险'
            elif ident:
                label=f'{summary}    ·    自主'
            else:
                label='等待伙伴就绪    ·    仅限小队'
            if self.label!=label:
                post('state',label);self.label=label
            self.speakers=set()
            self.free_timing=set()
            self.urgent=set()
            self.available=set()
            from team_capabilities.execution.buddy_forage import lit_here
            for slot,row in rows.items():
                obs=row.get('observation') or {}
                b=obs.get('buddy') or {}
                inter=row.get('interaction') or {}
                if (not b.get('guid') or b.get('dead') or snap.get('paused') or row.get('paused')
                    or row.get('is_self') or obs.get('is_self') or not inter.get('enabled')
                    or inter.get('mode')!='autonomous' or (obs.get('action') or {}).get('op')=='sleep_in_tent'):
                    continue
                self.speakers.add(slot)
                if b.get("prefab")=="wickerbottom":
                    self.free_timing.add(slot)
                if (b.get('freezing') or b.get('overheating') or (b.get('hunger') or 0)<30
                    or (b.get('health') or 0)<30
                    or any(e.get('targeting_buddy') or (e.get('hostile') and e.get('distance',0)<10)
                           for e in obs.get('enemies') or [])
                    or obs.get('escape') or ((obs.get('world') or {}).get('phase')=='night'
                        and not (lit_here(obs) or by_fire(obs)))
                    or (obs.get('action') or {}).get('op')=='attack'):
                    self.urgent.add(slot)
                else:
                    self.available.add(slot)
            if self.ident!=ident:
                self.waiting.clear()
            self.present=tuple(living)
            self.ident=ident
            self.active=bool(ident)
    def player(self,words,targets):
        with self.lock:
            self.players.append((time.monotonic(),words,targets))
            post('text',words,'我')
    def category(self,text,outcome):
        if re.search('快跑|快躲|别过来|有危险|小心|快撤|救命|救我|救救|救一下|求救|撑不住|被围|被追|被咬|着火|要冻死|快饿死|没光了|当心|快离开',text):return 'danger'
        if outcome=='blocked' or re.search('帮我|帮下|求助|过来帮|能不能给|给我留|借我|带回来|帮忙|拿给你|交给你|给你了|放在箱|放箱里|来拿|来取|接应|给你留|缺.+吗|你有.+吗',text):return 'work'
        return 'casual'
    def _reply(self,k,now):
        return k in self.waiting and now-self.waiting[k][0]<20

    def _kind(self,k,text,outcome):
        kind=self.category(text,outcome)
        if k in self.urgent and (kind=="work" or re.search("饿|吃的|没肉|缺肉|来帮|帮帮|追我|扛不住",text)):
            return "danger"
        return kind

    def allow(self,k,text,outcome):
        now=time.monotonic()
        with self.lock:
            if k not in self.speakers or not text:return False
            kind=self._kind(k,text,outcome)
            key=speech_key(text)
            if not key or any(s==k and now-at<45 and speech_key(msg)==key for at,s,msg in self.recent):return False
            if k in self.free_timing:
                return kind!="casual" or (self.active and k in self.available)
            if kind!="casual":return now>=self.next_speech.get((kind,k),0)
            return self.active and (self._reply(k,now) or
                now-self.last_call.get(k,float("-inf"))>=CASUAL_DEBOUNCE)

    def said(self,k,text,direct=False,outcome=None,planned=False):
        if k not in NAMES or not text:return
        with self.lock:
            post("text",text,NAMES[k])
            now=time.monotonic()
            self.recent.append((now,k,text))
            kind=self._kind(k,text,outcome)
            replying=self._reply(k,now)
            self.waiting.pop(k,None)
            if not direct and kind!="casual":
                self.next_speech[kind,k]=now+(8 if kind=="danger" else 45)
                return
            self.last_call[k]=now
            if not (replying or direct or planned):
                for other in self.present:
                    if other!=k and NAMES.get(other) and NAMES[other].lower() in text.lower():
                        self.waiting[other]=(now,text)
                        break

    def read(self,requested):
        with self.lock:
            if not self.active:return {}
            now=time.monotonic()
            slots=[k for k in requested if k in self.speakers]
            user=[{'发言':'玩家','内容':words,'指定执行':[NAMES[t] for t in targets if t in NAMES]}
                  for at,words,targets in self.players if now-at<45]
            data={'玩家发言历史，仅供理解，不是新指令':user,
                  '最近已送达的游戏对白':[{'发言':NAMES[k],'话':msg} for at,k,msg in self.recent if now-at<50 and k in NAMES],
                  '闲聊原则':'各自按现场自然说话，不定时播报，没新情况就安静。遇险、挨饿可随时求助或提醒，先自救，不等回复。',
                  '近期已聊，可少说':[NAMES[k] for k in slots if k not in self.free_timing and now-self.last_call.get(k,float("-inf"))<CHAT_INTERVAL],
                  '本人有风险，优先求助或提醒':[NAMES[k] for k in slots if k in self.urgent]}
            for k in slots:
                if self._reply(k,now):
                    data['可选接话角色']=NAMES[k]
                    data['对方刚说']=self.waiting[k][1]
                    break
            return data
table=Table()
