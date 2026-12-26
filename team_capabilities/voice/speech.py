"""Team Capabilities speech. Only the spoken line is passed to the selected provider."""
from team_capabilities.paths import PROJECT_ROOT
import base64, json, os, subprocess, winsound, urllib.request, urllib.parse
from pathlib import Path
HERE = PROJECT_ROOT
CONFIG = HERE / "voice.json"
NAMES = ["Huihui", "Yaoyao", "Kangkang"]
DEFAULT = dict(engine="windows", voice="Huihui", speed=1.0, volume=0.9,
               url="", model="", speaker="", key_env="FERN_DST_TTS_KEY")
def read():
    return DEFAULT | (json.loads(CONFIG.read_text(encoding="utf-8-sig")) if CONFIG.exists() else {})
def save(cfg):
    tmp=CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False,indent=2),encoding="utf8")
    tmp.replace(CONFIG)
def windows(text,c):
    if c['voice']=='Breeze':
        from team_capabilities.voice import buddy_breeze
        try:return buddy_breeze.synth(text,c)
        except Exception as exc:
            print("Breeze 暂不可用，已退回本机 Kokoro。",type(exc).__name__,flush=True)
            c=c|dict(voice='Kokoro-13',speed=1.04)
    if c["voice"].startswith("Kokoro-"):
        from team_capabilities.voice import buddy_kokoro
        return buddy_kokoro.synth(text,c)
    data=dict(voice="Microsoft "+c["voice"],speed=float(c["speed"]),volume=float(c["volume"]),text=text)
    script=(HERE/"voice.ps1.txt").read_text(encoding="utf-8-sig")
    return subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
        input=base64.b64encode(json.dumps(data).encode()),capture_output=True,timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,check=True).stdout
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k): return None
def remote(text,c):
    u=urllib.parse.urlsplit(c["url"])
    if u.scheme!="https" and not (u.scheme=="http" and u.hostname in ("127.0.0.1","localhost","::1")):
        raise ValueError("需要 HTTPS 或本机 HTTP 服务")
    if u.username or u.password or not u.hostname or u.query or u.fragment:
        raise ValueError("请使用不含密钥和查询参数的接口地址")
    payload=dict(input=text,voice=c["speaker"],model=c["model"],response_format="wav",speed=c["speed"])
    headers={"Content-Type":"application/json","Accept":"audio/wav"}
    token=os.environ.get(c["key_env"]) if c.get("key_env")=="FERN_DST_TTS_KEY" else None
    if token: headers["Authorization"]="Bearer "+token
    req=urllib.request.Request(c["url"],data=json.dumps(payload).encode(),headers=headers)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=12) as r:
        return r.read(8388609)
PROVIDERS={"windows":windows,"openai-wav":remote}
def synth(text,c):
    data=PROVIDERS[c["engine"]](text[:240],c)
    if not (44<=len(data)<=8388608 and data[:4]==b"RIFF" and data[8:12]==b"WAVE"):
        raise ValueError("需要 WAV 音频")
    return data
def play(text):
    try:
        data=synth(text,read())
    except Exception as e:
        print("语音服务异常，切回本机默认音色。",type(e).__name__)
        data=synth(text,DEFAULT)
    winsound.PlaySound(data,winsound.SND_MEMORY)
def settings():
    c=read()
    print("当前",c["engine"],c["voice"],"速度",c["speed"],"音量",c["volume"])
    a=input("1 慧慧   2 瑶瑶   3 康康   4 试听当前   5 打开外部语音配置   6 本地 Kokoro   7 本地 Breeze 语音设计   8 语音指令开关   回车返回 > ").strip()
    if a=="5":
        print("外部接口将收到朗读台词。修改前请阅读使用说明。")
        os.startfile(str(CONFIG))
        return
    if a=="8":
        c["ptt"]=not c.get("ptt",False)
        save(c)
        print("下次启动语音模式时，F8 语音指令"+("启用" if c["ptt"] else "关闭"))
        return
    if a=="7":
        from team_capabilities.voice import buddy_breeze
        style=input("输入中文声音描述，直接回车用原描述 > ").strip()[:220]
        c.update(engine="windows",voice="Breeze",breeze_style=style or c.get('breeze_style') or buddy_breeze.DEFAULT_STYLE)
        print("准备本机语音，首次载入需要一点时间……")
        try:
            data=buddy_breeze.synth("嘿，我是肥鱼，今天咱们去哪儿逛逛？",c)
            winsound.PlaySound(data,winsound.SND_MEMORY)
            save(c)
            print("已启用本地 Breeze。")
        except Exception as e:
            print("Breeze 暂不可用，保持原设置。",type(e).__name__)
        return
    if a=="6":
        sid=input("音色编号 3–57 中文女声，58–102 中文男声，默认 13 > ").strip() or "13"
        if not sid.isdecimal() or len(sid)>3 or not 3<=int(sid)<=102:
            print("无效编号，保留原设置。")
            return
        c.update(engine="windows",voice="Kokoro-"+sid)
        save(c)
        a="4"
    if a in ("1","2","3"):
        try:
            s=float(input("语速 0.6 到 1.6，默认 1 > ") or 1)
            v=float(input("音量 0 到 100，默认 90 > ") or 90)
            if not (0.6<=s<=1.6 and 0<=v<=100): raise ValueError
        except ValueError:
            print("数值不在范围内，保留原设置。")
            return
        c.update(engine="windows",voice=NAMES[int(a)-1],speed=s,volume=v/100)
        save(c)
        print("已保存。")
    if a=="4" or (a in ("1","2","3") and input("试听请按 1 > ").strip()=="1"):
        play("你好，我是肥鱼。你去探路，我来准备火把，天黑之前在营地见！")
