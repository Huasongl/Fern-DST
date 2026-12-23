"""Optional, game-only push-to-speak. No keystroke hook, audio log, or external ASR."""
from team_capabilities.paths import PROJECT_ROOT
import ctypes,threading,time,sys,re,queue,wave
from ctypes import wintypes as wt
from pathlib import Path
from functools import lru_cache
ROOT=PROJECT_ROOT
MODEL=ROOT/'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
def clean_text(t):
    return re.sub(r'<\|.*?\|>', '', t).strip()[:120]
@lru_cache(maxsize=1)
def asr():
    import sherpa_onnx as s
    return s.OfflineRecognizer.from_sense_voice(model=str(MODEL/'model.int8.onnx'),tokens=str(MODEL/'tokens.txt'),language='zh',use_itn=True,num_threads=3)
def recognize(samples,rate):
    r=asr()
    stream=r.create_stream()
    stream.accept_waveform(rate,samples)
    r.decode_stream(stream)
    return clean_text(stream.result.text)
def check_wav(f):
    import numpy as np
    with wave.open(str(f),'rb') as w:
        assert w.getsampwidth()==2 and w.getnchannels()==1
        return recognize(np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype('float32')/32768,w.getframerate())
def game_in_front():
    import psutil
    u=ctypes.windll.user32
    u.GetForegroundWindow.restype=wt.HWND
    hwnd=u.GetForegroundWindow()
    if not hwnd:return False
    pid=wt.DWORD()
    u.GetWindowThreadProcessId(wt.HWND(hwnd),ctypes.byref(pid))
    try:return psutil.Process(pid.value).name().lower()=='dontstarve_steam_x64.exe'
    except psutil.Error:return False
