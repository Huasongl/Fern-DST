"""Windows user installation. Never run the game, models or change a cluster here."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / "runtime"
CORE = Path("mods/team_capabilities")
ADDON = Path("mods/dst_buddy_start")
LEGACY = ("modinfo.lua", "modmain.lua", "scripts/buddy_start_flow.lua", "scripts/buddy_start_key.lua")
CORE_FILES = ("scripts/jev_buddy_start.lua", "modmain.lua", "modinfo.lua")
KEY = "scripts/jev_buddy_wake_key.lua"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def put(path, content):
    if isinstance(content, str):
        content = content.encode("utf-8")
    if path.is_file() and path.read_bytes() == content:
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(content)
        temp = Path(f.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def find_game(explicit):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    else:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                steam = Path(winreg.QueryValueEx(k,"SteamPath")[0])
        except OSError:
            steam = Path(os.environ["ProgramFiles(x86)"])/"Steam"
        libraries = [steam]
        manifest = steam/"steamapps/libraryfolders.vdf"
        if manifest.exists():
            libraries += [Path(s.replace("\\\\","\\")) for s in
                          re.findall(r'"path"\s*"([^"]+)"',manifest.read_text(encoding="utf-8-sig"))]
        candidates.extend(p/"steamapps/common/Don't Starve Together" for p in libraries)
    for p in candidates:
        if any((p/name).is_file() for name in ("bin64/dontstarve_steam_x64.exe","bin/dontstarve_steam.exe")) and (p/"mods").is_dir():
            return p.resolve()
    raise RuntimeError("未找到游戏，请把饥荒联机版的安装目录拖到 Install.cmd 上。")


def bootstrap(base):
    py = base/"venv/Scripts/python.exe"
    if not BUNDLE.exists():
        if not py.exists():
            raise RuntimeError("源码模式仅供已有本机安装使用。")
        return py
    if not py.exists():
        subprocess.run([sys.executable,"-m","venv",str(base/"venv")],check=True)
    deps=["mcp==2.3.0","pillow>=12.3,<13","PySide6-Essentials>=6.8,<7",
          "pywin32>=308","sounddevice>=0.5,<1","websockets>=15,<16","numpy>=2,<3"]
    if (BUNDLE/"requirements.txt").is_file():
        deps = ["-r", str(BUNDLE/"requirements.txt")]
    subprocess.run([str(py),"-m","pip","install","--disable-pip-version-check",*deps],check=True)
    return py


def alive():
    c=http.client.HTTPConnection("127.0.0.1",18766,timeout=1)
    try:
        c.request("GET","/health")
        response=c.getresponse()
        return response.status==200 and response.read(32)==b"DST-Buddy-Wake/1"
    except (OSError,http.client.HTTPException):
        return False
    finally:
        c.close()


def shortcut(py,script,remove=False):
    # The installed venv includes pywin32. Windows supplies the actual startup path.
    code="""import sys,win32com.client
from pathlib import Path
shell=win32com.client.Dispatch('WScript.Shell')
folder=Path(shell.SpecialFolders('Startup'))
link=folder/'Fern-DST Team Capabilities.lnk'
previous=folder/'Codex Buddy.lnk'
legacy=folder/'DST Buddy Start.lnk'
program=Path(sys.executable).with_name('pythonw.exe')
helper=Path(sys.argv[1])
def ours(path):
    if not path.is_file():return False
    item=shell.CreateShortcut(str(path))
    return Path(item.TargetPath)==program and item.Arguments.casefold()==('-I "'+str(helper)+'"').casefold()
if sys.argv[2]=='remove':
    if ours(link):link.unlink()
else:
    if link.exists() and not ours(link):raise RuntimeError('Team Capabilities shortcut already exists')
    entry=shell.CreateShortcut(str(link))
    entry.TargetPath=str(program)
    entry.Arguments='-I "'+str(helper)+'"'
    entry.WorkingDirectory=str(helper.parent)
    entry.Description='Fern-DST Team Capabilities - local game helper'
    entry.Save()
