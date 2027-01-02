"""Compose a controller session without mutating Fern's global classes."""
import os
import inspect
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading

from team_capabilities.runtime.buddy_config import backend_for, buddy_name, buddy_slots, load_config
from team_capabilities.paths import PROJECT_ROOT as BASE, FERN_ROOT as REPO
from team_capabilities.planning.model_backend import PROFILE, DEFAULT, backend_class
from team_capabilities.observability.dialogue import NOTES

AGENT = REPO / "python/mcp_agent/companion_agent.py"


def client_class(base, *, voice=False, microphone=False):
    from team_capabilities.execution.fern_client import with_foraging
    if voice and microphone:
        from team_capabilities.voice.buddy_talk import with_microphone
        base = with_microphone(base)
    base = with_foraging(base, persist_goals=True)
    if voice:
        from team_capabilities.voice.fish_game_voice import with_speech
        base = with_speech(base)
    else:
        from team_capabilities.voice.team_feed import with_text
        base = with_text(base)
    return base


def available(port=8766):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False
def check_link():
    import asyncio
    from mcp import Client, StdioServerParameters
    async def poll():
        spec=StdioServerParameters(command=sys.executable,args=[str(REPO/"python/mcp_server/companion_server.py")],cwd=str(REPO))
        async with Client(spec,read_timeout_seconds=8) as client:
            tools=await client.list_tools()
            print("控制器正常，已加载",len(tools.tools),"个 MCP 工具。")
            result=await client.call_tool("buddy_observe",{})
            if result.is_error:
                print("还没有读到伙伴，请先进入世界并召唤。")
            else:
                print("已收到游戏状态。")
    asyncio.run(poll())