def record_once():
    import sounddevice as sd,numpy as np,winsound
    from team_capabilities.voice import fish_cloud
    preferred=list(fish_cloud.m.devices())[0][0][1]
    rate=16000
    try:sd.check_input_settings(device=preferred,channels=1,samplerate=rate,dtype='float32')
    except sd.PortAudioError:rate=int(sd.query_devices(preferred,kind='input')['default_samplerate'])
    winsound.Beep(740,95)
    blocks=[];voice_frames=0;quiet=0
    with sd.InputStream(device=preferred,samplerate=rate,channels=1,dtype='float32',blocksize=rate//20) as mic:
        for idx in range(160):
            if idx%4==0 and not game_in_front():return ''
            buf,_=mic.read(rate//20)
            blocks.append(buf[:,0].copy())
            if np.sqrt(np.mean(buf*buf))>.009:
                quiet=0;voice_frames+=1
            else:quiet+=1
            if (voice_frames>=4 and quiet>=17) or (voice_frames<4 and idx>=68):break
    if voice_frames<4:return ''
    return recognize(np.concatenate(blocks),rate)
def eligible(snapshot):
    from team_capabilities.runtime.buddy_config import buddy_slots
    members=snapshot.get("members") or {}
    if snapshot.get("paused") or not members or not set(members)<=set(buddy_slots()):return
    active=[]
    for slot,row in sorted(members.items()):
        mode=row.get("interaction") or {}
        obs=row.get('observation') or {}
        if not row or row.get('is_self') or obs.get('is_self'):return
        if not row.get('ready') or not mode.get('enabled') or mode.get('mode')!='autonomous':continue
        world=(obs.get('world') or {}).get('world_id') or snapshot.get('session_id')
        if not world or not row.get('intent_version'):return
        active.append((slot,world,row['intent_version']))
    return tuple(active) or None
def inject(snapshot,words,slot='buddy1'):
    row=snapshot['members'][slot]
    msg={'text':words,'source':'voice','id':int(time.time()*1000)}
    for item in (snapshot,row):
        old=item['interaction']
        item['interaction']={**old,'messages':[*list(old.get('messages') or [])[-2:],msg],
            'instruction':words,'request_kind':'message','target_ids':[slot]}
    row['review_reason']='player_dialogue'
class Voice:
    def __init__(self):
        self.last=None
        self.cmd=queue.Queue(maxsize=1)
        self.closed=threading.Event()
        self.busy=threading.Event()
    def current(self):
        sample=self.last
        if sample and time.monotonic()-sample[0]<2.5:return sample[1]
    def process(self,state,client):
        key=eligible(state)
        self.last=(time.monotonic(),key)
        if client.pending or time.monotonic()<client.retry_at:return
        try:stamp,origin,text=self.cmd.get_nowait()
        except queue.Empty:return
        if not origin or key!=origin or time.monotonic()-stamp>20:return
        from team_capabilities.runtime.buddy_config import buddy_aliases, buddy_slots, load_config
        cfg = load_config()
        slots_order = buddy_slots(cfg)
        prefix=r'^(?:你好[，, ]*)?'
        available={i[0] for i in key}
        matched_slots=[]
        for s in slots_order:
            pat='(?:' + '|'.join(re.escape(a) for a in buddy_aliases(s, cfg)) + ')'
            if re.search(pat, text):
                matched_slots.append(s)
        group = bool(re.match(prefix + r'(?:大家|全体|你俩|你们俩|两位)', text) or len(matched_slots) >= 2)
        if group:
            targets = sorted(available)
        else:
            slot = slots_order[0]
            for s in slots_order[1:]:
                pat = '(?:' + '|'.join(re.escape(a) for a in buddy_aliases(s, cfg)) + ')'
                if re.match(prefix + pat, text):
                    slot = s
                    break
            targets = [slot]
        if not targets or not set(targets)<=available:return
        orig=state['interaction']
        for target in targets:
            state['interaction']=orig
            inject(state,text,target)
            for book in (client.handled,client.finished,client.blocked_until):book.pop(target,None)
        state['interaction']['target_ids']=targets
        state['_spoken_room']=(text,targets)
    def listen(self):
        import winsound
        try:
            origin=self.current()
            if not origin or not game_in_front():return
            from team_capabilities.voice import fish_game_voice
            fish_game_voice.interrupt()
            words=record_once()
            if origin==self.current() and words and game_in_front() and not self.closed.is_set():
                self.cmd.put_nowait((time.monotonic(),origin,words))
                winsound.Beep(1046,95)
            else:winsound.Beep(330,180)
        except Exception as e:
            print("本次未发送语音",type(e).__name__,flush=True)
            winsound.Beep(330,180)
        finally:self.busy.clear()
    def run(self):
        u=ctypes.windll.user32;msg=wt.MSG();registered=False
        try:
            while not self.closed.wait(.12):
                active=bool(self.current()) and game_in_front()
                if active and not registered:registered=bool(u.RegisterHotKey(None,0x4510,0x4000,0x77))
                if registered and not active:
                    u.UnregisterHotKey(None,0x4510);registered=False
                while u.PeekMessageW(ctypes.byref(msg),None,0x0312,0x0312,1):
                    if registered and msg.wParam==0x4510 and not self.busy.is_set() and self.cmd.empty():
                        self.busy.set()
                        threading.Thread(target=self.listen,daemon=True).start()
        finally:
            if registered:u.UnregisterHotKey(None,0x4510)
def install():
    from mcp_agent import planning_client as pc
    pc.PlanningClient = with_microphone(pc.PlanningClient)

def with_microphone(base):
    class VoiceClient(base):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            self.ptt=Voice()
            threading.Thread(target=self.ptt.run,daemon=True).start()
        async def rpc(self,name,**args):
            result=await super().rpc(name,**args)
            if name=='get_planning_state':
                if getattr(self,'allow_voice',False):self.ptt.process(result,self)
                self.allow_voice=False
            return result
        async def cycle(self):
            self.allow_voice=True
            await super().cycle()
        def close(self):
            self.ptt.closed.set()
            return super().close()
    return VoiceClient
if __name__=='__main__':
    for file in sys.argv[1:]:print(check_wav(file))
