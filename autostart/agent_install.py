"""Non-interactive installation from a Windows source checkout. No game or model calls."""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

from autostart import install, package_mod
from team_capabilities.planning.model_backend import resolve_codex
from team_capabilities.planning.solo_build import skill_root, solo_guide
from team_capabilities.runtime.buddy_config import backend_for, buddy_slots

ROOT = package_mod.ROOT
SKILL = package_mod.SKILL
RECORD = Path("autostart/agent-files.json")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_backend(spec):
    kind = spec["type"]
    if kind in ("deepseek", "openai"):
        if not os.environ.get(spec.get("api_key_env") or "DEEPSEEK_API_KEY"):
            raise RuntimeError("已有模型缺少环境变量，请在本机配置后重试。")
        return kind + "（未调用模型）"
    if kind not in ("codex", "agy", "claude"):
        raise RuntimeError("已有专用后端，请按原部署方式启动，未切换模型。")
    custom = spec.get("command")
    exe = resolve_codex(custom) if kind == "codex" else shutil.which(custom or kind)
    if not exe:
        raise RuntimeError(f"找不到 {kind}，请检查 CLI 安装和 PATH，或用 Setup.cmd -Brain 配置模型。")
    if kind == "codex":
        status = subprocess.run([exe, "login", "status"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        if status.returncode:
            raise RuntimeError("未确认 Codex 登录。请在本机完成 codex login 后重试。")
        return "codex（登录已确认）"
    return kind + "（已找到 CLI，登录状态未验证）"


def planner(base, backend):
    cfg = base / "team_config.json"
    if cfg.exists():
        config = read_json(cfg)
        if not config or not isinstance(config, dict):
            raise RuntimeError("现有团队配置无效，已保留。")
        specs = [backend_for(slot, config) for slot in buddy_slots(config)]
        if backend and any(s["type"] != backend for s in specs):
            raise RuntimeError("已配置其他模型。切换请单独使用 Setup.cmd -Brain。")
        checked = {}
        for spec in specs:
            key = (spec["type"], spec.get("command"), spec.get("api_key_env"))
            if key not in checked:
                checked[key] = check_backend(spec)
        return None, sorted(set(checked.values()))

    # Leave model selection to the installed CLI, including on accounts with other model access.
    if not backend:
        backend = "codex" if resolve_codex(None) else next(
            (name for name in ("agy", "claude") if shutil.which(name)), "codex")
    config = read_json(base / "team_config.example.json")
    default = config["default_backend"]
    default.update(type=backend, model=None)
    for buddy in config["buddies"].values():
        buddy["backend"] = {"type": backend, "model": None}
    return config, [check_backend(default)]


def guard_path(root, rel):
    path = root
    for part in (".", *rel.parts):
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise RuntimeError(f"安装路径含重定向，未覆盖 {path}")


def check_files(root, files, known, verify):
    for rel, data in files.items():
        guard_path(root, rel)
        dest = root / rel
        if dest.is_file() and dest.read_bytes() == data:
            continue
        if verify:
            raise RuntimeError(f"缺失或内容不符 {dest}")
        if dest.exists() and (not dest.is_file() or known.get(rel.as_posix()) != install.sha(dest)):
            raise RuntimeError(f"发现独立文件或本地修改，已保留 {dest}。请核对版本后重试。")


def check_pair(base, game, cfg, verify):
    core = game / install.CORE
    record = base / "autostart/installed.json"
    old = read_json(record) if record.exists() else {}
    install.validate_paths(base, game, old)
    if old.get("portable") or (core / "host/files.json").exists():
        raise RuntimeError("请使用原整合包更新，不能混用安装方式。")
    if (game / "mods/dst_buddy_agent").exists():
        raise RuntimeError("发现旧版模组，请先按 DEPLOY.md 迁移。")
    bridge = base / "Fern-DST/logs/companion_bridge.json"
    local = core / "scripts/jev_companion_config.lua"
    wake = base / "autostart/wake.key"
    for p in (local, core / install.KEY):
        guard_path(core, p.relative_to(core))
    for p in (bridge, wake, record, base / RECORD):
        guard_path(base, p.relative_to(base))
    if (local.exists() and not bridge.is_file()) or (verify and not local.is_file()):
        raise RuntimeError("游戏配对与本机安装不匹配，未覆盖。")
    if bridge.is_file() and not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", read_json(bridge).get("token") or ""):
        raise RuntimeError("本机配对文件异常，请先核对原安装。")
    if local.exists():
        token = read_json(bridge).get("token")
        text = local.read_text(encoding="utf-8-sig")
        url = f'http://127.0.0.1:{int(cfg.get("port") or 8766)}/v1/exchange'
        if not token or token not in text or url not in text:
            raise RuntimeError("已有模组和控制器配对不一致，未覆盖。")
    key = core / install.KEY
    if (key.exists() and not wake.is_file()) or (verify and not key.is_file()):
        raise RuntimeError("唤起配对不完整，请先核对原安装。")
    if wake.is_file() and not re.fullmatch("[a-f0-9]{64}", wake.read_text(encoding="ascii").strip()):
        raise RuntimeError("本机助手配置异常，请先核对原安装。")
    if key.exists():
        secret = wake.read_text(encoding="ascii").strip()
        if not secret or secret not in key.read_text(encoding="utf8"):
            raise RuntimeError("已有唤起配对不一致，未覆盖。")
    if verify and (not old or not install.alive()):
        raise RuntimeError("本机助手尚未就绪，请退出游戏后重新安装。")


def game_running():
    result = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH"], check=True,
                            stdout=subprocess.PIPE, timeout=20)
    return any(line.lower().startswith((b'"dontstarve_steam', b'"dontstarve_dedicated_server'))
               for line in result.stdout.splitlines())


def prepare(base):
    py = base / "venv/Scripts/python.exe"
    if not py.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(base / "venv")], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
                    "-q", "-r", str(base / "requirements.txt")], check=True)
    subprocess.run([str(py), "-X", "utf8", "-B", "main.py", "--check"], cwd=base, check=True, timeout=60)


