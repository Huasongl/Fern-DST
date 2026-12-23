from team_capabilities.paths import PROJECT_ROOT
import json,sys,subprocess,time,threading,queue
from pathlib import Path
_q=queue.Queue(100)
def post(kind,text='',who=''):
    try:_q.put_nowait(dict(kind=kind,text=text,who=who,at=time.strftime('%H:%M:%S')))
    except queue.Full:pass
def launch():
    import os
    if os.environ.get('BUDDY_ROOM_TEST'):return
    def writer():
        try:
            p=subprocess.Popen([sys.executable,'-u',str(PROJECT_ROOT / 'team_room.py')],creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with p.stdin:
                while p.poll() is None:
                    try:item=_q.get(timeout=1)
                    except queue.Empty:continue
                    p.stdin.write((json.dumps(item)+'\n').encode('ascii'))
                    p.stdin.flush()
        except OSError:pass
    threading.Thread(target=writer,daemon=True).start()