def main():
    saved = BASE / "cli.txt"
    if saved.is_file() and not shutil.which("codex.exe"):
        os.environ["PATH"] = saved.read_text(encoding="utf-8-sig").strip() + os.pathsep + os.environ["PATH"]
    os.chdir(REPO)
    sys.path.insert(0, str(REPO / "python"))
    from mcp_agent import external_backends as api, companion_agent
    import mcp
    for fn in ("_build_companion_prompt", "_invoke_codex", "plan_companion", "_write_temp_file"):
        if not hasattr(api.ExternalAgentBackend, fn):
            raise RuntimeError("Fern-DST 接口变动，暂不启动。缺少 " + fn)
    if not hasattr(api, "_run_cancellable") or not hasattr(mcp, "Client"):
        raise RuntimeError("依赖不兼容，请核对 Fern-DST 和 MCP 版本")
    if "--check" in sys.argv:
        from mcp_agent import planning_client
        for entry in (companion_agent.main, companion_agent.run, planning_client.run_planning_loop):
            if "client_factory" not in inspect.signature(entry).parameters:
                raise RuntimeError("当前 Fern-DST 版本缺少会话扩展接口。请检查子目录是否完整。")
        client_class(planning_client.PlanningClient)
        backend_class(api)
        print("Python 模块和接口检查通过。")
        return
    (BASE / "planner").mkdir(exist_ok=True)
    NOTES.mkdir(exist_ok=True)
    if not PROFILE.exists():
        PROFILE.write_text(DEFAULT, encoding="utf-8-sig")
    from team_capabilities.voice import speech
    if not speech.CONFIG.exists():
        speech.save(speech.DEFAULT)
    from mcp_agent.planning_client import PlanningClient
    session = len(sys.argv)==3 and sys.argv[1]=="--game-session"
    if session:
        import ctypes, _thread
        kernel=ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype=ctypes.c_void_p
        handle=kernel.OpenProcess(0x100000,False,int(sys.argv[2]))
        if not handle:
            raise RuntimeError("无法连接游戏进程。")
        def stop_on_exit():
            while kernel.WaitForSingleObject(ctypes.c_void_p(handle),1000)==258:
                if (BASE / "end-session.flag").exists():
                    break
            kernel.CloseHandle(ctypes.c_void_p(handle))
            _thread.interrupt_main()
        threading.Thread(target=stop_on_exit,daemon=True).start()
    while True:
        cfg = load_config()
        port = int(cfg.get("port") or 8766)
        routing_summary = " / ".join(
            f"{buddy_name(s, cfg)}({s}):{backend_for(s, cfg)['type']}" for s in buddy_slots(cfg)
        )
        print(f"\n  Fern-DST Team Capabilities  /  饥荒联机版    ·    可配置多 Agent 模式\n  当前分工：{routing_summary}\n")
        print("  1  文字陪玩      2  文字 + 语音朗读")
        print("  3  修改偏好      4  查看冒险记录")
        print("  5  连接检查      6  运行上游离线测试")
        print("  7  音色与试听    8  显示手动配对命令    9  编辑队伍与Agent配置    0  退出")
        # voice.json {"enabled": false} keeps auto-started sessions text-only (no TTS/ASR models needed).
        voice_on = os.environ.get("TEAM_CAPABILITIES_TEXT_ONLY") != "1" and bool(speech.read().get("enabled", True))
        action = ("2" if voice_on else "1") if session else input("\n选择 > ").strip()
        if action == "0":
            return
        if action == "7":
            try:
                subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(BASE/"qwen_mic.py")], cwd=BASE)
            except Exception as exc:
                print("语音配置异常，请检查 voice.json。", type(exc).__name__)
        elif action == "8":
            print("仅在本机配对失败时使用，请勿分享或截图。")
            subprocess.run([sys.executable, str(AGENT), "--print-pair-command", "--port", str(port)], check=True)
        elif action == "9":
            from team_capabilities.runtime.buddy_config import config_path
            cpath = config_path(BASE)
            if not cpath.exists() and (BASE / "team_config.example.json").is_file():
                shutil.copyfile(BASE / "team_config.example.json", cpath)
            os.startfile(str(cpath))
        elif action == "3":
            os.startfile(str(PROFILE))
        elif action == "4":
            os.startfile(str(NOTES))
        elif action == "6":
            print("离线测试退出码", subprocess.call([sys.executable, "python/run_tests.py"]))
        elif action in ("1", "2", "5"):
            if not available(port):
                print(f"{port} 端口忙，请先退出其他伙伴控制器。")
                if session: return
                continue
            first_name = buddy_name(buddy_slots(cfg)[0], cfg)
            print(f"本机配对配置已写入。请在私人世界启用 Fern-DST: Team Capabilities，输入 /buddy summon {first_name}")
            print(f"先试 /buddy follow，再试 @{first_name} 收集三根草，回来交给我。")
            print("要停止请先在游戏中暂停伙伴，再在这里按 Ctrl+C。")
            if action == "5":
                print("只连接游戏并读取一次状态，等待游戏连接，不调用模型。")
                check_link()
                continue
            voice = action == "2"
            microphone = voice and speech.read().get("ptt", False)
            session_client = client_class(PlanningClient, voice=voice, microphone=microphone)
            if not voice:
                from team_capabilities.voice import team_feed
                team_feed.launch()
            if microphone:
                print("自主模式下，在游戏内按 F8，听提示音后说一句。只发识别文字给当前规划器。")
            if voice:
                print("千问分角色语音已加载，朗读伙伴回复和指定的小队消息，失败时保留文字。",flush=True)
            print(f"多伙伴分工与提前觅食已启用：{routing_summary}", flush=True)
            adapter = "agy" if all(backend_for(s, cfg)["type"] == "agy" for s in buddy_slots(cfg)) else "codex"
            sys.argv = [str(AGENT), "--execute", "--backend", adapter, "--port", str(port)]
            if session:
                try:
                    from team_capabilities.observability import decision_history
                    decision_history.start(os.getpid())
                except Exception as exc:print("Observer unavailable",type(exc).__name__)
            companion_agent.main(backend_factory=backend_class(api), client_factory=session_client)
            return
