"""Local Open Live configuration and optional per-session text archive."""
from collections import OrderedDict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

KEYS = ("BILI_ACCESS_KEY_ID", "BILI_ACCESS_KEY_SECRET", "BILI_APP_ID",
        "BILI_OWNER_CODE", "BILI_ROOM_ID")


def settings(path=None):
    """Use one explicit source. Never expand expressions or echo secrets."""
    if path is None:
        values = {k: os.getenv(k, "").strip() for k in KEYS}
    else:
        values = {}
        for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            name, sep, value = raw.partition("=")
            name = name.strip()
            if not sep or name not in KEYS or name in values:
                raise ValueError("Invalid configuration")
            values[name] = value.strip()
    missing = []
    for key in KEYS:
        value = values.get(key, "")
        if (not value or not value.isprintable() or any(c.isspace() for c in value)
                or value.startswith(("'", '"', "="))
                or (key in ("BILI_APP_ID","BILI_ROOM_ID")
                    and not (value.isascii() and value.isdecimal() and len(value)<=20 and int(value)>0))):
            missing.append(key)
    return values, missing


class RoomEvents:
    """Archive only this room's text. A failed archive must not stop the inbox."""
    def __init__(self, inbox, directory=None):
        self.inbox = inbox
        self.directory = Path(directory) if directory else None
        self.file = None
        self.seen = OrderedDict()

    def end(self):
        self.file = None
        self.seen.clear()
        self.inbox.stream_epoch += 1
        self.inbox.messages.clear()
        self.inbox.pending = None
        self.inbox.seen.clear()
        self.inbox.previous.clear()
        self.inbox.last = -1e9
        self.inbox.on_end()

    def accept(self, message):
        if (str(message.room_id) != self.inbox.room or getattr(message,"is_mirror",False)
                or getattr(message, "dm_type", 0) != 0):
            return
        text = message.msg
        if not isinstance(text,str) or not text.strip() or len(text)>4096:
            return
        mid = getattr(message,"msg_id","")
        if mid:
            if mid in self.seen:
                return
            self.seen[mid] = None
            if len(self.seen)>4096:
                self.seen.popitem(last=False)
        if self.directory:
            now = datetime.now(timezone.utc)
            try:
                if self.file is None:
                    self.directory.mkdir(parents=True, exist_ok=True)
                    self.file = self.directory / f"{now:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.jsonl"
                with self.file.open("a", encoding="utf8") as out:
                    out.write(json.dumps(dict(received_utc=now.isoformat(),text=text),ensure_ascii=False)+"\n")
            except (OSError,UnicodeError):
                self.directory = None
                print("Comment archive unavailable; preview still active.",file=sys.stderr)
        self.inbox.accept(message.room_id,text)
