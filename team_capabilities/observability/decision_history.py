"""Standalone, read-only observer of game logs and recent role snapshots."""
import argparse,ctypes,datetime,hashlib,json,os,re,sqlite3,sys,time
from pathlib import Path
from team_capabilities.runtime.buddy_roles import STORE,read,put,subset

SLOTS=('buddy1','buddy2','buddy3','buddy4')
ROOT=STORE.parent
DB='decisions.sqlite3'
def encode(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def stamp(s):return datetime.datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
def utc(ts):return datetime.datetime.fromtimestamp(ts,datetime.timezone.utc).isoformat()
def safe(t):
    return subset(t,'type prefab count recipe_id target_buddy_id ingredients product stop_on_products direction building_id plot_id radius x z cells allow_search')
def scrub(item):
    out=subset(item,'prefab health hunger sanity health_max hunger_max sanity_max temperature dead inventory position')
    out['tasks']=[{**subset(t,'id status depends_on activity'),'target':safe(t.get('target') or {}),
                   **({'blocked_reason':str(t['blocked_reason']).partition(':')[0][:60]} if t.get('blocked_reason') else {})}
                  for t in item.get('tasks',[]) if isinstance(t,dict)]
    return out
class Observer:
    def __init__(self,root):
        self.folder=root/'decision_history'
        self.folder.mkdir(exist_ok=True)
        self.state=root/'role_state'
        self.log=root/'Fern-DST/logs/companion_agent.jsonl'
        self.conn=sqlite3.connect(self.folder/DB,timeout=1)
        self.conn.executescript("""
          PRAGMA journal_mode=WAL;
          PRAGMA synchronous=NORMAL;
          CREATE TABLE IF NOT EXISTS events (
             id INTEGER PRIMARY KEY, utc TEXT, world TEXT, actor TEXT, kind TEXT,
             task TEXT, action TEXT, detail TEXT);
          CREATE INDEX IF NOT EXISTS role_order ON events(world,actor,id);
          CREATE INDEX IF NOT EXISTS look_action ON events(actor,action);
          CREATE TABLE IF NOT EXISTS offsets (name TEXT PRIMARY KEY,val TEXT);
        """)
        self.seen={}
        self.next_status=0
        if self.log.exists() and self.get('file') is None:
            st=self.log.stat()
            with self.conn:self.save('file',[str(st.st_ino),st.st_size])
    def get(self,k):
        row=self.conn.execute('SELECT val FROM offsets WHERE name=?',(k,)).fetchone()
        return json.loads(row[0]) if row else None
    def save(self,k,v):
        self.conn.execute('INSERT OR REPLACE INTO offsets VALUES (?,?)',(k,encode(v)))
    def add(self,t,w,a,kind,payload,task=None,act=None):
        self.conn.execute('INSERT INTO events(utc,world,actor,kind,task,action,detail) VALUES(?,?,?,?,?,?,?)',
                          (t,w,a,kind,task,act,encode(payload)))
    def snapshot(self,p,mt):
        world=p.parent.name
        who=p.stem
        items=[scrub(v) for v in read(p).get('recent',[])[-5:] if isinstance(v,dict)]
        if not items:return
        key=world+'/'+who
        prev=self.get(key) or []
        now=[hashlib.sha256(encode(v).encode()).hexdigest() for v in items]
        overlap=max([0]+[i for i in range(1,min(len(prev),len(now))+1) if prev[-i:]==now[:i]])
        for row in items[overlap:]:
            self.add(utc(mt),world,who,'observed_board',row)
        if prev!=now:self.save(key,now)
    def actions(self,windows,when):
        if not self.log.exists():return
        st=self.log.stat()
        identity=str(st.st_ino)
        old,pos=self.get('file') or [identity,0]
        if old!=identity or st.st_size<pos:pos=0
        if st.st_size==pos:return
        with self.log.open('rb') as f:
            f.seek(pos)
            for _ in range(1024):
                start=f.tell()
                raw=f.readline()
                if not raw.endswith(b'\n'):
                    f.seek(start);break
                if len(raw)>200000:continue
                try:
                    o=json.loads(raw)
                    if not isinstance(o,dict):continue
                    slot=o.get('buddy_id')
                    kind=o.get('event')
                    if slot not in SLOTS or kind not in ('action_result','action_queued','task_deferred','task_stop'):continue
                    t=stamp(o['timestamp_utc'])
                except (TypeError,AttributeError,ValueError,KeyError,OverflowError):continue
                matches={w for w,ts in windows[slot] if ts-7<=t<=ts+.05}
                if not matches and when-t<8:
                    f.seek(start);break
                world=next(iter(matches)) if len(matches)==1 else 'unassigned'
                aid=o.get('action_id')
                if kind in ('action_result','task_stop') and aid:
                    row=self.conn.execute("SELECT world FROM events WHERE actor=? AND action=? AND kind='action_queued' ORDER BY id DESC LIMIT 1",(slot,aid)).fetchone()
                    if row:world=row[0]
                detail=subset(o,'op reason status')
                if kind == "task_stop" and isinstance(o.get("stop_id"), str):
                    detail["stop_id"] = o["stop_id"][:64]
                facts = o.get("evidence")
                if isinstance(facts, dict):
                    info = {k:facts[k] for k in ("target_guid","actor_hits","sister_hits","initial_hp",
                            "remaining_hp","x","z","actor_x","actor_z","before","observed_after")
                            if type(facts.get(k)) in (int,float) and abs(facts[k]) <= 2**53}
                    for k in ("prefab","product","target_prefab"):
                        if isinstance(facts.get(k),str) and re.fullmatch(r"[a-z0-9_]{1,64}",facts[k]):
                            info[k]=facts[k]
                    if info:
                        detail["evidence"]=info
                detail['args']=subset(o.get('args') or {},'prefab recipe_id count product products target_buddy_id x z')
                # Per-world building references only. Never persist the rest of the RPC payload.
                if kind=='action_queued' and isinstance(o.get('args'),dict):
                    for k,fmt in (('building_id',r'building:[0-9]{1,20}'),('anchor_id',r'building:[0-9]{1,20}'),
                                  ('plot_id',r'(?:sow|pick|till|tend|water|fill|feed|gather|split|weed|plow)_[a-z0-9_-]{1,64}')):
                        value=o['args'].get(k)
                        if isinstance(value,str) and re.fullmatch(fmt,value):
                            detail['args'][k]=value
                self.add(utc(t),world,slot,kind,detail,o.get('task_id'),aid)
            if f.tell()!=pos:self.save('file',[identity,f.tell()])
    def poll(self):
        now=time.time()
        windows={s:[] for s in SLOTS}
        changed={}
        with self.conn:
            for p in self.state.glob('*/buddy*.json'):
                if p.stem not in SLOTS or not re.fullmatch('[0-9a-f]{16}',p.parent.name):continue
                mt=p.stat().st_mtime
                if now-mt>16:continue
                windows[p.stem].append((p.parent.name,mt))
                if self.seen.get(p)!=mt:
                    self.snapshot(p,mt)
                    changed[p]=mt
            self.actions(windows,now)
        self.seen.update(changed)
        if now>=self.next_status:
            put(self.folder/'status.json',dict(pid=os.getpid(),updated=utc(now),last_id=self.conn.execute('SELECT MAX(id) FROM events').fetchone()[0]))
            self.next_status=now+5
    def close(self):self.conn.close()

def run(pid):
    import msvcrt
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    handle=kernel.OpenProcess(0x100000,False,pid)
    if not handle:return
    handle=ctypes.c_void_p(handle)
    folder=ROOT/'decision_history'
    folder.mkdir(exist_ok=True)
    with (folder/'worker.lock').open('a+b') as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return
        obs=None
        try:
            while kernel.WaitForSingleObject(handle,0)==258:
                try:
                    if obs is None:obs=Observer(ROOT)
                    obs.poll()
                except Exception as exc:
                    try:put(folder/'status.json',dict(pid=os.getpid(),updated=utc(time.time()),error=type(exc).__name__))
                    except OSError:pass
                    time.sleep(2)
                if kernel.WaitForSingleObject(handle,900)!=258:break
        finally:
            if obs:obs.close()
            kernel.CloseHandle(handle)
def start(pid):
    import subprocess
    return subprocess.Popen([sys.executable,str(ROOT / 'decision_history.py'),'--watch',str(pid)],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--watch',type=int)
    p.add_argument('--slot',choices=SLOTS)
    p.add_argument('--limit',type=int,default=6)
    a=p.parse_args()
    if a.watch:run(a.watch)
    else:
        folder=ROOT/'decision_history'
        print(read(folder/'status.json'))
        if (folder/DB).is_file():
            con=sqlite3.connect((folder/DB).as_uri()+'?mode=ro',uri=True)
            for row in con.execute('SELECT utc,world,actor,kind,task,detail FROM events WHERE (? IS NULL OR actor=?) ORDER BY id DESC LIMIT ?',(a.slot,a.slot,max(1,min(200,a.limit)))):
                print(*row)


if __name__ == "__main__":
    main()
