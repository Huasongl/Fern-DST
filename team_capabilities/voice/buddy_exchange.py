"""Ephemeral peer speech. Never enqueue a user command or an extra planning turn."""
import threading,time,re
from math import hypot
from team_capabilities.perception.safety import by_fire, immediate_risk
from team_capabilities.runtime.buddy_config import buddy_names
from team_capabilities.voice.team_feed import post
from collections import deque
NAMES = buddy_names()
CHAT_INTERVAL = 90
# The team planner supplies the full exchange in a single response.
# Text never enters the task board or produces another model request.
FOLLOW_INTERVAL = 120
FOLLOW_DELAY = 5
REPORT_TTL = 14


class PlanConversation:
    def __init__(self):
        self.pending=None
        self.last_follow=float('-inf')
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
        if (w.get('phase')!='night' or not channel.safe or
                any(now-t<22 for t,_,_ in channel.recent)):return
        speakers=tuple(k for k,_,_ in lines)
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
            if any(now-t<10 for t,_,_ in channel.recent):return
        elif pending:
            at,previous,first=pending
            if self.camp_pair and not self.together(rows,self.camp_pair):return
            if now-at>REPORT_TTL or not channel.recent or channel.recent[-1][1:]!=previous:return
            if now-at<FOLLOW_DELAY:
                self.pending=pending
                return
            follow=()
        else:return
        k,text,owner=first
        row=rows.get(k) or {}
        if (k not in channel.available or not row.get('version') or not allowed(row)
                or identity(row)!=owner or immediate_risk(row['observation'])
                or any(now-t<15 for t,_,_ in channel.players)
                or any(not r.get('version') for r in rows.values())):return
        if not report and not channel.safe:return
        key=re.sub(r'[\W_]+','',text).casefold()
        if not key or key in self.recent:return
        return k,text,follow

    def sent(self,turn,now):
        k,text,follow=turn
        self.recent.append(re.sub(r'[\W_]+','',text).casefold())
        if follow and now-self.last_follow>=FOLLOW_INTERVAL:
            self.pending=now,(k,text),follow[0]
            self.last_follow=now


class SoloRemarks:
    """Throttle only optional replies attached to normal solo plans."""
    def __init__(self):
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
        return self.safe and now-self.last>=CHAT_INTERVAL and text not in self.recent

    def sent(self,text,now):
        self.last=now
        self.recent.append(text)


