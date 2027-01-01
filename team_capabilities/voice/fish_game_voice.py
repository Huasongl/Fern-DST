"""Speak only accepted reply events, at most one recent line per live actor."""
from team_capabilities.paths import PROJECT_ROOT
import asyncio,threading,time,re,os
from collections import OrderedDict
from pathlib import Path
import logging
from logging.handlers import RotatingFileHandler
from team_capabilities.voice import fish_cloud as cloud
from team_capabilities.voice.playback_gate import PlaybackGate, GameActivity
from team_capabilities.runtime.buddy_config import buddy_names
from team_capabilities.voice.buddy_exchange import PlanConversation, table
SLOTS = buddy_names()
log=logging.getLogger('buddy.game_voice')
def setup_log():
    # Auto-start discards console output. Never log credentials or utterances.
    if log.handlers:return
    try:
        folder=PROJECT_ROOT/'Fern-DST'/'logs'
        folder.mkdir(parents=True,exist_ok=True)
        handler=RotatingFileHandler(folder/'game_voice.log',maxBytes=262144,backupCount=1,encoding='utf8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        log.addHandler(handler);log.setLevel(logging.INFO);log.propagate=False
        log.info('started slots=%s',','.join(SLOTS))
    except OSError:pass

def accepted(result):
    return (isinstance(result,dict) and result.get('accepted',True) and result.get('queued',True)
            and result.get('ok',True) and not result.get('error'))
def identities(snapshot):
    if snapshot.get('paused'):return {}
    ids={}
    for k,row in (snapshot.get('members') or {}).items():
        obs=row.get('observation') or {}
        if k not in SLOTS or row.get('is_self') or obs.get('is_self'):return {}
        if not (row.get('interaction') or {}).get('enabled') or (obs.get('buddy') or {}).get('dead'):continue
        world=(obs.get('world') or {}).get('world_id') or snapshot.get('session_id')
        if row.get('intent_version'):ids[k]=(world,row['intent_version'],(obs.get('buddy') or {}).get('prefab'))
    return ids
def line(raw):
    s=' '.join(str(raw or '').split())
    if not s or re.search(r'https?://|sk-[\w-]{8}|[\w.]+@[\w.]+\.|[a-zA-Z0-9_-]{32,}',s,re.I):return ''
    if len(s)>60:s=re.split(r'(?<=[。！？])',s)[0][:60]
    return s
def interrupt():
    active=live
    if active:
        with active.cv:
            active.pending.clear()
            active._mark_activity()
            for k in SLOTS:active.generation[k]+=1
live=None
class Speech:
    def __init__(self):
        self.cv=threading.Condition();self.gate=PlaybackGate()
        self.rows={};self.generation={k:0 for k in SLOTS}
        self.pending=OrderedDict();self.last={};self.closed=False;self.seen=0
        from team_capabilities.voice.speech_cost import SpeechMeter
        self.meter=SpeechMeter()
        self._last_err={}
        self.activity=GameActivity()
        self.active_lines=0

    def _mark_activity(self):
        # Called under cv. Hold across enqueue, synthesis, waiting and playback.
        try:
            self.activity.update(bool(self.pending or self.active_lines))
        except OSError:
            log.warning("voice priority marker unavailable")

    def _finished_line(self):
        with self.cv:
            self.active_lines-=1
            self._mark_activity()

    def state(self,data):
        rows=identities(data)
        if rows:self.meter.tick(next(iter(rows.values()))[0])
        with self.cv:
            for k in SLOTS:
                if self.rows.get(k)!=rows.get(k):
                    self.pending.pop(k,None);self.last.pop(k,None);self.generation[k]+=1
            self.rows=rows;self.seen=time.monotonic()
            self._mark_activity()
    def push(self,k,raw,*,urgent=False):
        if os.environ.get("TEAM_CAPABILITIES_TEXT_ONLY")=="1":return
        s=line(raw)
        with self.cv:
            now=time.monotonic()
            if self.closed or k not in self.rows or not s:return
            old,when=self.last.get(k,('',0))
            if old==s and now-when<15:return
            character=self.rows[k][2]
            # Keep the current thought audible. Only the latest follow-up waits.
            if character=="wickerbottom" and not urgent:
                waiting=self.pending.get(k)
                if waiting and waiting[-1]:return
            else:
                self.generation[k]+=1
            self.last[k]=(s,now)
            self.pending[k]=(k,s,now,self.generation[k],character,urgent)
            self._mark_activity()
            self.cv.notify_all()
    def valid(self,k,n):
        return not self.closed and k in self.rows and self.generation[k]==n and time.monotonic()-self.seen<4
    def run(self,slot):
        while True:
            with self.cv:
                self.cv.wait_for(lambda:self.closed or slot in self.pending)
                if self.closed:return
                k,s,stamp,n,character,urgent=self.pending.pop(slot)
                self.active_lines+=1
            if not self.valid(k,n) or time.monotonic()-stamp>3.5:
                self._finished_line()
                log.info('expired %s',k)
                print('千问语音',SLOTS[k],'已失效，跳过',flush=True)
                continue
            try:
                v=cloud.selected(k)
                world=self.meter.world
                reported=[]
                def charge(usage):
                    reported.append(True)
                    self.meter.record(k,world,usage)
                ok=asyncio.run(cloud.play(s,v,valid=lambda:self.valid(k,n),gate=self.gate,on_usage=charge,
                    max_wait=7.8-(time.monotonic()-stamp),character=character,urgent=urgent))
                if not reported:self.meter.record(k,world,None)
                log.info('%s %s voice=%s elapsed=%.2f','played' if ok else 'cancelled',k,v,time.monotonic()-stamp)
                print('千问语音',SLOTS.get(k,k),v,'已播放' if ok else '过期或取消',flush=True)
            except Exception as e:
                ename=type(e).__name__
                log.info('audio_failed %s %s',k,ename)
                now=time.monotonic()
                if now-self._last_err.get(ename,-999)>=300:
                    self._last_err[ename]=now
                    print('千问语音仅显示文字',ename,flush=True)
            finally:
                self._finished_line()

    def party_loop(self,room,started):
        # Independent of game snapshots. Only read explicit local voice requests.
        while not self.closed:
            time.sleep(.25)
            acquired=False
            try:
                item=room.claim_voice(started)
                if not item or item["slot"] not in SLOTS or self.closed:
                    continue
                text=line(item["text"])
                if not text or os.environ.get("TEAM_CAPABILITIES_TEXT_ONLY")=="1":
                    continue
                with self.cv:
                    self.active_lines+=1
                    acquired=True
                    self._mark_activity()
                k=item["slot"]
                world=self.meter.world
                identity=self.rows.get(k)
                asyncio.run(cloud.play(text,cloud.selected(k),gate=self.gate,
                    character=identity[2] if identity else None,urgent=table.category(text,None)=="danger",
                    valid=lambda: not self.closed and time.time()-item["stamp"]<12,
                    on_usage=lambda usage:self.meter.record(k,world,usage),max_wait=7.8))
            except Exception as exc:
                log.info("party_text_only %s",type(exc).__name__)
                time.sleep(1)
            finally:
                if acquired:self._finished_line()

    def stop(self):
        with self.cv:
            self.closed=True;self.pending.clear();self._mark_activity();self.cv.notify_all()
def install():
    from mcp_agent import planning_client as pc
    pc.PlanningClient = with_speech(pc.PlanningClient)

def with_speech(base):
    if getattr(base,'cloud_audio',False):return base
    class Spoken(base):
        cloud_audio=True
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            setup_log()
            from team_capabilities.voice import team_feed
            team_feed.speech_active=True
            team_feed.launch()
            global live
            self.audio=live=Speech()
            if team_feed.room is not None:
                threading.Thread(target=self.audio.party_loop,args=(team_feed.room,team_feed.started),daemon=True).start()
            self.next_voice_status=0
            self.conversation=PlanConversation()
            for slot in SLOTS:threading.Thread(target=self.audio.run,args=(slot,),daemon=True).start()
        async def plan_feedback(self):
            director=getattr(self,'director',None)
            if not director:return
            report=director.take_dialogue()
            if not report and director.fireside:
                report=self.conversation.fireside_turn(director,self.speech_rows,table,time.monotonic())
            if not report and not self.conversation.pending:return
            mic=getattr(getattr(self,'ptt',None),'busy',None)
            turn=self.conversation.next_line(report,self.speech_rows,table,time.monotonic(),
                interrupted=bool(mic and mic.is_set()) or not getattr(self,'local_routines',False))
            if not turn:return
            k,text,_=turn
            if k not in self.audio.rows or not line(text):return
            version=self.reply_versions.get(k,self.speech_rows[k]['version'])
            result=await self.rpc('send_planning_reply',buddy_id=k,version=version,
                                  text=text,_strategy_line=True)
            if accepted(result):self.conversation.sent(turn,time.monotonic())

        async def cycle(self):
            self.speech_rows={}
            self.reply_versions={}
            await super().cycle()
            try:
                if time.monotonic()>=self.next_voice_status:
                    self.next_voice_status=time.monotonic()+30
                    log.info('state active=%s audio=%s',table.active,','.join(self.audio.rows))
                await self.plan_feedback()
            except Exception as exc:
                log.info('plan_feedback_skipped %s',type(exc).__name__)

        async def rpc(self,name,**kw):
            planned=kw.pop('_strategy_line',False)
            if name=='send_planning_reply':
                k=kw.get('buddy_id')
                row=getattr(self,'speech_rows',{}).get(k) or {}
                direct=not planned and (not row or row.get('interaction',{}).get('mode')!='autonomous'
                    or self.new_intent(k,row) or kw.get('outcome')=='completed')
                solo=getattr(self,"remarks",None)
                aside=solo and solo.optional(k,line(kw.get('text')) or "",kw.get("outcome"))
                if not direct and not aside and not table.allow(k,line(kw.get('text')),kw.get('outcome')):
                    print('自主执行，略过日常对白',SLOTS.get(k),flush=True)
                    return {'accepted':False,'quiet':True}
            try:data=await super().rpc(name,**kw)
            except Exception:
                if name=='get_planning_state':self.audio.state({});table.update({})
                raise
            if name=="submit_task_board" and data.get("accepted"):
                if hasattr(self,"reply_versions"):
                    self.reply_versions.update(data.get("versions") or {})
            if name=='get_planning_state':
                self.speech_rows=data.get("members") or {}
                self.audio.state(data);table.update(data)
                spoken=data.pop('_spoken_room',None)
                if spoken:table.player(*spoken)
            if getattr(getattr(self,'ptt',None),'busy',None) and self.ptt.busy.is_set():return data
            if name=='send_planning_reply' and accepted(data):
                k=kw.get('buddy_id')
                text=line(kw.get('text'))
                table.said(k,text,direct,kw.get('outcome'),planned=planned)
                from team_capabilities.observability.dialogue import remember, file_for
                remember(file_for(getattr(self.context,'world_id',None)),SLOTS[k]+'说，'+text)
                log.info('queued %s source=%s',k,'strategy' if planned else 'planner')
                self.audio.push(k,text,urgent=table.category(text,kw.get("outcome"))=="danger")
            return data
        def close(self):
            self.audio.stop()
            return super().close()
    return Spoken
