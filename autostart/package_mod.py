"""Build the Windows host + DST mod from portable sources only."""
from pathlib import Path
import argparse
import hashlib
import json
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
MOD = Path("Fern-DST/mods/team_capabilities")
SKILL = Path("skills/play-dst")
ROLES = ("wendy", "wickerbottom", "wathgrithr")
LOCAL = {"jev_companion_config.lua", "jev_buddy_wake_key.lua", ".fern-dst-version"}
INSTALL = b"""@echo off
setlocal
cd /d "%~dp0"
py -3.12 -X utf8 "host\\install.py" %*
if errorlevel 1 pause
""".replace(b"\n", b"\r\n")


def skills(root):
    for name in ("SKILL.md", "agents/openai.yaml", "references/wendy-camp.md", "references/party.md", *(f"references/{r}.md" for r in ROLES)):
        yield SKILL / name, (root / ".agents" / SKILL / name).read_bytes()


def game_files(root=ROOT):
    # Keep gameplay data, configuration templates and code. Never copy the working tree.
    mod = root / MOD
    for p in sorted(mod.rglob("*")):
        rel = p.relative_to(mod)
        if p.name in LOCAL or p.name == 'jev_local_review_settings.lua' or not p.is_file():
            continue
        if (rel.parts[0] == "scripts" and p.suffix == ".lua" or
                rel.parts[0] == "anim" and p.suffix == ".zip" or
                rel.as_posix() in {"modinfo.lua", "modmain.lua", "modworldgenmain.lua",
                                   "modicon.tex", "modicon.xml", "preview.jpg", "README.md"}):
            yield rel, p.read_bytes()
    yield from skills(root)


def contents(root=ROOT):
    yield from game_files(root)
    yield Path("Install.cmd"), INSTALL
    host = Path("host")
    for name in ("install.py", "buddy_wake.py", "README.md", "Uninstall.cmd"):
        yield host / name, (root / "autostart" / name).read_bytes()
    runtime = host / "runtime"
    for name in ("main.py", "requirements.txt", "team_config.example.json", "configure_brain.py",
                 "voice.ps1.txt", "qwen_mic.py", "team_room.py", "生存分工.txt", "Fern-DST/LICENSE",
                 "Fern-DST/data/worldgen_resources.json", "Fern-DST/data/DSTKnowledge.txt",
                 "team_capabilities/planning/squad_guide.md"):
        yield runtime / name, (root / name).read_bytes()
    for directory in ("team_capabilities", "Fern-DST/python"):
        for p in sorted((root / directory).rglob("*.py")):
            rel = p.relative_to(root)
            if not set(rel.parts).intersection({"tests", "lab", "tools", "__pycache__"}):
                yield runtime / rel, p.read_bytes()


def build(archive, root=ROOT):
    archive.parent.mkdir(parents=True, exist_ok=True)
    files = dict(contents(root))
    manifest = {rel.as_posix(): hashlib.sha256(data).hexdigest()
                for rel, data in files.items()}
    files[Path("host/files.json")] = json.dumps(manifest, indent=2).encode()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        for rel, data in files.items():
            z.writestr("team_capabilities/" + rel.as_posix(), data)
    return len(files)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("archive", type=Path)
    opts = cli.parse_args()
    print(build(opts.archive), "files", opts.archive)