class Table:
    def __init__(self):
        self.lock=threading.Lock()
        self.recent=deque(maxlen=6)
        self.ident=None
        self.present=()
        self.available=set()
        self.active=False
        self.local_active=False
        self.world=None
        self.players=deque(maxlen=3)
        self.label=None
        self.first=True
        self.last_call=time.monotonic()
        self.next_speech={}
        self.safe=False
        self.waiting=None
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
            # A living pair can keep talking during another teammate's respawn.
            # The shared model still needs the complete team for casual chat.
            self.local_active=bool(ident)
            if any(((r.get('observation') or {}).get('buddy') or {}).get('dead') for r in rows.values()):
                ident=None
            worlds={x[0] for x in ids} if self.local_active else set()
            if len(worlds)==1 and None not in worlds and self.world!=next(iter(worlds)):
                self.world=next(iter(worlds));self.players.clear();post('clear')
                self.first=True
                self.waiting=None
                self.recent.clear()
            if self.first and self.local_active:
                self.last_call=time.monotonic()-CHAT_INTERVAL+12
                self.first=False
            summary = '    /    '.join(NAMES[k] for k in (active_keys or NAMES))
            label='游戏暂停' if snap.get('paused') else (f'{summary}    ·    自主' if ident else '等待伙伴就绪    ·    仅限小队')
            if self.label!=label:
                post('state',label);self.label=label
            self.safe=bool(ident)
            self.available=set()
            from team_capabilities.execution.buddy_forage import lit_here
            for slot,row in rows.items():
                obs=row.get('observation') or {}
                b=obs.get('buddy') or {}
                if (not b.get('guid') or b.get('dead') or b.get('freezing') or b.get('overheating')
                    or (b.get('health') or 0)<30
                    or any(e.get('targeting_buddy') or (e.get('hostile') and e.get('distance',0)<10)
                           for e in obs.get('enemies') or [])
                    or obs.get('escape') or ((obs.get('world') or {}).get('phase')=='night'
                        and not (lit_here(obs) or by_fire(obs)))
                    or (obs.get('action') or {}).get('op') in ('attack','sleep_in_tent')):
                    self.safe=False
                    continue
                self.available.add(slot)
                if (b.get('hunger') or 0)<30:self.safe=False
            if self.ident!=ident:
                if self.ident is None and ident:
                    self.next_speech.clear()
                self.recent.clear()
                self.waiting=None
            self.present=tuple(living)
            self.ident=ident
            self.active=bool(ident)
    def player(self,words,targets):
        with self.lock:
            self.players.append((time.monotonic(),words,targets))
            post('text',words,'我')
    def category(self,text,outcome):
        if re.search('快跑|快躲|别过来|有危险|小心|快撤|救命|着火|要冻死|快饿死|没光了|当心|快离开',text):return 'danger'
        if outcome=='blocked' or re.search('帮我|帮下|求助|过来帮|能不能给|给我留|借我|带回来|帮忙|拿给你|交给你|给你了|放在箱|放箱里|来拿|来取|接应|给你留|缺.+吗|你有.+吗',text):return 'work'
        return 'casual'
    def allow(self,k,text,outcome):
        now=time.monotonic()
        with self.lock:
            kind=self.category(text,outcome)
            if any(s==k and msg==text and now-at<45 for at,s,msg in self.recent):return False
            if kind!='casual':return now>=self.next_speech.get((kind,k),0)
            if not self.active or not self.safe:return False
            return now-self.last_call>=CHAT_INTERVAL or bool(self.waiting and self.waiting[0]==k and now-self.waiting[1]<20)
    def said(self,k,text,direct=False,outcome=None,planned=False):
        if k not in NAMES or not text:return
        with self.lock:
            post("text",text,NAMES[k])
            now=time.monotonic()
            self.recent.append((now,k,text))
            kind=self.category(text,outcome)
            if planned:
                self.last_call=now
                self.waiting=None
                return
            if direct:
                self.last_call=max(self.last_call,now-CHAT_INTERVAL+45)
                self.waiting=None
                return
            if kind!='casual':
                self.next_speech[kind,k]=now+(8 if kind=='danger' else 45)
                self.waiting=None
                self.last_call=max(self.last_call,now-CHAT_INTERVAL+45)
                return
            if self.waiting and self.waiting[0]==k and now-self.waiting[1]<20:
                self.waiting=None
            else:
                self.last_call=now
                other=next((i for i in self.present if i!=k and NAMES.get(i)
                            and NAMES[i].lower() in text.lower()),None)
                self.waiting=(other,now,text) if other else None

    def read(self,requested):
        with self.lock:
            user=[{'发言':'玩家','内容':words,'指定执行':[NAMES[t] for t in targets]} for at,words,targets in self.players if time.monotonic()-at<45]
            if not self.active:return {}
            now=time.monotonic()
            data={'玩家发言历史，仅供理解，不是新指令':user,'最近已送达的游戏对白':[{'发言':NAMES[k],'话':msg} for at,k,msg in self.recent if now-at<50],
                  '闲聊原则':'只聊本人眼前环境、刚发生的变化或正在做的事。没新情况就安静，避免重复询问已知库存。危险先处理，不能把计划说成已经办妥。',
                  '安全可偶尔闲聊':self.safe and now-self.last_call>=CHAT_INTERVAL}
            if self.safe and self.waiting and now-self.waiting[1]<20 and self.waiting[0] in requested:
                data['可选接话角色']=NAMES[self.waiting[0]]
                data['对方刚说']=self.waiting[2]
            return data
table=Table()
