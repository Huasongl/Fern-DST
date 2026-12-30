"""World-scoped record of accepted speech. Read only the latest lines."""
from team_capabilities.paths import PROJECT_ROOT
import datetime
import hashlib
import re
from pathlib import Path

NOTES = PROJECT_ROOT / "冒险记录"

# Keep ordinary “收到” (received supplies), “原地” (sheltering) and “取消” (breaking off a handoff).
_INTERNAL = re.compile(
    r"^[（(]不说话[）)][。！!]*$|"
    r"字段|任务板|任务编号|任务ID|参数错误|校验失败|不受支持的|"
    r"(?a:\b(?:json|schema|validation|[a-z]+_[a-z_]+)\b)|"
    r"(?:原地|进入|保持)待命|等待(?:下一步|新的|玩家)?(?:指令|指示)|"
    r"^(?:收到[，,。！!]?\s*)?(?:我)?(?:将|会|先)?待命[。！!]*$|"
    r"^(?:收到[，,。！!]?)?(?:已(?:经)?(?:改为|安排|切换为|提交任务|更新任务)|"
    r"(?:任务|指令)(?:已|执行)(?:接收|收到|提交|完成|取消|失败))|"
    r"^收到(?:指令|命令|任务)?[。！!]*$|^/buddy\b",
    re.IGNORECASE,
)


def internal_reply(text):
    """Keep planner diagnostics out of in-world speech and its short history."""
    return bool(_INTERNAL.search(" ".join((text or "").split())))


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
        lines = f.read().decode("utf8", "ignore").splitlines()
    return [s for s in lines if not internal_reply(s.split("说，", 1)[-1])][-5:]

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
