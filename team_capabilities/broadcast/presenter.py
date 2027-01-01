"""Bounded read-only public facts and a separate audience inbox."""
from collections import OrderedDict, deque
from datetime import datetime, timezone
import json
import re
import time
import unicodedata

# Only these values may leave the local game log. Never include player text,
# identifiers, coordinates, requests, environment, tasks or game credentials.
ITEMS = ("seeds","potato_seeds","tomato_seeds","log","rocks","goldnugget","twigs","cutgrass","charcoal","froglegs",
         "meatballs","pickaxe","torch","berries","carrot","silk")
ACTIONS = {"collect","work","search","eat","craft","place","move","cook_meal",
           "refuel","attack","equip","give_buddy","visit_building","stay"}


def game_summary(path, now=None, *, slot="buddy2"):
    now = now or datetime.now(timezone.utc)
    result = {}
    try:
        with path.open("rb") as f:
            f.seek(max(0, f.seek(0,2)-131072))
            lines = f.read().splitlines()
    except OSError:
        return {}
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if row.get("buddy_id") != slot:continue
            age = (now-datetime.fromisoformat(row["timestamp_utc"])).total_seconds()
            if not 0<=age<=45:continue
            if row.get("event")=="observation":
                if not row.get("enabled"):return {}
                if row.get("dead"):return {"ghost":True}
                bag = row.get("inventory") or {}
                result["carried"] = {p:bag[p] for p in ITEMS if type(bag.get(p)) is int and 0<bag[p]<=999}
                return result
            if row.get("event")=="action_queued" and row.get("op") in ACTIONS:
                result.setdefault("last_attempt",row["op"])
        except (KeyError,ValueError,TypeError,AttributeError):
            continue
    return {}


def clean(text,limit):
    if not isinstance(text,str):return ""
    text=unicodedata.normalize("NFKC",text).strip()
    if not 0<len(text)<=limit or not text.isprintable():return ""
    if re.search(r"(?i)(?:https?://|www\.|/buddy\b|^[/!~]|sk-|\d{7,}|@|[a-z0-9_-]{28})",text):return ""
    return text


class Inbox:
    def __init__(self,room,clock=time.monotonic):
        self.room=str(room)
        self.clock=clock
        self.messages=deque(maxlen=20)
        self.seen=OrderedDict()
        self.last=-1e9
        self.previous=deque(maxlen=8)
        self.pending=None
        self.seq=0
        self.stream_epoch=0
        self.context=None
        self.source=None

    def on_end(self):
        pass

    def sync(self):
        if not self.source:return {}
        context,game=self.source()
        if context!=self.context:
            self.context=context
            self.messages.clear()
            self.pending=None
            self.previous.clear()
            self.seen.clear()
            self.last=-1e9
        return game

    def accept(self,room,text):
        if str(room)!=self.room:return
        if self.source and not self.sync():return
        message=clean(text,100)
        if not message:return
        now=self.clock()
        key=re.sub(r"[\W_]+","",message.casefold())
        if not key or now-self.seen.get(key,-1e9)<90 or key in self.previous:return
        self.seen[key]=now
        self.seen.move_to_end(key)
        if len(self.seen)>128:self.seen.popitem(last=False)
        self.seq+=1
        self.messages.append((now,self.seq,message))

    def take(self):
        game=self.sync()
        now=self.clock()
        if now-self.last<30:return {}
        while self.messages:
            at,seq,text=self.messages.popleft()
            if now-at>45:continue
            self.last=now
            self.pending=(at,seq)
            result={"number":seq,"comment":text}
            if game:result["game"]=game
            return result
        return {}

    def preview(self,number,text):
        self.sync()
        reply=clean(text,20)
        key=re.sub(r"[\W_]+","",reply.casefold())
        if (not self.pending or self.pending[1]!=number or self.clock()-self.pending[0]>60
                or not key or key in self.seen or key in self.previous or re.search(r"(任务已|指令已|已执行|已安排|已派发)",reply)):
            return {"accepted":False,"sent":False}
        self.pending=None
        self.previous.append(key)
        return {"accepted":True,"draft":reply,"sent":False}
