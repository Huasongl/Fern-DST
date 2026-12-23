"""Breeze speech provider for the local DST controller."""
from team_capabilities.paths import PROJECT_ROOT
import array,base64,io,json,http.client,os,secrets,socket,subprocess,sys,time,urllib.parse,wave
from pathlib import Path
BASE=PROJECT_ROOT
B=BASE/'Breeze'
STATE=B/'service.json'
DEFAULT_STYLE="年轻成年女性，普通话清晰，音色明亮温暖，像和熟悉的队友边玩游戏边聊天。语速自然轻快，带一点俏皮的笑意，句尾放松，不要播音腔。"
def owner():
    try:
        import psutil
        return next((p.pid for p in psutil.process_iter(['name']) if (p.info['name'] or '').lower()=='dontstarve_steam_x64.exe'),0)
    except Exception:return 0
def request(state,body=None,timeout=1):
    conn=http.client.HTTPConnection("127.0.0.1",int(state['port']),timeout=timeout)
    try:
        headers={"X-Buddy":state['secret']}
        if body is not None:
            headers['Content-Type']='application/x-www-form-urlencoded'
            conn.request('POST','/v1/audio/speech',body,headers)
        else:conn.request('GET','/health',headers=headers)
        r=conn.getresponse()
        if r.status!=200: raise RuntimeError('Breeze unavailable: '+str(r.status))
        if body is None:
            ok=json.loads(r.read(1024))
            if ok.get('status')!='ok' or ok.get('sample_rate')!=24000: raise ValueError('health check failed')
            return True
        if r.getheader('Content-Type','').split(';')[0]!='audio/pcm' or r.getheader('X-Sample-Rate')!='24000':raise ValueError('invalid audio format')
        pcm=r.read(4_000_001)
        if len(pcm)<2400 or len(pcm)>4000000 or len(pcm)%2: raise ValueError('invalid PCM')
        return pcm
    finally:conn.close()
def ensure(wait=75):
    import psutil
    state={}
    try:
        state=json.loads(STATE.read_text())
        proc=psutil.Process(state['pid'])
        if abs(proc.create_time()-state['started'])>0.01:state={}
        elif request(state):return state
    except psutil.Error:state={}
    except (OSError,ValueError,RuntimeError,KeyError):pass
    if not state or not state.get('started') or time.time()-state['started']>100:
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            port=s.getsockname()[1]
        token=secrets.token_hex(24)
        env={**os.environ,'BUDDY_BREEZE_SESSION':token,'PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1'}
        with (B/'service.log').open('ab') as log:
            p=subprocess.Popen([str(B/'venv/Scripts/python.exe'),'-u',str(B/'serve.py'),str(port),str(owner())],cwd=B,env=env,creationflags=subprocess.CREATE_NO_WINDOW,stdout=log,stderr=log,stdin=subprocess.DEVNULL)
        proc=psutil.Process(p.pid)
        state=dict(pid=p.pid,started=proc.create_time(),secret=token,port=port)
        tmp=STATE.with_suffix('.tmp')
        tmp.write_text(json.dumps(state))
        tmp.replace(STATE)
    end=time.monotonic()+wait
    while time.monotonic()<end and proc.is_running():
        try:
            if request(state):return state
        except (OSError,RuntimeError):time.sleep(.25)
    raise RuntimeError("Breeze not ready")
def synth(text,c):
    if not text.strip():raise ValueError('empty text')
    data=urllib.parse.urlencode(dict(text=text.strip()[:120],instruction=c.get("breeze_style") or DEFAULT_STYLE,seed=int(c.get('breeze_seed',42)),cfg_scale=4)).encode()
    raw=request(ensure(),data,timeout=25)
    samples=array.array('h',raw)
    gain=min(1,max(0,float(c.get('volume',0.9))))
    if not any(samples):raise ValueError('silent')
    audio=io.BytesIO()
    with wave.open(audio,'wb') as w:
        w.setparams((1,2,24000,0,'NONE','not compressed'))
        w.writeframes(array.array('h',(int(x*gain) for x in samples)).tobytes())
    return audio.getvalue()
if __name__=='__main__':
    cfg=json.loads((BASE/'voice.json').read_text(encoding='utf-8-sig'))
    item=json.loads(base64.b64decode(os.environ['DST_KOKORO_LINE']))
    try:result=synth(item['text'],cfg)
    except Exception:
        from team_capabilities.voice import buddy_kokoro
        result=buddy_kokoro.synth(item['text'],dict(voice='Kokoro-13',speed=1.04,volume=cfg.get('volume',.9)))
    sys.stdout.buffer.write(result)