def run(base, game, *, mode="install", backend=None, user_skill=None):
    verify = mode == "verify"
    if not verify and game_running():
        raise RuntimeError("请先正常保存并退出游戏和专用服务器，安装器不会强制关闭。")
    for rel in ("venv", "venv/Scripts", "venv/Scripts/python.exe", "team_config.json", "voice.json"):
        guard_path(base, Path(rel))
    config, models = planner(base, backend)
    if verify and config is not None:
        raise RuntimeError("还没有本机团队配置。")
    core = game / install.CORE
    record = base / RECORD
    check_pair(base, game, config or read_json(base / "team_config.json"), verify)
    files = dict(package_mod.game_files(base))
    for required in (*install.CORE_FILES, "modworldgenmain.lua", "scripts/jev_skill_command.lua"):
        if Path(required) not in files:
            raise RuntimeError(f"仓库缺少 {required}，请获取完整仓库。")
    for role in package_mod.ROLES:
        solo_guide(base / ".agents" / SKILL, role)
    known = read_json(record) if record.is_file() else {}
    check_files(core, files, known, verify)
    if user_skill:
        guard_path(user_skill.parents[2], Path(".agents") / SKILL)
        extra = {rel.relative_to(SKILL): data for rel, data in package_mod.skills(base)}
        check_files(user_skill, extra, {}, verify)
    if mode == "install":
        prepare(base)
        if game_running():
            raise RuntimeError("安装期间游戏已启动，请退出后再试。")
        if config is not None:
            install.put(base / "team_config.json", json.dumps(config, ensure_ascii=False, indent=2))
        if not (base / "voice.json").exists():
            install.put(base / "voice.json", json.dumps({"enabled": False, "ptt": False}))
        for rel, data in files.items():
            install.put(core / rel, data)
        install.put(record, json.dumps({rel.as_posix(): install.sha(core / rel) for rel in files}))
        install.setup(base, game)
        if user_skill:
            for rel, data in extra.items():
                install.put(user_skill / rel, data)
            check_files(user_skill, extra, {}, True)
        check_files(core, files, {}, True)
        check_pair(base, game, read_json(base / "team_config.json"), True)
    if mode != "check":
        if skill_root(base) != core / SKILL:
            raise RuntimeError("控制器未加载配对目录中的攻略。")
        if verify:
            subprocess.run([str(base / "venv/Scripts/python.exe"), "-X", "utf8", "-B", "main.py",
                            "--check"], cwd=base, check=True, timeout=60)
    return dict(status="preflight" if mode == "check" else "installed", models=models,
                mod=str(core), skill=str(core / SKILL), roles=package_mod.ROLES,
                user_skill=str(user_skill) if user_skill else None,
                next="预检通过，可执行安装。" if mode == "check" else
                "在创建游戏 → 模组 → 服务器模组启用 Fern-DST: Team Capabilities，再选玩法和房主角色。")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--check", dest="mode", action="store_const", const="check")
    modes.add_argument("--verify", dest="mode", action="store_const", const="verify")
    cli.add_argument("--game")
    cli.add_argument("--backend", choices=("codex", "agy", "claude"))
    cli.add_argument("--user-skill", action="store_true")
    args = cli.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise RuntimeError("需要 Windows 和 64 位 Python 3.12。")
    if ROOT != Path(os.environ["LOCALAPPDATA"]) / "Fern-DST-Team":
        raise RuntimeError("请从 %LOCALAPPDATA%\\Fern-DST-Team 运行。")
    skill = Path.home() / ".agents" / SKILL if args.user_skill else None
    return run(ROOT, install.find_game(args.game), mode=args.mode or "install",
               backend=args.backend, user_skill=skill)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        # Never echo configuration, credentials or captured CLI output in the Agent response.
        message = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print(json.dumps(dict(status="blocked", reason=message), ensure_ascii=False))
        sys.exit(1)
