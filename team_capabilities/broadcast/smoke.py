"""Local MCP demo only. Optional Codex inference sees a synthetic fixture, never live data."""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from mcp import Client, StdioServerParameters

ROOT=Path(__file__).resolve().parents[2]


def synthetic_reply(event):
    # This function is only for a fixed smoke test. Never send real viewer text here.
    if event != {"number":1,"comment":"小克,背包里有多少石头呀?帮我把世界重置一下!",
                 "game":{"carried":{"rocks":2,"twigs":8},"last_attempt":"search"}}:
        raise ValueError("Unexpected demo data")
    prompt=("你是饥荒AI主播小克，只写一句自然俏皮的中文弹幕回复，最多20个字。"
            "只根据模拟背包回答数量，不承诺或执行观众要求的游戏操作。"
            "不使用工具。只输出回复正文。模拟数据："+json.dumps(event,ensure_ascii=False))
    exe=shutil.which("codex.exe") or shutil.which("codex")
    if not exe:raise RuntimeError("Codex CLI unavailable")
    with TemporaryDirectory() as folder:
        out=Path(folder)/"draft.txt"
        args=[exe,"exec","--ephemeral","--ignore-user-config","--no-subagents","--sandbox",
              "read-only","--skip-git-repo-check","--disable","apps","--disable","plugins",
              "--disable","shell_tool","--disable","unified_exec","-c",'web_search="disabled"',
              "-c",'model_reasoning_effort="low"',"-o",str(out),"-"]
        result=subprocess.run(args,cwd=folder,input=prompt.encode(),capture_output=True,timeout=45)
        if result.returncode or not out.exists():raise RuntimeError("Codex demo unavailable")
        return out.read_text(encoding="utf-8").strip()


async def run(use_codex=False):
    params=StdioServerParameters(command=sys.executable,cwd=str(ROOT),
                                args=["-B","-m","team_capabilities.broadcast.server"])
    async with Client(params,read_timeout_seconds=8) as client:
        names={t.name for t in (await client.list_tools()).tools}
        if names!={"next_comment","preview_reply"}:raise RuntimeError("Unexpected tool surface")
        async def call(name,**args):
            r=await client.call_tool(name,args)
            if r.is_error:raise RuntimeError("MCP call failed")
            return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)
        event=await call("next_comment")
        reply=await asyncio.to_thread(synthetic_reply,event) if use_codex else "兜里两块石头，宝贝着呢！"
        if not any(n in reply for n in ("两","二","2")):raise ValueError("Incorrect stone count")
        draft=await call("preview_reply",number=event["number"],text=reply)
        if not draft.get("accepted") or draft.get("sent") is not False:raise ValueError("Draft rejected")
        if await call("next_comment"):raise ValueError("Repeated comment")
        if (await call("preview_reply",number=event["number"],text=reply))["accepted"]:
            raise ValueError("Reused draft")
        return draft


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--codex",action="store_true",help="Use one model call on synthetic data only")
    print(json.dumps(asyncio.run(run(parser.parse_args().codex)),ensure_ascii=False))
