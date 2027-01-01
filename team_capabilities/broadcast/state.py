"""One way from the controller to the presenter. Never read comments in game."""
import json
import re
import time
from uuid import uuid4

from team_capabilities.paths import PROJECT_ROOT
from team_capabilities.runtime.buddy_config import VALID_SLOTS, buddy_name
from team_capabilities.broadcast.presenter import ITEMS, ACTIONS

STATE = PROJECT_ROOT / "logs" / "presenter.json"


def presenter_slot(rows):
    """A single AI can present regardless of its slot. Prefer the host in a team."""
    if not rows or not set(rows).issubset(VALID_SLOTS):
        return
    if len(rows)==1:
        return next(iter(rows))
    hosts = [k for k,r in rows.items() if (r.get("observation") or {}).get("host_manager") is True]
    if len(hosts)==1:
        return hosts[0]
    if not hosts and "buddy2" in rows:
        return "buddy2"


def _name(value):
    return value if isinstance(value,str) and re.fullmatch(r"[一-鿿A-Za-z·]{1,16}",value) else "主播"


def _public(info):
    result = {"presenter":_name(info.get("presenter"))}
    if info.get("ghost") is True:
        return dict(result,ghost=True)
    bag = info.get("carried") or {}
    result["carried"] = {p:bag[p] for p in ITEMS if type(bag.get(p)) is int and 0<bag[p]<=999}
    if info.get("last_attempt") in ACTIONS:
        result["last_attempt"] = info["last_attempt"]
    return result


class PresenterState:
    def __init__(self,path=STATE):
        self.path=path
        self.key=self.last=None
        self.due=0

    def update(self,snapshot,cfg):
        rows=snapshot.get("members") or {}
        slot=presenter_slot(rows)
        row=rows.get(slot) or {}
        o=row.get("observation") or {}
        b=o.get("buddy") or {}
        c=row.get("interaction") or {}
        world=(o.get("world") or {}).get("world_id") or o.get("ghost_world_id")
        active=(slot and world and b.get("guid") and row.get("ready") and o.get("bound")
                and not row.get("is_self") and not o.get("is_self") and not row.get("paused")
                and not snapshot.get("paused") and c.get("enabled") and c.get("mode")=="autonomous")
        key=None
        if active:
            name=_name(o.get("buddy_name") or b.get("name") or buddy_name(slot,cfg,rows))
            key=(world,slot,b["guid"],b.get("prefab"),name)
        now=time.monotonic()
        if key==self.key and now<self.due:
            return
        if key!=self.key:
            self.generation=uuid4().hex
            self.key=key
        record={}
        if active:
            game=_public(dict(presenter=name,ghost=b.get("dead"),carried=b.get("inventory"),
                              last_attempt=(o.get("action") or {}).get("op")))
            record=dict(generation=self.generation,updated=time.time(),game=game,
                        speaker_slot=slot,character=b.get("prefab"))
        self.due=now+3
        if not record and self.last=={}:
            return
        tmp=self.path.with_suffix(".tmp")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp.write_text(json.dumps(record,ensure_ascii=False),encoding="utf8")
        tmp.replace(self.path)
        self.last=record


def speaker_for(generation,path=STATE):
    """Local voice routing only; do not include these fields in the model view."""
    try:
        row=json.loads(path.read_text(encoding="utf8"))
        if (generation and row.get("generation")==generation and row["speaker_slot"] in VALID_SLOTS
                and re.fullmatch(r"[a-z_]{1,40}",row["character"])):
            return row["speaker_slot"],row["character"]
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    return None


def read_state(path=STATE):
    try:
        data=json.loads(path.read_text(encoding="utf8"))
        if not 0<=time.time()-data["updated"]<=15 or not data["generation"]:
            return None,{}
        return data["generation"],_public(data["game"])
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return None,{}
