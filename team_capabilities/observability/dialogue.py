"""World-scoped record of accepted speech. Read only the latest lines."""
from team_capabilities.paths import PROJECT_ROOT
import datetime
import hashlib
from pathlib import Path

NOTES = PROJECT_ROOT / "冒险记录"

def file_for(world):
    if not world:
        return None
    key = hashlib.sha256(str(world).encode()).hexdigest()[:16]
    return NOTES / (key + ".txt")
def tail(path):
    if not path or not path.exists():
        return []
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 4096))
        return f.read().decode("utf8", "ignore").splitlines()[-5:]

def remember(path, line):
    if not line:
        return
    print("伙伴 · " + line, flush=True)
    if path:
        try:
            path.parent.mkdir(exist_ok=True)
            with path.open("a", encoding="utf8") as f:
                f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M  ") + line + "\n")
        except OSError:
            print("记录未写入，游戏继续。")