for old in (previous,legacy):
    if ours(old):old.unlink()
"""
    subprocess.run([str(py),"-I","-c",code,str(script),"remove" if remove else "add"],check=True)


def stop(py,script):
    if script.is_file() and alive():
        subprocess.run([str(py),"-I",str(script),"--stop-helper"],check=True,timeout=6)
        for _ in range(35):
            if not alive():return
            time.sleep(.1)
        raise RuntimeError("旧版助手尚未退出。")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def validate_paths(base,game,old):
    if old and Path(old.get("game","")).resolve()!=game.resolve():
        raise RuntimeError("现有配对属于另一个安装目录，未改动。")
    for path in (game/"mods", game/CORE, game/ADDON, base/"autostart",
                 game/ADDON/"scripts", game/CORE/"scripts", base/"Fern-DST"/CORE,
                 base/"Fern-DST"/CORE/"scripts"):
        if path.is_symlink() or getattr(path,"is_junction",lambda:False)():
            raise RuntimeError("安装目录包含重定向，未写入。")
    legacy=game/ADDON
    if legacy.exists():
        known=old.get("files",{})
        for p in legacy.rglob("*"):
            name=p.relative_to(legacy).as_posix()
            if name=="scripts" and p.is_dir():continue
            if name not in LEGACY or p.is_symlink() or not p.is_file() or sha(p)!=known.get(name):
                raise RuntimeError("旧客户端模组有手动改动，已保留，请先核对。")


def verify_core(base,game,source):
    for name in CORE_FILES:
        target=game/CORE/name
        ref=base/"Fern-DST"/CORE/name
        if name in ("modmain.lua","modinfo.lua") and not (target.is_file() and ref.is_file()):
            raise RuntimeError("本机主模组未安装。")
        if target.is_file() and target.read_bytes()!=(source/name).read_bytes():
            if not ref.is_file() or sha(ref)!=sha(target):
                raise RuntimeError("游戏里的主模组有独立修改，已停止覆盖。")


def copy_core(base,game,source):
    for name in CORE_FILES:
        data=(source/name).read_bytes()
        for folder in (game/CORE,base/"Fern-DST"/CORE):
            put(folder/name,data)


def finish_merge(base,game,key,portable):
    folder=base/"autostart"
    record=folder/"installed.json"
    old=json.loads(record.read_text(encoding="utf8")) if record.exists() else {}
    validate_paths(base,game,old)
    if not re.fullmatch("[0-9a-f]{64}",key):raise RuntimeError("助手配置异常。")
    target=game/CORE/KEY
    put(target,'return "'+key+'"\n')
    # Only retire files installed by the v1 helper. Never touch a world or mod index.
    legacy=game/ADDON
    for name in LEGACY:
        p=legacy/name
        if p.is_file() and sha(p)==old.get("files",{}).get(name):p.unlink()
    for p in (legacy/"scripts",legacy):
        if p.is_dir() and not any(p.iterdir()):p.rmdir()
    put(record,json.dumps(dict(game=str(game),portable=portable,layout=2,files={KEY:sha(target)})))


def bundled_files():
    """Only install indexed portable files. Exclude saves, pairing and local overrides."""
    index = HERE / "files.json"
    if not index.exists():
        if (HERE.parent / "modmain.lua").exists():
            raise RuntimeError("模组安装清单丢失，请重新解压。")
        return None  # older, separate runtime package
    files = []
    for name, digest in json.loads(index.read_text(encoding="utf8")).items():
        rel = Path(name)
        if (rel.anchor or ".." in rel.parts or ":" in name or
                rel.name in {"team_config.json", "jev_companion_config.lua", "jev_buddy_wake_key.lua"}):
            raise RuntimeError("模组安装清单路径异常。")
        source = HERE.parent / rel
        if not source.resolve().is_relative_to(HERE.parent) or not source.is_file() or sha(source) != digest:
            raise RuntimeError("模组内容不完整或已更改，请重新解压。")
        files.append(rel)
    for required in ("modmain.lua", "skills/play-dst/SKILL.md", "skills/play-dst/references/wendy-camp.md", "host/runtime/main.py",
                     *(f"skills/play-dst/references/{r}.md" for r in ("wendy","wathgrithr","wickerbottom"))):
        if Path(required) not in files:
            raise RuntimeError("模组缺少控制器或角色攻略。")
    return files


def install_runtime(base,game):
    repo=base/"Fern-DST"
    src=BUNDLE if BUNDLE.is_dir() else HERE.parent
    manifest=base/"autostart/installed.json"
    old=json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    source=src/"Fern-DST"/CORE
    validate_paths(base,game,old)
    core=game/CORE
    files = bundled_files() if BUNDLE.exists() else None
    if files:
        source = HERE.parent
    if not BUNDLE.exists():
        verify_core(base,game,source)
    elif not old.get("portable") and ((base/"main.py").exists() or
            (core.exists() and not (files and core.resolve() == source))):
        raise RuntimeError("发现独立安装的主模组或控制器，已保留原文件。请使用与该版本配套的升级包。")
    py=bootstrap(base)
    if BUNDLE.exists():
        if files:
            for rel in files:
                data = (source / rel).read_bytes()
                put(core / rel, data)
                if rel.parts[0] != "host" and rel.name != "Install.cmd":
                    put(base / "Fern-DST" / CORE / rel, data)
            put(core / "host/files.json", (HERE / "files.json").read_bytes())
        runtime_files = (source / rel for rel in files if rel.is_relative_to("host/runtime")) if files else BUNDLE.rglob("*")
        for p in runtime_files:
            if p.is_file():
                rel=p.relative_to(BUNDLE)
                if any(x in rel.parts for x in ("__pycache__","logs",".env","venv")) or p.name in ("team_config.json","jev_companion_config.lua","jev_buddy_wake_key.lua"):
                    continue
                put(base/rel,p.read_bytes())
                if p.is_relative_to(BUNDLE/"Fern-DST"/CORE):
                    put(core/p.relative_to(BUNDLE/"Fern-DST"/CORE),p.read_bytes())
        put(base/"Play.cmd",'@echo off\r\ncd /d "%~dp0"\r\nset PYTHONUTF8=1\r\n"venv\\Scripts\\python.exe" "main.py"\r\npause\r\n')
        put(base/"Stop-Session.cmd",'@echo off\r\n> "%~dp0end-session.flag" echo stop\r\n')
    if files and not (base/"voice.json").exists():
        put(base/"voice.json",json.dumps({"enabled": False, "ptt": False}))
    cfg=base/"team_config.json"
    if not cfg.exists():
        use="codex" if shutil.which("codex") or not shutil.which("agy") else "agy"
        backend=dict(type=use,model=None,effort="high")
        initial=json.loads((base/"team_config.example.json").read_text(encoding="utf-8-sig"))
        initial["default_backend"].update(backend)
        for actor in initial["buddies"].values():
            actor["backend"]=dict(backend)
        put(cfg,json.dumps(initial,ensure_ascii=False,indent=2))
        print("首次安装的规划后端为",use,"，请自行完成 CLI 登录。")
    port=int(json.loads(cfg.read_text(encoding="utf-8-sig")).get("port") or 8766)
    if not 1<=port<=65535 or port==18766:
        raise RuntimeError("伙伴端口无效或冲突。")
    pair=repo/"logs/companion_bridge.json"
    local=core/"scripts/jev_companion_config.lua"
    if not pair.exists():
        if local.exists():
            raise RuntimeError("找到独立配对文件，未改写，请先核对原安装。")
        put(pair,json.dumps({"token":secrets.token_hex(32)}))
    token=json.loads(pair.read_text(encoding="utf-8-sig"))["token"]
    if not re.fullmatch("[a-zA-Z0-9_-]{32,128}",token):
        raise RuntimeError("本机配对配置异常。")
    url=f"http://127.0.0.1:{port}/v1/exchange"
    if local.exists():
        previous=local.read_text(encoding="utf-8-sig")
        if token not in previous or url not in previous:
            raise RuntimeError("现有配对与本机后台不一致，未重置。")
    else:
        put(local,'return {enabled=true,url="'+url+'",token="'+token+'"}\n')
    subprocess.run([str(py),"-X","utf8",str(base/"main.py"),"--check"],cwd=base,check=True,timeout=45)
    subprocess.run([str(py),"-X","utf8","-c","import sys; sys.path.insert(0,'Fern-DST/python'); from team_capabilities.execution import buddy_forage; from team_capabilities.voice import fish_game_voice, speech"],cwd=base,check=True,timeout=45)
    copy_core(base,game,source)
    return py


def setup(base,game):
    folder=base/"autostart"
    script=folder/"buddy_wake.py"
    py=install_runtime(base,game)
    stop(py,script)
    if alive():
        raise RuntimeError("唤起端口已有独立服务。")
    keyfile=folder/"wake.key"
    if not keyfile.exists():put(keyfile,secrets.token_hex(32))
    key=keyfile.read_text(encoding="ascii").strip()
    if not re.fullmatch("[0-9a-f]{64}",key):
        raise RuntimeError("助手配置异常。")
    put(folder/"game.txt",str(game))
    put(script,(HERE/"buddy_wake.py").read_bytes())
    finish_merge(base,game,key,BUNDLE.exists())
    for name in ("install.py","Uninstall.cmd","README.md"):
        put(folder/name,(HERE/name).read_bytes())
    child=subprocess.Popen([str(py.with_name("pythonw.exe")),"-I",str(script)],cwd=folder,
        creationflags=FLAGS,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(50):
        if alive() and child.poll() is None:
            shortcut(py,script)
            print("Fern-DST: Team Capabilities 已就绪。只需在建房的服务器模组里启用这一项。")
            return
        if child.poll() is not None:break
        time.sleep(.1)
    raise RuntimeError("助手未能监听本机 18766 端口，请检查端口占用。")


def remove(base):
    folder=base/"autostart"
    manifest=folder/"installed.json"
    if not manifest.exists():
        print("未找到已安装的 Team Capabilities。")
        return
    state=json.loads(manifest.read_text(encoding="utf-8"))
    py=base/"venv/Scripts/python.exe"
    script=folder/"buddy_wake.py"
    shortcut(py,script,True)
    stop(py,script)
    merged=state.get("layout")==2
    mod=Path(state["game"])/(CORE if merged else ADDON)
    for name in ((KEY,) if merged else LEGACY):
        f=mod/name
        if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(mod.resolve()) and sha(f)==state["files"].get(name):
            f.unlink()
    for p in (() if merged else (mod/"scripts",mod)):
        if p.is_dir() and not any(p.iterdir()):p.rmdir()
    generated = ["wake.key", "game.txt", "installed.json"]
    if state.get("portable"):
        # In a source checkout the helper is tracked, not an installed copy.
        generated.append("buddy_wake.py")
    for name in generated:
        (folder/name).unlink(missing_ok=True)
    print("Fern-DST: Team Capabilities 的后台助手及登录启动项已移除。保留主模组、伙伴配置和存档。")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--game")
    parser.add_argument("--remove",action="store_true")
    args=parser.parse_args()
    if os.name!="nt":raise RuntimeError("本包支持 Windows 版饥荒联机版。")
    # The workshop bundle runs from the game folder. A checkout owns its local runtime.
    base = Path(os.environ["LOCALAPPDATA"]) / "Fern-DST-Team" if BUNDLE.is_dir() else HERE.parent
    if args.remove:remove(base)
    else:setup(base,find_game(args.game))


if __name__=="__main__":
    try:main()
    except Exception as error:
        print("安装助手未完成。",str(error) if isinstance(error,RuntimeError) else type(error).__name__)
        raise SystemExit(1)
