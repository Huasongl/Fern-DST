from team_capabilities.paths import PROJECT_ROOT
import json,sys,subprocess,time,threading,queue
from team_capabilities.voice.party import Channel, STYLE
import os,sqlite3,logging
room=None
started=0
speech_active=False
log=logging.getLogger(__name__)

def context():
    data={"队伍说话方式":STYLE}
    if room:
        try:
            data["队伍文字频道（仅供接话）"]=[{"编号":r["id"],"发言":r["who"],"话":r["text"]}
                for r in room.recent(limit=5,since=max(started,time.time()-90)) if r["slot"] or not speech_active]
        except sqlite3.Error:
            pass
    return data

_q=queue.Queue(100)
def post(kind,text='',who=''):
    if room is not None:
        if kind=="clear":return  # map changes do not erase the independent chat
        if kind=="text":
            try:
                room.append(who,text)
                return
            except (sqlite3.Error,ValueError):
                log.warning("team history unavailable, displaying live only")
    try:_q.put_nowait(dict(kind=kind,text=text,who=who,at=time.strftime('%H:%M:%S')))
    except queue.Full:pass
def with_text(base):
    """Mirror accepted game dialogue even without a speech session."""
    class TextClient(base):
        async def rpc(self,name,**kwargs):
            result=await super().rpc(name,**kwargs)
            if (name=="send_planning_reply" and isinstance(result,dict)
                    and result.get("accepted",True) and result.get("queued",True)
                    and result.get("ok",True) and not result.get("error")):
                from team_capabilities.runtime.buddy_config import buddy_names
                slot=kwargs.get("buddy_id")
                if slot in buddy_names() and kwargs.get("text"):
                    post("text",kwargs["text"],buddy_names()[slot])
            return result
    return TextClient


def launch():
    global room,started
    if os.environ.get('BUDDY_ROOM_TEST') or room is not None:return
    from team_capabilities.runtime.buddy_config import buddy_names
    try:
        started=time.time()
        channel=Channel()
        channel.register(buddy_names())
        room=channel
    except (OSError,sqlite3.Error):
        log.warning("team channel unavailable, displaying live only")
    def writer():
        try:
            p=subprocess.Popen([sys.executable,'-u',str(PROJECT_ROOT / 'team_room.py')]+(['--folder',str(room.folder)] if room else []),creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with p.stdin:
                while p.poll() is None:
                    try:item=_q.get(timeout=1)
                    except queue.Empty:continue
                    p.stdin.write((json.dumps(item)+'\n').encode('ascii'))
                    p.stdin.flush()
        except OSError:pass
    threading.Thread(target=writer,daemon=True).start()
